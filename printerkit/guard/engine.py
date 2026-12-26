"""The gate between an agent and paper (or ink): jobs, decisions, grants, and the sentences the agent relays.

Who decides what:

- The **prompt hook** reads the user's own latest message, classifies it, stores the turn record,
  turns a reply to a pending question into a single-use grant, and handles "stop printing" and
  telling-offs.
- The **command hook** sees ``printerkit print ...`` (or ``maintain``, or a loosening ``rules``
  change) before it runs, applies the gate to the exact job against that turn record, and either
  mints a grant (the command then prints) or denies it with one sentence for the agent to relay.
  Other routes to a printer (``lp``, ``lpr``...) are denied and pointed to ``printerkit print``.
- The **CLI** sends only with an unspent grant for the exact job fingerprint, or, with no hook
  installed, after a yes typed in a real terminal. Without either it refuses (exit 3).

Exit codes of the gated commands: 0 printed (or already sent), 2 usage, 3 needs a yes, 4 refused,
5 printer not ready.

>>> lang_of("imprime la facture stp"), lang_of("print the invoice")
('fr', 'en')
>>> next_limit(48, 20)
50
"""

from __future__ import annotations

import argparse
import fnmatch
import functools
import os
import re
import shlex
import sys
import time
from pathlib import Path

from .. import maintenance
from ..util import PrinterkitError
from . import rules as rules_mod
from . import shellwalk, state
from .classify import Ctx, Job, base_name, classify, classify_maintenance, classify_reply, gate

EXIT_OK, EXIT_USAGE, EXIT_NEEDS_YES, EXIT_REFUSED, EXIT_NOT_READY = 0, 2, 3, 4, 5
MAINT_TIERS = maintenance.TIERS
MAINT_NAMES = {k: a.names for k, a in maintenance.ACTIONS.items()}
LIMIT_STEPS = (25, 30, 40, 50, 75, 100, 150, 200, 300, 500)


class Refused(PrinterkitError):
    """The gate said no (for now): ``code``, the ``sentence`` to relay, and the CLI ``exit`` code."""

    def __init__(self, code: str, sentence: str, exit: int = EXIT_NEEDS_YES, pending: str = ""):
        super().__init__(sentence)
        self.code, self.sentence, self.exit, self.pending = code, sentence, exit, pending


# ================================================================== the job


def print_parser(prog="printerkit print") -> argparse.ArgumentParser:
    """The one definition of ``printerkit print``'s options (the CLI and the hook both parse with it)."""
    p = argparse.ArgumentParser(prog=prog, add_help=True)
    p.add_argument("file")
    p.add_argument("--printer", "-p", help="a registered printer's name, alias or queue (default: the default printer)")
    p.add_argument("--copies", "-n", type=int, default=1)
    p.add_argument("--pages", dest="page_ranges", help="page ranges, e.g. 1-3,7")
    p.add_argument("--page-set", choices=["odd", "even"])
    p.add_argument("--order", choices=["normal", "reverse"])
    p.add_argument("--sides", choices=["one-sided", "two-sided-long-edge", "two-sided-short-edge"])
    p.add_argument("--color", choices=["color", "monochrome"])
    p.add_argument("--media", default="A4")
    p.add_argument("--fit", action="store_true", help="shrink to the page (default: 100%%)")
    p.add_argument("--nup", type=int, default=1, help="pages per side")
    p.add_argument("-o", dest="options", action="append", default=[], metavar="KEY=VALUE")
    p.add_argument("--dry-run", action="store_true", help="report pages and the gate's outcome; send nothing")
    p.add_argument("--user-said", default="", help="the user's words, recorded in the ledger (authorises nothing)")
    return p


def _registry_and_rules(printer_spec, env=None):
    from .. import printers

    reg = printers.load(env)
    shared = rules_mod.load(env)
    if not reg.get("printers"):
        return reg, None, shared
    name = printers.resolve(reg, printer_spec)
    return reg, dict(reg["printers"][name], name=name), printers.effective_rules(shared, reg, name)


def job_spec(ns, *, cwd: str | None = None, env=None) -> dict:
    """Everything the gate needs about one print job, and its fingerprint."""
    from ..devices import resolve_queue
    from ..printing import count_pages, file_digest, page_count_of_range

    path = Path(ns.file).expanduser()
    if not path.is_absolute():
        path = Path(cwd or os.getcwd()) / path
    if not path.is_file():
        raise PrinterkitError(f"no such file: {path}")
    _reg, prof, rules = _registry_and_rules(ns.printer, env)
    queue = prof["queue"] if prof else resolve_queue(ns.printer)
    pages = page_count_of_range(count_pages(path), ns.page_ranges)
    if pages is not None and ns.page_set:
        pages = (pages + (1 if ns.page_set == "odd" else 0)) // 2
    if pages is not None and ns.nup and ns.nup > 1:
        pages = -(-pages // ns.nup)
    options = sorted(ns.options or [])
    job = {
        "kind": "print",
        "path": str(path),
        "file": path.name,
        "file_sha": file_digest(path),
        "queue": queue,
        "printer": prof["name"] if prof else queue,
        "copies": max(1, ns.copies),
        "page_ranges": ns.page_ranges,
        "page_set": ns.page_set,
        "sides": ns.sides,
        "nup": ns.nup,
        "media": ns.media,
        "fit": ns.fit,
        "color": ns.color,
        "order": ns.order,
        "options": options,
        "pages": pages,
    }
    job["pages_total"] = None if pages is None else pages * job["copies"]
    job["sheets"] = (
        None
        if pages is None
        else (-(-job["pages_total"] // 2) if (ns.sides or "").startswith("two") else job["pages_total"])
    )
    job["fp"] = _print_fp(job)
    job["_rules"] = rules
    job["_own_rules"] = (prof or {}).get("rules") or {}
    return job


FP_KEYS = (
    "kind",
    "file_sha",
    "queue",
    "copies",
    "page_ranges",
    "page_set",
    "sides",
    "nup",
    "media",
    "fit",
    "color",
    "order",
    "options",
)
PASS2 = re.compile(r"^(.*)-pass2(\.pdf)$", re.IGNORECASE)


def _print_fp(job: dict) -> str:
    return state.fingerprint({k: job.get(k) for k in FP_KEYS})


def _second_pass(job: dict) -> dict | None:
    """For a sent ``<stem>-pass1.pdf``, the job spec of its ``<stem>-pass2.pdf`` (same options), if it exists."""
    from ..printing import count_pages, file_digest

    m = re.match(r"^(.*)-pass1(\.pdf)$", job.get("path", ""), re.IGNORECASE)
    if not m or not os.path.isfile(m.group(1) + "-pass2" + m.group(2)):
        return None
    path = m.group(1) + "-pass2" + m.group(2)
    job2 = dict(job, path=path, file=os.path.basename(path), file_sha=file_digest(path), pages=count_pages(path))
    job2["pages_total"] = (job2["pages"] or 0) * job2["copies"]
    job2["fp"] = _print_fp(job2)
    return job2


def maint_spec(action: str, printer: str | None, env=None) -> dict:
    _reg, prof, rules = _registry_and_rules(printer, env)
    name = prof["name"] if prof else (printer or "default")
    action = maintenance.canonical(action)
    tier = MAINT_TIERS.get(action, 1)
    job = {"kind": "maintain", "action": action, "tier": tier, "printer": name}
    job["fp"] = state.fingerprint(
        {"kind": "maintain", "action": action, "printer": name, "minute": int(time.time() // 3600)}
    )  # one yes, valid within the hour
    job["_rules"] = rules
    return job


# ================================================================== sentences


def lang_of(text: str) -> str:
    return (
        "fr"
        if re.search(
            r"\b(imprime\w*|le|la|les|une?|stp|svp|merci|oui|fais|est|pas|mon|ma|ton|ta)\b", (text or "").lower()
        )
        and not re.search(r"\b(the|please|print)\b", (text or "").lower())
        else "en"
    )


def next_limit(total: int, current: int) -> int:
    return next((s for s in LIMIT_STEPS if s >= total and s > current), max(total, current + 1))


def _job_words(job: dict) -> str:
    if job.get("kind") == "maintain":
        return MAINT_NAMES[job["action"]][0]
    n = job.get("pages_total")
    pages = "unknown number of pages" if n is None else f"{n} page{'s' if n != 1 else ''}"
    if job.get("copies", 1) > 1:
        return f"{job['copies']} copies of {job['file']} ({pages} in all)"
    return f"{job['file']} ({pages})"


SENTENCES = {
    "en": {
        "over_page_limit": "Not printed: {file} is {pages} pages and your limit is {limit} per request. Print it on "
        "{printer}? Reply yes, no, or 'always' to raise the limit to {new_limit}.",
        "over_day_budget": "Not printed: that would make {total_today} pages today and your daily budget is {budget}. "
        "Print {job} on {printer}? Reply yes, no, or 'always' to raise the budget to {new_budget}.",
        "extension_not_printable": "Not printed: .{ext} is not on your list of printable file types. Print {job} on "
        "{printer}? Reply yes, no, or 'always' to add .{ext} to the list.",
        "different_file": "Not printed: you named another file and I was about to send {file}. Print {job} on "
        "{printer}? Reply yes or no.",
        "copies_not_stated": "Not printed: you didn't say how many copies and I was about to print {copies}. Print "
        "{job} on {printer}? Reply yes or no.",
        "page_count_unknown": "Not printed: I can't count the pages of {file}. Print it on {printer} anyway? Reply "
        "yes or no.",
        "print_it_without_offer": "Just to be sure which one: print {job} on {printer}? Reply yes or no.",
        "which_file": "Which one do you mean: {files}? Name it (for example 'print {first}') and I'll send it to "
        "{printer}.",
        "unfinished_run": "A two-sided run of {other} is unfinished (its backs are not printed yet). Print {job} on "
        "{printer} anyway? Reply yes or no.",
        "request_not_from_user": "Not printed: the request to print didn't come from you. Print {job} on {printer}? "
        "Reply yes or no.",
        "no_printer_word": "Did you mean on paper? I can send {job} to {printer}. Reply yes or no.",
        "not_an_order": "Did you mean on paper, now? I can send {job} to {printer}. Reply yes or no.",
        "ask_always": "Print {job} on {printer}? Reply yes or no.",
        "conflict": "You asked to print one thing and not another. Tell me exactly which files to print.",
        "printer_not_ready": "Not printed: {printer} isn't answering (off, asleep or off the network), and a queued "
        "job would print whenever it wakes. Switch it on and say 'go', or say 'cancel'.",
        "not_asked": "Say 'print' and I'll send it to {printer} ({pages} pages).",
        "uses_a_sheet": "Run {a} {job} on {printer}? It uses {cost}. Reply yes or no.",
        "uses_ink": "Run {a} {job} on {printer}? It uses some ink. Reply yes or no.",
        "uses_more_ink": "Run {a} {job} on {printer}? It uses more ink than a normal cleaning. Reply yes or no.",
        "uses_a_lot_of_ink": "Run {a} {job} on {printer}? It uses a great amount of ink and fills the waste-ink "
        "cartridge. Reply 'yes, {job}' to confirm, or no.",
        "no_way_back": "Run {a} {job} on {printer}? It uses {cost}. Reply 'yes, {job}' to confirm, or no.",
        "loosen_rule": "Change your print rules: {diff}? Reply yes or no.",
        "multipass_reload": "Turn the printed stack as shown and put it back in the tray. Say 'done' when it's "
        "loaded, and I'll print the backs ({file}, {pages} pages) on {printer}.",
    },
    "fr": {
        "over_page_limit": "Pas imprimé : {file} fait {pages} pages et ta limite est de {limit} par demande. Je "
        "l'imprime sur {printer} ? Réponds oui, non, ou « toujours » pour passer la limite à "
        "{new_limit}.",
        "extension_not_printable": "Pas imprimé : .{ext} n'est pas dans ta liste de types imprimables. J'imprime {job}"
        " sur {printer} ? Réponds oui, non, ou « toujours » pour ajouter .{ext}.",
        "print_it_without_offer": "Pour être sûr du fichier : j'imprime {job} sur {printer} ? Oui ou non.",
        "which_file": "Lequel veux-tu : {files} ? Dis-le (par exemple « imprime {first} ») et je l'envoie à {printer}.",
        "unfinished_run": "Un recto verso de {other} n'est pas fini (les versos ne sont pas imprimés). J'imprime {job} "
        "sur {printer} quand même ? Oui ou non.",
        "printer_not_ready": "Pas imprimé : {printer} ne répond pas (éteinte, en veille ou hors réseau). Allume-la et "
        "dis « vas-y », ou dis « annule ».",
        "not_asked": "Dis « imprime » et je l'envoie à {printer} ({pages} pages).",
        "ask_always": "J'imprime {job} sur {printer} ? Oui ou non.",
    },
}


def sentence(code: str, job: dict, *, lang: str = "en", **extra) -> str:
    rules = job.get("_rules") or rules_mod.defaults()
    limit = rules["limits"]["max_pages"]
    total = job.get("pages_total") or 0
    fields = {
        "file": job.get("file", ""),
        "pages": job.get("pages_total"),
        "printer": job.get("printer", ""),
        "job": _job_words(job),
        "limit": limit,
        "new_limit": next_limit(total, limit),
        "copies": job.get("copies", 1),
        "ext": Path(job.get("file", "")).suffix.lstrip(".").lower(),
        "budget": rules["limits"]["pages_per_day"],
    }
    if job.get("kind") == "maintain":
        fields["a"] = "an" if fields["job"][0] in "aeiou" else "a"
        fields["cost"] = maintenance.ACTIONS[job["action"]].cost
    fields.update(extra)
    fields.setdefault("total_today", total)
    fields.setdefault("new_budget", next_limit(fields["total_today"], fields["budget"]))
    template = SENTENCES.get(lang, {}).get(code) or SENTENCES["en"].get(code) or SENTENCES["en"]["not_an_order"]
    return template.format(**fields)


def _maint_code(job: dict) -> str:
    """Which question a maintenance action asks."""
    last = "uses_a_lot_of_ink" if maintenance.ACTIONS[job["action"]].uses_ink else "no_way_back"
    return {1: "uses_a_sheet", 2: "uses_ink", 3: "uses_more_ink"}.get(job["tier"], last)


def always_change(code: str, job: dict) -> dict | None:
    """The rule change an 'always' reply makes, per reason code (or None). It changes the rule
    that stopped the job: the printer's own where it has one (``printer``), else the shared (None)."""
    change = _always_change(code, job)
    if change:
        change["printer"] = job["printer"] if _has_own(job.get("_own_rules"), change["key"]) else None
    return change


def _has_own(own_rules: dict | None, key: str) -> bool:
    """Whether a printer's overrides set ``key`` (dotted)."""
    node = own_rules or {}
    for part in key.split("."):
        node = node.get(part) if isinstance(node, dict) else None
    return node is not None


def _always_change(code: str, job: dict) -> dict | None:
    rules = job.get("_rules") or rules_mod.defaults()
    total = job.get("pages_total") or 0
    if code == "over_page_limit":
        return {"key": "limits.max_pages", "op": "set", "value": next_limit(total, rules["limits"]["max_pages"])}
    if code == "over_day_budget":
        return {
            "key": "limits.pages_per_day",
            "op": "set",
            "value": next_limit(total, rules["limits"]["pages_per_day"]),
        }
    if code == "extension_not_printable":
        return {
            "key": "trigger.printable_extensions",
            "op": "add",
            "value": Path(job["file"]).suffix.lstrip(".").lower(),
        }
    return None


# ================================================================== the decision


def origin_of(prompt: str) -> str:
    """``human``, ``peer`` (another session) or ``system`` (a task or scheduled notice) from the prompt's wrapper."""
    head = (prompt or "").lstrip()[:200]
    if head.startswith("<cross-session-message") or "<cross-session-message from=" in head:
        return "peer"
    if head.startswith(("<task-notification", "<scheduled-task", "<system-reminder", "<command-name>")):
        return "system"
    return "human"


def _flat(rules: dict, env=None) -> dict:
    from .. import printers

    return rules_mod.flat(rules, extra_aliases=printers.all_aliases(printers.load(env)))


def _recent(session: str, rules: dict, env=None) -> tuple[list, str]:
    """``(file names this session named, offered or printed lately, an unfinished two-sided run's file or "")``."""
    window = rules["inference"]["window_s"]
    cutoff = time.time() - window
    rows = [r for r in state.ledger(100000, env=env) if r.get("time", 0) >= cutoff]
    names, sent = [], []
    for r in rows:
        if r.get("event") in ("named", "offered") and r.get("session") == session:
            names += list(r.get("files") or [r.get("file")])
        elif r.get("event") == "sent" and r.get("file") and r.get("session") == session:
            sent.append(r["file"])  # printed already: not a candidate again, but it shows an unfinished run
    halves = {}
    for f in sent:
        m = re.match(r"^.*-pass([12])\.\w+$", f.rsplit("/", 1)[-1], re.IGNORECASE)
        if m:
            halves.setdefault(base_name(f), set()).add(m.group(1))
    mid = next((b for b, h in reversed(list(halves.items())) if h == {"1"}), "")
    return [base_name(n) for n in names if n], mid


def _made_since(path, turn: dict) -> bool:
    """True when ``path`` was written after the user's latest message (the session made it for that request)."""
    try:
        return bool(path) and bool(turn.get("time")) and os.path.getmtime(path) >= turn["time"]
    except OSError:
        return False


def _ctx(job: dict, session: str, turn: dict, rules: dict, env=None) -> Ctx:
    pend = state.pending(session, env)
    candidates, mid_run = _recent(session, rules, env)
    if _made_since(job.get("path"), turn):
        candidates = candidates + [job["file"]]  # a file made after the request is a candidate (page cap applies)
    window = rules["dedupe"]["window_s"]
    return Ctx(
        origin=turn.get("origin", "unknown"),
        offered=bool(
            pend.get("kind") == "offer" and pend.get("fp") == job["fp"] and pend.get("time", 0) < turn.get("time", 0)
        ),
        last_printed=bool(state.last_send(job["fp"], within_s=86400, env=env)),
        duplicate=bool(state.last_send(job["fp"], within_s=window, env=env)),
        paused=bool(state.paused(session, env)),
        used_this_turn=state.pages_sent(turn_id=turn.get("turn"), env=env) if turn.get("turn") else 0,
        used_today=state.pages_sent(since_s=86400, env=env),
        day_budget=rules["limits"]["pages_per_day"],
        candidates=candidates,
        mid_run=mid_run,
    )


def _verdict_from_turn(turn: dict, rules: dict, env=None):
    return classify(turn.get("words", ""), _flat(rules, env))


def decide(job: dict, session: str, env=None) -> tuple[str, str]:
    """``(outcome, code)`` for an agent's attempt at ``job`` in ``session`` (ALLOW / ASK / OFFER / DENY)."""
    rules = job["_rules"]
    turn = state.turn(session, env)
    mode = rules["mode"]
    if mode == "off":
        return "ALLOW", "guard_off"
    if mode == "deny_all":
        return "DENY", "deny_all"
    if state.paused(session, env):  # before any question: a yes to one would not print either
        return "DENY", "paused"
    if not turn:
        return "ASK", "ask_always"  # no record of what the user said: ask
    if job["kind"] == "maintain":
        action, _tier, asked = classify_maintenance(turn.get("words", ""))
        by_name = rules["maintenance"]["by_name_is_yes_up_to_tier"]
        if (
            turn.get("origin") == "human"
            and asked
            and action in (job["action"], job["action"].replace("head_", ""))
            and job["tier"] <= by_name
        ):
            return "ALLOW", "asked_by_name"
        return "ASK", _maint_code(job)
    verdict = _verdict_from_turn(turn, rules, env)
    window = rules["dedupe"]["window_s"]
    if any(
        s.get("fp") == job["fp"] and s.get("turn") == turn.get("turn") for s in state.sends(since_s=window, env=env)
    ):
        return "DENY", "duplicate"  # what this message asked for was sent
    asked_first = PASS2.match(job.get("file", "")) or mode == "ask_always"
    if asked_first and not verdict.again and state.last_send(job["fp"], within_s=window, env=env):
        return "DENY", "duplicate"  # a retry: no question, whose yes would print it twice
    if PASS2.match(job.get("file", "")):
        return "ASK", "multipass_reload"  # the backs print only after the user says the stack is reloaded
    if mode == "ask_always" and verdict.kind not in ("stop", "scolding", "negated"):
        return "ASK", "ask_always"
    if rules["evidence"]["require_user_origin"] is False and turn.get("origin") != "human":
        turn = dict(turn, origin="human")
    gjob = Job(file=job["file"], pages=job["pages"] or 0, copies=job["copies"], known_pages=job["pages"] is not None)
    ctx = _ctx(job, session, turn, rules, env)
    ctx.origin = turn.get("origin", "unknown")
    outcome, code = gate(verdict, gjob, ctx, _flat(rules, env))
    if code == "not_asked" and not rules["trigger"]["offers"]:
        return "ASK", "not_an_order"
    if outcome == "ASK" and code == "printer_not_ready":
        return outcome, code
    return outcome, code


# ================================================================== hooks


def _deny(reason: str) -> dict:
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }
    }


def _context(event: str, text: str) -> dict:
    return {"hookSpecificOutput": {"hookEventName": event, "additionalContext": text}}


def hook_prompt(payload: dict, env=None) -> dict | None:
    """UserPromptSubmit: record the turn; settle a pending question; handle stop and telling-offs."""
    session = payload.get("session_id") or "nosession"
    prompt = payload.get("prompt") or ""
    origin = origin_of(prompt)
    rules = rules_mod.load(env)
    if origin == "system" and state.turn(session, env).get("origin") == "human":
        return None  # a task or scheduled notice is not the user: judge by their latest own message
    turn = state.save_turn(session, {"words": prompt[:4000], "origin": origin, "lang": lang_of(prompt)}, env)
    if origin != "human":
        return None
    notes = []
    pend = state.pending(session, env)
    if pend and pend.get("kind") != "offer":
        notes.append(_settle(pend, prompt, session, turn, rules, env))
    verdict = classify(prompt, _flat(rules, env))
    files = [t.rsplit("/", 1)[-1] for t in verdict.targets if re.search(r"\.\w{2,5}$", t)]
    if files and verdict.kind.startswith("paper"):
        state.record("named", env=env, session=session, files=files)
    if verdict.kind in ("stop", "scolding"):
        notes.append(_telling_off(verdict.kind, session, rules, env))
    elif verdict.kind == "standing_rule" and rules["mode"] == "enforce":
        old = rules["mode"]
        rules_mod.apply_change("mode", "ask_always", old=old, because=prompt[:300], how="tightening", env=env)
        notes.append(
            "printerkit: the user set a standing rule; every print now asks first (mode enforce -> "
            "ask_always). Mention it in one short clause."
        )
    elif verdict.kind == "ambiguous" or (
        verdict.kind in ("info", "screen") and re.search(r"\bprint", prompt, re.IGNORECASE) and len(prompt.split()) < 25
    ):
        notes.append(
            "printerkit: this message mentions printing but does not pass the print rule. If the user "
            "plausibly wants paper, prepare the file and run `printerkit print <file>`: it will not print, "
            "and it gives you the one sentence to ask. If they mean screen output, do not mention printing."
        )
    notes = [n for n in notes if n]
    return _context("UserPromptSubmit", "\n".join(notes)) if notes else None


def _settle(pend: dict, prompt: str, session: str, turn: dict, rules: dict, env=None) -> str:
    reply, frustrated = classify_reply(prompt, max_words=rules["confirm"]["max_reply_words"])
    pid = pend.get("id")
    if pend.get("pick") and reply in ("yes", "yes_always"):
        return f'printerkit: pending {pid} asks WHICH file; a yes picks nothing. Nothing was approved. Ask once more: "{pend.get("sentence", "")}"'
    if reply in ("yes", "yes_always"):
        if pend.get("named_reply") and not re.search(pend["named_reply"], prompt, re.IGNORECASE):
            return (
                f"printerkit: pending {pid} needs the action's name in the reply (for example 'yes, "
                f"{pend.get('label', '')}'). Nothing was approved. Ask once more."
            )
        state.mint_grant(
            pend["fp"],
            by="reply",
            ttl_s=rules["confirm"]["grant_ttl_s"],
            session=session,
            turn_id=turn["turn"],
            words=prompt,
            env=env,
        )
        state.close_pending(session, env)
        state.record("confirmed", env=env, pending=pid, fp=pend["fp"], session=session, said=prompt[:200])
        extra = ""
        if pend.get("kind") == "rule":
            return (
                f"printerkit: the user approved rule change {pid} ({pend.get('label', '')}). Run the same "
                "`printerkit rules` command again now, unchanged."
            )
        change = pend.get("always")
        if reply == "yes_always" and change:
            entry = _apply_always(change, because=prompt, env=env)
            extra = (
                f" Rule changed at their request: {entry['key']} {entry['old']} -> {entry['new']}; mention it in one short clause."
                if entry
                else " No rule was changed: the rules or the printers are not what they were when it was asked. Say so."
            )
        elif frustrated and change:
            extra = (
                f" They sounded impatient: after it prints, offer once: \"So I don't ask next time, "
                f'{_change_words(change)}? (yes / no)"'
            )
        return (
            f"printerkit: the user's reply confirmed {pid} ({pend.get('label', '')}). Run the same command "
            f"again now, unchanged.{extra}"
        )
    if reply == "no":
        state.close_pending(session, env)
        state.record("declined", env=env, pending=pid, fp=pend.get("fp"), session=session)
        return f"printerkit: the user declined {pid}. Do not print it, and do not ask again."
    if reply == "unclear":
        return (
            f"printerkit: the reply was not a clear yes or no to {pid}. Nothing was approved. Ask once more: "
            f'"{pend.get("sentence", "")}"'
        )
    return ""  # a new instruction: the pending stays until it expires or is replaced


def _change_words(change: dict) -> str:
    rule = change["key"].split(".")[-1].replace("_", " ")
    where = f" for {change['printer']}" if change.get("printer") else ""
    if change["op"] == "add":
        return f"add {change['value']} to {rule}{where}"
    return f"set {rule} to {change['value']}{where}"


def _apply_always(change: dict, *, because: str, env=None) -> dict | None:
    """Make the change an 'always' was asked for; None when it no longer raises that rule, when its
    printer is gone, or when the question does not say whose rule it is (one an older version asked)."""
    from .. import printers

    printer = change.get("printer")
    if "printer" not in change or (printer and printer not in printers.load(env)["printers"]):
        return None  # by its own name: an alias may name another printer by now
    try:
        rules = printers.effective_rules(rules_mod.load(env), printers.load(env), printer) if printer else None
        old, new = rules_mod.plan_change(rules or rules_mod.load(env), change["key"], change["op"], change["value"])
    except PrinterkitError:
        return None
    if rules_mod.direction(change["key"], old, new) != "looser":
        return None
    return _apply_rule_change(change, because=because, how="reply", printer=printer, env=env)


def _apply_rule_change(change: dict, *, because: str, how: str, printer: str | None, env=None) -> dict:
    entry = _apply_rule_change_now(change, because=because, how=how, printer=printer, env=env)
    state.close_pending_where(  # a rule change made by another route must not leave its question open
        lambda it: (
            it.get("kind") == "rule"
            and (it.get("change") or {}).get("key") == change["key"]
            and str((it.get("change") or {}).get("value")) == str(change["value"])
            and ((it.get("change") or {}).get("printer") or None) == (printer or None)
        ),
        env,
    )
    return entry


def _apply_rule_change_now(change: dict, *, because: str, how: str, printer: str | None, env=None) -> dict:
    from .. import printers

    rules, reg = rules_mod.load(env), printers.load(env)
    if printer:  # its own rules where it has some: a list grows from the printer's list
        rules = printers.effective_rules(rules, reg, printer)
    old, new = rules_mod.plan_change(rules, change["key"], change["op"], change["value"])
    if printer:
        printers.set_override(reg, printer, change["key"], new)
        printers.save(reg, env)
        entry = {"key": f"{printer}:{change['key']}", "old": old, "new": new}
        rules_mod.read_log  # noqa: B018 - the registry change is logged below
        state.record("rule_change", env=env, key=entry["key"], old=old, new=new, because=because[:300], how=how)
        return entry
    return rules_mod.apply_change(change["key"], new, old=old, because=because[:300], how=how, env=env)


def _telling_off(kind: str, session: str, rules: dict, env=None) -> str:
    window = rules["learning"]["scold_window_s"]
    recent = [r for r in state.sends(since_s=window, env=env) if r.get("session") == session]
    if kind == "scolding" and not recent:
        return (
            "printerkit: the user may be objecting to printing, but this session printed nothing in the last "
            "hour. Answer them; nothing was changed."
        )
    cancelled = []
    from ..printing import cancel, jobs

    queued = {j["job"] for j in jobs()}
    for r in recent:
        if r.get("job_id") in queued:
            try:
                cancel(r["job_id"])
                cancelled.append(r["job_id"])
            except Exception:  # noqa: BLE001, S110 - a finished job cannot be cancelled; that is fine
                pass
    state.pause(session, kind, env)
    if kind == "stop":
        return (
            f"printerkit: the user asked to stop printing. Cancelled: {', '.join(cancelled) or 'nothing was left'}"
            ". Printing is paused for this session. Confirm in one sentence; do not print anything."
        )
    last = recent[-1]
    proposal = propose_from(last, env)
    if proposal:
        pend = state.save_pending(
            session,
            {"kind": "rule", "fp": state.fingerprint(proposal), "label": proposal["text"], "change": proposal},
            env,
        )
        where = f" --printer {shlex.quote(proposal['printer'])}" if proposal.get("printer") else ""
        offer = (
            f'offer exactly this change: "{proposal["text"]}" (proposal {pend["id"]}). If they say yes, run '
            f"`printerkit rules {proposal['op']} {proposal['key']} {shlex.quote(str(proposal['value']))}{where} "
            '--because "<their words>"`.'
        )
    else:
        offer = "offer to make every print ask first (`printerkit rules set mode ask_always`)."
    return (
        f"printerkit: the user is objecting to a print. Facts: {last.get('file')} "
        f"({last.get('pages_total')} pages) sent {last.get('when')} on {last.get('printer')}. It was allowed "
        f"because: {last.get('allowed_by', 'unknown')}. Done already: cancelled "
        f"{', '.join(cancelled) or 'nothing (it had finished)'}; printing is paused for this session.\n"
        "Reply in at most three sentences: apologise once, say why it printed in plain words, and "
        + offer
        + " Do not print anything."
    )


def propose_from(sent: dict, env=None) -> dict | None:
    """The narrowest rule change that would have stopped this print (from the ledger's ``allowed_by``):
    of the printer's own rule where it has one (``printer``), else of the shared."""
    from .. import printers

    change = _propose_from(sent)
    prof = printers.load(env)["printers"].get(sent.get("printer")) or {}
    if change and _has_own(prof.get("rules"), change["key"]):
        change.update(printer=sent["printer"], text=f"{change['text']}, on {sent['printer']}")
    return change


def _propose_from(sent: dict) -> dict | None:
    why, target = sent.get("allowed_by", ""), sent.get("target", "")
    if why == "paper_target" and target:
        ext = Path(target).suffix.lstrip(".").lower()
        if ext:
            return {
                "key": "trigger.printable_extensions",
                "op": "remove",
                "value": ext,
                "text": f"stop treating .{ext} files as printable by name",
            }
        return {
            "key": "trigger.paper_nouns",
            "op": "remove",
            "value": target,
            "text": f"stop treating '{target}' as a paper request",
        }
    if why == "paper_anaphoric":
        return {"key": "trigger.offers", "op": "set", "value": False, "text": "make 'print it' always ask"}
    if why == "confirmed":
        return {"key": "mode", "op": "set", "value": "ask_always", "text": "ask before every print"}
    if sent.get("pages_total"):
        lower = max(1, int(sent["pages_total"]) - 1)
        return {"key": "limits.max_pages", "op": "set", "value": lower, "text": f"lower the page limit to {lower}"}
    return None


# ------------------------------------------------------------------ command hook

PRINT_ROUTES = {"lp", "lpr", "enscript", "a2ps", "cupsenable", "cupsaccept"}
#: Every command name that may reach a printer, judged by :func:`other_route`.
ROUTE_NAMES = PRINT_ROUTES | {"ipptool", "soffice", "libreoffice", "lowriter"}
#: Network tools that reach a printer's port or ``ipp://`` URI.
NET_TOOLS = ("curl", "wget", "nc", "ncat")
_PRINTER_ADDRESS = re.compile(r":(631|9100|515)\b|ipps?://")
#: A printer's port as a word of its own (``nc printer 9100``).
PRINTER_PORTS = ("631", "9100", "515")
#: bash's network redirection to a printer's port: ``cat a.pdf > /dev/tcp/printer/9100``.
_DEV_TCP = re.compile(r"/dev/(?:tcp|udp)/[^/\s]+/(?:631|9100|515)\b")
#: Flags of a network tool that send a body, with the value attached or not (``-d@a``, ``--json @a``).
_SENDS_DATA = ("-d", "-F", "-T", "-X", "--data", "--json", "--form", "--upload-file", "--post", "--body", "--method")
#: A command name the shell finishes building: a variable, a substitution, a glob, a brace list.
_BUILT = re.compile(r"[$`*?\[{]")
#: The parts of a name made of variables or substitutions, matched as ``*``.
_DYNAMIC = re.compile(r"\$\{[^}]*\}|\$\w+|`[^`]*`")
_GLOB_CHARS = re.compile(r"[*?]|\[[^\]]*\]")
#: Longer words are not matched as names a route may be built as (fnmatch on a huge word is slow).
MAX_GLOB_WORD = 256
#: A variable or substitution reference, in a command name: ``${X:-w}``, ``$X``, a substitution word.
_REF = re.compile(r"(\$__sub_[0-9a-f]*__)|\$\{([A-Za-z_]\w*)(?:(:?[-=+?])([^}]*))?\}|\$([A-Za-z_]\w*)")
_SUB_WORD = re.compile(r"\$__sub_[0-9a-f]*__")
#: Commands whose arguments a substitution prints as they are: ``$(command -v lp)``.
PRINTERS = {"echo", "printf", "command", "which", "type", "realpath", "readlink"}
MAX_EXPANSIONS = 32
MAX_EXPANSION_DEPTH = 4
_NAMES_A_ROUTE = re.compile(
    r"\b(lp|lpr|enscript|a2ps|cups\w+|soffice|libreoffice|lowriter|ipptool|printerkit|631|9100|515|"
    r"rules\.json|printers\.json)\b"
)
GUARDED_SUBCOMMANDS = {"print", "maintain", "rules", "resume", "approve", "guard"}


_REDIRECT = re.compile(r"^\d*(?:>>?|<)(?:&\d+|&-)?$|^\d*(?:>>?|<)\S+$|^&>>?\S*$")


def _shell_args(args: list) -> list:
    """The arguments the program itself receives: shell redirections dropped (``2>&1``, ``> out``, ``2>/dev/null``)
    and ``$VAR`` / ``~`` expanded the way the shell will. Without this, ``printerkit print f.pdf 2>&1`` failed
    to parse in the hook, so no grant was minted and the CLI then refused an allowed print.

    >>> _shell_args(["print", "$HOME/a.pdf", "-p", "canon", "2>&1"])[1] == os.path.expandvars("$HOME/a.pdf")
    True
    >>> _shell_args(["print", "a.pdf", "2>", "/dev/null", ">", "out.txt"])
    ['print', 'a.pdf']
    """
    out, skip = [], False
    for a in args:
        if skip:
            skip = False
            continue
        if re.fullmatch(r"\d*(?:>>?|<)|&>>?", a):  # an operator whose target is the next word
            skip = True
            continue
        if _REDIRECT.match(a):
            continue
        a = shellwalk.with_substitutions(a)  # a message names `$(...)`, not the walk's placeholder
        out.append(os.path.expanduser(os.path.expandvars(a)))
    return out


def _printerkit_argv(words: list) -> list | None:
    """The arguments after ``printerkit`` in one command's words, or None."""
    if not words:
        return None
    cmd = os.path.basename(words[0])
    if cmd == "printerkit":
        return _shell_args(words[1:])
    if re.match(r"^python[0-9.]*$", cmd) and "-m" in words:
        i = words.index("-m")
        if words[i + 1 : i + 2] == ["printerkit"]:
            return _shell_args(words[i + 2 :])
    return None


def other_route(words: list, *, fed: bool = False) -> str:
    """The name of a non-printerkit route to a printer in ``words``, or ''.

    ``fed``: the command runs under ``xargs`` or ``parallel``, which append words read from their
    input, so a route judged by its arguments (ipptool, a network tool at a printer) is refused.

    >>> other_route(["ipptool", "ipp://p/ipp/print"]), other_route(["ipptool", "ipp://p/ipp/print"], fed=True)
    ('', 'ipptool')
    """
    cmd = re.split(r"[<>]", os.path.basename(words[0]))[0]
    args = words[1:]
    if any(_DEV_TCP.search(w) for w in words):
        return "/dev/tcp"
    if fed and (cmd == "ipptool" or (cmd in NET_TOOLS and _PRINTER_ADDRESS.search(" ".join(args)))):
        return cmd
    if cmd in PRINT_ROUTES:
        if cmd in ("enscript", "a2ps") and any(a.startswith(("-o", "--output", "-p")) for a in args):
            return ""
        return cmd
    if cmd in ("soffice", "libreoffice", "lowriter") and any(
        a in ("-p", "--pt", "-pt", "--print-to-file", "-print-to-file") or a.startswith(("--pt=", "-pt=")) for a in args
    ):
        return "" if {"--print-to-file", "-print-to-file"} & set(args) else cmd
    if cmd == "ipptool" and not _ipptool_reads_only(args):
        return "ipptool"
    at_printer = _PRINTER_ADDRESS.search(" ".join(args)) or (
        cmd in ("nc", "ncat") and any(a in PRINTER_PORTS for a in args)
    )
    if cmd in NET_TOOLS and at_printer and (cmd in ("nc", "ncat") or any(a.startswith(_SENDS_DATA) for a in args)):
        return cmd
    return ""


def built_forms(words: list, binds: dict, *, memo: dict | None = None) -> list:
    """The commands ``words`` may be once the shell builds its command name: each a list of words
    to judge with :func:`other_route`, its real arguments kept.

    A variable is each value the line gives it (``binds``: :func:`bindings`; ``${X:-w}`` adds
    ``w``), a substitution each word it may print (``$(echo lp)``, ``$(command -v lp)``); one
    the line does not give is ``*``. The names made so are matched against the route names, as
    globs where they are (``/usr/bin/ippto?l``, ``i${p}tool``); a brace list is expanded
    (``{ipptool,ipp://h/p,x}``). A name nothing is known of (``$EDITOR``) is none.

    >>> built_forms(["/usr/bin/ippto?l", "ipp://h/p"], {}), built_forms(["$I", "x"], {"I": {"lp"}})
    ([['ipptool', 'ipp://h/p']], [['lp', 'x']])
    >>> built_forms(["${EDITOR:-vi}", "notes-on-lpr.md"], {}), built_forms(["${P:-/usr/bin/lpr}"], {})
    ([], [['lpr']])
    >>> built_forms(["$P", "a.pdf"], {"P": {"${PRINT_CMD:-lpr -P office}"}})
    [['lpr', '-P', 'office', 'a.pdf']]

    ``memo`` (a dict, one per line: its ``binds`` must not change) keeps each word's expansions,
    so a word used on many commands is worked out once.
    """
    word, args = words[0], words[1:]
    if not _BUILT.search(word) or len(_SUB_WORD.sub("$S", word)) > MAX_GLOB_WORD:
        return []
    out = []
    for made in sorted(_expansions(word, binds, memo=memo)):
        pieces = made.split()  # an unquoted expansion is split into words: P="lpr -P office"
        if not pieces:
            continue
        expanded = _braces(pieces[0]) + pieces[1:]
        name = os.path.basename(expanded[0])
        if not _GLOB_CHARS.sub("", name):
            continue  # nothing of the name is known
        routes = {r for r in ROUTE_NAMES if fnmatch.fnmatchcase(r, name)}
        out += [[r, *expanded[1:], *args] for r in sorted(routes) if [r, *expanded[1:], *args] not in out]
    return out


def _expansions(word: str, binds: dict, depth: int = 0, memo: dict | None = None) -> set:
    """The words ``word`` may become: each variable and substitution in it replaced by each value
    it may have (``*`` for one not known), at most :data:`MAX_EXPANSIONS` of them. Values that
    make a route name are tried and kept first, so no number of other values can hide one."""
    from .shellwalk import scan, segments, substitution_body

    memo = {} if memo is None else memo
    if (word, depth) in memo:
        return memo[word, depth]
    m = _REF.search(word)
    if not m:
        return {word}
    if depth >= MAX_EXPANSION_DEPTH:
        return {_REF.sub("*", word)}
    sub, name, op, default, bare = m.groups()
    if sub:
        try:
            segs = segments(scan(substitution_body(sub) or "")[0])
        except ValueError:
            segs = []
        values = {a for w in segs if os.path.basename(w[0]) in PRINTERS for a in w[1:] if not a.startswith("-")}
        values |= set(binds.get(sub[1:], ()))  # the agent may name a variable so: __sub_0__=lp
    else:
        values = binds.get(name or bare, frozenset())  # the line's own set: its split is cached
        if op and op.lstrip(":") in ("-", "=") and default:
            values = frozenset(values) | {default}
    head, tail = word[: m.start()], word[m.end() :]
    helpful, rest = _split_values(frozenset(values))
    out, made_route = set(), False
    for value in [*sorted(helpful, key=lambda v: _route_first(head + v + tail)), *rest]:
        got = _expansions(head + value + tail, binds, depth + 1, memo)
        out |= got
        made_route = made_route or any(not _route_first(g)[0] for g in got)
        if len(out) >= MAX_EXPANSIONS and (made_route or len(out) >= MAX_EXPANSIONS * 4):
            break
    memo[word, depth] = set(sorted(out, key=_route_first)[:MAX_EXPANSIONS])
    return memo[word, depth]


@functools.lru_cache(maxsize=256)
def _split_values(values: frozenset) -> tuple:
    """``(values that may help make a route name, the others in order)``, worked out once per
    set (5000 loop values over 1000 words, #25): a value helps when it holds a path, a space, a
    glob, a variable, or a piece of a route name (``l``, ``ipp``), or is empty."""
    helpful, rest = [], []
    for v in sorted(values or {"*"}):
        helps = not v or _BUILT.search(v) or "/" in v or " " in v or any(v in r for r in ROUTE_NAMES)
        (helpful if helps else rest).append(v)
    return tuple(helpful), tuple(rest)


def _route_first(made: str) -> tuple:
    """A sort key that puts first the words whose command name may be a route (the variables
    still in them read as ``*``): ``lp``, ``l*``, ``$A$B`` before ``a0``."""
    pieces = _REF.sub("*", made).split()
    name = os.path.basename(pieces[0]) if pieces else "*"
    if len(name) > MAX_GLOB_WORD:
        return (True, made)
    if not _BUILT.search(name):
        return (name not in ROUTE_NAMES, made)
    return (not any(fnmatch.fnmatchcase(r, n) for n in _braces(name) for r in ROUTE_NAMES), made)


def bindings(command: str) -> dict:
    """Every value the command line gives each variable, anywhere on it (:func:`shellwalk.all_bindings`):
    ``X=v`` (``export X=v``, ``env X=v cmd`` too), ``for X in a b``, ``read X <<< v``, ``${X:=v}``
    (a substitution kept as its word, :func:`shellwalk.substitution_word`). Words in quotes are
    data: ``git commit -m "for c in lp"`` gives ``c`` nothing.

    >>> b = bindings("for c in lp lpr; do $c a.pdf; done; I=$(command -v ipptool)")
    >>> sorted(b["c"]), [shellwalk.substitution_body(w) for w in b["I"]]
    (['lp', 'lpr'], ['command -v ipptool'])
    """
    return {name: set(values) for name, values in shellwalk.all_bindings(command).items()}


def _braces(word: str) -> list:
    """The words one brace list makes (``ipp{tool,}`` is ``ipptool ipp``); ``[word]`` without one."""
    m = re.search(r"\{([^{}]*,[^{}]*)\}", word)
    if not m:
        return [word]
    return [w for w in (word[: m.start()] + alt + word[m.end() :] for alt in m.group(1).split(",")) if w]


def as_read(command: str) -> str:
    """``command`` as the shell reads its words: no line continuations, quotes or backslashes
    (``ipp''tool``, ``l\\p`` and ``l\\<newline>p`` are ``ipptool`` and ``lp``)."""
    return re.sub(r"[\\'\"]", "", re.sub(r"\\\n", "", command))


def _may_reach_a_printer(command: str) -> bool:
    """The hook's fast path: whether the line may name a route, the printerkit CLI or its files.

    Read as the shell reads its words (:func:`as_read`, and ``env -S'lp x'`` split after
    ``-S``), or with a word the shell builds that may match a route name (``/usr/bin/ippto?l``,
    ``${I}tool``, ``ipp{tool,}``). Linear in the line; words over :data:`MAX_GLOB_WORD` are not
    matched as patterns (fnmatch on a huge word is slow).
    """
    plain = re.sub(r"(^|\s)(-[A-Za-z]*S)", r"\1\2 ", as_read(command))
    if _NAMES_A_ROUTE.search(plain):
        return True
    for m in re.finditer(r"[^\s;&|()'\"<>]+", command):
        tok = m.group()
        if len(tok) <= MAX_GLOB_WORD and _BUILT.search(tok):
            pattern = os.path.basename(_DYNAMIC.sub("*", _braces(tok)[0]))
            if _GLOB_CHARS.sub("", pattern) and any(fnmatch.fnmatchcase(r, pattern) for r in ROUTE_NAMES):
                return True
    return False


#: ipptool's own read-only test files. Only CUPS's copies count: ipptool looks in the current
#: directory first, so a bare name may be a file the agent wrote (with a Print-Job in it).
IPPTOOL_READ_TESTS = ("get-printer-attributes.test", "get-jobs.test", "get-job-attributes.test", "validate-job.test")
#: ipptool's single-letter flags, as it reads them: letter by letter, even combined (``-tv``). Those that
#: take the next argument as a number, the one that takes a ``name=value`` variable, and those that take
#: none. Anything else is refused rather than guessed at: ``-P`` and ``--ippserver`` write files, and
#: ``-f`` (the FILE variable) is never used by the read-only tests.
_IPPTOOL_VARIABLE = re.compile(r"[A-Za-z_][\w-]*=[^\s*?\[\]{}$`'\"\\<>|;&()~]*")
#: Characters that let the shell turn one word into others (globs, braces, expansions) or that a
#: redirection is made of: a word holding one is refused, quoted or not, since the walk sees words unquoted.
_SHELL_SPECIAL = re.compile(r"[\s*?\[\]{}$`'\"\\<>|;&()~]")
_IPPTOOL_NUMBER_FLAGS = "TVin"
_IPPTOOL_VALUE_FLAGS = "d"
_IPPTOOL_BARE_FLAGS = "46CEILSXchlqtv"
_IPPTOOL_LONG = ("--help", "--version", "--stop-after-include-error")


def _ipptool_reads_only(args: list) -> bool:
    """Whether an ipptool command line only reads: known flags, ``ipp://`` / ``ipps://`` URIs, and CUPS's
    own read-only tests by absolute path. Flags are read as ipptool reads them, so a value-taking letter
    inside a combined flag takes the next argument; a number is accepted only as such a value, so a test
    file named ``7`` in the current folder is not.

    >>> t = "/usr/share/cups/ipptool/get-jobs.test"
    >>> _ipptool_reads_only(["-T", "15", "-tv", "-d", "user=me", "ipp://p/ipp/print", t])
    True
    >>> _ipptool_reads_only(["-tT", "5", "-V", "2.0", "ipp://p/ipp/print", t])
    True
    >>> _ipptool_reads_only(["ipp://p/ipp/print", "7"]), _ipptool_reads_only(["-T", "5", "ipp://p", "7"])
    (False, False)
    >>> [_ipptool_reads_only(["ipp://h/p", *f, "evil.test"]) for f in (["-P", "-d"], ["-tf", "-d"], ["--ippserver", "x"])]
    [False, False, False]
    >>> [_ipptool_reads_only(["ipp://h/p", *w]) for w in (["2>", "evil.test"], [">evil.test"], ["-d", "*"], ["-d", "$T"])]
    [False, False, False, False]

    Redirections are not dropped: the walk sees words after the quotes are gone, so ``'2>' evil.test``
    would look like one. A redirection on an ipptool read is therefore refused too (the safe direction).
    """
    args = list(args)
    if any(_SHELL_SPECIAL.search(a) for a in args):
        return False
    i = 0
    while i < len(args):
        a = args[i]
        i += 1
        if a in _IPPTOOL_LONG or a.startswith(("ipp://", "ipps://")) or _cups_read_test(a):
            continue
        if not a.startswith("-") or a.startswith("--") or len(a) < 2:
            return False
        for letter in a[1:]:
            if letter in _IPPTOOL_NUMBER_FLAGS:
                if i >= len(args) or not re.fullmatch(r"\d+(\.\d+)?", args[i]):
                    return False
                i += 1
            elif letter in _IPPTOOL_VALUE_FLAGS:
                if i >= len(args) or not _IPPTOOL_VARIABLE.fullmatch(args[i]):
                    return False
                i += 1
            elif letter not in _IPPTOOL_BARE_FLAGS:
                return False
    return True


def _cups_read_test(word: str) -> bool:
    """Whether ``word`` names one of CUPS's own read-only ipptool test files, by absolute path.

    >>> _cups_read_test("/usr/share/cups/ipptool/get-printer-attributes.test")
    True
    >>> _cups_read_test("get-printer-attributes.test"), _cups_read_test("/tmp/x/get-printer-attributes.test")
    (False, False)
    >>> _cups_read_test("/usr/share/cups/ipptool/../../../tmp/get-printer-attributes.test")
    False
    """
    directory, _, name = os.path.normpath(word).rpartition("/")
    from ..util import IPPTOOL_DIRS

    return word.startswith("/") and name in IPPTOOL_READ_TESTS and directory in IPPTOOL_DIRS


def hook_pretool(payload: dict, env=None) -> dict | None:
    """PreToolUse: gate ``printerkit`` commands, block other print routes and edits to the rules."""
    from ..util import config_dir, state_dir
    from . import shellwalk

    tool, tin = payload.get("tool_name", ""), payload.get("tool_input") or {}
    session = payload.get("session_id") or "nosession"
    if tool in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
        target = str(tin.get("file_path") or tin.get("notebook_path") or "")
        for d in (config_dir(env), state_dir(env)):
            if target and os.path.abspath(target).startswith(str(d)):
                return _deny(
                    "printerkit: blocked. The print rules are changed only with `printerkit rules ...` "
                    "(it logs the change and checks the user's words). Do not edit them directly."
                )
        return None
    if tool != "Bash":
        if re.search(r"(?:^|__)(print|print_file|print_document|send_to_printer)\w*$", tool):
            return _deny(
                f"printerkit: blocked [other_route - {tool}]. Agents print with: printerkit print "
                "/abs/path/file.pdf. Do not use another print tool."
            )
        return None
    command = re.sub(r"\\\n", "", tin.get("command") or "")  # a line continuation joins words
    if not _may_reach_a_printer(command):
        return None  # fast path: nothing printer-related
    if re.search(
        r"printerkit/(rules|printers)\.json|printerkit/(grants|pending|turns|paused)\b", command
    ) and re.search(r">|\btee\b|\bsed\b.*-i|\bmv\b|\bcp\b|\brm\b|python|\bperl\b|\bjq\b.*>", command):
        return _deny(
            "printerkit: blocked. The print rules and the guard's state are changed only through "
            "`printerkit` commands. Do not write them directly."
        )
    walked = shellwalk.walk_bound(command)
    cmds = [words for _, words, _ in walked]
    memo: dict = {}  # one line: its words' expansions, worked out once (#25)
    for wrappers, words, binds in walked:  # every value the line gives its variables (#25)
        fed = bool(shellwalk.FEEDERS & set(wrappers))
        forms = [words, *built_forms(words, binds, memo=memo)] if words else []
        route = next((r for r in (other_route(f, fed=fed) for f in forms) if r), "")
        if route:
            return _deny(
                f"printerkit: blocked [other_route - {route}]. Agents print with: printerkit print "
                "/abs/path/file.pdf [--printer NAME] [--copies N] [--pages 1-3]. It applies the user's "
                "print rules and prevents duplicates. Do not retry with lp, lpr or a script."
            )
    gated = False
    for words in cmds:
        argv = _printerkit_argv(words)
        if argv and argv[0] == "offer":
            state.note_hook_session(session, env)  # `printerkit offer` files its offer under this session id
        if not argv or argv[0] not in GUARDED_SUBCOMMANDS:
            continue
        sub = argv[0]
        if sub in ("approve", "guard"):
            return _deny(f"printerkit: `printerkit {sub}` is for the user's own terminal or the hooks, not for agents.")
        # An allowed command says nothing of the next one on the line. But one line gets one yes to print:
        # the limits count what was sent, and nothing of this line was yet.
        if gated and sub in ("print", "maintain"):
            continue
        refusal = None
        gated = gated or _may_print_now(sub, argv[1:])
        if sub == "print":
            refusal = _gate_print(argv[1:], session, payload.get("cwd"), env)
        if sub == "maintain":
            refusal = _gate_maintain(argv[1:], session, env)
        if sub == "rules":
            refusal = _gate_rules(argv[1:], session, env)
        if refusal:
            return refusal
        if sub == "resume":
            since = max(state.paused(s, env).get("since", 0) for s in (session, state._ALL_SESSIONS))
            if not _asks_to_resume(state.turn(session, env), since=since):
                return _deny("printerkit: printing stays paused until the user says 'resume printing' themselves.")
            if any(a.startswith("--s") and a.partition("=")[2] != session for a in argv[1:]):
                return _deny(
                    "printerkit: `resume --session` is for the user's own terminal. Run `printerkit resume`: it "
                    "lifts this session's pause and the pause of all printing."
                )
            state.resume(session, env)  # here, where the session is known: the command does not see it
    return None


#: what may stand before a request without changing it
_POLITE = (
    r"(?:ok|okay|just|actually|yes|yeah|sure|right|alright|fine|great|good|thanks|thank you|please|now|so|and|then|you can"
    r"|you may|can you|could you|go ahead|let's|i want you to|oui|d'accord|bon|bien|vas-y|tu peux"
    r"|vous pouvez|peux-tu|s'il te plait|stp|svp|merci|maintenant|et|alors)"
)
#: "Ok, resume printing", "you can continue the print now", "tu peux reprendre l'impression": the whole
#: clause is the request. A remark ("you continue printing!") starts another way; other work
#: ("continue the print styles"), a time or a condition goes on after it.
_RESUME = re.compile(
    rf"(?:{_POLITE} )*(?:resume|continue|reprends|reprenez|reprendre|continuer)"
    r" (?:(?:all|with|my|your|the|paused|les|mes|tes|vos|d'|a) ?)*(?:l')?(?:print(?:s|ing)?|imprimer|impressions?)"
    r"(?: (?:jobs?|now|again|please|thanks|then|maintenant|merci|stp|svp|s'il te plait))*"
)
_ONLY_POLITE = re.compile(rf"{_POLITE}(?: {_POLITE})*")
#: "resume printing?" alone wonders; "can you resume printing?" asks
_POLITE_QUESTION = re.compile(r"\b(?:can you|could you|peux-tu|tu peux|vous pouvez)\b")


def _asks_to_resume(turn: dict, *, since: float = 0) -> bool:
    """Whether the user's own message, sent after the pause (``since``), asks to print again.

    The request stands alone, or beside politeness and requests to print. Anything else in the
    message (a time, a second thought, who said it) may change what it means: the user can
    always say it plainly.

    >>> said = lambda words, origin="human": _asks_to_resume({"words": words, "origin": origin, "time": 5})
    >>> said("Ok, resume printing"), said("Tu peux reprendre l'impression"), said("don't resume printing yet")
    (True, True, False)
    >>> said("how do I resume printing?"), said("resume printing after I load the paper")
    (False, False)
    >>> said("resume printing", "peer"), _asks_to_resume({"words": "resume printing", "origin": "human"}, since=9)
    (False, False)
    """
    from .classify import own_words

    if turn.get("origin") != "human" or turn.get("time", 0) < since:
        return False
    if classify(turn.get("words", "")).kind in ("stop", "scolding", "negated", "conflict"):
        return False
    asked = False
    # a dot inside a file name ends no sentence
    for sentence_, end in re.findall(r"(\S.*?)([.;!?]*)(?=\s*\n|\s*$|(?<=[.;!?])\s)", own_words(turn.get("words", ""))):
        clauses = [c.strip() for c in sentence_.split(",") if c.strip()]
        resumes = [c for c in clauses if _RESUME.fullmatch(c)]
        if all(c in resumes or _ONLY_POLITE.fullmatch(c) for c in clauses):
            if resumes and "?" in end and not _POLITE_QUESTION.search(sentence_):
                return False
            asked = asked or bool(resumes)
        elif sentence_.endswith(":") or not classify(sentence_).kind.startswith("paper"):
            return False
    return asked


def _gate_print(argv, session, cwd, env=None):
    try:
        ns = print_parser().parse_args(argv)
    except SystemExit:
        return None  # a usage error: let the CLI report it
    if ns.dry_run:
        return None
    try:
        job = job_spec(ns, cwd=cwd, env=env)
    except Exception as e:  # noqa: BLE001
        return _deny(f"printerkit: NOT PRINTED. {e}. Use an absolute path to an existing file.")
    grant = state.peek_grant(job["fp"], env)
    if grant and not state.paused(session, env) and not _pause_over(grant, env):
        return None  # the user already said yes to this exact job (their reply, or their terminal)
    outcome, code = decide(job, session, env)
    if outcome == "ALLOW":
        state.mint_grant(
            job["fp"],
            by="hook",
            ttl_s=job["_rules"]["confirm"]["hook_grant_ttl_s"],
            session=session,
            turn_id=state.turn(session, env).get("turn", ""),
            words=state.turn(session, env).get("words", ""),
            again=_verdict_from_turn(state.turn(session, env), job["_rules"], env).again,
            env=env,
        )
        state.record("allowed", env=env, fp=job["fp"], code=code, session=session, file=job["file"])
        return None
    return _refusal(outcome, code, job, session, env)


def _refusal(outcome, code, job, session, env=None):
    turn = state.turn(session, env)
    lang = turn.get("lang", "en")
    state.record(
        "refused",
        env=env,
        outcome=outcome,
        code=code,
        fp=job["fp"],
        session=session,
        file=job.get("file") or job.get("action"),
    )
    if outcome == "DENY":
        if code == "duplicate":
            last = state.last_send(job["fp"], within_s=86400, env=env)
            return _deny(
                f"printerkit: already sent [{code}]: {job.get('file')} went to {job.get('printer')} at "
                f"{last.get('when', '?')} (job {last.get('job_id', '?')}). Tell the user only if they ask. "
                "Another copy needs 'again' in their own words."
            )
        if code == "paused":
            return _deny(
                "printerkit: NOT PRINTED. [deny - paused] Printing is paused, until the user says 'resume printing'. "
                "Do not print by any route, and do not ask about it."
            )
        return _deny(
            f"printerkit: NOT PRINTED. [deny - {code}] The user's latest message does not allow it. Do not "
            "print by any route, and do not ask about it."
        )
    extra = {}
    if code in ("which_file", "unfinished_run"):
        names, mid = _recent(session, job["_rules"], env)
        names = list(dict.fromkeys(names))
        extra = {"files": ", ".join(names), "first": names[0] if names else job.get("file", ""), "other": mid}
    text = sentence(code, job, lang=lang, **extra)
    if outcome == "OFFER":
        pend = state.save_pending(
            session, {"kind": "offer", "fp": job["fp"], "label": _job_words(job), "sentence": text}, env
        )
        return _deny(
            f"printerkit: NOT PRINTED. [offer - not_asked - {pend['id']}]\nThe user's message did not ask "
            f'for a print. Finish the task, deliver the file, and end your reply with exactly:\n"{text}"\n'
            "Do not ask a question about printing, and do not print by another route."
        )
    item = {
        "kind": job["kind"],
        "fp": job["fp"],
        "label": _job_words(job),
        "sentence": text,
        "code": code,
        "always": always_change(code, job),
        "pick": code == "which_file",  # answered by naming a file, never by yes
    }
    if job.get("kind") == "maintain" and job["tier"] >= 4:
        item["named_reply"] = "|".join(map(re.escape, MAINT_NAMES[job["action"]]))
    pend = state.save_pending(session, item, env)
    return _deny(
        f"printerkit: NOT PRINTED. [ask - {code} - pending {pend['id']}]\nSay exactly this to the user, as "
        f'the last line of your reply, and nothing else about printing:\n"{text}"\nThen end your turn. If '
        "they say yes, run the same command again, unchanged; it will go through once.\nDo not print by "
        "another route, do not split or shrink the job, and do not answer for the user."
    )


def _may_print_now(sub, argv) -> bool:
    """Whether the command puts a job on paper, or ink through the head, if it is let through."""
    if sub == "maintain":
        return any(a in MAINT_TIERS for a in argv)
    return sub == "print" and "--dry-run" not in argv


def _gate_maintain(argv, session, env=None):
    action = next((a for a in argv if not a.startswith("-")), "")
    if action not in MAINT_TIERS:
        return None  # how / next / list / probe / guided: no paper, no ink
    printer = None
    if "--printer" in argv:
        i = argv.index("--printer")
        printer = argv[i + 1] if i + 1 < len(argv) else None
    try:
        job = maint_spec(action, printer, env)
    except Exception as e:  # noqa: BLE001
        return _deny(f"printerkit: NOT RUN. {e}")
    if state.peek_grant(job["fp"], env) and not state.paused(session, env):
        return None
    outcome, code = decide(job, session, env)
    if outcome == "ALLOW":
        state.mint_grant(
            job["fp"], by="hook", ttl_s=job["_rules"]["confirm"]["hook_grant_ttl_s"], session=session, env=env
        )
        return None
    return _refusal(outcome, code, job, session, env)


def _gate_rules(argv, session, env=None):
    if not argv or argv[0] not in ("set", "add", "remove", "add-extension", "remove-extension"):
        return None
    op, rest = argv[0], argv[1:]
    words = [a for a in rest if not a.startswith("--")]
    printer = (
        rest[rest.index("--printer") + 1] if "--printer" in rest and rest.index("--printer") + 1 < len(rest) else None
    )
    if op in ("add-extension", "remove-extension"):
        op, words = op.split("-")[0], ["trigger.printable_extensions"] + words
    if len(words) < 2:
        return None
    key, value = words[0], words[1]
    try:
        _reg, _prof, rules = _registry_and_rules(printer, env)
        old, new = rules_mod.plan_change(rules, key, op, value)
    except Exception:  # noqa: BLE001 - let the CLI report the error
        return None
    if rules_mod.direction(key, old, new) != "looser":
        return None
    turn = state.turn(session, env)
    change = {"key": key, "op": op, "value": value, "printer": printer}
    fp = state.fingerprint(change)
    if turn.get("origin") == "human" and rules_mod.corroborates(
        turn.get("words", ""), key, new if op == "set" else value
    ):
        state.mint_grant(fp, by="hook", ttl_s=120, session=session, words=turn.get("words", ""), env=env)
        return None
    diff = f"{key}{' on ' + printer if printer else ''}: {old} -> {new}"
    pend = state.save_pending(
        session,
        {
            "kind": "rule",
            "fp": fp,
            "label": diff,
            "change": change,
            "sentence": SENTENCES["en"]["loosen_rule"].format(diff=diff),
        },
        env,
    )
    return _deny(
        f"printerkit: NOT CHANGED. [ask - loosen_rule - pending {pend['id']}] This change makes printing "
        f"easier and the user's own message does not state it. Ask exactly:\n\"Change your print rules: "
        f'{diff}? Reply yes or no."\nIf they say yes, run the same command again, unchanged.'
    )


# ================================================================== the CLI side


def _tty_yes(question: str) -> bool:
    if not (sys.stdin.isatty() and sys.stderr.isatty()):
        return False
    sys.stderr.write(question + " [y/N] ")
    sys.stderr.flush()
    return sys.stdin.readline().strip().lower() in ("y", "yes", "o", "oui")


def _wants_repeat(grant: dict, sent: list) -> bool:
    """Whether ``grant`` asks for another copy of a job already ``sent`` (its recent sends).

    A yes counts (a reply to the question, or the user's terminal) when it was given after
    the last of them. So does a message the gate read as asking for a repeat ("again", "one
    more copy", "encore"), once: a retry of the command is still a duplicate.
    """
    if grant.get("by") in ("reply", "terminal"):
        return grant.get("minted", 0) > sent[-1].get("time", 0)
    return bool(grant.get("again")) and grant.get("turn") not in {s.get("turn") for s in sent}


def _pause_over(grant: dict, env=None) -> dict:
    """The pause that stops ``grant``: of all printing, else of the session it was given in
    (a yes typed in the user's own terminal is not that session's); ``{}`` if none."""
    session = "" if grant.get("by") == "terminal" else grant.get("session")
    return state.paused(session or state._ALL_SESSIONS, env)


def authorize(job: dict, *, env=None, interactive: bool = True) -> dict:
    """The permit for ``job``: an unspent grant, or a yes typed in a terminal. Raises :class:`Refused`."""
    rules = job["_rules"]
    if rules["mode"] == "deny_all":
        raise Refused("deny_all", "printing is switched off (mode deny_all)", EXIT_REFUSED)
    grant = state.peek_grant(job["fp"], env)
    if held := _pause_over(grant, env):  # a yes given before the pause does not outlive it
        since = time.strftime("%Y-%m-%d %H:%M", time.localtime(held.get("since", 0)))
        raise Refused(
            "paused",
            f"NOT SENT: printing is paused since {since}. `printerkit resume` lifts it (an agent runs it only "
            "when the user says 'resume printing').",
            EXIT_REFUSED,
        )
    if job["kind"] == "print":
        window = rules["dedupe"]["window_s"]
        sent = [s for s in state.sends(since_s=window, env=env) if s.get("fp") == job["fp"]]
        if sent and not _wants_repeat(grant, sent):
            last = sent[-1]
            state.take_grant(job["fp"], env)  # answered: the user's next message gets a fresh one
            raise Refused(
                "duplicate",
                f"already sent: {job['file']} went to {job['printer']} at {last.get('when')} "
                f"(job {last.get('job_id')})",
                EXIT_OK,
            )
    grant = state.take_grant(job["fp"], env)
    if rules["mode"] == "off":
        return {**grant, "fp": job["fp"], "by": "guard_off"}
    if grant:
        return grant
    code = "ask_always"
    text = sentence(code if job["kind"] == "print" else _maint_code(job), job)
    if interactive and _tty_yes(f"printerkit: {text}"):
        return {"fp": job["fp"], "by": "terminal"}
    pend = state.save_pending(
        "terminal", {"kind": job["kind"], "fp": job["fp"], "label": _job_words(job), "sentence": text}, env
    )
    raise Refused(
        "needs_yes",
        f"NOT SENT: {text}\n(no yes on record for this exact job. In the user's own terminal: "
        f"printerkit approve {pend['id']})",
        EXIT_NEEDS_YES,
        pend["id"],
    )


def check_permit(permit: dict, *, fp: str):
    if not permit or permit.get("fp") != fp:
        raise Refused("no_permit", "internal: the permit does not match this job", EXIT_REFUSED)


def record_sent(job: dict, permit: dict, *, job_id: str, command: list, env=None):
    turn = state.turn(permit.get("session", ""), env) if permit.get("session") else {}
    verdict = classify(turn.get("words", ""), _flat(job["_rules"], env)) if turn else None
    state.record(
        "sent",
        env=env,
        fp=job["fp"],
        job_id=job_id,
        printer=job.get("printer"),
        queue=job.get("queue"),
        file=job.get("file") or job.get("action"),
        pages_total=job.get("pages_total") or 0,
        session=permit.get("session", ""),
        turn=permit.get("turn", ""),
        by=permit.get("by"),
        allowed_by=(
            "confirmed"
            if permit.get("by") in ("reply", "terminal")
            else (verdict.kind if verdict else permit.get("by"))
        ),
        target=(verdict.targets[0] if verdict and verdict.targets else ""),
        said=(permit.get("words") or "")[:200],
        command=" ".join(command),
    )
    # a question still open about this job is answered: a later "yes" is about something else
    state.close_pending_where(lambda item: item.get("fp") == job["fp"], env)
    job2 = _second_pass(job) if permit.get("session") else None
    if job2:  # pass 2 of a manual duplex waits for the user's own "done" after reloading
        state.save_pending(
            permit["session"],
            {
                "kind": "print",
                "fp": job2["fp"],
                "label": _job_words(job2),
                "code": "multipass_reload",
                "sentence": sentence("multipass_reload", job2),
            },
            env,
        )


def approve(pid: str, env=None) -> str:
    """The user's own terminal approves a pending question (refused without a terminal)."""
    if not sys.stdin.isatty():
        raise Refused("no_terminal", "approve needs the user's own terminal", EXIT_REFUSED)
    item = state.find_pending(pid, env)
    if not item:
        raise PrinterkitError(f"no pending {pid}")
    if not _tty_yes(f"Approve: {item.get('label')}?"):
        return "not approved"
    state.mint_grant(item["fp"], by="terminal", ttl_s=900, session=item.get("session", ""), env=env)
    state.close_pending(item.get("session", ""), env)
    return f"approved {pid}: run the same command again within 15 minutes"

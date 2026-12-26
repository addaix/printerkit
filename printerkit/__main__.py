"""``printerkit``: printers, scanners, ink, maintenance, manuals and the print guard, from one command.

Run ``printerkit --help`` for the verbs, ``printerkit VERB --help`` for each one's options.
Gated verbs (``print``, ink-using ``maintain`` actions, loosening ``rules`` changes) exit 3 with
one sentence to relay when the user's yes is missing.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from .util import PrinterkitError


def _out(obj, as_json: bool):
    """Print text as text and anything structured as JSON (a list of lines is text; a list of records is JSON)."""
    lines = isinstance(obj, list) and all(isinstance(x, str) for x in obj)
    if as_json or not (isinstance(obj, str) or lines):
        print(json.dumps(obj, indent=1, ensure_ascii=False, default=str))
    elif isinstance(obj, list):
        print("\n".join(map(str, obj)))
    else:
        print(obj)


def _reg():
    from . import printers

    return printers, printers.load()


def _profile(name):
    printers, reg = _reg()
    if not reg.get("printers"):
        raise PrinterkitError("no printer registered yet: run `printerkit printers discover`")
    return printers.get(reg, name)


# ------------------------------------------------------------------ printers


def cmd_printers(a):
    printers, reg = _reg()
    if a.action == "discover":
        from .devices import queues

        new = printers.discover(reg, queues())
        printers.save(reg)
        return f"registered: {', '.join(new) or 'nothing new'}; default: {reg.get('default')}"
    if a.action == "add":
        printers.add(reg, a.name, queue=a.queue, model=a.model or "", aliases=a.alias or [], make_default=a.default)
        printers.save(reg)
        return f"added {a.name} -> {a.queue}"
    if a.action == "remove":
        printers.remove(reg, a.name)
        printers.save(reg)
        return f"removed {a.name}"
    if a.action == "default":
        reg["default"] = printers.resolve(reg, a.name)
        printers.save(reg)
        return f"default printer: {reg['default']}"
    if a.action == "alias":
        p = reg["printers"][printers.resolve(reg, a.name)]
        p["aliases"] = sorted(set(p.get("aliases", [])) | set(a.alias or []))
        printers.save(reg)
        return f"{a.name} is also called: {', '.join(p['aliases'])}"
    if a.action == "set":
        if a.key in ("rules", "queue"):
            raise PrinterkitError("use `printerkit rules set ... --printer NAME` for rule overrides")
        reg["printers"][printers.resolve(reg, a.name)][a.key] = a.value
        printers.save(reg)
        return f"{a.name}.{a.key} = {a.value}"
    if a.action == "show":
        return printers.get(reg, a.name)
    rows = [
        f"{'*' if n == reg.get('default') else ' '} {n:<14} {p.get('queue', ''):<30} {p.get('vendor', ''):<8} "
        f"{'overrides: ' + json.dumps(p['rules']) if p.get('rules') else ''}"
        for n, p in reg["printers"].items()
    ]
    return rows or ["no printer registered: run `printerkit printers discover`"]


# ------------------------------------------------------------------ status, ink, jobs


def cmd_status(a):
    from .status import status

    names = [a.printer] if a.printer or not a.all else list(_reg()[1]["printers"])
    out = []
    for n in names:
        p = _profile(n)
        s = status(p["queue"], live=not a.cached)
        s["printer"] = p["name"]
        out.append(s)
    if a.json:
        return out
    lines = []
    for s in out:
        lines.append(f"{s['printer']}: {s.get('state') or '?'} ({s.get('source')})")
        for sup in s.get("supplies", []):
            lines.append(f"  {sup['name']:<14} {sup['level']:>4}%  {sup.get('flag', '')}")
        for pr in s.get("problems", []):
            lines.append(f"  ! {pr['meaning']}")
    return lines


def cmd_ink(a):
    from . import supplies
    from .status import status

    printers, reg = _reg()
    if a.action == "shops":
        shop = reg.setdefault("shopping", {"country": "", "suppliers": []})
        if a.country:
            shop["country"] = a.country.lower()
        if a.shop:
            shop["suppliers"] = [
                s
                if s in supplies.SUPPLIERS or s == "vendor"
                else {"name": s.split("=", 1)[0], "url": s.split("=", 1)[1]}
                for s in a.shop
            ]
        printers.save(reg)
        return shop
    if a.action == "code":
        p = reg["printers"][printers.resolve(reg, a.printer)]
        codes = p.setdefault("supplies", {}).setdefault("codes", {})
        codes[a.key] = {"code": a.code, "part": a.part or "", "source": "set by the user"}
        printers.save(reg)
        return codes[a.key]
    if a.action == "link":
        p = reg["printers"][printers.resolve(reg, a.printer)]
        links = p.setdefault("supplies", {}).setdefault("links", {})
        code, url = a.key, a.url or a.code
        if not (code and url):
            raise PrinterkitError("usage: printerkit ink link CODE URL [--printer P]")
        links[code] = sorted(set(supplies._as_list(links.get(code))) | {url})
        printers.save(reg)
        return links
    names = list(reg["printers"]) if a.all_printers else [printers.resolve(reg, a.printer)]
    plans = []
    for n in names:
        prof = dict(reg["printers"][n], name=n)
        plan = supplies.shopping_list(
            prof, status(prof["queue"], live=True), which="all" if a.all else "low", shopping=reg.get("shopping")
        )
        found = {
            it["key"]: {"code": it["code"], "part": it.get("part", ""), "source": it["code_source"]}
            for it in plan["items"]
            if it["code"]
        }
        codes = reg["printers"][n].setdefault("supplies", {}).setdefault("codes", {})
        for k, v in found.items():
            codes.setdefault(k, v)  # cache what the printer told us
        plans.append(plan)
        if a.open:
            supplies.open_links([it["links"][0]["url"] for it in plan["items"] if it["links"]])
    printers.save(reg)
    if a.json:
        return plans
    lines = []
    for plan in plans:
        lines.append(f"{plan['printer']} (shops for: {plan['country']})")
        if not plan["items"]:
            lines.append("  nothing is low")
        for it in plan["items"]:
            lines.append(
                f"  {it['supply']}: {it['level']}% {it['flag']} -> {it['code'] or '?'}"
                f"{' (part ' + it['part'] + ')' if it.get('part') else ''}"
            )
            lines += [f"    {lk['shop']:<8} {lk['url']}" for lk in it["links"]]
    lines.append("printerkit does not buy anything: these open a product page or a search; the checkout is yours.")
    return lines


def cmd_jobs(a):
    from .printing import jobs

    return jobs(_profile(a.printer)["queue"] if a.printer else None)


def cmd_cancel(a):
    from .printing import cancel

    return cancel(a.job)


# ------------------------------------------------------------------ print, offer


def cmd_print(a):
    from .guard import engine
    from .printing import lp_command_for, printer_answers, submit

    job = engine.job_spec(a)
    summary = (
        f"{job['file']}: {job['pages_total'] if job['pages_total'] is not None else '?'} pages "
        f"({job['sheets'] if job['sheets'] is not None else '?'} sheets) on {job['printer']}"
    )
    if a.dry_run:
        return {"would_send": " ".join(lp_command_for(job)), "summary": summary, "fp": job["fp"]}
    permit = engine.authorize(job)
    if job["_rules"]["offline"]["policy"] == "wait" and not printer_answers(job["queue"]):
        from .guard import state

        state.restore_grant(permit)  # the yes was not used: it still counts on the retry
        raise engine.Refused("printer_not_ready", engine.sentence("printer_not_ready", job), engine.EXIT_NOT_READY)
    res = submit(job, permit=permit)
    return f"sent: {summary}, job {res['job']}"


def cmd_offer(a):
    from .guard import engine, state

    job = engine.job_spec(a)
    # the guard looks offers up by the harness's session id; --session is only a label when a hook has named one
    session = state.hook_session() or a.session or "terminal"
    pend = state.save_pending(
        session, {"kind": "offer", "fp": job["fp"], "label": job["file"], "label_session": a.session}
    )
    state.record("offered", session=session, file=job["file"])
    return engine.sentence("not_asked", job) + f"  [{pend['id']}]"


# ------------------------------------------------------------------ scan


def cmd_scanners(a):
    from .scan import capabilities, scanners

    found = scanners()
    return (
        [{"name": s.name, "url": s.url, **(capabilities(s) if a.caps else {})} for s in found]
        if a.json or a.caps
        else [f"{s.name}  {s.url}" for s in found] or ["no scanner answering"]
    )


def cmd_scan(a):
    from .scan import resolve_scanner, scan

    files = scan(
        Path(a.out), scanner=resolve_scanner(a.scanner), dpi=a.dpi, color=a.color, source=a.source, duplex=a.duplex
    )
    return [str(f) for f in files]


# ------------------------------------------------------------------ maintenance


def cmd_maintain(a):
    from . import maintenance
    from .guard import engine

    p = _profile(a.printer)
    model = p.get("model", "")
    if a.action in (None, "list"):
        return [f"{k:<22} tier {v.tier}  {v.cost}" for k, v in maintenance.ACTIONS.items()]
    if a.action == "next":
        ladder = [rung.key for rung in maintenance.LADDER]
        if a.after and a.after not in ladder:
            raise PrinterkitError(f"{a.after!r} is no step of the ladder: {', '.join(ladder)}")
        if a.times is not None and (a.times < 1 or not a.after):
            raise PrinterkitError("--times goes with --after, and is 1 or more")
        rows = engine.state.ledger(100000, event="maintenance")
        done = {k: maintenance.times_done(rows, k, printer=p.get("name", ""), now=time.time()) for k in ladder}
        if a.after:  # done at least once: the user says so
            done[a.after] = a.times or max(1, done[a.after])
        step = maintenance.next_step(a.after, attempts=done)
        if not step:
            return "nothing further on the ladder: contact support"
        out = maintenance.how_to(step.key, model=model)
        if a.after:
            out["counted"] = {k: n for k, n in done.items() if n}
            out["counted_note"] = (
                "what --after and --times say, and otherwise the steps this tool started itself lately; it cannot "
                f"see those the user started: ask how many there were in all in the last {maintenance.SAME_PROBLEM_HOURS} "
                "hours (older ones are taken to be for another problem), and give it with --after STEP --times N; if "
                "none, leave out --times"
            )
            if a.after != "cleaning":
                out["counted_note"] += (
                    ". Of deep cleanings, if there were any, count the first in that time, and then only those that came "
                    f"{maintenance.REST_HOURS_BEFORE_SECOND_DEEP_CLEAN} hours or more after the one before: ask when "
                    "each was"
                )
        rest = f"{maintenance.REST_HOURS_BEFORE_SECOND_DEEP_CLEAN} hours switched off but plugged in"
        if step.key == "deep_cleaning" and done["deep_cleaning"]:
            out["first"] = f"after the last deep cleaning, leave the printer {rest}"
        if step.key == "ink_flush":
            out["first"] = f"only if the printer was {rest} between the two deep cleanings: ask the user"
        return out
    if a.action == "how":
        return maintenance.how_to(a.what, model=model, web_page=p.get("web_page", ""))
    if a.action == "probe":
        from .vendors.canon_rui import RemoteUI

        if p.get("vendor") != "canon" or not p.get("host"):
            raise PrinterkitError(
                "the direct driver is Canon-only for now, and needs the printer's host in its profile"
            )
        return RemoteUI(p["host"]).probe()
    if a.action == "guided":
        page = p.get("web_page") or (f"http://{p['host']}/" if p.get("host") else "")
        return maintenance.run_guided(a.what, model=model, web_page=page)
    if a.action not in engine.MAINT_TIERS:
        raise PrinterkitError(f"unknown action {a.action!r}; see `printerkit maintain list`")
    job = engine.maint_spec(a.action, p["name"])
    engine.authorize(job)
    action = job["action"]
    from .vendors.canon_rui import ACTION_CGI, RemoteUI

    if p.get("vendor") == "canon" and p.get("host") and action in ACTION_CGI:
        ui = RemoteUI(p["host"])
        try:
            ui.start(action)
        finally:
            ui.close()
        engine.state.record("maintenance", action=action, printer=p["name"])
        return f"started {action} on {p['name']}"
    return maintenance.run_guided(action, model=model, web_page=p.get("web_page", ""))


# ------------------------------------------------------------------ duplex


def cmd_duplex(a):
    from . import duplex
    from .duplex import calibrate, planner
    from .util import data_dir

    p = _profile(a.printer)
    queue = p.get("queue", "")
    asked = duplex.printer_output_attrs(queue) if queue and not a.offline else None
    facts = duplex.paper_facts(queue, printer_attrs=asked) if queue else {}
    order = a.driver_order if a.driver_order != "auto" else facts.get("driver_order", {}).get("value", "normal")
    if a.action == "calibrate":
        files = calibrate.calibration_files(a.out or data_dir() / "duplex-calibration", driver_order=order)
        face = facts.get("output_face_up")
        return {
            "printer": p["name"],
            "driver_order": order,
            "read_from_printer": facts,
            "files": files,
            "steps": [
                "Load exactly two blank sheets.",
                f"Print pass 1 with `printerkit print {files['pass1']['path']}`.",
                (
                    "Ask question 1. Then: pick the two sheets up, printed side toward you, text upright (turn them "
                    "over first if they landed face down), and load them without flipping: in a rear tray, keep the "
                    "side facing you toward you and slide the bottom edge into the slot; in a flat tray, tip them away "
                    "from you onto the tray, so the side facing you faces up and its top edge points into the printer."
                ),
                f"Print pass 2 with `printerkit print {files['pass2']['path']}`.",
                "Ask questions 2 and 3.",
            ],
            "questions": list(calibrate.QUESTIONS)
            + ([] if face and face.get("confidence") == "read" else ["Did the sheets land printed side up?"])
            + ([] if a.tray or _registered_tray(p) else ["Does the paper stand up in a rear tray, or lie flat?"]),
            "then": f"printerkit duplex learn --printer {p['name']} --top N --other 2|4 --side back|same "
            "--upside-down yes|no [--tray upright|flat] [--face-up yes|no]",
        }
    if a.action == "learn":
        tray = a.tray or _registered_tray(p)
        face = facts.get("output_face_up")
        face_up = {"yes": True, "no": False}.get(a.face_up or "")
        if face_up is None and face and face.get("confidence") == "read":
            face_up = face["value"]
        if tray is None or face_up is None or a.other is None or a.side is None or a.upside_down is None:
            raise PrinterkitError("learn needs --other, --side, --upside-down, and --tray / --face-up when not known")
        path = calibrate.solve(tray, face_up, other=a.other, side=a.side, upside_down=a.upside_down == "yes", top=a.top)
        saved = duplex.save_paper_path(p["name"], path, source="user_test")
        return {"printer": p["name"], "paper_path": path.__dict__, "source": "user_test", "saved": str(saved)}

    path, source, notes = duplex.resolve_paper_path(
        p["name"], stated=a.paper_path, registered=p.get("paper_path"), facts=facts
    )
    if a.action == "plan":
        if a.pages is None:  # "duplex plan file.pdf" plans for the file's own page count
            from pypdf import PdfReader

            a.pages = len(PdfReader(str(a.pdf)).pages) if a.pdf else 2
        pl = planner.plan(path, planner.Document(a.pages, binding=a.binding))
        fronts, backs = duplex.pass_pages(a.pages, pl)
        top = duplex.top_page_when_held(fronts, path)

        def file_order(pages):
            return pages[::-1] if order == "reverse" else pages

        return {
            "paper_path_source": source,
            "driver_order": order,
            "top_page_when_held": top,
            "steps": list(pl.steps),
            "move": pl.move,
            "first_pass": pl.first_pass_order,
            "second_pass": pl.second_pass_order,
            "pass1": {"comes_out": fronts, "file": file_order(fronts)},
            "pass2": {"comes_out": backs, "file": file_order(backs)},
            "odd": pl.odd_page_handling,
            "turn_pile_over": pl.turn_pile_over,
            "finish": duplex.finish_text(pl, a.pages),
            "notes": list(pl.notes) + notes,
            "images": [str(x) for x in duplex.step_images(pl.steps, first_on_top=top == 1)],
        }
    if a.action == "split":
        r = duplex.pass_files(
            a.pdf, a.out or Path(a.pdf).parent, paper_path=path, binding=a.binding, driver_order=order
        )
        r["paper_path_source"], r["notes"] = source, list(r["plan"]["notes"]) + notes
        return r
    raise PrinterkitError("duplex: plan, split, calibrate or learn")


def _registered_tray(p):
    from .duplex.planner import ARCHETYPES

    arche = ARCHETYPES.get(p.get("paper_path") or "")
    return arche.tray if arche else None


# ------------------------------------------------------------------ manuals


def cmd_manuals(a):
    from . import manuals

    if a.action == "list":
        return manuals.stored()
    if a.action == "refresh":
        return manuals.refresh_all()
    if a.action == "check":
        return [manuals.quick_check(m["vendor"], m["model"]) for m in manuals.stored()]
    p = _profile(a.printer) if a.printer or a.action != "show" else {}
    model = p.get("manual_model") or p.get("model", "")
    if a.action == "fetch":
        return manuals.fetch(p.get("vendor", ""), model)
    if a.action == "search":
        return manuals.search(p.get("vendor", ""), model, " ".join(a.query))
    if a.action == "show":
        return manuals.show(a.query[0])
    raise PrinterkitError("manuals: list, check, fetch, refresh, search or show")


def cmd_updates(a):
    from . import updates

    return updates.check()


# ------------------------------------------------------------------ rules and the guard


def cmd_rules(a):
    from . import printers
    from .guard import engine, state
    from .guard import rules as R

    reg = printers.load()
    if a.action == "show":
        eff = printers.effective_rules(R.load(), reg, a.printer) if reg.get("printers") and a.printer else R.load()
        return eff if a.json else [f"{k:<42} {json.dumps(_get(eff, k))[:60]:<62} {v}" for k, v in R.EXPLAIN.items()]
    if a.action == "log":
        return R.read_log(a.n) + state.ledger(a.n, event="rule_change")
    if a.action == "test":
        from .guard.classify import classify

        v = classify(" ".join(a.words), engine._flat(R.load()))
        return {"verdict": v.kind, "code": v.code, "targets": v.targets}
    op = a.action
    key, value = a.key, a.value
    if op in ("add-extension", "remove-extension"):
        op, key, value = op.split("-")[0], "trigger.printable_extensions", a.key
    base = printers.effective_rules(R.load(), reg, a.printer) if a.printer else R.load()
    old, new = R.plan_change(base, key, op, value)
    direction = R.direction(key, old, new)
    if direction == "looser":
        fp = state.fingerprint({"key": key, "op": op, "value": value, "printer": a.printer})
        if not state.take_grant(fp) and not engine._tty_yes(f"Loosen the print rules: {key}: {old} -> {new}?"):
            raise engine.Refused(
                "loosen_rule",
                f"NOT CHANGED: {key}: {old} -> {new} makes printing easier and needs "
                "the user's yes (ask them in these words: \"Change your print rules: "
                f'{key}: {old} -> {new}? Reply yes or no.")',
                engine.EXIT_NEEDS_YES,
            )
    entry = engine._apply_rule_change(
        {"key": key, "op": op, "value": value}, because=a.because or "", how=direction, printer=a.printer
    )
    return f"{entry['key']}: {entry['old']} -> {entry['new']} ({direction})"


def _get(d, key):
    for part in key.split("."):
        d = d.get(part, {}) if isinstance(d, dict) else {}
    return d


def cmd_pending(a):
    from .guard import state

    return [p for p in (state._read(f) for f in state._dir("pending").glob("*.json")) if p]


def cmd_approve(a):
    from .guard import engine

    return engine.approve(a.id)


def cmd_pause(a):
    from .guard import state

    state.pause(a.session or state._ALL_SESSIONS, "user")
    return "printing paused" + (f" for session {a.session}" if a.session else "")


def cmd_resume(a):
    from .guard import state

    if a.session:
        state.resume(a.session)
    else:  # (the hook that let an agent run this has lifted that session's own pause)
        state.resume(state._ALL_SESSIONS)
    if a.session and state.paused(a.session):
        return "all printing is still paused; `printerkit resume` lifts that"
    if not (left := state._paused_sessions()):
        return "printing resumed"
    return (
        f"printing resumed; still paused in: {', '.join(left)} "
        "(the user's own terminal lifts one with `printerkit resume --session ID`)"
    )


def cmd_ledger(a):
    from .guard import state

    return state.ledger(a.n, event=a.event)


def cmd_explain(a):
    from .guard import engine, state

    last = state.ledger(1, event="sent")
    if not last:
        return "nothing printed yet"
    return {"last_print": last[0], "proposal": engine.propose_from(last[0])}


def cmd_guard(a):
    from .guard.hook import main as hook_main

    return hook_main() or None


def cmd_install(a):
    from .install import install

    return install(a.harness, dry_run=a.dry_run, scope=a.scope)


def cmd_uninstall(a):
    from .install import uninstall

    return uninstall(a.harness, dry_run=a.dry_run, scope=a.scope)


def cmd_doctor(a):
    from .install import doctor

    lines = doctor()
    print("\n".join(lines))
    if any(line.startswith("!!") for line in lines):
        raise SystemExit(1)  # the catalogue's "is it installed" check reads this exit status


# ------------------------------------------------------------------ parser


def build_parser() -> argparse.ArgumentParser:
    from .guard.engine import print_parser

    ap = argparse.ArgumentParser(prog="printerkit", description=__doc__.splitlines()[0])
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    sub = ap.add_subparsers(dest="verb", required=True)

    def verb(name, fn, help_):
        p = sub.add_parser(name, help=help_)
        p.set_defaults(fn=fn)
        p.add_argument("--json", action="store_true", default=argparse.SUPPRESS)
        return p

    p = verb("printers", cmd_printers, "list, discover, add, remove, alias, set or show the registered printers")
    p.add_argument(
        "action",
        nargs="?",
        default="list",
        choices=["list", "discover", "add", "remove", "default", "alias", "set", "show"],
    )
    p.add_argument("name", nargs="?")
    p.add_argument("key", nargs="?")
    p.add_argument("value", nargs="?")
    p.add_argument("--queue")
    p.add_argument("--model")
    p.add_argument("--alias", action="append")
    p.add_argument("--default", action="store_true", default=None)

    p = verb("status", cmd_status, "state, ink levels and alerts, asked of the printer")
    p.add_argument("--printer", "-p")
    p.add_argument("--all", action="store_true", help="every registered printer")
    p.add_argument("--cached", action="store_true", help="the print system's last reading; do not ask the printer")

    p = verb("ink", cmd_ink, "what to buy (low supplies, exact codes, links); never buys")
    p.add_argument("action", nargs="?", default="list", choices=["list", "shops", "code", "link"])
    p.add_argument("key", nargs="?", help="code: the supply (black, cyan, maintenance...); link: the code")
    p.add_argument("code", nargs="?")
    p.add_argument("--printer", "-p")
    p.add_argument("--all-printers", action="store_true")
    p.add_argument("--all", action="store_true", help="every supply, not only the low ones")
    p.add_argument("--open", action="store_true", help="open the first link of each item in the browser")
    p.add_argument("--country", help="shops: the country to shop in (fr, us, uk...)")
    p.add_argument("--shop", action="append", help="shops: vendor, amazon, google, ebay, or NAME=URL-with-{q}")
    p.add_argument("--part", help="code: the maker's part number")
    p.add_argument("--url", help="link: a direct product page")

    verb("jobs", cmd_jobs, "jobs waiting or printing").add_argument("--printer", "-p")
    verb("cancel", cmd_cancel, "cancel a queued job").add_argument("job")

    pp = print_parser()
    p = sub.add_parser("print", parents=[pp], add_help=False, help="print a file (gated by the user's rules)")
    p.set_defaults(fn=cmd_print)
    p = sub.add_parser(
        "offer",
        parents=[print_parser()],
        add_help=False,
        help="register an offer and print the one line to end a reply with",
    )
    p.add_argument("--session")
    p.set_defaults(fn=cmd_offer)

    p = verb("scanners", cmd_scanners, "scanners answering on the network")
    p.add_argument("--caps", action="store_true", help="with their capabilities")
    p = verb("scan", cmd_scan, "scan to a file (.jpg, .png, .pdf)")
    p.add_argument("out")
    p.add_argument("--scanner")
    p.add_argument("--dpi", type=int, default=300)
    p.add_argument("--color", default="RGB24", choices=["RGB24", "Grayscale8", "BlackAndWhite1"])
    p.add_argument("--source", default="Platen", choices=["Platen", "Feeder"])
    p.add_argument("--duplex", action="store_true")

    p = verb("maintain", cmd_maintain, "maintenance: list, next, how, probe, guided, or an action (gated)")
    p.add_argument("action", nargs="?")
    p.add_argument("what", nargs="?")
    p.add_argument("--printer", "-p")
    p.add_argument("--after", help="next: the last step done")
    p.add_argument(
        "--times",
        type=int,
        help="next: how many times that step was done for this problem (the answer says how to count them; "
        "default: what this tool started)",
    )

    p = verb(
        "duplex",
        cmd_duplex,
        "manual two-sided printing: plan the steps, split a PDF into two passes, or learn the paper path "
        "(calibrate: write the two-sheet test; learn: store the answers)",
    )
    p.add_argument("action", choices=["plan", "split", "calibrate", "learn"])
    p.add_argument(
        "--offline",
        action="store_true",
        help="do not ask the printer about its output tray (it is asked read-only, over IPP, by default)",
    )
    p.add_argument("pdf", nargs="?")
    p.add_argument("--pages", type=int, default=None, help="page count (default: read from the pdf, else 2)")
    p.add_argument("--binding", default="long", choices=["long", "short"])
    p.add_argument("--paper-path")
    p.add_argument(
        "--driver-order",
        default="auto",
        choices=["auto", "normal", "reverse"],
        help="whether the queue prints last page first (auto: read it from lpoptions and the PPD)",
    )
    p.add_argument("--out")
    p.add_argument("--printer", "-p")
    p.add_argument("--tray", choices=["upright", "flat"], help="learn: the paper stands in a rear tray, or lies flat")
    p.add_argument("--face-up", choices=["yes", "no"], help="learn: pass 1 landed printed side up")
    p.add_argument("--top", type=int, help="learn: the number on top of the pile after pass 1")
    p.add_argument("--other", type=int, choices=[2, 4], help="learn: the other number on the sheet with the 1")
    p.add_argument("--side", choices=["back", "same"], help="learn: on the back of the 1, or printed over it")
    p.add_argument("--upside-down", choices=["yes", "no"], help="learn: the other number reads upside down")

    p = verb(
        "manuals",
        cmd_manuals,
        "the printer's manual: list, check (contents pages only), fetch, refresh (full re-crawl), search WORDS, show PAGE",
    )
    p.add_argument("action", choices=["list", "check", "fetch", "refresh", "search", "show"])
    p.add_argument("query", nargs="*")
    p.add_argument("--printer", "-p")

    p = verb("rules", cmd_rules, "show or change the print rules (stricter applies; looser needs the user's yes)")
    p.add_argument(
        "action", choices=["show", "set", "add", "remove", "add-extension", "remove-extension", "log", "test"]
    )
    p.add_argument("key", nargs="?")
    p.add_argument("value", nargs="?")
    p.add_argument("words", nargs="*")
    p.add_argument("--printer", "-p", help="change this printer's override instead of the shared rule")
    p.add_argument("--because", help="the user's words")
    p.add_argument("-n", type=int, default=20)

    verb("pending", cmd_pending, "open questions waiting for the user's yes")
    verb("approve", cmd_approve, "approve a pending question (the user's own terminal only)").add_argument("id")
    verb("pause", cmd_pause, "pause all printing").add_argument("--session", help="pause this one only")
    verb("resume", cmd_resume, "resume printing").add_argument("--session", help="this one only")
    p = verb("ledger", cmd_ledger, "decisions, prints, maintenance and rule changes")
    p.add_argument("-n", type=int, default=30)
    p.add_argument("--event")
    verb("explain", cmd_explain, "why the last print was allowed, and the change that would have stopped it")
    verb("guard", cmd_guard, "hook entry point (reads hook JSON on stdin)")
    p = verb("install", cmd_install, "install the hooks, skills and printer agent into a harness")
    p.add_argument("harness", choices=["claude"])
    p.add_argument("--scope", default="user", choices=["user", "project"])
    p.add_argument("--dry-run", action="store_true")
    p = verb("uninstall", cmd_uninstall, "remove the hooks and links `install` made (keeps printers, rules, data)")
    p.add_argument("harness", choices=["claude"])
    p.add_argument("--scope", default="user", choices=["user", "project"])
    p.add_argument("--dry-run", action="store_true")
    p = verb(
        "updates",
        cmd_updates,
        "weekly look for updates: firmware changes and the manual's contents pages; marks a manual stale, downloads nothing",
    )
    verb("doctor", cmd_doctor, "check the installation (exit 1 when something is missing)")
    return ap


def main(argv=None) -> int:
    from .guard.engine import EXIT_USAGE, Refused

    ap = build_parser()
    a = ap.parse_args(argv)
    if a.verb == "rules" and a.action == "test":
        a.words = [x for x in (a.key, a.value, *a.words) if x]
    try:
        res = a.fn(a)
    except Refused as r:
        print(r.sentence, file=sys.stderr if r.exit else sys.stdout)
        return r.exit
    except PrinterkitError as e:
        print(f"printerkit: {e}", file=sys.stderr)
        return EXIT_USAGE
    if res is not None:
        _out(res, getattr(a, "json", False))
    return 0


if __name__ == "__main__":
    sys.exit(main())

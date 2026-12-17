"""The user's print rules: one JSON file, edited only through ``printerkit rules`` (and so by asking the agent).

A change that makes printing *stricter* applies at once. A change that makes it *looser* applies at
once only when the user's own latest message, as recorded by the hook, contains the new value and a
rule word ("raise the page limit to 50"); otherwise it becomes a proposal the user says yes to.
Every change is logged with the words that caused it.

>>> r = defaults()
>>> get(r, 'limits.max_pages')
20
>>> direction('limits.max_pages', 20, 50)
'looser'
>>> direction('trigger.printable_extensions', ['pdf'], ['pdf', 'epub'])
'looser'
>>> direction('mode', 'enforce', 'ask_always')
'stricter'
>>> corroborates('raise the page limit to 50 please', 'limits.max_pages', 50)
True
>>> corroborates('print it', 'limits.max_pages', 50)
False
"""

from __future__ import annotations

import copy
import json
import os
import re
import time
import uuid

from ..util import config_dir

DEFAULTS = {
    "schema": 1,
    "mode": "enforce",  # enforce | ask_always | deny_all | off
    "trigger": {
        "mode": "order",  # order | printable_target | explicit_device
        "printable_extensions": [
            "pdf",
            "ps",
            "doc",
            "docx",
            "odt",
            "rtf",
            "pages",
            "xls",
            "xlsx",
            "ods",
            "numbers",
            "ppt",
            "pptx",
            "odp",
            "key",
            "png",
            "jpg",
            "jpeg",
            "tif",
            "tiff",
            "heic",
            "bmp",
            "gif",
            "webp",
        ],
        "type_words": [
            "pdf",
            "pdfs",
            "docx",
            "word document",
            "word doc",
            "document word",
            "powerpoint",
            "pptx",
            "xlsx",
            "jpeg",
            "jpg",
            "png",
        ],
        "paper_nouns": [
            "letter",
            "invoice",
            "photo",
            "boarding pass",
            "lettre",
            "facture",
            "courrier",
            "carte d'embarquement",
            "attestation",
        ],
        "printer_aliases": [],
        "offers": True,
        "extra_negative_phrases": [],
        "short_message_words": 40,
    },
    "limits": {"max_pages": 20, "pages_per_day": 100, "copies_must_be_stated": True},
    "evidence": {"require_user_origin": True},
    "confirm": {"max_reply_words": 12, "grant_ttl_s": 900, "hook_grant_ttl_s": 120},
    "dedupe": {"window_s": 600},
    "offline": {"policy": "wait", "probe_seconds": 2.0},
    "maintenance": {"by_name_is_yes_up_to_tier": 0},  # 0: every action that uses ink or paper asks once
    # "print it / these" with no offer on record: print without asking when exactly one file is meant
    "inference": {"enabled": True, "max_pages": 10, "window_s": 21600},
    "learning": {"on_telling_off": "pause_and_propose", "scold_window_s": 3600},
}

MODE_ORDER = ["deny_all", "ask_always", "enforce", "off"]  # stricter -> looser
TRIGGER_ORDER = ["explicit_device", "printable_target", "order"]
LOOSER_IF_LARGER = {
    "limits.max_pages",
    "limits.pages_per_day",
    "confirm.grant_ttl_s",
    "confirm.hook_grant_ttl_s",
    "confirm.max_reply_words",
    "maintenance.by_name_is_yes_up_to_tier",
    "trigger.short_message_words",
    "inference.max_pages",
    "inference.window_s",
}
LOOSER_IF_SMALLER = {"dedupe.window_s", "learning.scold_window_s"}
LISTS_LOOSER_WHEN_ADDED = {
    "trigger.printable_extensions",
    "trigger.type_words",
    "trigger.paper_nouns",
    "trigger.printer_aliases",
}
LISTS_STRICTER_WHEN_ADDED = {"trigger.extra_negative_phrases"}
BOOLS_LOOSER_WHEN_FALSE = {"limits.copies_must_be_stated", "evidence.require_user_origin"}
BOOLS_LOOSER_WHEN_TRUE = {"trigger.offers", "inference.enabled"}
RULE_WORDS = re.compile(
    r"\b(?:limit|limits|cap|max|maximum|allow|always|printable|extension|type|rule|rules|setting"
    r"|budget|pages?|add|raise|increase|limite|plafond|autorise|toujours|regle|règle|ajoute"
    r"|augmente|imprimable)\b",
    re.IGNORECASE,
)


def defaults() -> dict:
    return copy.deepcopy(DEFAULTS)


def rules_path(env=None):
    return config_dir(env) / "rules.json"


def log_path(env=None):
    return config_dir(env) / "rules.log.jsonl"


def _merge(base, over):
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def load(env=None) -> dict:
    p = rules_path(env)
    try:
        return _merge(DEFAULTS, json.loads(p.read_text()))
    except FileNotFoundError:
        return defaults()
    except ValueError:
        return defaults()  # a broken file must never loosen anything: the defaults are the strict side


def save(rules: dict, env=None):
    p = rules_path(env)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(rules, indent=1, ensure_ascii=False))
    os.chmod(tmp, 0o600)
    tmp.replace(p)


def get(rules: dict, key: str):
    node = rules
    for part in key.split("."):
        if not isinstance(node, dict) or part not in node:
            raise KeyError(f"unknown rule {key!r}; see `printerkit rules show`")
        node = node[part]
    return node


def _set(rules: dict, key: str, value):
    parts = key.split(".")
    node = rules
    for part in parts[:-1]:
        node = node[part]
    node[parts[-1]] = value


def coerce(key: str, value, rules=None):
    """Turn a command-line string into the rule's type (``'50'`` -> 50, ``'false'`` -> False)."""
    current = get(rules or DEFAULTS, key)
    if isinstance(current, bool):
        return str(value).lower() in ("1", "true", "yes", "on", "oui")
    if isinstance(current, int):
        return int(value)
    return value


def direction(key: str, old, new) -> str:
    """``'stricter'``, ``'looser'`` or ``'same'``: what a change does to how easily things print."""
    if old == new:
        return "same"
    if key == "mode":
        return "looser" if MODE_ORDER.index(new) > MODE_ORDER.index(old) else "stricter"
    if key == "trigger.mode":
        return "looser" if TRIGGER_ORDER.index(new) > TRIGGER_ORDER.index(old) else "stricter"
    if key in LOOSER_IF_LARGER:
        return "looser" if new > old else "stricter"
    if key in LOOSER_IF_SMALLER:
        return "looser" if new < old else "stricter"
    if key in LISTS_LOOSER_WHEN_ADDED:
        return "looser" if set(new) - set(old) else "stricter"
    if key in LISTS_STRICTER_WHEN_ADDED:
        return "stricter" if set(new) - set(old) else "looser"
    if key in BOOLS_LOOSER_WHEN_FALSE:
        return "looser" if new is False else "stricter"
    if key in BOOLS_LOOSER_WHEN_TRUE:
        return "looser" if new is True else "stricter"
    return "looser"  # unknown keys: treat as loosening, so they need the user's words


def corroborates(words: str, key: str, value) -> bool:
    """True when the user's own words contain the new value and a word about rules."""
    if not words:
        return False
    w = words.lower()
    shown = str(value).lower().lstrip(".")
    if key == "mode" and value == "off":
        return bool(re.search(r"\b(off|disable|désactive|desactive)\b", w)) and "print" in w
    return shown in w and bool(RULE_WORDS.search(w))


def plan_change(rules: dict, key: str, op: str, value) -> tuple:
    """``(old, new)`` for ``op`` in set / add / remove."""
    old = get(rules, key)
    if op == "set":
        new = coerce(key, value, rules)
    elif op in ("add", "remove"):
        if not isinstance(old, list):
            raise ValueError(f"{key} is not a list: use `rules set`")
        item = str(value).strip()
        if key == "trigger.printable_extensions":
            item = item.lower().lstrip(".")
        new = (old + [item] if item not in old else list(old)) if op == "add" else [x for x in old if x != item]
    else:
        raise ValueError(f"unknown operation {op!r}")
    return old, new


def apply_change(key: str, new, *, old, because: str = "", how: str = "", env=None) -> dict:
    rules = load(env)
    _set(rules, key, new)
    save(rules, env)
    entry = {
        "time": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "id": "ch-" + uuid.uuid4().hex[:6],
        "key": key,
        "old": old,
        "new": new,
        "direction": direction(key, old, new),
        "because": because,
        "how": how,
    }
    lp = log_path(env)
    lp.parent.mkdir(parents=True, exist_ok=True)
    with open(lp, "a") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry


def read_log(n: int = 20, env=None) -> list:
    try:
        lines = log_path(env).read_text().splitlines()
    except FileNotFoundError:
        return []
    return [json.loads(x) for x in lines[-n:]]


def flat(rules: dict, *, extra_aliases=()) -> dict:
    """The flat dict the classifier takes."""
    t = rules["trigger"]
    mode = "ask_always" if rules["mode"] == "ask_always" else t["mode"]
    return {
        "max_pages": rules["limits"]["max_pages"],
        "printable_extensions": t["printable_extensions"],
        "type_words": t["type_words"],
        "paper_nouns": t["paper_nouns"],
        "printer_aliases": sorted(set(t["printer_aliases"]) | set(extra_aliases)) or ["printer"],
        "trigger_mode": mode,
        "short_message_words": t["short_message_words"],
        "inference": rules["inference"],
    }


EXPLAIN = {
    "mode": "enforce: the rules below decide; ask_always: every print asks; deny_all: nothing prints; off: no guard",
    "trigger.mode": "order: any order to print is enough ('print set 11', 'print it'); printable_target: the order must name a printable file; explicit_device: the message must say printer or paper",
    "trigger.printable_extensions": "file types that 'print <file>' may send without a question",
    "trigger.paper_nouns": "words that mean paper by themselves ('print the invoice')",
    "trigger.offers": "after the agent offered a file, 'print it' prints that file",
    "inference.enabled": "'print it' with no offer: print when exactly one file is meant, else ask or list the files",
    "inference.max_pages": "a file longer than this is confirmed, never inferred",
    "inference.window_s": "how long a file you named, an offer or a print keeps counting as a candidate",
    "limits.max_pages": "printed pages (x copies) allowed per message before asking",
    "limits.pages_per_day": "pages per 24 hours, all sessions, before asking",
    "limits.copies_must_be_stated": "more than one copy only if the number is in your words",
    "dedupe.window_s": "the same job is not sent twice within this many seconds",
    "offline.policy": "wait: nothing is queued to a printer that does not answer",
    "maintenance.by_name_is_yes_up_to_tier": "0: every ink-using maintenance action asks; 1-2: naming it is the yes",
}

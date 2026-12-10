"""The user's printers: one profile per printer, each able to override the shared rules.

One user, several printers. Each printer gets a short name ("office", "canon", "photo"), the print
queue it maps to, words that name it in a request ("the canon", "the big one"), and optional
overrides of any shared rule (a higher page limit on the laser, ``ask_always`` on the photo
printer). Everything not overridden comes from the shared rules (:mod:`printerkit.guard.rules`).

Stored in ``<config>/printers.json``::

    {"default": "canon",
     "printers": {"canon": {"queue": "Canon_G3020_series", "vendor": "canon", "model": "Canon G3020 series",
                            "aliases": ["the canon"], "rules": {"limits": {"max_pages": 30}},
                            "supplies": {"codes": {}, "links": {}}}},
     "shopping": {"country": "", "suppliers": []}}

>>> reg = {"default": "a", "printers": {"a": {"queue": "Q_A", "rules": {"limits": {"max_pages": 5}}},
...                                      "b": {"queue": "Q_B", "aliases": ["the big one"]}}}
>>> resolve(reg, None)
'a'
>>> resolve(reg, 'Q_B'), resolve(reg, 'the big one')
('b', 'b')
>>> effective_rules({"limits": {"max_pages": 20, "pages_per_day": 100}}, reg, 'a')['limits']
{'max_pages': 5, 'pages_per_day': 100}
"""

from __future__ import annotations

import copy
import json
import os
import re

from .util import PrinterkitError, config_dir

EMPTY = {"default": "", "printers": {}, "shopping": {"country": "", "suppliers": []}}


def registry_path(env=None):
    return config_dir(env) / "printers.json"


def load(env=None) -> dict:
    try:
        reg = json.loads(registry_path(env).read_text())
    except (FileNotFoundError, ValueError):
        reg = {}
    out = copy.deepcopy(EMPTY)
    out.update(reg)
    return out


def save(reg: dict, env=None):
    p = registry_path(env)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(reg, indent=1, ensure_ascii=False))
    os.chmod(tmp, 0o600)
    tmp.replace(p)


def short_name(queue: str) -> str:
    """A default short name for a queue: ``Canon_G3020_series`` -> ``canon-g3020``.

    >>> short_name('Canon_G3020_series'), short_name('HP_LaserJet_Pro_M404')
    ('canon-g3020', 'hp-laserjet')
    """
    words = [w for w in re.split(r"[_\s-]+", queue.lower()) if w and w not in ("series", "printer")]
    return "-".join(words[:2]) or "printer"


def vendor_of_model(model: str) -> str:
    m = (model or "").lower()
    for v in ("canon", "epson", "brother", "hp", "samsung", "xerox", "kyocera", "ricoh", "lexmark", "oki"):
        if v in m or (v == "hp" and re.search(r"\b(laserjet|deskjet|officejet|envy)\b", m)):
            return v
    return ""


def resolve(reg: dict, spec: str | None) -> str:
    """The printer's short name for ``spec`` (a short name, a queue, an alias); the default when None."""
    printers = reg.get("printers", {})
    if not spec:
        if reg.get("default") in printers:
            return reg["default"]
        if len(printers) == 1:
            return next(iter(printers))
        raise PrinterkitError(
            "no default printer: name one, or set it with `printerkit printers default NAME`"
            if printers
            else "no printer registered yet: run `printerkit printers add`"
        )
    s = spec.strip().lower()
    for name, p in printers.items():
        if s == name.lower() or s == p.get("queue", "").lower() or s in (a.lower() for a in p.get("aliases", [])):
            return name
    raise PrinterkitError(f"unknown printer {spec!r}; registered: {', '.join(printers) or 'none'}")


def get(reg: dict, name: str | None) -> dict:
    n = resolve(reg, name)
    return dict(reg["printers"][n], name=n)


def _merge(base, over):
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def effective_rules(shared: dict, reg: dict, name: str | None) -> dict:
    """The shared rules with this printer's overrides on top."""
    if not reg.get("printers"):
        return copy.deepcopy(shared)
    return _merge(shared, reg["printers"][resolve(reg, name)].get("rules", {}))


def all_aliases(reg: dict) -> list:
    """Every word that names a registered printer, for the request classifier."""
    out = set()
    for name, p in reg.get("printers", {}).items():
        out.add(name.lower())
        out.update(a.lower() for a in p.get("aliases", []))
        model = p.get("model", "")
        out.update(w.lower() for w in re.findall(r"[A-Za-z]*\d+[A-Za-z0-9]*", model))  # model numbers: "g3020"
        if p.get("vendor"):
            out.add(p["vendor"])
    return sorted(a for a in out if len(a) > 1 and re.search(r"[a-z]", a))  # no bare numbers: "3750" is not a name


def add(reg: dict, name: str, *, queue: str, model: str = "", vendor: str = "", aliases=(), make_default=None) -> dict:
    printers = reg.setdefault("printers", {})
    entry = printers.get(name, {"rules": {}, "supplies": {"codes": {}, "links": {}}})
    entry.update(
        queue=queue,
        model=model or entry.get("model", ""),
        vendor=vendor or entry.get("vendor") or vendor_of_model(model or queue),
    )
    entry["aliases"] = sorted(set(entry.get("aliases", [])) | set(aliases))
    printers[name] = entry
    if make_default or (make_default is None and not reg.get("default")):
        reg["default"] = name
    return entry


def remove(reg: dict, name: str):
    n = resolve(reg, name)
    del reg["printers"][n]
    if reg.get("default") == n:
        reg["default"] = next(iter(reg["printers"]), "")


def discover(reg: dict, queues) -> list:
    """Register every print queue not registered yet; return the new short names."""
    known = {p.get("queue") for p in reg.get("printers", {}).values()}
    new = []
    for q in queues:
        if q.name in known:
            continue
        name = short_name(q.name)
        while name in reg.get("printers", {}):
            name += "-2"
        add(reg, name, queue=q.name, model=getattr(q, "model", "") or q.name, make_default=None)
        new.append(name)
    return new


def set_override(reg: dict, name: str, key: str, value):
    """Set ``key`` (dotted) in a printer's rule overrides; ``value=None`` removes the override."""
    node = reg["printers"][resolve(reg, name)].setdefault("rules", {})
    parts = key.split(".")
    for part in parts[:-1]:
        node = node.setdefault(part, {})
    if value is None:
        node.pop(parts[-1], None)
    else:
        node[parts[-1]] = value

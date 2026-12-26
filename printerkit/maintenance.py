"""Printer maintenance: nozzle check, head cleaning, deep cleaning, ink flush, head alignment, and the rest.

IPP has no standard operation for head cleaning, so each vendor exposes maintenance its own way
(Canon: the printer's web page, "Remote UI", under Utilities; Epson: Web Config or the driver utility;
HP: the Embedded Web Server). This module knows:

- the **actions**, with what each costs (ink, paper) and the order to try them in (the ladder);
- for each action, **how to reach it** on a given vendor (where in the web page, which panel menu);
- a **driver** that carries the action out. The default driver is ``guided``: it opens the
  printer's own web page and gives the user the exact clicks and the manual's own words. A
  direct driver (HTTP calls to the web page) is added per vendor once its pages are mapped.

Actions that use ink or paper are never started without the user's yes for that action; the
guard enforces it in the CLI (``printerkit maintain ... --yes-from-user "<their words>"``).

>>> [a.key for a in LADDER]
['nozzle_check', 'cleaning', 'deep_cleaning', 'ink_flush']
>>> next_step('cleaning', attempts={'cleaning': 2}).key
'deep_cleaning'
>>> ACTIONS['ink_flush'].cost
'a large amount of ink'
>>> ACTIONS['ink_flush'].tier, canonical('alignment')
(4, 'head_alignment')
"""

from __future__ import annotations

from dataclasses import dataclass

from .util import PrinterkitError


@dataclass(frozen=True)
class Action:
    """One row of :data:`ACTIONS`, the only list of maintenance actions: the guard takes its
    tiers and names from here (vendor paths are in :data:`REACH`)."""

    key: str
    title: str
    cost: str  # what it consumes, in words the user understands
    uses_ink: bool
    uses_paper: bool
    tier: int  # what the guard asks for: 1 a sheet or a little ink, 2 ink, 3 more ink, 4 a lot of ink or no way back
    when: str
    names: tuple = ()  # as the user says it: English first (the label), then French; default: the key in words

    def __post_init__(self):
        if not self.names:
            object.__setattr__(self, "names", (self.key.replace("_", " "),))


ACTIONS = {
    a.key: a
    for a in [
        Action(
            "nozzle_check",
            "Nozzle check",
            "one sheet of plain paper and a little ink",
            True,
            True,
            1,
            "prints are faint, streaked, or a colour is missing: look at the pattern before cleaning",
            ("nozzle check", "vérification des buses"),
        ),
        Action(
            "cleaning",
            "Print head cleaning",
            "a small amount of ink",
            True,
            False,
            2,
            "the nozzle check pattern has gaps; at most twice in a row, with a nozzle check after each",
            ("cleaning", "nettoyage"),
        ),
        Action(
            "deep_cleaning",
            "Deep cleaning",
            "more ink than a cleaning",
            True,
            False,
            3,
            "two cleanings did not fix the pattern",
            ("deep cleaning", "nettoyage en profondeur"),
        ),
        Action(
            "ink_flush",
            "Ink flush (system cleaning)",
            "a large amount of ink",
            True,
            False,
            4,
            "deep cleaning, 24 hours switched off but still plugged in, and deep cleaning again did not help",
            ("ink flush", "purge"),
        ),
        Action(
            "head_alignment",
            "Print head alignment",
            "one or two sheets of plain paper and a little ink",
            True,
            True,
            1,
            "ruled lines look broken or shifted, or colours are misregistered",
            ("head alignment", "alignement des têtes"),
        ),
        Action(
            "alignment_values",
            "Print the head alignment values",
            "one sheet of paper",
            True,
            True,
            1,
            "to see the current alignment settings",
            ("alignment values print",),
        ),
        Action(
            "roller_cleaning",
            "Paper feed roller cleaning",
            "no ink; the rollers turn (paper may be needed)",
            False,
            True,
            1,
            "paper does not feed, or feeds several sheets at once",
        ),
        Action(
            "bottom_plate_cleaning",
            "Bottom plate cleaning",
            "one sheet of paper",
            False,
            True,
            1,
            "the back of printed pages is smudged",
        ),
        Action(
            "test_page",
            "Test page",
            "one sheet of paper and a little ink",
            True,
            True,
            1,
            "to see whether the printer prints at all",
            ("test page", "page de test"),
        ),
        Action(
            "firmware_update",
            "Firmware update",
            "no ink; the printer must stay on until it ends, and there may be no way back",
            False,
            False,
            4,
            "the maker's notes for a newer version name the problem",
        ),
        Action(
            "factory_reset",
            "Factory reset",
            "no ink; every setting is lost, the network and the password included",
            False,
            False,
            4,
            "the printer is given away, or support asks for it",
        ),
    ]
}
ALIASES = {"alignment": "head_alignment"}
#: What the guard needs before each action, aliases included.
TIERS = {**{k: a.tier for k, a in ACTIONS.items()}, **{k: ACTIONS[v].tier for k, v in ALIASES.items()}}
LADDER = [ACTIONS[k] for k in ("nozzle_check", "cleaning", "deep_cleaning", "ink_flush")]
MAX_CLEANINGS_IN_A_ROW = 2
REST_HOURS_BEFORE_SECOND_DEEP_CLEAN = 24
#: Steps done within this many hours are about the same problem (it holds the 24-hour rest).
SAME_PROBLEM_HOURS = 72

# How each action is reached, per vendor. "web" is the path in the printer's own web page,
# "panel" the path on the printer's buttons. Verified against the vendor's manual where noted.
REACH = {
    "canon": {
        "_verified": "Canon G3020 series online manual (macOS maintenance via Remote UI; panel Setup menu)",
        "_web_note": "Log in to the web page (Remote UI) first: the password is set on the printer; "
        "a factory password is often the serial number on the printer's label. The login page uses "
        "https with the printer's own certificate, so the browser warns once.",
        "nozzle_check": {"web": "Utilities > Nozzle Check", "panel": "Setup > Maintenance > Nozzle check"},
        "cleaning": {"web": "Utilities > Cleaning", "panel": "Setup > Maintenance > Cleaning"},
        "deep_cleaning": {"web": "Utilities > Deep Cleaning", "panel": "Setup > Maintenance > Deep cleaning"},
        "ink_flush": {
            "web": "Utilities > Ink Flush",
            "panel": "Setup > Maintenance > Ink flush (on models that have it)",
        },
        "head_alignment": {
            "web": "Utilities > Print Head Alignment - Auto",
            "panel": "Setup > Maintenance > Head alignment (then put the sheet face down on the glass and press Black or Color)",
        },
        "alignment_values": {
            "web": "Utilities > Print the head alignment value",
            "panel": "Setup > Maintenance > Print align value",
        },
        "roller_cleaning": {"panel": "Setup > Maintenance > Roller cleaning"},
        "bottom_plate_cleaning": {"panel": "Setup > Maintenance > Bottom plate cleaning"},
    },
    "epson": {
        "_verified": "",  # typical paths, not yet checked against a manual: say so to the user
        "_web_note": "Epson's Web Config has no head cleaning on most models; use the printer's panel or Epson's printer utility.",
        "nozzle_check": {"panel": "Settings > Maintenance > Print Head Nozzle Check"},
        "cleaning": {"panel": "Settings > Maintenance > Print Head Cleaning"},
        "deep_cleaning": {"panel": "Settings > Maintenance > Power Cleaning (on models that have it)"},
        "head_alignment": {"panel": "Settings > Maintenance > Print Head Alignment"},
    },
    "hp": {
        "_verified": "",  # typical paths, not yet checked against a manual: say so to the user
        "_web_note": "HP's Embedded Web Server: Tools > Print Quality Toolbox on most models.",
        "nozzle_check": {"web": "Tools > Print Quality Toolbox > Print Quality Report"},
        "cleaning": {"web": "Tools > Print Quality Toolbox > Clean Printhead"},
        "head_alignment": {"web": "Tools > Print Quality Toolbox > Align Printhead"},
    },
    "brother": {
        "_verified": "",  # typical paths, not yet checked against a manual: say so to the user
        "_web_note": "Brother lasers have no head cleaning; inkjets clean from the panel (Ink > Cleaning).",
        "cleaning": {"panel": "Ink > Cleaning"},
        "nozzle_check": {"panel": "Ink > Improve Print Quality > Check Print Quality"},
    },
}


def vendor_of(model: str) -> str:
    m = (model or "").lower()
    for v in REACH:
        if v in m:
            return v
    return ""


def canonical(action: str) -> str:
    """The key of an action given by its key or another name for it."""
    return ALIASES.get(action, action)


def times_done(rows: list, action: str, *, printer: str, now: float) -> int:
    """How often ``action`` was started on ``printer`` for the problem at hand, from the
    ledger's ``maintenance`` rows (:data:`SAME_PROBLEM_HOURS`). A deep cleaning without the
    rest since the one before (:data:`REST_HOURS_BEFORE_SECOND_DEEP_CLEAN`) is not counted. Nor
    is a row older than one above it (the clock was set back): too few is the safe side.

    >>> rows = [{"action": "cleaning", "printer": "office", "time": t} for t in (0, 3.6e5, 3.7e5)]
    >>> times_done(rows, "cleaning", printer="office", now=3.8e5), times_done(rows, "cleaning", printer="b", now=3.8e5)
    (2, 0)
    >>> [times_done([dict(r, action="deep_cleaning") for r in rows], "deep_cleaning", printer="office", now=t)
    ...  for t in (3.8e5, 1)]
    [1, 1]
    """
    since = now - SAME_PROBLEM_HOURS * 3600
    apart = REST_HOURS_BEFORE_SECOND_DEEP_CLEAN * 3600 if action == "deep_cleaning" else 0
    n, last = 0, None
    for r in rows:
        at = r.get("time", 0)
        same = r.get("action") == action and r.get("printer") == printer and since <= at <= now
        if same:
            n, last = n + (last is None or at - last >= apart), at if last is None else max(at, last)
    return n


def next_step(last: str | None, *, attempts: dict | None = None) -> Action | None:
    """The next rung of the ladder after ``last`` (``None`` = start), given how many times each was done.
    A nozzle check follows each cleaning, so after one the rung depends on the cleanings before it.

    >>> next_step('nozzle_check', attempts={'cleaning': 2}).key
    'deep_cleaning'
    >>> next_step('deep_cleaning', attempts={'deep_cleaning': 2, 'ink_flush': 1}) is None
    True
    """
    attempts = attempts or {}
    if last and attempts.get("ink_flush"):  # the last step there is, whatever was done since
        return None
    if last == "nozzle_check":
        last = next((k for k in ("deep_cleaning", "cleaning") if attempts.get(k)), last)
    if last is None:
        return ACTIONS["nozzle_check"]
    if last == "nozzle_check":
        return ACTIONS["cleaning"]
    if last == "cleaning":
        return ACTIONS["cleaning"] if attempts.get("cleaning", 0) < MAX_CLEANINGS_IN_A_ROW else ACTIONS["deep_cleaning"]
    if last == "deep_cleaning":
        return ACTIONS["ink_flush"] if attempts.get("deep_cleaning", 0) >= 2 else ACTIONS["deep_cleaning"]
    return None


def how_to(action: str, *, model: str = "", web_page: str = "") -> dict:
    """Where to run ``action`` on this printer, what it costs, and when it is the right step."""
    action = canonical(action)
    if action not in ACTIONS:
        raise PrinterkitError(f"unknown action {action!r}; known: {', '.join(ACTIONS)}")
    a = ACTIONS[action]
    vendor = vendor_of(model)
    reach = REACH.get(vendor, {})
    where = reach.get(action, {})
    return {
        "action": a.key,
        "title": a.title,
        "cost": a.cost,
        "needs_yes": a.tier > 0,
        "when": a.when,
        "vendor": vendor or "unknown",
        "web_page": web_page,
        "web_path": where.get("web", ""),
        "panel_path": where.get("panel", ""),
        "web_note": reach.get("_web_note", ""),
        "verified_in": reach.get("_verified", ""),
        "note": "" if where else "no known path for this vendor: look it up in the manual (printerkit manuals search)",
    }


def run_guided(action: str, *, model: str = "", web_page: str = "", open_page: bool = True) -> dict:
    """The default driver: open the printer's web page and return the exact path to click. Nothing starts by itself."""
    info = how_to(action, model=model, web_page=web_page)
    if open_page and info["web_path"] and web_page:
        import subprocess
        import sys

        opener = "open" if sys.platform == "darwin" else "xdg-open"
        try:
            subprocess.Popen([opener, _root(web_page)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            info["opened"] = _root(web_page)
        except OSError:
            info["opened"] = ""
    return info


def _root(url: str) -> str:
    import urllib.parse

    u = urllib.parse.urlparse(url)
    return f"{u.scheme}://{u.netloc}/"

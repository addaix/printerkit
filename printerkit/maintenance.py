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
"""

from __future__ import annotations

from dataclasses import dataclass

from .util import PrinterkitError


@dataclass(frozen=True)
class Action:
    key: str
    title: str
    cost: str  # what it consumes, in words the user understands
    uses_ink: bool
    uses_paper: bool
    tier: int  # 0 free, 1 a little ink/paper, 2 more, 3 a lot
    when: str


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
        ),
        Action(
            "cleaning",
            "Print head cleaning",
            "a small amount of ink",
            True,
            False,
            1,
            "the nozzle check pattern has gaps; at most twice in a row, with a nozzle check after each",
        ),
        Action(
            "deep_cleaning",
            "Deep cleaning",
            "more ink than a cleaning",
            True,
            False,
            2,
            "two cleanings did not fix the pattern",
        ),
        Action(
            "ink_flush",
            "Ink flush (system cleaning)",
            "a large amount of ink",
            True,
            False,
            3,
            "deep cleaning, 24 hours switched off but still plugged in, and deep cleaning again did not help",
        ),
        Action(
            "head_alignment",
            "Print head alignment",
            "one or two sheets of plain paper and a little ink",
            True,
            True,
            1,
            "ruled lines look broken or shifted, or colours are misregistered",
        ),
        Action(
            "alignment_values",
            "Print the head alignment values",
            "one sheet of paper",
            True,
            True,
            1,
            "to see the current alignment settings",
        ),
        Action(
            "roller_cleaning",
            "Paper feed roller cleaning",
            "no ink; the rollers turn (paper may be needed)",
            False,
            True,
            0,
            "paper does not feed, or feeds several sheets at once",
        ),
        Action(
            "bottom_plate_cleaning",
            "Bottom plate cleaning",
            "one sheet of paper",
            False,
            True,
            0,
            "the back of printed pages is smudged",
        ),
    ]
}
LADDER = [ACTIONS[k] for k in ("nozzle_check", "cleaning", "deep_cleaning", "ink_flush")]
MAX_CLEANINGS_IN_A_ROW = 2
REST_HOURS_BEFORE_SECOND_DEEP_CLEAN = 24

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


def next_step(last: str | None, *, attempts: dict | None = None) -> Action | None:
    """The next rung of the ladder after ``last`` (``None`` = start), given how many times each was done."""
    attempts = attempts or {}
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
        "needs_yes": a.uses_ink or a.uses_paper,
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

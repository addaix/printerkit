"""Printer status, ink and supplies, read over IPP and explained in plain words.

Two sources, both read-only:

- the **queue** (``ipp://localhost/printers/<queue>``): what the print system last heard from
  the printer. Always answers, even when the printer is off, but may be stale.
- the **device** itself (``ipps://<host>:<port>/ipp/print``): live, only when the printer is on.

``ipptool`` (shipped with CUPS on macOS and Linux) does the IPP; no Python IPP library is needed.

>>> attrs = parse_ipptool('''
...         marker-names (1setOf nameWithoutLanguage) = Black,Cyan,MC
...         marker-levels (1setOf integer) = 10,30,80
...         marker-low-levels (1setOf integer) = 15,15,0
...         marker-high-levels (1setOf integer) = 100,100,80
...         marker-types (1setOf keyword) = ink-cartridge,ink-cartridge,waste-ink
...         marker-colors (1setOf nameWithoutLanguage) = #000000,#00CFFF,#008080
...         printer-state (enum) = idle
...         printer-state-reasons (1setOf keyword) = marker-supply-low-warning,offline-report
... ''')
>>> [(s.name, s.level, s.flag) for s in supplies(attrs)]
[('Black', 10, 'low'), ('Cyan', 30, ''), ('MC', 80, 'near full')]
>>> explain_reason('marker-supply-low-warning')
'a supply (ink or toner) is low (warning)'
>>> explain_reason('media-jam-error')
'paper jam (error: the printer has stopped)'
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass

from .util import PrinterkitError, have, run

IPPTOOL_TEST = "get-printer-attributes.test"
IPP_TIMEOUT = 15.0

# printer-state-reasons keywords (RFC 8011 §5.4.12, PWG 5100.9), in plain words
REASONS = {
    "none": "no problem reported",
    "offline-report": "the print system cannot reach the printer (off, asleep, or off the network)",
    "connecting-to-device": "the print system is trying to reach the printer",
    "paused": "the queue is paused",
    "media-empty": "out of paper",
    "media-needed": "load paper",
    "media-jam": "paper jam",
    "media-low": "paper running low",
    "marker-supply-low": "a supply (ink or toner) is low",
    "marker-supply-empty": "a supply (ink or toner) is empty",
    "marker-waste-almost-full": "the waste-ink box (maintenance cartridge) is almost full",
    "marker-waste-full": "the waste-ink box (maintenance cartridge) is full",
    "toner-low": "toner is low",
    "toner-empty": "toner is empty",
    "cover-open": "a cover is open",
    "door-open": "a door is open",
    "input-tray-missing": "a paper tray is missing",
    "output-area-full": "the output tray is full",
    "spool-area-full": "the printer's memory is full",
    "cups-missing-filter": "the print system has no driver/filter for this file type",
    "cups-insecure-filter": "a print filter has unsafe permissions",
    "other": "the printer reports a problem it does not name: look at its screen",
    "moving-to-paused": "the queue is pausing",
    "shutdown": "the printer is shutting down",
    "stopped-partly": "part of the printer is stopped",
    "interpreter-resource-unavailable": "the printer cannot read this file format",
    "cups-waiting-for-job-completed": "waiting for the printer to finish the last job",
    "identify-printer-requested": "someone asked the printer to identify itself",
}
SEVERITY = {"-error": "error: the printer has stopped", "-warning": "warning", "-report": ""}


def explain_reason(keyword: str) -> str:
    """A printer-state-reasons keyword in plain words (``media-jam-error`` -> ``paper jam (error...)``)."""
    base, sev = keyword, ""
    for suffix, label in SEVERITY.items():
        if keyword.endswith(suffix):
            base, sev = keyword[: -len(suffix)], label
            break
    text = REASONS.get(keyword) or REASONS.get(base) or base.replace("-", " ")
    return f"{text} ({sev})" if sev else text


def parse_ipptool(text: str) -> dict:
    """``{attribute: value or [values]}`` from ``ipptool -tv`` output."""
    attrs = {}
    for line in text.splitlines():
        m = re.match(r"\s+([a-z][a-z0-9-]*) \(([^)]*)\) = (.*)$", line)
        if not m:
            continue
        name, syntax, value = m.groups()
        if syntax.startswith("1setOf"):
            parts = value.split(",") if "," in value else [value]
            vals = [int(p) if "integer" in syntax and re.fullmatch(r"-?\d+", p.strip()) else p.strip() for p in parts]
            attrs[name] = vals
        elif syntax in ("integer", "enum") and re.fullmatch(r"-?\d+", value.strip()):
            attrs[name] = int(value)
        else:
            attrs[name] = value.strip()
    return attrs


def queue_uri(queue: str) -> str:
    return f"ipp://localhost/printers/{queue}"


def get_attributes(uri: str, *, timeout: float = IPP_TIMEOUT) -> dict:
    """All printer attributes at ``uri`` (a queue's ``ipp://localhost/...`` or a device's ``ipps://...``)."""
    if not have("ipptool"):
        raise PrinterkitError(
            "`ipptool` not found: it ships with CUPS (macOS: built in; Linux: package cups-ipp-utils or cups)"
        )
    import os
    import tempfile

    from .util import IPPTOOL_DIRS

    # ipptool reads a test file from the current folder before its own copy: name CUPS's copy, or run it from an
    # empty folder, so a file named like the test in the caller's folder is never the one run
    test = next((f"{d}/{IPPTOOL_TEST}" for d in IPPTOOL_DIRS if os.path.isfile(f"{d}/{IPPTOOL_TEST}")), IPPTOOL_TEST)
    with tempfile.TemporaryDirectory() as empty:
        out = run(["ipptool", "-T", str(int(timeout)), "-tv", uri, test], timeout=timeout + 5, check=False, cwd=empty)
    attrs = parse_ipptool(out)
    if not attrs:
        raise PrinterkitError(f"no answer from {uri}: {out.strip().splitlines()[-1] if out.strip() else 'nothing'}")
    return attrs


@dataclass
class Supply:
    name: str
    kind: str  # ink-cartridge, toner, waste-ink, ...
    level: int  # percent; -1 unknown, -2 unknown but present, -3 "some remaining"
    low: int
    high: int
    color: str = ""

    @property
    def is_waste(self) -> bool:
        return self.kind.startswith("waste")

    @property
    def flag(self) -> str:
        """``low`` / ``empty`` for consumables, ``near full`` / ``full`` for waste, ``unknown``, or ``''``."""
        if self.level < 0:
            return "unknown"
        if self.is_waste:  # waste counters count up toward ``high`` (CUPS: marker-high-levels is the warning point)
            return "full" if self.level >= 100 else ("near full" if self.high and self.level >= self.high else "")
        if self.level == 0:
            return "empty"
        return "low" if self.level <= self.low else ""


def _listify(v):
    return v if isinstance(v, list) else ([] if v is None else [v])


def supplies(attrs: dict) -> list[Supply]:
    names = _listify(attrs.get("marker-names"))
    get = lambda key, i, default: (_listify(attrs.get(key)) + [default] * len(names))[i]
    return [
        Supply(
            n,
            str(get("marker-types", i, "")),
            int(get("marker-levels", i, -1)),
            int(get("marker-low-levels", i, 0)),
            int(get("marker-high-levels", i, 100)),
            str(get("marker-colors", i, "")),
        )
        for i, n in enumerate(names)
    ]


def summarize(attrs: dict, *, source: str = "") -> dict:
    """The useful part of the attributes, as plain data (what ``printerkit status`` prints)."""
    reasons = [r for r in _listify(attrs.get("printer-state-reasons")) if r and r != "none"]
    return {
        "source": source,
        "model": attrs.get("printer-make-and-model", ""),
        "state": attrs.get("printer-state", ""),
        "message": attrs.get("printer-state-message", ""),
        "problems": [{"keyword": r, "meaning": explain_reason(r)} for r in reasons],
        "supplies": [dict(asdict(s), flag=s.flag) for s in supplies(attrs)],
        "firmware": attrs.get("printer-firmware-string-version") or attrs.get("printer-firmware-version", ""),
        "web_page": attrs.get("printer-more-info", "")
        if "localhost" not in str(attrs.get("printer-more-info", ""))
        else "",
        "supplies_changed": _iso(attrs.get("marker-change-time")),
        "supply_page": attrs.get("printer-supply-info-uri", "")
        if "localhost" not in str(attrs.get("printer-supply-info-uri", ""))
        else "",
    }


def _iso(epoch):
    import datetime

    try:
        return datetime.datetime.fromtimestamp(int(epoch)).astimezone().isoformat(timespec="minutes")
    except (TypeError, ValueError, OSError):
        return ""


def web_page_from_ppd(queue: str, *, ppd_dir: str = "/etc/cups/ppd") -> str:
    """The printer's own web page (supplies page) that macOS records in the queue's PPD, or ``''``."""
    import os

    try:
        with open(os.path.join(ppd_dir, f"{queue}.ppd"), encoding="latin-1") as f:
            m = re.search(r'^\*APSupplies:\s*"([^"]+)"', f.read(), re.MULTILINE)
        return m.group(1) if m else ""
    except OSError:
        return ""


def status(queue: str, *, live: bool = True) -> dict:
    """Status of a queue's printer: live from the device when it answers, else what the print system last heard."""
    from .devices import device_for_queue

    if live:
        dev = device_for_queue(queue)
        if dev is not None:
            try:
                return summarize(get_attributes(dev.url), source=f"live from the printer ({dev.url})")
            except PrinterkitError:
                pass
    s = summarize(
        get_attributes(queue_uri(queue)), source="the print system's last reading (the printer did not answer live)"
    )
    s["web_page"] = s["web_page"] or web_page_from_ppd(queue)
    return s

"""The weekly look for updates: cheap checks only, never a download.

For each registered printer, :func:`check` reads the firmware version the printer reports (one IPP
request) and compares it with the last one seen; for each stored manual it asks whether its
contents pages changed (:func:`printerkit.manuals.quick_check`, a handful of requests). Either
change marks the manual ``stale``. Nothing is re-downloaded here: a full re-crawl of a 1,200-page
manual takes a quarter of an hour, and most work does not need the newest manual, so the crawl
(``printerkit manuals refresh``) runs when a problem calls for it and the manual is stale.
"""

from __future__ import annotations

from . import manuals, printers
from .util import PrinterkitError


def firmware_changes(*, reg=None, read=None) -> list[dict]:
    """One row per printer: the firmware it reports now, the one last seen, and whether it changed.

    ``read(queue) -> dict`` defaults to a live :func:`printerkit.status.status`. A printer that does
    not answer live is reported and left alone.
    """
    from .status import status

    reg = reg if reg is not None else printers.load()
    read = read or (lambda q: status(q, live=True))
    rows, dirty = [], False
    for name, p in reg.get("printers", {}).items():
        try:
            s = read(p["queue"])
        except PrinterkitError as e:
            rows.append({"printer": name, "error": str(e)})
            continue
        now = s.get("firmware", "") if str(s.get("source", "")).startswith("live") else ""
        seen = p.get("firmware_seen", "")
        rows.append(
            {
                "printer": name,
                "firmware": now or "(not answering)",
                "last_seen": seen,
                "changed": bool(now and seen and now != seen),
            }
        )
        if now and now != seen:
            p["firmware_seen"], dirty = now, True
    if dirty:
        printers.save(reg)
    return rows


def check(*, read=None, quick=None) -> dict:
    """Firmware rows and a contents-page check per stored manual; marks manuals stale, downloads nothing."""
    quick = quick or manuals.quick_check
    reg = printers.load()
    fw = firmware_changes(reg=reg, read=read)
    for r in fw:
        if r.get("changed"):
            p = reg["printers"][r["printer"]]
            manuals.mark_stale(
                p.get("vendor", ""),
                p.get("manual_model") or p.get("model", ""),
                f"firmware {r['last_seen']} -> {r['firmware']}",
            )
    return {"firmware": fw, "manuals": [quick(m["vendor"], m["model"]) for m in manuals.stored()]}

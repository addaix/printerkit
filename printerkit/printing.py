"""Build and send print jobs through the system's print queues (CUPS ``lp``), and look at jobs.

Sending is never done from here directly by an agent: :func:`submit` takes a ``permit``
from :mod:`printerkit.guard` (the rules decide), and the CLI's ``print`` verb is the
only caller. Everything else here is read-only or pure.

>>> lp_command('a.pdf', queue='Office', copies=2)
['lp', '-d', 'Office', '-n', '2', '-o', 'print-scaling=none', '-o', 'media=A4', 'a.pdf']
>>> lp_command('a.pdf', queue='Office', page_set='even', order='reverse', fit=True, media=None)
['lp', '-d', 'Office', '-o', 'page-set=even', '-o', 'outputorder=reverse', 'a.pdf']
>>> count_pages_of_text('x\\n' * 130)
3
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

from .util import have, run

LINES_PER_PAGE = 60  # plain text: what CUPS' texttopdf puts on an A4/Letter page at its default size
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".tif", ".tiff", ".bmp", ".webp", ".heic"}
TEXT_SUFFIXES = {".txt", ".text", ".log", ".csv", ".md"}


def file_digest(path) -> str:
    """A short content hash: the same file sent twice in a row is caught by the guard's dedupe window."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()[:16]


def count_pages_of_text(text: str, *, lines_per_page: int = LINES_PER_PAGE) -> int:
    return max(1, -(-len(text.splitlines()) // lines_per_page))


def count_pdf_pages(path) -> int | None:
    try:
        from pypdf import PdfReader

        return len(PdfReader(str(path)).pages)
    except ImportError:
        pass
    except Exception:  # noqa: BLE001, S110 - unreadable PDF: try pdfinfo, else unknown
        pass
    if have("pdfinfo"):
        m = re.search(r"^Pages:\s+(\d+)", run(["pdfinfo", str(path)], check=False), re.MULTILINE)
        if m:
            return int(m.group(1))
    data = Path(path).read_bytes()
    n = len(re.findall(rb"/Type\s*/Page(?!s)", data))
    return n or None


def count_pages(path) -> int | None:
    """Physical pages the file will print as (before copies), or ``None`` if it cannot be known.

    PDF: exact. Images: one page each (a multi-frame TIFF counts its frames when Pillow is installed).
    Plain text: lines / 60. Anything else (Office documents, PostScript...): ``None``, which the
    guard treats as "over the cap" so the user is asked.
    """
    p = Path(path)
    suffix = p.suffix.lower()
    if suffix == ".pdf":
        return count_pdf_pages(p)
    if suffix in IMAGE_SUFFIXES:
        try:
            from PIL import Image

            with Image.open(p) as im:
                return getattr(im, "n_frames", 1) or 1
        except Exception:  # noqa: BLE001 - Pillow missing or unknown format: one picture, one page
            return 1
    if suffix in TEXT_SUFFIXES:
        return count_pages_of_text(p.read_text(errors="replace"))
    return None


def page_count_of_range(n_pages: int | None, page_ranges: str | None) -> int | None:
    """How many of ``n_pages`` a CUPS ``page-ranges`` value selects (``'1-3,7'`` -> 4).

    >>> page_count_of_range(10, '1-3,7')
    4
    >>> page_count_of_range(10, None)
    10
    """
    if not page_ranges or n_pages is None:
        return n_pages
    sel = set()
    for part in page_ranges.split(","):
        a, dash, b = part.strip().partition("-")
        lo = int(a) if a else 1
        hi = int(b) if b else (n_pages if dash else lo)
        sel.update(range(lo, min(hi, n_pages) + 1))
    return len(sel)


def lp_command(
    path,
    *,
    queue: str,
    copies: int = 1,
    media: str | None = "A4",
    fit: bool = False,
    page_set: str | None = None,
    page_ranges: str | None = None,
    order: str | None = None,
    sides: str | None = None,
    color: str | None = None,
    extra: dict | None = None,
) -> list[str]:
    """The exact ``lp`` command. ``print-scaling=none`` (100%) is the default; ``fit=True`` lets CUPS shrink to the page.

    ``page_set`` is ``odd``/``even`` (manual duplex), ``order`` is ``normal``/``reverse``, ``sides`` is
    ``one-sided``/``two-sided-long-edge``/``two-sided-short-edge``, ``color`` is ``monochrome``/``color``.
    """
    cmd = ["lp", "-d", queue]
    if copies and copies != 1:
        cmd += ["-n", str(int(copies))]
    opts = {}
    if not fit:
        opts["print-scaling"] = "none"
    if media:
        opts["media"] = media
    if page_set:
        opts["page-set"] = page_set
    if page_ranges:
        opts["page-ranges"] = page_ranges
    if order:
        opts["outputorder"] = order
    if sides:
        opts["sides"] = sides
    if color:
        opts["print-color-mode"] = color
    opts.update(extra or {})
    for k, v in opts.items():
        cmd += ["-o", f"{k}={v}"]
    return cmd + [str(path)]


def lp_command_for(job: dict) -> list[str]:
    """The ``lp`` command for a job spec from :func:`printerkit.guard.engine.job_spec`."""
    extra = dict(o.split("=", 1) for o in job.get("options", []) if "=" in o)
    if job.get("nup", 1) > 1:
        extra["number-up"] = str(job["nup"])
    return lp_command(
        job["path"],
        queue=job["queue"],
        copies=job["copies"],
        media=job.get("media"),
        fit=job.get("fit", False),
        page_set=job.get("page_set"),
        page_ranges=job.get("page_ranges"),
        order=job.get("order"),
        sides=job.get("sides"),
        color=job.get("color"),
        extra=extra,
    )


def submit(job: dict, *, permit: dict, env=None) -> dict:
    """Send one job. ``permit`` comes from :func:`printerkit.guard.engine.authorize` and must match the job."""
    from .guard import engine

    engine.check_permit(permit, fp=job["fp"])
    cmd = lp_command_for(job)
    out = run(cmd, timeout=60)
    m = re.search(r"request id is (\S+)", out)
    job_id = m.group(1) if m else ""
    engine.record_sent(job, permit, job_id=job_id, command=cmd, env=env)
    return {"job": job_id, "command": cmd}


def printer_answers(queue: str) -> bool:
    """True when the printer itself answers now (a queue can say 'idle' for a printer that is off)."""
    from .status import status

    try:
        return str(status(queue, live=True).get("source", "")).startswith("live")
    except Exception:  # noqa: BLE001
        return False


def jobs(queue: str | None = None) -> list[dict]:
    """Jobs still waiting or printing (``lpstat -o``)."""
    if not have("lpstat"):
        return []
    out = run(["lpstat", "-o"] + ([queue] if queue else []), check=False)
    rows = []
    for line in out.splitlines():
        f = line.split()
        if f:
            rows.append(
                {
                    "job": f[0],
                    "user": f[1] if len(f) > 1 else "",
                    "bytes": f[2] if len(f) > 2 else "",
                    "since": " ".join(f[3:]),
                }
            )
    return rows


def cancel(job: str) -> str:
    """Cancel one queued job (``cancel <job>``): stopping paper is always allowed."""
    return run(["cancel", job], check=True) or f"cancelled {job}"

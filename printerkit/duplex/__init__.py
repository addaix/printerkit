"""Manual duplex (printing both sides on a one-sided printer): plan, pass files, pictures, and per-printer memory.

The planner (:mod:`.planner`) and the reference (``reference.md``) come from a standalone kit; this
module adds what a tool needs around them:

- :func:`pass_files` writes the two passes as explicit PDFs (odd fronts, even backs, in the planned
  order), so no driver option (``page-set``, ``outputorder``) and no driver quirk decides the order,
  and the guard counts exactly the sheets of each pass.
- :func:`image_for` maps a step id to its picture, for showing the user one step at a time; :func:`step_images`
  does it for a whole plan, picking the page-1-on-top variants when ``top_page_when_held`` is 1.
- :func:`load_paper_path` / :func:`save_paper_path` remember a printer's paper path once the user
  confirmed it (by the corner-mark test), with where the values came from.

>>> p = plan(ARCHETYPES['rear_feed_inkjet'], Document(5))
>>> p.move, p.second_pass_order
('calendar_flip', 'normal')
>>> image_for('move_calendar_flip').name
'move-calendar-flip.png'
>>> pass_pages(5, p)
([1, 3, 5], [2, 4])
"""

from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path

from ..util import PrinterkitError, data_dir
from .planner import ARCHETYPES, Document, DuplexPlan, PaperPath, compose, plan

HERE = Path(__file__).resolve().parent
IMAGES = HERE / "images"
REFERENCE = HERE / "reference.md"
__all__ = [
    "ARCHETYPES",
    "Document",
    "DuplexPlan",
    "PaperPath",
    "compose",
    "driver_output_order",
    "image_for",
    "load_paper_path",
    "pass_files",
    "pass_pages",
    "plan",
    "save_paper_path",
    "step_images",
    "top_page_when_held",
]


def image_for(
    step_id: str, *, kind: str = "steps", fmt: str = "png", after: str = "", first_on_top: bool = False
) -> Path:
    """The picture for a planner step id (``move_calendar_flip`` -> ``images/steps/move-calendar-flip.png``).

    ``after`` is the id of the step just before (``move_calendar_flip``): the loading picture shows the sheet as that
    move left it, so ``load_upright_tray`` after ``move_calendar_flip`` prefers ``load-upright-tray-after-calendar-flip``.

    ``first_on_top`` says pass 1 came out with page 1 on top of the held stack (``top_page_when_held == 1``, e.g. a
    driver that reverses every job): the pictures that show a page number on the stack then use their ``-first``
    variant; the others are the same either way.

    >>> image_for('hold_readable').name, image_for('hold_readable', first_on_top=True).name
    ('hold-readable.png', 'hold-readable-first.png')
    >>> image_for('load_flat_tray', first_on_top=True).name
    'load-flat-tray.png'
    """
    stem = step_id.replace("_", "-")
    candidates = []
    if after.startswith("move_"):
        candidates.append(f"{stem}-after-{after[5:].replace('_', '-')}")
    candidates.append(stem)
    for name in candidates:
        for suffix in ("-first", "") if first_on_top else ("",):
            path = IMAGES / kind / f"{name}{suffix}.{fmt}"
            if path.exists():
                return path
    raise PrinterkitError(f"no image for {step_id!r} in {kind}")


def step_images(steps, *, first_on_top: bool = False, fmt: str = "png") -> list[Path]:
    """One picture per planner step, each chosen knowing the step before it and which page is on top.

    >>> p = plan(ARCHETYPES['rear_feed_inkjet'], Document(5))
    >>> [x.name for x in step_images(p.steps)][1:3]
    ['hold-readable.png', 'move-calendar-flip.png']
    >>> [x.name for x in step_images(p.steps, first_on_top=True)][1:3]
    ['hold-readable-first.png', 'move-calendar-flip-first.png']
    """
    steps = list(steps)
    return [
        image_for(s, fmt=fmt, after=(steps[i - 1] if i else ""), first_on_top=first_on_top)
        for i, s in enumerate(steps)
    ]


def pass_pages(n_pages: int, p: DuplexPlan) -> tuple[list[int], list[int]]:
    """Page numbers (1-based) of pass 1 and pass 2, in the order they must be sent.

    The leftover blank back of an odd count is never sent; when pass 2 runs in reverse the
    planner tells the user to set that sheet aside first, so the backs line up.
    """
    fronts = list(range(1, n_pages + 1, 2))
    backs = list(range(2, n_pages + 1, 2))
    if p.first_pass_order == "reverse":
        fronts.reverse()
    if p.second_pass_order == "reverse":
        backs.reverse()
    return fronts, backs


def driver_output_order(queue: str, *, ppd_dir: str = "/etc/cups/ppd") -> str:
    """``"reverse"`` when the queue prints every job last page first, else ``"normal"``.

    A face-up inkjet's driver often defaults to reverse order (the Canon G3020's PPD says
    ``*DefaultOutputOrder: Reverse``), so a one-sided job comes out collated, page 1 on top. That
    reverses both passes of a manual duplex too; :func:`pass_files` takes it into account. The
    user's own ``lpoptions outputorder`` wins over the PPD default.
    """
    import re
    import subprocess

    try:
        opts = subprocess.run(
            ["lpoptions", "-p", queue], capture_output=True, text=True, timeout=10, check=False
        ).stdout
        m = re.search(r"\boutputorder=(\w+)", opts)
        if m:
            return "reverse" if m.group(1).lower() == "reverse" else "normal"
    except (OSError, subprocess.SubprocessError):
        pass
    ppd = Path(ppd_dir) / f"{queue}.ppd"
    try:
        m = re.search(r"^\*DefaultOutputOrder:\s*(\w+)", ppd.read_text(errors="replace"), re.MULTILINE)
    except OSError:
        return "normal"
    return "reverse" if m and m.group(1).lower() == "reverse" else "normal"


def top_page_when_held(fronts_physical: list[int], paper_path: PaperPath) -> int | None:
    """The page the user sees on top after pass 1, holding the stack to read it."""
    if not fronts_physical:
        return None
    return fronts_physical[-1] if paper_path.output_face_up else fronts_physical[0]


def pass_files(
    pdf,
    out_dir,
    *,
    paper_path: PaperPath,
    binding: str = "long",
    first_pass_reversed: bool = False,
    driver_order: str = "normal",
) -> dict:
    """Write ``<stem>-pass1.pdf`` and ``<stem>-pass2.pdf`` for a manual duplex job, plus the plan.

    ``driver_order="reverse"`` (see :func:`driver_output_order`) means the queue prints each file last page first:
    the plan is made for the order the sheets physically come out, and each file is written so the driver's
    reversal yields that order. The printer's own default stays as it is.

    >>> import tempfile, pypdf
    >>> d = tempfile.mkdtemp(); w = pypdf.PdfWriter()
    >>> for _ in range(10): _ = w.add_blank_page(100, 100)
    >>> _ = w.write(d + "/doc.pdf")
    >>> r = pass_files(d + "/doc.pdf", d, paper_path=ARCHETYPES['rear_feed_inkjet'], driver_order="reverse")
    >>> r["files"]["pass1"]["pages"], r["files"]["pass2"]["pages"], r["top_page_when_held"]
    ([1, 3, 5, 7, 9], [2, 4, 6, 8, 10], 1)
    >>> r = pass_files(d + "/doc.pdf", d, paper_path=ARCHETYPES['rear_feed_inkjet'])
    >>> r["files"]["pass2"]["pages"], r["top_page_when_held"]
    ([2, 4, 6, 8, 10], 9)
    """
    try:
        from pypdf import PdfReader, PdfWriter
    except ImportError as e:  # pragma: no cover - pypdf is a core dependency
        raise PrinterkitError("pypdf is needed to split the passes: pip install pypdf") from e
    reader = PdfReader(str(pdf))
    n = len(reader.pages)
    driver_reverses = driver_order == "reverse"
    p = plan(paper_path, Document(n, binding=binding), first_pass_reversed=first_pass_reversed != driver_reverses)
    physical = pass_pages(n, p)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    files = {}
    for label, pages in zip(("pass1", "pass2"), physical):
        pages = pages[::-1] if driver_reverses else pages  # the driver turns it back into the physical order
        w = PdfWriter()
        for i in pages:
            w.add_page(reader.pages[i - 1])
        path = out_dir / f"{Path(pdf).stem}-{label}.pdf"
        with open(path, "wb") as f:
            w.write(f)
        files[label] = {"path": str(path), "pages": pages}
    top = top_page_when_held(physical[0], paper_path)
    return {
        "plan": asdict(p),
        "driver_order": driver_order,
        "top_page_when_held": top,
        "files": files,
        "images": [str(x) for x in step_images(p.steps, first_on_top=top == 1)],
    }


def _profiles_dir(env=None) -> Path:
    return data_dir(env) / "devices"


def save_paper_path(printer: str, paper_path: PaperPath, *, source: str, env=None) -> Path:
    """Remember a printer's paper path. ``source``: ``user_test`` | ``manual`` | ``ipp`` | ``archetype``."""
    d = _profiles_dir(env)
    d.mkdir(parents=True, exist_ok=True)
    path = d / f"{_safe(printer)}.json"
    prof = json.loads(path.read_text()) if path.exists() else {}
    prof["paper_path"] = dict(asdict(paper_path), source=source)
    path.write_text(json.dumps(prof, indent=1))
    return path


def load_paper_path(printer: str, *, env=None):
    """``(PaperPath, source)`` remembered for a printer, or ``(None, None)``."""
    path = _profiles_dir(env) / f"{_safe(printer)}.json"
    if not path.exists():
        return None, None
    pp = dict(json.loads(path.read_text()).get("paper_path") or {})
    if not pp:
        return None, None
    source = pp.pop("source", "")
    return PaperPath(**pp), source


def _safe(name: str) -> str:
    import re

    return re.sub(r"[^A-Za-z0-9_.-]", "_", name)

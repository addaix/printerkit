"""Manual duplex (printing both sides on a one-sided printer): plan, pass files, pictures, and per-printer memory.

The planner (:mod:`.planner`) and the reference (``reference.md``) come from a standalone kit; this
module adds what a tool needs around them:

- :func:`pass_files` writes the two passes as explicit PDFs (odd fronts, even backs), each in the order that makes
  the sheets come out in the planned *physical* order on this queue (reversed when the queue prints every job last
  page first), so no driver option (``page-set``, ``outputorder``) decides the order, and the guard counts
  exactly the sheets of each pass. The plan picks the physical orders so the finished pile is collated.
- :func:`paper_facts` reads what the print system knows about the paper path (the queue's page order, and on a
  driverless queue whether output lands face up), and what the printer itself reports about its output tray when
  :func:`printer_output_attrs` asked it (a read-only IPP Get-Printer-Attributes, :mod:`printerkit.ipp`);
  :func:`resolve_paper_path` combines it with what was stored
  for the printer and refuses to guess; :mod:`.calibrate` learns the rest from a two-sheet test.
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
>>> p.steps[-2:]
('turn_pile_over', 'last_sheet_at_bottom')
"""

from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path

from ..util import PrinterkitError, data_dir
from .planner import ARCHETYPES, Document, DuplexPlan, PaperPath, compose, plan
from .simulate import run_plan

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
    "finish_text",
    "image_for",
    "load_paper_path",
    "paper_facts",
    "pass_files",
    "pass_pages",
    "plan",
    "resolve_paper_path",
    "run_plan",
    "save_paper_path",
    "step_images",
    "top_page_when_held",
]


def image_for(
    step_id: str,
    *,
    kind: str = "steps",
    fmt: str = "png",
    after: str = "",
    first_on_top: bool = False,
    aside: bool = False,
) -> Path:
    """The picture for a planner step id (``move_calendar_flip`` -> ``images/steps/move-calendar-flip.png``).

    ``after`` is the id of the step just before (``move_calendar_flip``): the loading picture shows the sheet as that
    move left it, so ``load_upright_tray`` after ``move_calendar_flip`` prefers ``load-upright-tray-after-calendar-flip``.

    ``first_on_top`` says pass 1 came out with page 1 on top of the held stack (``top_page_when_held == 1``, e.g. a
    driver that reverses every job): the pictures that show a page number on the stack then use their ``-first``
    variant; the others are the same either way.

    ``aside`` says the last sheet was set aside before this step (``set_aside_last_sheet_before``): a picture
    that would show that sheet's page on top of the stack uses its ``-aside`` variant, which shows the page now
    on top.

    >>> image_for('hold_readable').name, image_for('hold_readable', first_on_top=True).name
    ('hold-readable.png', 'hold-readable-first.png')
    >>> image_for('load_flat_tray', first_on_top=True).name
    'load-flat-tray.png'
    >>> image_for('move_keep', aside=True).name, image_for('move_keep', first_on_top=True, aside=True).name
    ('move-keep-aside.png', 'move-keep-first.png')
    """
    stem = step_id.replace("_", "-")
    candidates = []
    if after.startswith("move_"):
        candidates.append(f"{stem}-after-{after[5:].replace('_', '-')}")
    candidates.append(stem)
    first = "-first" if first_on_top else ""
    suffixes = dict.fromkeys([first + ("-aside" if aside else ""), first, ""])
    for name in candidates:
        for suffix in suffixes:
            path = IMAGES / kind / f"{name}{suffix}.{fmt}"
            if path.exists():
                return path
    raise PrinterkitError(f"no image for {step_id!r} in {kind}")


def step_images(steps, *, first_on_top: bool = False, fmt: str = "png") -> list[Path]:
    """One picture per planner step, each chosen knowing the step before it and which page is on top.

    >>> p = plan(ARCHETYPES['rear_feed_inkjet'], Document(4))
    >>> [x.name for x in step_images(p.steps)][1:3]
    ['hold-readable.png', 'move-calendar-flip.png']
    >>> [x.name for x in step_images(p.steps, first_on_top=True)][1:3]
    ['hold-readable-first.png', 'move-calendar-flip-first.png']

    After the last sheet (page 5) is set aside, the pictures show the page now on top of the stack:

    >>> p = plan(ARCHETYPES['rear_feed_inkjet'], Document(5))
    >>> [x.name for x in step_images(p.steps, first_on_top=True)][2:5]
    ['set-aside-last-sheet-before.png', 'move-calendar-flip-first-aside.png', 'load-upright-tray-after-calendar-flip-first-aside.png']
    """
    steps = list(steps)
    aside_at = steps.index("set_aside_last_sheet_before") if "set_aside_last_sheet_before" in steps else len(steps)
    return [
        image_for(s, fmt=fmt, after=(steps[i - 1] if i else ""), first_on_top=first_on_top, aside=i > aside_at)
        for i, s in enumerate(steps)
    ]


def pass_pages(n_pages: int, p: DuplexPlan) -> tuple[list[int], list[int]]:
    """Page numbers (1-based) of pass 1 and pass 2, in the order they must be sent.

    The leftover blank back of an odd count is never sent: the planner tells the user to set
    that sheet aside before the reload, so the backs line up and no sheet stays in the tray.
    """
    fronts = list(range(1, n_pages + 1, 2))
    backs = list(range(2, n_pages + 1, 2))
    if p.first_pass_order == "reverse":
        fronts.reverse()
    if p.second_pass_order == "reverse":
        backs.reverse()
    return fronts, backs


def _ppd_text(queue: str, ppd_dir: str) -> str:
    try:
        return (Path(ppd_dir) / f"{queue}.ppd").read_text(errors="replace")
    except OSError:
        return ""


def _lpoptions_order(queue: str) -> str | None:
    import re
    import subprocess

    try:
        opts = subprocess.run(
            ["lpoptions", "-p", queue], capture_output=True, text=True, timeout=10, check=False
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.search(r"\boutputorder=(\w+)", opts)
    return ("reverse" if m.group(1).lower() == "reverse" else "normal") if m else None


def driver_output_order(queue: str, *, ppd_dir: str = "/etc/cups/ppd") -> str:
    """``"reverse"`` when the queue prints every job last page first, else ``"normal"``.

    A face-up inkjet's queue often defaults to reverse order (``*DefaultOutputOrder: Reverse`` in its PPD), so a
    one-sided job comes out collated, page 1 on top. That reverses both passes of a manual duplex too;
    :func:`pass_files` takes it into account. The user's own ``lpoptions outputorder`` wins over the PPD default.
    """
    return paper_facts(queue, ppd_dir=ppd_dir)["driver_order"]["value"]


def printer_output_attrs(queue: str, *, get=None, find_device=None) -> dict | None:
    """What the printer behind ``queue`` reports about its output tray and bins, asked over IPP with a read-only
    Get-Printer-Attributes (:mod:`printerkit.ipp`), or ``None`` when it is not a network printer, is off, or does
    not answer. ``get`` and ``find_device`` are the seams (default: :func:`printerkit.ipp.get_printer_attributes`,
    :func:`printerkit.devices.device_for_queue`).

    >>> class Dev: url = "ipp://printer.local/ipp/print"
    >>> printer_output_attrs("q", find_device=lambda q: Dev(), get=lambda uri: {"output-bin-default": "face-up"})
    {'output-bin-default': 'face-up'}
    >>> printer_output_attrs("q", find_device=lambda q: None) is None
    True
    """
    from .. import ipp
    from ..util import PrinterkitError

    if find_device is None:
        from ..devices import device_for_queue as find_device
    get = get or ipp.get_printer_attributes
    try:
        device = find_device(queue)
        return get(device.url) if device is not None else None
    except (PrinterkitError, OSError, ValueError):  # best effort: the queue's files still answer
        return None


def paper_facts(
    queue: str, *, ppd_dir: str = "/etc/cups/ppd", ppd_text: str | None = None, printer_attrs: dict | None = None
) -> dict:
    """What the print system says about this queue's paper path, each fact with its source. Read-only (files and
    ``lpoptions``; nothing is sent to the printer: ``printer_attrs`` is what the printer reported, when the caller
    asked it, see :func:`printer_output_attrs`).

    - ``output_face_up`` from ``printer_attrs``: the printer's own output tray (``printer-output-tray``
      ``pagedelivery`` or ``stackingorder``) or default bin (``output-bin-default``), ``confidence: "read"``,
      preferred over everything below (:func:`printerkit.ipp.output_face_up`).

    - ``driver_order``: ``normal``/``reverse``, from ``lpoptions`` then the PPD's ``*DefaultOutputOrder``.
    - ``output_face_up``: on a driverless queue (AirPrint / IPP Everywhere), CUPS derives
      ``*DefaultOutputOrder`` from the output tray the printer reports: ``Reverse`` when sheets stack last to
      first, which is what face-up delivery does, so ``Reverse`` there is read as face-up output
      (``confidence: "read"``). ``Normal`` is also what a printer that reports nothing gets, and a vendor PPD's
      order is the vendor's choice, so those are only hints (``confidence: "hint"``). A ``*DefaultOutputBin``
      named face-up/face-down is read as such. Missing when nothing says.

    >>> ppd = '*NickName: "Example Inkjet-AirPrint"\\n*DefaultOutputOrder: Reverse\\n'
    >>> f = paper_facts("q", ppd_dir="/nonexistent", ppd_text=ppd)
    >>> f["output_face_up"]["value"], f["output_face_up"]["confidence"]
    (True, 'read')
    >>> paper_facts("q", ppd_dir="/nonexistent", ppd_text="*DefaultOutputOrder: Normal\\n")["output_face_up"]["confidence"]
    'hint'
    >>> tray = {"printer-output-tray": "type=unRemovableBin;stackingorder=firstToLast;pagedelivery=faceDown;"}
    >>> f = paper_facts("q", ppd_dir="/nonexistent", ppd_text=ppd, printer_attrs=tray)["output_face_up"]
    >>> f["value"], f["source"]
    (False, 'ipp printer-output-tray pagedelivery=faceDown')
    """
    import re

    text = _ppd_text(queue, ppd_dir) if ppd_text is None else ppd_text
    facts = {}
    ppd_order = None
    m = re.search(r"^\*DefaultOutputOrder:\s*(\w+)", text, re.MULTILINE)
    if m:
        ppd_order = "reverse" if m.group(1).lower() == "reverse" else "normal"
    user_order = _lpoptions_order(queue) if queue and ppd_text is None else None
    if user_order:
        facts["driver_order"] = {"value": user_order, "source": "lpoptions outputorder"}
    elif ppd_order:
        facts["driver_order"] = {"value": ppd_order, "source": "PPD *DefaultOutputOrder"}
    else:
        facts["driver_order"] = {"value": "normal", "source": "default (nothing says otherwise)"}

    nick = re.search(r'^\*NickName:\s*"([^"]*)"', text, re.MULTILINE)
    driverless = bool(nick and re.search(r"AirPrint|IPP Everywhere|driverless", nick.group(1), re.IGNORECASE))
    bin_ = re.search(r"^\*DefaultOutputBin:\s*(\S+)", text, re.MULTILINE)
    if bin_ and re.search(r"face-?up|faceup", bin_.group(1), re.IGNORECASE):
        facts["output_face_up"] = {
            "value": True,
            "source": f"PPD *DefaultOutputBin {bin_.group(1)}",
            "confidence": "read",
        }
    elif bin_ and re.search(r"face-?down|facedown", bin_.group(1), re.IGNORECASE):
        facts["output_face_up"] = {
            "value": False,
            "source": f"PPD *DefaultOutputBin {bin_.group(1)}",
            "confidence": "read",
        }
    elif ppd_order:
        facts["output_face_up"] = {
            "value": ppd_order == "reverse",
            "source": "PPD *DefaultOutputOrder "
            + (
                "(driverless queue: derived from the printer's own output-tray report)"
                if driverless
                else "(vendor PPD)"
            ),
            "confidence": "read" if driverless and ppd_order == "reverse" else "hint",
        }
    if printer_attrs:
        from ..ipp import output_face_up

        reported = output_face_up(printer_attrs)
        if reported is not None:
            facts["output_face_up"] = reported
    return facts


def resolve_paper_path(
    printer: str,
    *,
    stated: str | None = None,
    registered: str | None = None,
    queue: str = "",
    facts: dict | None = None,
    env=None,
) -> tuple[PaperPath, str, list]:
    """The paper path to plan with, its source, and notes; refuses to guess.

    In order: ``stated`` (an archetype named for this job), the calibrated profile (:func:`load_paper_path`, from
    the two-sheet test), ``registered`` (the archetype in the printer's registry entry). A paper path the print
    system contradicts (the output face, when read rather than hinted) is refused. Nothing known: raise, pointing
    at the two-sheet calibration.

    >>> import tempfile
    >>> env = {"PRINTERKIT_DATA_DIR": tempfile.mkdtemp()}
    >>> resolve_paper_path("x", env=env)
    Traceback (most recent call last):
    ...
    printerkit.util.PrinterkitError: printerkit does not know how 'x' feeds and turns the paper, and will not guess: run the two-sheet test (`printerkit duplex calibrate --printer NAME`), or name the archetype (`printerkit printers set NAME paper_path ARCHETYPE`)
    >>> _ = save_paper_path("x", ARCHETYPES["rear_feed_inkjet"], source="user_test", env=env)
    >>> resolve_paper_path("x", env=env)[1]
    'user_test'
    """
    facts = facts if facts is not None else (paper_facts(queue) if queue else {})
    calibrated, cal_source = load_paper_path(printer, env=env)
    notes = []
    for name in (stated, registered):
        if name and name not in ARCHETYPES:
            raise PrinterkitError(f"unknown paper path {name!r}; known: {', '.join(ARCHETYPES)}")
    if stated:
        path, source = ARCHETYPES[stated], f"archetype {stated}"
    elif calibrated is not None:
        path, source = calibrated, cal_source or "profile"
    elif registered:
        path, source = ARCHETYPES[registered], f"archetype {registered}"
    else:
        known = facts.get("output_face_up")
        verb = "says" if known and known.get("confidence") == "read" else "suggests"
        said = f" (the print system {verb} output lands face {'up' if known['value'] else 'down'})" if known else ""
        raise PrinterkitError(
            f"printerkit does not know how {printer!r} feeds and turns the paper{said}, and will not guess: run the "
            "two-sheet test (`printerkit duplex calibrate --printer NAME`), or name the archetype "
            "(`printerkit printers set NAME paper_path ARCHETYPE`)"
        )
    if source.startswith("archetype") and calibrated is None:
        notes.append(
            "Typical values for this kind of printer, not tested on it: `printerkit duplex calibrate` checks them."
        )
    face = facts.get("output_face_up")
    if face and face.get("confidence") == "read" and face["value"] != path.output_face_up:
        raise PrinterkitError(
            f"the paper path ({source}) says output lands face {'up' if path.output_face_up else 'down'}, but "
            f"{face['source']} says face {'up' if face['value'] else 'down'}: run `printerkit duplex calibrate`"
            + (
                " (or, if the printer misreports its tray, add `--offline` so it is not asked)"
                if face["source"].startswith("ipp")
                else ""
            )
        )
    return path, source, notes


def finish_text(p: DuplexPlan, n_pages: int) -> str:
    """What the user does with the finished pile, in one or two sentences (quote it as the last step).

    >>> finish_text(plan(ARCHETYPES['rear_feed_inkjet'], Document(10)), 10)
    'Turn the whole pile over once, as one block: page 1 is then on top and every page is in order.'
    >>> finish_text(plan(ARCHETYPES['cassette_laser_face_down'], Document(5)), 5)
    'The pile is in order as it comes out, page 1 on top. Then put the sheet with page 5 (nothing on its back) under the pile, printed side up.'
    >>> finish_text(plan(ARCHETYPES['cassette_laser_face_down'], Document(5), first_pass_reversed=False), 5)
    'First put the sheet with page 5 (nothing on its back) on top of the pile, printed side up, next to the sheet with pages 3 and 4. The pile will not be in reading order: deal the sheets one by one from the top into a new pile, without turning any over; page 1 is then on top (or re-plan without forcing the first-pass order).'
    >>> finish_text(plan(ARCHETYPES['rear_feed_inkjet'], Document(5), first_pass_reversed=True), 5)
    'First put the sheet with page 5 (nothing on its back) under the pile, printed side up, next to the sheet with pages 3 and 4: it already shows its printed side, leave it so when you turn the others over. The pile will not be in reading order: turn each of the other sheets over where it lies, keeping their order; page 1 is then on top (or re-plan without forcing the first-pass order).'
    """
    if not p.collated:
        # #32: what to do, from the pile's shape (simulate.run_plan): face-up output leaves each sheet's back
        # on top, its sheets in order (2 1, 4 3, ...); face-down output leaves the sheets last first (5 6, ...)
        sort = (
            f"turn {'each of the other sheets' if n_pages % 2 else 'each sheet'} over where it lies, keeping their order"
            if p.backs_up
            else "deal the sheets one by one from the top into a new pile, without turning any over"
        )
        text = (
            f"The pile will not be in reading order: {sort}; page 1 is then on top"
            " (or re-plan without forcing the first-pass order)."
        )
        if n_pages % 2:  # first, so the sheet is placed before the pile is sorted (#31 review)
            on_top = "last_sheet_on_top" in p.steps
            text = (
                f"First put the sheet with page {n_pages} (nothing on its back)"
                f" {'on top of' if on_top else 'under'} the pile, printed side up, next to the"
                f" sheet with pages {n_pages - 2} and {n_pages - 1}"
                + ("" if on_top else ": it already shows its printed side, leave it so when you turn the others over")
                + ". "
                + text
            )
        return text
    if p.turn_pile_over:
        text = "Turn the whole pile over once, as one block: page 1 is then on top and every page is in order."
    else:
        text = "The pile is in order as it comes out, page 1 on top."
    if n_pages % 2:
        text += f" Then put the sheet with page {n_pages} (nothing on its back) under the pile, printed side up."
    return text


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
    first_pass_reversed: bool | None = None,
    driver_order: str = "normal",
) -> dict:
    """Write ``<stem>-pass1.pdf`` and ``<stem>-pass2.pdf`` for a manual duplex job, plus the plan.

    The plan fixes the *physical* order of each pass (the order the sheets come out), chosen so the backs land
    right and the finished pile is collated. ``driver_order="reverse"`` (see :func:`driver_output_order`) means the
    queue prints each file last page first, so each file is written reversed and the queue turns it back into
    the physical order. The printer's own default stays as it is. ``first_pass_reversed`` forces the physical
    order of pass 1 (``None``: the collating one).

    A rear-tray inkjet with face-up output on a queue that prints last page first: pass 1 comes out 1, 3, 5...
    (page 9 on top), pass 2 comes out 2, 4, 6..., and the finished pile, turned over once, reads 1 to 10.

    >>> import tempfile, pypdf
    >>> d = tempfile.mkdtemp(); w = pypdf.PdfWriter()
    >>> for _ in range(10): _ = w.add_blank_page(100, 100)
    >>> _ = w.write(d + "/doc.pdf")
    >>> r = pass_files(d + "/doc.pdf", d, paper_path=ARCHETYPES['rear_feed_inkjet'], driver_order="reverse")
    >>> r["files"]["pass1"]["pages"], r["files"]["pass2"]["pages"], r["top_page_when_held"]
    ([9, 7, 5, 3, 1], [10, 8, 6, 4, 2], 9)
    >>> r["physical"], r["plan"]["turn_pile_over"]
    ({'pass1': [1, 3, 5, 7, 9], 'pass2': [2, 4, 6, 8, 10]}, True)
    >>> r = pass_files(d + "/doc.pdf", d, paper_path=ARCHETYPES['rear_feed_inkjet'])
    >>> r["files"]["pass1"]["pages"], r["files"]["pass2"]["pages"], r["top_page_when_held"]
    ([1, 3, 5, 7, 9], [2, 4, 6, 8, 10], 9)
    """
    try:
        from pypdf import PdfReader, PdfWriter
    except ImportError as e:  # pragma: no cover - pypdf is a core dependency
        raise PrinterkitError("pypdf is needed to split the passes: pip install pypdf") from e
    reader = PdfReader(str(pdf))
    n = len(reader.pages)
    driver_reverses = driver_order == "reverse"
    p = plan(paper_path, Document(n, binding=binding), first_pass_reversed=first_pass_reversed)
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
        "physical": {"pass1": physical[0], "pass2": physical[1]},
        "top_page_when_held": top,
        "finish": finish_text(p, n),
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

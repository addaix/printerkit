"""Learn a printer's paper path from a two-sheet test, when it cannot be read from the printer.

What the print system can tell (:func:`printerkit.duplex.paper_facts`): whether the queue prints last page first,
and, on a driverless queue, whether the output lands face up. What it cannot: which side of the sheet gets printed,
which sheet is fed first, which edge leads. Two sheets settle those:

1. :func:`calibration_files` writes ``calibrate-pass1.pdf`` (a big 1 and a big 3) and ``calibrate-pass2.pdf``
   (2 and 4), each page marked TOP, in the order the queue needs so they come out 1, 3 and 2, 4.
2. The user loads two blank sheets; pass 1 is printed (through ``printerkit print``, like any job); the user notes
   which number is on top of the output, picks the two sheets up printed side toward them, text upright, and puts
   them back in the tray the same way round (no flip); pass 2 is printed.
3. The user answers about the sheet with the 1: which number is also on it (2 or 4), on its back or over the 1,
   and whether it reads upside down. :func:`solve` finds the one paper path that produces those answers
   (:func:`printerkit.duplex.simulate.calibration_outcome` for each of the eight), and
   :func:`printerkit.duplex.save_paper_path` remembers it with ``source="user_test"``.

>>> from printerkit.duplex.planner import ARCHETYPES
>>> pp = ARCHETYPES['cassette_laser_face_down']
>>> solve('flat', False, other=2, side='back', upside_down=False) == pp
True
"""

from __future__ import annotations

from itertools import product
from pathlib import Path

from ..util import PrinterkitError
from .planner import PaperPath
from .simulate import calibration_outcome

PASS1, PASS2 = (1, 3), (2, 4)

QUESTIONS = (
    "After pass 1: which number is on the sheet on top of the pile, as it came out (1 or 3)?",
    (
        "After pass 2, take the sheet with the big 1. Which other number is on it (2 or 4)? "
        "Is it on the back of the 1, or printed over it on the same side?"
    ),
    "Turn that sheet over like a book page (or look at the same side): is the other number upside down?",
)


def _pdf(pages: list[int], *, label: str) -> bytes:
    """A small A4 PDF: per page a big number, ``TOP`` and an arrow at the page top, and a footer."""
    w, h = 595, 842
    objs = []

    def add(body: bytes) -> int:
        objs.append(body)
        return len(objs)

    font = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>")
    kids = []
    pages_id = len(objs) + 1 + 2 * len(pages)  # pages object comes after every page and content stream
    for n in pages:
        ops = (
            f"BT /F1 360 Tf {w / 2 - 100:.0f} {h / 2 - 120:.0f} Td ({n}) Tj ET\n"
            f"BT /F1 40 Tf {w / 2 - 50:.0f} {h - 200:.0f} Td (TOP) Tj ET\n"
            f"4 w {w / 2:.0f} {h - 150:.0f} m {w / 2:.0f} {h - 60:.0f} l S\n"
            f"{w / 2 - 25:.0f} {h - 85:.0f} m {w / 2:.0f} {h - 60:.0f} l {w / 2 + 25:.0f} {h - 85:.0f} l S\n"
            f"BT /F1 12 Tf 40 40 Td (printerkit duplex calibration - {label} - page {n}) Tj ET\n"
        ).encode()
        content = add(b"<< /Length %d >>\nstream\n" % len(ops) + ops + b"\nendstream")
        kids.append(
            add(
                b"<< /Type /Page /Parent %d 0 R /MediaBox [0 0 %d %d] /Resources << /Font << /F1 %d 0 R >> >> "
                b"/Contents %d 0 R >>" % (pages_id, w, h, font, content)
            )
        )
    assert len(objs) + 1 == pages_id
    add(b"<< /Type /Pages /Kids [%s] /Count %d >>" % (b" ".join(b"%d 0 R" % k for k in kids), len(kids)))
    catalog = add(b"<< /Type /Catalog /Pages %d 0 R >>" % pages_id)
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for i, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root %d 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, catalog, xref)
    return bytes(out)


def calibration_files(out_dir, *, driver_order: str = "normal") -> dict:
    """Write the two calibration passes. Each file is in the order that makes the sheets come out 1, 3 then 2, 4:
    reversed when the queue prints every job last page first (``driver_order="reverse"``).

    >>> import tempfile, pypdf
    >>> r = calibration_files(tempfile.mkdtemp(), driver_order="reverse")
    >>> r["pass1"]["pages"], r["pass2"]["pages"], len(pypdf.PdfReader(r["pass1"]["path"]).pages)
    ([3, 1], [4, 2], 2)
    """
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    files = {}
    for label, pages in (("pass1", list(PASS1)), ("pass2", list(PASS2))):
        pages = pages[::-1] if driver_order == "reverse" else pages
        path = out_dir / f"calibrate-{label}.pdf"
        path.write_bytes(_pdf(pages, label=label))
        files[label] = {"path": str(path), "pages": pages}
    return files


def solve(tray: str, output_face_up: bool, *, other: int, side: str, upside_down: bool, top: int | None = None):
    """The paper path that gives these answers to the two-sheet test (see :data:`QUESTIONS`).

    ``top`` (optional) checks the queue's page order: the sheets were sent so that 3 comes out last, so 3 is on
    top; a 1 on top means the queue's order was read wrong, and the test says nothing until that is fixed.

    >>> solve('upright', True, other=4, side='same', upside_down=True)
    PaperPath(tray='upright', prints_side_facing_up=True, output_face_up=True, feeds_top_sheet=True, page_top_leads=True)
    """
    if top is not None and top != PASS1[-1]:
        raise PrinterkitError(
            "page 1 came out on top, so the queue's page order is not what printerkit read: set it with "
            "`--driver-order` (normal/reverse) and run the test again"
        )
    if side not in ("back", "same") or other not in PASS2:
        raise PrinterkitError("answers: other is 2 or 4; side is 'back' or 'same'")
    want = {"other": other, "side": side, "upside_down": bool(upside_down)}
    found = []
    for a, c, lead in product((True, False), repeat=3):
        pp = PaperPath(
            tray, prints_side_facing_up=a, output_face_up=output_face_up, feeds_top_sheet=c, page_top_leads=lead
        )
        o = calibration_outcome(pp)
        if all(o[k] == v for k, v in want.items()):
            found.append(pp)
    if len(found) != 1:  # the eight outcomes are distinct (tests pin it), so this means a wrong tray or output face
        raise PrinterkitError(
            f"no single paper path gives these answers ({len(found)} do): check the tray kind and the output face"
        )
    return found[0]

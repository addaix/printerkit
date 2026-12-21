"""Manual duplex on paper, simulated sheet by sheet: the tray, the printer, the output pile and the user's hands.

This is the check on the planner, built without its reversal counting: it moves real (modelled) sheets through
a printer described by a :class:`~.planner.PaperPath` and reports what comes out. A sheet has two sides
(``a``/``b``) and two edges (``p``/``q``); printing a page records which side it went on and which edge its top
is at. From that one can read the finished pile the way a person would.

It also drives the calibration (:mod:`printerkit.duplex.calibrate`): the outcome of the two-sheet test for every
possible paper path, so the user's answers pick out the one their printer has.

>>> from printerkit.duplex.planner import ARCHETYPES, Document, plan
>>> pp = ARCHETYPES['rear_feed_inkjet']
>>> r = run_plan(pp, plan(pp, Document(10)), 10)
>>> r.backs_ok, r.reading
(True, [1, 2, 3, 4, 5, 6, 7, 8, 9, 10])

The plan printerkit made before it checked the finished pile (pass 1 last page first): backs right, pile not.
It comes out each sheet its back first (2 1, 4 3, ...); turned over once, its sheets are last first:

>>> r = run_plan(pp, plan(pp, Document(10), first_pass_reversed=True), 10)
>>> r.backs_ok, r.reading[:4]
(True, [9, 10, 7, 8])
"""

from __future__ import annotations

from dataclasses import dataclass, field

_OTHER = {"a": "b", "b": "a", "p": "q", "q": "p"}


def other(x: str) -> str:
    return _OTHER[x]


@dataclass
class Sheet:
    """One sheet. ``faces``: side -> list of ``(page, edge the page's top is at)`` (more than one = overprint)."""

    faces: dict = field(default_factory=lambda: {"a": [], "b": []})

    def front_side(self) -> str | None:
        for side, prints in self.faces.items():
            if any(pg % 2 == 1 for pg, _ in prints):
                return side
        return None

    @property
    def front(self):
        side = self.front_side()
        return self.faces[side][0] if side else None


@dataclass
class Outcome:
    reading: list  # pages, read from the top of the finished pile (top side, then the side under it, next sheet...)
    backs_ok: bool  # every even page on the back of its odd page, the right way up for the binding
    problems: list


# Stacks are lists, index 0 = the top (or front-most) sheet.
# Tray entry: (sheet, side facing up / toward the user, leading edge).
# Output pile entry: (sheet, side facing up).
# Held entry: (sheet, side toward the user, edge pointing up).


def run_pass(printer, tray: list, pages: list) -> tuple[list, list]:
    """Feed one sheet per page; returns (output pile, what is left in the tray)."""
    tray, pile = list(tray), []
    for page in pages:
        if not tray:
            raise ValueError(f"the tray ran out before page {page}")
        sheet, up, lead = tray.pop(0) if printer.feeds_top_sheet else tray.pop()
        side = up if printer.prints_side_facing_up else other(up)
        top_edge = lead if printer.page_top_leads else other(lead)
        sheet.faces[side].append((page, top_edge))
        pile.insert(0, (sheet, side if printer.output_face_up else other(side)))
    return pile, tray


def turn_over(pile: list) -> list:
    """Turn a whole pile over: the order reverses and every sheet shows its other side."""
    return [(s, other(up)) for s, up in reversed(pile)]


def hold_readable(pile: list, printer) -> list:
    """Pick up pass 1's output, printed side toward you, text upright (turning a face-down pile over first)."""
    if not printer.output_face_up:
        pile = turn_over(pile)
    held = []
    for sheet, up in pile:
        side = sheet.front_side()
        if side is None or side != up:
            raise ValueError("a sheet of pass 1 does not show its printed side")
        held.append((sheet, side, sheet.front[1]))
    return held


def apply_move(held: list, move: str) -> list:
    """One of the four moves applied to the held stack (a flip turns the stack over, so reverses it)."""
    if move == "keep":
        return list(held)
    if move == "spin_180":
        return [(s, side, other(e)) for s, side, e in held]
    if move == "book_flip":
        return [(s, other(side), e) for s, side, e in reversed(held)]
    if move == "calendar_flip":
        return [(s, other(side), other(e)) for s, side, e in reversed(held)]
    raise ValueError(move)


def load(held: list, tray_kind: str) -> list:
    """Put the held stack in the tray. Upright: the side toward you stays toward you, the bottom edge goes in.
    Flat: tip it away onto the tray, so the side toward you faces up and its top edge points into the printer."""
    if tray_kind == "upright":
        return [(s, side, other(e)) for s, side, e in held]
    return [(s, side, e) for s, side, e in held]


def read_pile(pile: list) -> list:
    """Pages in the order a reader meets them: the top sheet's upper side, its lower side, then the next sheet."""
    out = []
    for sheet, up in pile:
        for side in (up, other(up)):
            out += [pg for pg, _ in sheet.faces[side]]
    return out


def _blank_tray(n: int) -> list:
    return [(Sheet(), "a", "p") for _ in range(n)]


def run_plan(printer, p, n_pages: int, *, binding: str = "long") -> Outcome:
    """Carry out a :class:`~.planner.DuplexPlan` on paper and report the finished pile."""
    problems = []
    n_sheets = (n_pages + 1) // 2
    fronts = list(range(1, n_pages + 1, 2))
    backs = list(range(2, n_pages + 1, 2))
    if p.first_pass_order == "reverse":
        fronts.reverse()
    if p.second_pass_order == "reverse":
        backs.reverse()
    out1, rest = run_pass(printer, _blank_tray(n_sheets), fronts)
    assert not rest
    held = hold_readable(out1, printer)
    aside = None
    if "set_aside_last_sheet_before" in p.steps:
        i = next(i for i, (s, _, _) in enumerate(held) if s.front[0] == n_pages)
        if i not in (0, len(held) - 1):
            problems.append("the sheet to set aside is in the middle of the stack")
        aside = held.pop(i)[0]
    held = apply_move(held, p.move)
    out2, rest = run_pass(printer, load(held, printer.tray), backs)
    if "remove_leftover_after" in p.steps:
        if len(rest) != 1:
            problems.append(f"{len(rest)} sheets left in the tray, expected the one leftover")
        aside = rest[0][0] if rest else None
    elif rest:
        problems.append(f"{len(rest)} sheets left in the tray")
    pile = out2
    if "turn_pile_over" in p.steps:
        pile = turn_over(pile)
    if "last_sheet_at_bottom" in p.steps and aside is not None:
        pile = pile + [(aside, aside.front_side())]
    elif "last_sheet_on_top" in p.steps and aside is not None:
        pile = [(aside, aside.front_side())] + pile
    elif aside is not None:
        problems.append("the leftover sheet is never put back")

    backs_ok = True
    for sheet in [s for s, _ in out1]:
        f_side = sheet.front_side()
        b = sheet.faces[other(f_side)]
        if len(sheet.faces[f_side]) != 1:
            backs_ok = False
            problems.append(f"overprint on page {sheet.front[0]}")
            continue
        page, top = sheet.front
        want = [] if page == n_pages else [(page + 1, top if binding == "long" else other(top))]
        if b != want:
            backs_ok = False
            problems.append(f"page {page}: back has {b}, expected {want}")
    return Outcome(reading=read_pile(pile), backs_ok=backs_ok, problems=problems)


# ------------------------------------------------------------------ calibration test


def calibration_outcome(printer) -> dict:
    """What the user sees after the two-sheet calibration test on this printer.

    Pass 1 prints big "1" and "3" (normal physical order) on two blank sheets. The user holds the output readable,
    does not flip it, and loads it back. Pass 2 prints "2" and "4" (normal physical order). Answers:

    - ``top``: the number on the sheet on top of the pile after pass 1, as it came out;
    - ``other``: the pass-2 number on the sheet that carries the 1 (2 or 4);
    - ``side``: ``back`` if it is on the other side of the 1, ``same`` if printed over it;
    - ``upside_down``: on the back, turned over like a book page, the number reads upside down; on the same side,
      it is upside down relative to the 1.

    >>> from printerkit.duplex.planner import ARCHETYPES
    >>> calibration_outcome(ARCHETYPES['rear_feed_inkjet'])
    {'top': 3, 'other': 4, 'side': 'same', 'upside_down': True}
    """
    out1, _ = run_pass(printer, _blank_tray(2), [1, 3])
    top = out1[0][0].front[0]
    held = hold_readable(out1, printer)
    out2, _ = run_pass(printer, load(apply_move(held, "keep"), printer.tray), [2, 4])
    sheet1 = next(s for s, _ in out2 if s.front[0] == 1)
    f_side = sheet1.front_side()
    one_edge = sheet1.front[1]
    if len(sheet1.faces[f_side]) > 1:
        page, edge = sheet1.faces[f_side][1]
        side = "same"
    else:
        page, edge = sheet1.faces[other(f_side)][0]
        side = "back"
    return {"top": top, "other": page, "side": side, "upside_down": edge != one_edge}

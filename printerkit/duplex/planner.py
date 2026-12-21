"""Plan a manual duplex (hand duplexing) job for a simplex printer.

A pure, dependency-free planner. Give it the printer's paper-path properties and
the document's properties; it returns the move the user must make between the two
passes, the order of the second pass, how to handle an odd page count, and the
ordered list of step ids (each step id has an illustration in ``images/steps``).

The model (see ``manual-duplex-reference.md`` for the full explanation):

* Every reload is one of 8 = 2 (face) x 2 (edge) x 2 (order) choices.
* Face x edge are the 4 poses of a sheet: the Klein four-group
  {keep, book flip, calendar flip, spin 180}.
* We normalise the printed stack to a *reading pose* (printed side toward the
  user, text upright), then apply exactly one of the 4 moves, then load.
* The plan also makes the *finished* pile collated: in reading order once picked
  up, after at most one whole-pile turn. That fixes the physical order of pass 2
  (normal for face-up output, reverse for face-down: see :func:`collating_first_pass`),
  and so the physical order of pass 1, which is the free choice.

>>> g3020 = PaperPath(tray='upright', prints_side_facing_up=True, output_face_up=True)
>>> p = plan(g3020, Document(n_pages=5))
>>> p.move, p.first_pass_order, p.second_pass_order, p.odd_page_handling, p.turn_pile_over
('calendar_flip', 'normal', 'normal', 'set_aside_last_sheet_before', True)
>>> p.steps  # doctest: +NORMALIZE_WHITESPACE
('print_odd_normal', 'hold_readable', 'set_aside_last_sheet_before', 'move_calendar_flip',
 'load_upright_tray', 'print_even_normal', 'check_result', 'turn_pile_over',
 'last_sheet_at_bottom')

A typical laser: front cassette (prints the side facing down), face-down output.
The pile comes out collated with both passes printed last page first:

>>> laser = PaperPath(tray='flat', prints_side_facing_up=False, output_face_up=False)
>>> p = plan(laser, Document(n_pages=4))
>>> p.move, p.first_pass_order, p.second_pass_order, p.odd_page_handling, p.turn_pile_over
('keep', 'reverse', 'reverse', None, False)

Forcing the first-pass order still gives backs on the right sheets, but the plan says
the finished pile will not be collated:

>>> p = plan(laser, Document(n_pages=4), first_pass_reversed=False)
>>> p.second_pass_order, p.collated
('normal', False)

A front-cassette inkjet with face-up output reverses the first pass (Epson's front-feed
recipe), so that the second runs in normal order:

>>> inkjet_u = PaperPath(tray='flat', prints_side_facing_up=False, output_face_up=True)
>>> plan(inkjet_u, Document(7)).first_pass_order, plan(inkjet_u, Document(7)).second_pass_order
('reverse', 'normal')
>>> plan(inkjet_u, Document(7), first_pass_reversed=False).odd_page_handling
'set_aside_last_sheet_before'

Short-edge binding swaps book flip <-> calendar flip (and keep <-> spin):

>>> plan(g3020, Document(4, binding='short')).move
'book_flip'
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

Tray = Literal["upright", "flat"]
Binding = Literal["long", "short"]
Move = Literal["keep", "book_flip", "calendar_flip", "spin_180"]
Order = Literal["normal", "reverse"]

# (needs face swap, needs top-down) -> move, from the reading pose
_MOVES = {
    (False, False): "keep",
    (False, True): "spin_180",
    (True, False): "book_flip",
    (True, True): "calendar_flip",
}

# Klein four-group composition table: _COMPOSE[a][b] = "do a, then b"
_COMPOSE = {
    "keep": {"keep": "keep", "book_flip": "book_flip", "calendar_flip": "calendar_flip", "spin_180": "spin_180"},
    "book_flip": {"keep": "book_flip", "book_flip": "keep", "calendar_flip": "spin_180", "spin_180": "calendar_flip"},
    "calendar_flip": {
        "keep": "calendar_flip",
        "book_flip": "spin_180",
        "calendar_flip": "keep",
        "spin_180": "book_flip",
    },
    "spin_180": {"keep": "spin_180", "book_flip": "calendar_flip", "calendar_flip": "book_flip", "spin_180": "keep"},
}

#: the pages one sheet holds, a front and a back
PAGES_PER_SHEET = 2


def compose(a: Move, b: Move) -> Move:
    """Compose two sheet moves (Klein four-group V4 = Z2 x Z2).

    >>> compose('book_flip', 'calendar_flip')
    'spin_180'
    >>> all(compose(m, m) == 'keep' for m in _COMPOSE)
    True
    """
    return _COMPOSE[a][b]


@dataclass(frozen=True)
class PaperPath:
    """The properties of a simplex printer's paper path that matter for duplexing.

    tray:
        'upright' -- sheets stand in a (rear) tray; the user slides the stack
        down into a slot. 'flat' -- sheets lie in a cassette, flat tray or
        manual feed slot; the user lays the stack down, tipping it away from
        themselves so its top edge points into the printer.
    prints_side_facing_up:
        Property A. True if the printer prints the side facing up in the tray
        (for an upright tray: the side facing the user). Manuals say
        "load with the print side facing up".
    output_face_up:
        Property B. True if sheets land printed side up.
    feeds_top_sheet:
        Property C. True (almost always) if the top / front-most sheet is fed first.
    page_top_leads:
        True (almost always) if the page's top edge enters the printer first.
    """

    tray: Tray
    prints_side_facing_up: bool
    output_face_up: bool
    feeds_top_sheet: bool = True
    page_top_leads: bool = True


@dataclass(frozen=True)
class Document:
    n_pages: int
    binding: Binding = "long"


@dataclass(frozen=True)
class DuplexPlan:
    """The procedure. Orders are *physical*: the order the sheets come out of the printer.

    ``collated``: the finished pile is in reading order (after ``turn_pile_over``, if set).
    ``turn_pile_over``: face-up output leaves the last sheet on top, its back up; turning the whole pile over
    once puts page 1 on top. Not collated, face-up output leaves each sheet's back on top (2 1, 4 3, ...): turned
    over once it is a face-down pile's, its sheets last first (5 6, 3 4, 1 2), sorted the same way (#32).
    """

    move: Move
    first_pass_order: Order
    second_pass_order: Order
    odd_page_handling: str | None
    steps: tuple[str, ...]
    reversal_count: int = field(default=0)
    notes: tuple[str, ...] = ()
    collated: bool = True
    turn_pile_over: bool = False


def collated_second_pass(printer: PaperPath) -> Order:
    """The physical order of pass 2 that leaves the finished pile collated.

    Pass 2 prints the backs, and every sheet lands on top of the output pile. Face-up output: the backs face up, so
    sheet 1 must be printed first (bottom of the pile); turning the pile over then reads 1, 2, 3...
    Face-down output: the fronts face up, so sheet 1 must be printed last (top of the pile), and the pile reads
    1, 2, 3... as it is.

    >>> collated_second_pass(ARCHETYPES['rear_feed_inkjet']), collated_second_pass(ARCHETYPES['cassette_laser_face_down'])
    ('normal', 'reverse')
    """
    return "normal" if printer.output_face_up else "reverse"


def collating_first_pass(printer: PaperPath) -> bool:
    """Whether pass 1 must be printed last page first for the finished pile to be collated.

    Reversing pass 1 flips the parity of the reversal count, so exactly one first-pass order gives the second-pass
    order :func:`collated_second_pass` asks for.

    >>> {k: collating_first_pass(v) for k, v in ARCHETYPES.items()}  # doctest: +NORMALIZE_WHITESPACE
    {'rear_feed_inkjet': False, 'cassette_laser_face_down': True, 'cassette_inkjet_face_up': True,
     'manual_slot_laser_face_down': False}
    """
    want = collated_second_pass(printer)
    return plan(printer, Document(2), first_pass_reversed=False).second_pass_order != want


def plan(printer: PaperPath, doc: Document, *, first_pass_reversed: bool | None = None) -> DuplexPlan:
    """Compute the manual duplex procedure. See module docstring for examples.

    ``first_pass_reversed``: the physical order of pass 1. ``None`` (default) chooses the one that leaves the
    finished pile collated (:func:`collating_first_pass`); ``True``/``False`` force it (the backs still land
    right, and ``collated`` says whether the pile reads in order).
    """
    if doc.n_pages < 2:
        raise ValueError("Manual duplex needs at least 2 pages.")
    if first_pass_reversed is None:
        first_pass_reversed = collating_first_pass(printer)

    # --- Move (face x edge), from the reading pose ------------------------
    # Reading pose: printed side toward the user, text upright.
    # The side toward the user ends up facing up in the tray (upright tray: as
    # is; flat tray: after tipping the stack away). The blank side must face up
    # iff the printer prints the side facing up.
    face_swap = printer.prints_side_facing_up
    # Which edge must lead: the front page's top edge, for long-edge binding on
    # a printer that feeds the page top first. Each 'no' flips the answer.
    front_top_leads = printer.page_top_leads == (doc.binding == "long")
    # Leading edge as held: upright tray -> bottom edge; flat tray -> top edge.
    top_down = (printer.tray == "upright") == front_top_leads
    move: Move = _MOVES[(face_swap, top_down)]

    # --- Order: count reversals --------------------------------------------
    # The last sheet printed lands on top of the output pile (1 reversal).
    reversals = 1
    if first_pass_reversed:
        reversals += 1
    # Bringing a face-down pile to the reading pose turns it over.
    if not printer.output_face_up:
        reversals += 1
    # A book or calendar flip turns the stack over; keep/spin do not.
    if face_swap:
        reversals += 1
    # Feeding from the bottom of the stack reverses once more.
    if not printer.feeds_top_sheet:
        reversals += 1
    second: Order = "normal" if reversals % 2 == 0 else "reverse"

    # --- Parity ---------------------------------------------------------------
    # The last sheet has nothing on its back: it is set aside before the reload, whatever
    # the order. A reverse pass 2 would feed it first and shift every back by one; a normal
    # one feeds it last, so setting it aside changes nothing for the others and leaves no
    # sheet in the tray for the next job to print on. (``remove_leftover_after``, taking it
    # out of the tray after pass 2, is no longer planned; its picture stays for old plans.)
    odd = doc.n_pages % 2 == 1
    odd_handling = "set_aside_last_sheet_before" if odd else None

    first: Order = "reverse" if first_pass_reversed else "normal"
    steps = [f"print_odd_{first}", "hold_readable"]
    if odd_handling == "set_aside_last_sheet_before":
        steps.append("set_aside_last_sheet_before")
    steps += [f"move_{move}", f"load_{printer.tray}_tray", f"print_even_{second}"]
    steps.append("check_result")
    in_order = second == collated_second_pass(printer)
    # one sheet reads in order whichever order it was printed in: no note, no sorting (#34)
    collated = in_order or doc.n_pages <= PAGES_PER_SHEET
    # face-up output is turned over whether or not it is collated: one that is not then has its sheets last
    # first, fronts up, as a face-down pile's, and is sorted by dealing it into a new pile (#32 review: turning
    # each sheet over cannot be done inside a pile, and turns a lone sheet another way than the rest)
    turn = printer.output_face_up
    if turn:
        steps.append("turn_pile_over")
    if odd:
        # where the sheet with the last page goes back: next to the sheet with page N-1. A
        # collated pile ends with that sheet: under the pile. One that is not collated has
        # its sheets last first (5 6, 3 4, 1 2), face-up output once turned over: on top
        # (#28, #32).
        at_bottom = in_order
        steps.append("last_sheet_at_bottom" if at_bottom else "last_sheet_on_top")

    notes = []
    if not collated:
        notes.append(
            "The backs land right, but the finished pile will not be in reading order: "
            f"print pass 1 in {'normal' if first_pass_reversed else 'reverse'} order for a collated pile."
        )
    if doc.binding == "short":
        notes.append("Short-edge binding: the back is printed head-to-tail (notepad style).")
    if not printer.page_top_leads:
        notes.append("This printer feeds the page bottom first; verify with the corner-mark test.")

    return DuplexPlan(
        move=move,
        first_pass_order=first,
        second_pass_order=second,
        odd_page_handling=odd_handling,
        steps=tuple(steps),
        reversal_count=reversals,
        notes=tuple(notes),
        collated=collated,
        turn_pile_over=turn,
    )


# Ready-made archetypes (typical values; always confirm with the corner-mark test)
ARCHETYPES = {
    "rear_feed_inkjet": PaperPath("upright", prints_side_facing_up=True, output_face_up=True),
    "cassette_laser_face_down": PaperPath("flat", prints_side_facing_up=False, output_face_up=False),
    "cassette_inkjet_face_up": PaperPath("flat", prints_side_facing_up=False, output_face_up=True),
    "manual_slot_laser_face_down": PaperPath("flat", prints_side_facing_up=True, output_face_up=False),
}


if __name__ == "__main__":
    import doctest

    print(doctest.testmod())
    for name, pp in ARCHETYPES.items():
        p = plan(pp, Document(5))
        print(
            f"{name:30s} move={p.move:14s} 1st={p.first_pass_order:8s} 2nd={p.second_pass_order:8s} "
            f"odd={p.odd_page_handling} turn_pile_over={p.turn_pile_over}"
        )

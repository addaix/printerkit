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

>>> g3020 = PaperPath(tray='upright', prints_side_facing_up=True, output_face_up=True)
>>> p = plan(g3020, Document(n_pages=5))
>>> p.move, p.second_pass_order, p.odd_page_handling
('calendar_flip', 'normal', 'remove_leftover_after')
>>> p.steps  # doctest: +NORMALIZE_WHITESPACE
('print_odd_normal', 'hold_readable', 'move_calendar_flip', 'load_upright_tray',
 'print_even_normal', 'remove_leftover_after', 'check_result')

A typical laser: front cassette (prints the side facing down), face-down output:

>>> laser = PaperPath(tray='flat', prints_side_facing_up=False, output_face_up=False)
>>> p = plan(laser, Document(n_pages=4))
>>> p.move, p.second_pass_order, p.odd_page_handling
('keep', 'normal', None)

A front-cassette inkjet with face-up output needs the second pass reversed,
unless the first pass is reversed instead (Epson's front-feed recipe):

>>> inkjet_u = PaperPath(tray='flat', prints_side_facing_up=False, output_face_up=True)
>>> plan(inkjet_u, Document(7)).second_pass_order
'reverse'
>>> plan(inkjet_u, Document(7)).odd_page_handling
'set_aside_last_sheet_before'
>>> plan(inkjet_u, Document(7), first_pass_reversed=True).second_pass_order
'normal'

Short-edge binding swaps book flip <-> calendar flip (and keep <-> spin):

>>> plan(g3020, Document(4, binding='short')).move
'book_flip'
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

Tray = Literal['upright', 'flat']
Binding = Literal['long', 'short']
Move = Literal['keep', 'book_flip', 'calendar_flip', 'spin_180']
Order = Literal['normal', 'reverse']

# (needs face swap, needs top-down) -> move, from the reading pose
_MOVES = {
    (False, False): 'keep',
    (False, True): 'spin_180',
    (True, False): 'book_flip',
    (True, True): 'calendar_flip',
}

# Klein four-group composition table: _COMPOSE[a][b] = "do a, then b"
_COMPOSE = {
    'keep': {'keep': 'keep', 'book_flip': 'book_flip',
             'calendar_flip': 'calendar_flip', 'spin_180': 'spin_180'},
    'book_flip': {'keep': 'book_flip', 'book_flip': 'keep',
                  'calendar_flip': 'spin_180', 'spin_180': 'calendar_flip'},
    'calendar_flip': {'keep': 'calendar_flip', 'book_flip': 'spin_180',
                      'calendar_flip': 'keep', 'spin_180': 'book_flip'},
    'spin_180': {'keep': 'spin_180', 'book_flip': 'calendar_flip',
                 'calendar_flip': 'book_flip', 'spin_180': 'keep'},
}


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
    binding: Binding = 'long'


@dataclass(frozen=True)
class DuplexPlan:
    move: Move
    first_pass_order: Order
    second_pass_order: Order
    odd_page_handling: str | None
    steps: tuple[str, ...]
    reversal_count: int = field(default=0)
    notes: tuple[str, ...] = ()


def plan(
    printer: PaperPath, doc: Document, *, first_pass_reversed: bool = False
) -> DuplexPlan:
    """Compute the manual duplex procedure. See module docstring for examples."""
    if doc.n_pages < 2:
        raise ValueError('Manual duplex needs at least 2 pages.')

    # --- Move (face x edge), from the reading pose ------------------------
    # Reading pose: printed side toward the user, text upright.
    # The side toward the user ends up facing up in the tray (upright tray: as
    # is; flat tray: after tipping the stack away). The blank side must face up
    # iff the printer prints the side facing up.
    face_swap = printer.prints_side_facing_up
    # Which edge must lead: the front page's top edge, for long-edge binding on
    # a printer that feeds the page top first. Each 'no' flips the answer.
    front_top_leads = printer.page_top_leads == (doc.binding == 'long')
    # Leading edge as held: upright tray -> bottom edge; flat tray -> top edge.
    top_down = (printer.tray == 'upright') == front_top_leads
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
    second: Order = 'normal' if reversals % 2 == 0 else 'reverse'

    # --- Parity ---------------------------------------------------------------
    odd = doc.n_pages % 2 == 1
    if not odd:
        odd_handling = None
    elif second == 'normal':
        odd_handling = 'remove_leftover_after'
    else:
        odd_handling = 'set_aside_last_sheet_before'

    first: Order = 'reverse' if first_pass_reversed else 'normal'
    steps = [f'print_odd_{first}', 'hold_readable']
    if odd_handling == 'set_aside_last_sheet_before':
        steps.append('set_aside_last_sheet_before')
    steps += [f'move_{move}', f'load_{printer.tray}_tray', f'print_even_{second}']
    if odd_handling == 'remove_leftover_after':
        steps.append('remove_leftover_after')
    steps.append('check_result')

    notes = []
    if doc.binding == 'short':
        notes.append('Short-edge binding: the back is printed head-to-tail (notepad style).')
    if not printer.page_top_leads:
        notes.append('This printer feeds the page bottom first; verify with the corner-mark test.')

    return DuplexPlan(
        move=move,
        first_pass_order=first,
        second_pass_order=second,
        odd_page_handling=odd_handling,
        steps=tuple(steps),
        reversal_count=reversals,
        notes=tuple(notes),
    )


# Ready-made archetypes (typical values; always confirm with the corner-mark test)
ARCHETYPES = {
    'rear_feed_inkjet': PaperPath('upright', prints_side_facing_up=True, output_face_up=True),
    'cassette_laser_face_down': PaperPath('flat', prints_side_facing_up=False, output_face_up=False),
    'cassette_inkjet_face_up': PaperPath('flat', prints_side_facing_up=False, output_face_up=True),
    'manual_slot_laser_face_down': PaperPath('flat', prints_side_facing_up=True, output_face_up=False),
}


if __name__ == '__main__':
    import doctest

    print(doctest.testmod())
    for name, pp in ARCHETYPES.items():
        p = plan(pp, Document(5))
        print(f'{name:30s} move={p.move:14s} 2nd={p.second_pass_order:8s} odd={p.odd_page_handling}')

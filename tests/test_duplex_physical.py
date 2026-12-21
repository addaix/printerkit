"""Manual duplex, end to end on (modelled) paper: the backs land right AND the finished pile reads 1..N.

The planner counts reversals; :mod:`printerkit.duplex.simulate` instead moves sheets through the tray, the printer,
the output pile and the user's hands. These tests run every plan through that model, for every paper path (the
archetypes and all 32 combinations of tray, print side, output face, feed order and leading edge), both queue
page orders, odd and even page counts and both bindings, and also feed the *files* :func:`pass_files` writes
through a queue that reverses every job.
"""

from itertools import product

import pypdf
import pytest

from printerkit.duplex import ARCHETYPES, Document, PaperPath, finish_text, pass_files, plan
from printerkit.duplex.calibrate import calibration_files, solve
from printerkit.duplex.simulate import calibration_outcome, run_plan

ALL_PATHS = [PaperPath(t, a, b, c, lead) for t, a, b, c, lead in product(("upright", "flat"), *[(True, False)] * 4)]
PAGE_COUNTS = [2, 3, 4, 5, 6, 7, 10, 11]


def _check(pp, n, binding, p):
    r = run_plan(pp, p, n, binding=binding)
    assert r.backs_ok, r.problems
    assert not r.problems, r.problems
    assert r.reading == list(range(1, n + 1)), (pp, n, binding, p.steps, r.reading)


@pytest.mark.parametrize("name", list(ARCHETYPES))
@pytest.mark.parametrize("n", PAGE_COUNTS)
@pytest.mark.parametrize("binding", ["long", "short"])
def test_archetype_plans_collate(name, n, binding):
    pp = ARCHETYPES[name]
    p = plan(pp, Document(n, binding=binding))
    assert p.collated
    assert p.turn_pile_over == pp.output_face_up
    assert ("turn_pile_over" in p.steps) == pp.output_face_up
    assert ("last_sheet_at_bottom" in p.steps) == (n % 2 == 1)
    _check(pp, n, binding, p)


@pytest.mark.parametrize("pp", ALL_PATHS, ids=str)
def test_every_paper_path_collates(pp):
    for n, binding in product(PAGE_COUNTS, ("long", "short")):
        _check(pp, n, binding, plan(pp, Document(n, binding=binding)))


def _blank_pdf(path, n):
    w = pypdf.PdfWriter()
    for _ in range(n):
        w.add_blank_page(100, 100)
    with open(path, "wb") as f:
        w.write(f)
    return path


@pytest.mark.parametrize("name", list(ARCHETYPES))
@pytest.mark.parametrize("driver_order", ["normal", "reverse"])
@pytest.mark.parametrize("n", [5, 6])
def test_pass_files_through_the_queue_collate(name, driver_order, n, tmp_path):
    """What the queue prints (the file, reversed if the queue reverses every job) is the plan's physical order."""
    pp = ARCHETYPES[name]
    r = pass_files(_blank_pdf(tmp_path / "doc.pdf", n), tmp_path, paper_path=pp, driver_order=driver_order)
    for label in ("pass1", "pass2"):
        sent = r["files"][label]["pages"]
        printed = sent[::-1] if driver_order == "reverse" else sent
        assert printed == r["physical"][label]
    p = plan(pp, Document(n))
    _check(pp, n, "long", p)
    assert r["plan"]["first_pass_order"] == p.first_pass_order


def test_rear_inkjet_on_a_reversing_queue(tmp_path):
    """The case that came out uncollated: rear tray, face-up output, a queue that prints last page first."""
    pp = ARCHETYPES["rear_feed_inkjet"]
    r = pass_files(_blank_pdf(tmp_path / "doc.pdf", 10), tmp_path, paper_path=pp, driver_order="reverse")
    assert r["files"]["pass1"]["pages"] == [9, 7, 5, 3, 1]
    assert r["files"]["pass2"]["pages"] == [10, 8, 6, 4, 2]
    assert r["physical"] == {"pass1": [1, 3, 5, 7, 9], "pass2": [2, 4, 6, 8, 10]}
    assert r["top_page_when_held"] == 9
    assert r["plan"]["move"] == "calendar_flip" and r["plan"]["turn_pile_over"]
    assert "Turn the whole pile over" in r["finish"]


def test_the_old_choice_was_uncollated():
    """Pass 1 printed last page first on this printer: backs right, but every sheet shows its back first."""
    pp = ARCHETYPES["rear_feed_inkjet"]
    p = plan(pp, Document(10), first_pass_reversed=True)
    r = run_plan(pp, p, 10)
    assert r.backs_ok and not p.collated
    assert r.reading[:4] == [9, 10, 7, 8]  # once turned over (#32): it was 2 1 4 3, each sheet its back first
    assert "not be in reading order" in finish_text(p, 10)


@pytest.mark.parametrize("pp", ALL_PATHS, ids=str)
@pytest.mark.parametrize("forced", [True, False])
def test_forced_first_pass_still_gets_the_backs_right(pp, forced):
    for n in (4, 5):
        p = plan(pp, Document(n), first_pass_reversed=forced)
        r = run_plan(pp, p, n)
        assert r.backs_ok, r.problems
        assert p.collated == (r.reading == list(range(1, n + 1)))


@pytest.mark.parametrize("pp", ALL_PATHS, ids=str)
@pytest.mark.parametrize("binding", ["long", "short"])
def test_a_pile_that_is_not_collated_gets_its_last_sheet_back_next_to_the_one_before(pp, binding):
    """#28: with pass 1's order forced against collation, an odd count's set-aside sheet was
    never put back. It goes next to the sheet with page N-1: on top of a pile whose sheets come
    last first (5 6, 3 4, 1 2), face-down output or face-up output once turned over (#32)."""
    forced = plan(pp, Document(2)).first_pass_order == "normal"  # the order that breaks collation
    for n in (3, 5, 7, 11):
        p = plan(pp, Document(n, binding=binding), first_pass_reversed=forced)
        assert not p.collated
        r = run_plan(pp, p, n, binding=binding)
        assert r.backs_ok and not r.problems, (n, r.problems)
        assert sorted(r.reading) == list(range(1, n + 1))
        # last sheets first: n | n-2 n-1 ... (face-up output once turned over, #32)
        assert r.reading[:3] == [n, n - 2, n - 1], r.reading
        assert "last_sheet_on_top" in p.steps and "on top of the pile" in finish_text(p, n)
        # placed before the pile is sorted, or it lands on top of page 1 (#31 review)
        put = f"put the sheet with page {n} "
        first = "Turn the whole pile over once, as one block. Then " if pp.output_face_up else "First "
        assert finish_text(p, n).startswith(first + put)


# ------------------------------------------------------------------ calibration


@pytest.mark.parametrize("tray", ["upright", "flat"])
@pytest.mark.parametrize("face_up", [True, False])
def test_calibration_tells_every_paper_path_apart(tray, face_up):
    seen = {}
    for pp in ALL_PATHS:
        if pp.tray != tray or pp.output_face_up != face_up:
            continue
        o = calibration_outcome(pp)
        assert o["top"] == 3
        key = (o["other"], o["side"], o["upside_down"])
        assert key not in seen, (pp, seen[key])
        seen[key] = pp
        assert solve(tray, face_up, other=o["other"], side=o["side"], upside_down=o["upside_down"], top=3) == pp
    assert len(seen) == 8


def test_calibration_refuses_a_misread_queue_order():
    from printerkit.util import PrinterkitError

    with pytest.raises(PrinterkitError, match="page order"):
        solve("upright", True, other=4, side="same", upside_down=True, top=1)


def test_calibration_files_are_two_pages_each(tmp_path):
    r = calibration_files(tmp_path, driver_order="normal")
    for label, pages in (("pass1", [1, 3]), ("pass2", [2, 4])):
        assert r[label]["pages"] == pages
        assert len(pypdf.PdfReader(r[label]["path"]).pages) == 2


@pytest.mark.parametrize("pp", ALL_PATHS, ids=str)
def test_an_odd_last_sheet_is_set_aside_before_the_reload_never_left_in_the_tray(pp):
    """#22: a sheet taken out of the tray after pass 2 can be forgotten there, and the next job then prints on its
    blank back. Setting it aside before the reload gives the same pile, whatever the order of pass 2."""
    for n, binding in product([3, 5, 11], ("long", "short")):
        p = plan(pp, Document(n, binding=binding))
        assert p.odd_page_handling == "set_aside_last_sheet_before"
        assert "remove_leftover_after" not in p.steps
        assert p.steps.index("set_aside_last_sheet_before") < p.steps.index(f"load_{pp.tray}_tray")
        _check(pp, n, binding, p)  # also: no sheet left in the tray, the set-aside one at an end of the stack


@pytest.mark.parametrize("n", range(3, 10))  # one sheet is collated (#34): its own test below
@pytest.mark.parametrize("binding", ["long", "short"])
def test_what_the_finish_says_to_do_sorts_a_pile_that_is_not_collated(n, binding):
    """#32: "put the sheets in order by hand" said nothing of how. Now: the pile, turned over as one block for
    face-up output and with the sheet with the last page put on top, is dealt one by one into a new pile. Done
    to the simulated pile it reads 1 to n. No sheet is turned on its own (#32 review: turned one by one, a
    lone page came out upside down with short-edge binding). Which way up each sheet lies in the pile is not
    simulated (``read_pile`` reads pages, not edges), so that part rests on the steps, not on this test (#34)."""
    seen = 0
    for (name, pp), forced in product(ARCHETYPES.items(), (True, False)):
        p = plan(pp, Document(n, binding=binding), first_pass_reversed=forced)
        if p.collated:
            continue
        seen += 1
        text = finish_text(p, n)
        r = run_plan(pp, p, n, binding=binding)
        assert r.backs_ok and not r.problems, (name, r.problems)
        sheets = []  # the pages of each sheet, top side first, from the top of the pile
        for page in r.reading:
            if sheets and (sheets[-1][0] + 1) // 2 == (page + 1) // 2:
                sheets[-1].append(page)
            else:
                sheets.append([page])
        assert "deal the sheets one by one from the top into a new pile, without turning any over" in text
        assert "over where it lies" not in text and "by hand" not in text
        assert [pg for s in sheets[::-1] for pg in s] == list(range(1, n + 1)), (name, forced, text)
    assert seen >= 2


@pytest.mark.parametrize("binding", ["long", "short"])
def test_one_sheet_is_collated_whichever_order_it_was_printed_in(binding):
    """#34: with the order that breaks collation forced, one sheet got "the finished pile will not be in
    reading order" while the finish text rightly said nothing of sorting."""
    n = 2  # the fewest pages a manual duplex takes
    for (name, pp), forced in product(ARCHETYPES.items(), (True, False)):
        p = plan(pp, Document(n, binding=binding), first_pass_reversed=forced)
        r = run_plan(pp, p, n, binding=binding)
        assert p.collated and r.reading == list(range(1, n + 1)), (name, forced, r.reading)
        assert r.backs_ok and not r.problems, (name, r.problems)
        assert not any("reading order" in note for note in p.notes), (name, p.notes)
        assert "deal" not in finish_text(p, n), name

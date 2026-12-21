"""The manual-duplex step pictures match the stack the user actually holds after pass 1.

The page on top after pass 1 follows the plan's *physical* first-pass order, not the queue's: a queue that
reverses every job gets its files written reversed, so the sheets still come out in the planned order. Page 1
is on top when the plan itself prints pass 1 last page first (face-up output) or first page first (face-down
output, turned over to read); the pictures must say so rather than show the last front on top.
"""

from pathlib import Path

import pypdf
import pytest

from printerkit.duplex import ARCHETYPES, Document, pass_files, pass_pages, plan, step_images, top_page_when_held

REAR = ARCHETYPES["rear_feed_inkjet"]


@pytest.fixture
def five_page_pdf(tmp_path):
    w = pypdf.PdfWriter()
    for _ in range(5):
        w.add_blank_page(100, 100)
    path = tmp_path / "doc.pdf"
    with open(path, "wb") as f:
        w.write(f)
    return path


def _names(images):
    return [Path(x).name for x in images]


def test_reversing_driver_does_not_change_the_pile(five_page_pdf, tmp_path):
    """The queue reverses the file, the file is written reversed: pass 1 still comes out 1, 3, 5 (5 on top)."""
    r = pass_files(five_page_pdf, tmp_path, paper_path=REAR, driver_order="reverse")
    assert r["files"]["pass1"]["pages"] == [5, 3, 1]
    assert r["top_page_when_held"] == 5
    names = _names(r["images"])
    assert "hold-readable.png" in names
    assert not any(n.endswith("-first.png") for n in names)


@pytest.mark.parametrize("driver_order", ["normal", "reverse"])
def test_page_one_on_top_when_the_plan_reverses_pass_one(five_page_pdf, tmp_path, driver_order):
    """A front-cassette inkjet with face-up output prints pass 1 last page first, so page 1 is on top."""
    r = pass_files(five_page_pdf, tmp_path, paper_path=ARCHETYPES["cassette_inkjet_face_up"], driver_order=driver_order)
    assert r["physical"]["pass1"] == [5, 3, 1]
    assert r["top_page_when_held"] == 1
    names = _names(r["images"])
    assert "hold-readable-first.png" in names and "hold-readable.png" not in names
    assert all(Path(x).exists() for x in r["images"])


@pytest.mark.parametrize("name", list(ARCHETYPES))
@pytest.mark.parametrize("n", [4, 5])
@pytest.mark.parametrize("forced", [None, True, False])
def test_every_step_has_a_picture(name, n, forced):
    """A plan with pass 1's order forced has its pictures too (#28: ``last_sheet_on_top``)."""
    p = plan(ARCHETYPES[name], Document(n), first_pass_reversed=forced)
    top = top_page_when_held(pass_pages(n, p)[0], ARCHETYPES[name])
    assert len(step_images(p.steps, first_on_top=top == 1)) == len(p.steps)


def test_normal_driver_keeps_last_page_on_top_pictures(five_page_pdf, tmp_path):
    r = pass_files(five_page_pdf, tmp_path, paper_path=REAR)
    assert r["top_page_when_held"] == 5
    names = _names(r["images"])
    assert "hold-readable.png" in names
    assert not any(n.endswith("-first.png") for n in names)


@pytest.mark.parametrize("reversed_, expected", [(True, "hold-readable-first.png"), (False, "hold-readable.png")])
def test_plan_images_follow_top_page(reversed_, expected):
    """The CLI's ``duplex plan`` path: plan, then pick pictures from ``top_page_when_held``."""
    p = plan(REAR, Document(5), first_pass_reversed=reversed_)
    top = top_page_when_held(pass_pages(5, p)[0], REAR)
    assert expected in _names(step_images(p.steps, first_on_top=top == 1))


@pytest.mark.parametrize("name", list(ARCHETYPES))
@pytest.mark.parametrize("first_on_top", [False, True])
def test_after_the_set_aside_no_picture_shows_the_last_page_on_the_stack(name, first_on_top):
    """#22: once page 5's sheet is set aside, the move and loading pictures show the page now on top, not 5."""
    p = plan(ARCHETYPES[name], Document(5))
    images = step_images(p.steps, first_on_top=first_on_top, fmt="svg")
    start, end = p.steps.index("set_aside_last_sheet_before"), p.steps.index(f"print_even_{p.second_pass_order}")
    for step, image in list(zip(p.steps, images))[start + 1 : end]:
        assert ">5</text>" not in Path(image).read_text(), (step, Path(image).name)


def _build_tool():
    import importlib.util

    path = Path(__file__).parents[1] / "tools" / "build_duplex_images.py"
    spec = importlib.util.spec_from_file_location("build_duplex_images", path)
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    return tool


@pytest.mark.parametrize("name", list(ARCHETYPES))
@pytest.mark.parametrize("n, kind", [(4, "even"), (5, "odd")])
def test_each_recipe_card_is_the_picture_the_plan_shows(name, n, kind):
    """#22 review: the strips drew every archetype as if the last front were on top, and the committed strips
    must be what the tool draws now."""
    import re

    tool = _build_tool()
    pp = ARCHETYPES[name]
    p = plan(pp, Document(n))
    first = top_page_when_held(pass_pages(n, p)[0], pp) == 1
    title, sub = tool.RECIPES[name.replace("_", "-")]
    strip = tool.recipe(title, f"{sub} · {kind} page count", p.steps, first_on_top=first)
    cards = re.findall(r'<svg x="\d+" y="120" (.*?</svg>)', strip)
    pictures = step_images(p.steps, first_on_top=first, fmt="svg")
    assert len(cards) == len(p.steps)
    for step, card, picture in zip(p.steps, cards, pictures):
        assert card == Path(picture).read_text().split(" ", 1)[1].split(" ", 1)[1], (step, Path(picture).name)
    committed = Path(pictures[0]).parents[1] / "recipes" / f"recipe-{name.replace('_', '-')}-{kind}-pages.svg"
    assert committed.read_text() == strip


def test_every_png_is_its_svg_drawn_at_twice_the_size():
    """A PNG left behind by a redraw of its SVG shows the old picture; at least its size must follow."""
    import re
    import struct

    from printerkit.duplex import IMAGES

    for svg in IMAGES.rglob("*.svg"):
        root = re.search(r"<svg [^>]*>", svg.read_text())[0]
        size = [re.search(rf'\b{k}="([\d.]+)"', root) for k in ("width", "height")]
        assert all(size), svg.name
        w, h = (float(m[1]) for m in size)
        header = svg.with_suffix(".png").read_bytes()[16:24]  # the IHDR chunk's width and height
        assert struct.unpack(">II", header) == (2 * w, 2 * h), svg.name


@pytest.mark.parametrize("name", list(ARCHETYPES))
def test_the_cli_plan_shows_no_set_aside_page_on_the_stack(name, monkeypatch, tmp_path):
    """#22 review: `printerkit duplex plan` built its own picture list and never took the `-aside` pictures."""
    from types import SimpleNamespace

    import printerkit.__main__ as cli

    monkeypatch.setenv("PRINTERKIT_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(cli, "_profile", lambda printer: {"name": "x"})
    a = SimpleNamespace(
        printer="x", action="plan", offline=True, pdf=None, pages=5, binding="long", paper_path=name,
        driver_order="normal", out=None,
    )  # fmt: skip
    r = cli.cmd_duplex(a)
    steps = r["steps"]
    assert len(r["images"]) == len(steps)
    start, end = steps.index("set_aside_last_sheet_before"), steps.index(f"print_even_{r['second_pass']}")
    for step, image in list(zip(steps, r["images"]))[start + 1 : end]:
        assert ">5</text>" not in Path(image).with_suffix(".svg").read_text(), (step, Path(image).name)

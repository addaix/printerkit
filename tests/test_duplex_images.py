"""The manual-duplex step pictures match the stack the user actually holds after pass 1.

A queue whose driver reverses every job delivers pass 1 with page 1 on top; the pictures must say so
rather than show the last front on top.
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


def test_reversing_driver_shows_page_one_on_top(five_page_pdf, tmp_path):
    r = pass_files(five_page_pdf, tmp_path, paper_path=REAR, driver_order="reverse")
    assert r["top_page_when_held"] == 1
    names = _names(r["images"])
    assert "hold-readable-first.png" in names
    assert "hold-readable.png" not in names
    assert all(Path(x).exists() for x in r["images"])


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

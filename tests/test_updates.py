"""The weekly look for updates asks only about contents pages and firmware, and never downloads a manual."""

import hashlib
import json

import pytest

from printerkit import manuals, printers, updates

CONTENTS = "https://m/contents.html"


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("PRINTERKIT_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("PRINTERKIT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(manuals.time, "sleep", lambda s: None)
    reg = printers.load()
    reg["printers"]["canon"] = {"queue": "Q", "vendor": "canon", "model": "G3020 series", "firmware_seen": "1.060"}
    printers.save(reg)
    pages = {CONTENTS: b"toc", **{f"https://m/{i}.html": b"p" for i in range(30)}}
    d = manuals.manual_dir("canon", "G3020 series")
    d.mkdir(parents=True)
    files = {u: {"path": u, "sha256": hashlib.sha256(b).hexdigest()} for u, b in pages.items()}
    (d / "manifest.json").write_text(
        json.dumps(
            {
                "vendor": "canon",
                "model": "G3020 series",
                "source": "url",
                "urls": [CONTENTS],
                "fetched": "x",
                "files": files,
            }
        )
    )
    return tmp_path


def _manifest():
    return json.loads((manuals.manual_dir("canon", "G3020 series") / "manifest.json").read_text())


def test_check_asks_only_the_contents_pages(home, monkeypatch):
    asked = []
    monkeypatch.setattr(manuals, "_get", lambda u, **k: (asked.append(u), (200, b"toc", {}))[1])
    r = manuals.quick_check("canon", "G3020 series")
    assert asked == [CONTENTS] and r["changed"] == [] and r["stale"] is None


def test_a_change_marks_stale_and_downloads_nothing(home, monkeypatch):
    before = _manifest()["files"]
    monkeypatch.setattr(manuals, "_get", lambda u, **k: (200, b"new toc", {}))
    r = manuals.quick_check("canon", "G3020 series")
    assert r["changed"] == [CONTENTS] and r["stale"]["why"] == ["1 contents page(s) changed"]
    assert _manifest()["files"] == before  # the stored copy is untouched
    assert manuals.stored()[0]["stale"]


def test_firmware_change_marks_the_manual_stale(home):
    quiet = lambda v, m: {"model": m, "changed": []}
    same = lambda q: {"firmware": "1.060", "source": "live from the printer"}
    assert not updates.check(read=same, quick=quiet)["firmware"][0]["changed"]
    assert "stale" not in _manifest()
    newer = lambda q: {"firmware": "1.070", "source": "live from the printer"}
    assert updates.check(read=newer, quick=quiet)["firmware"][0]["changed"]
    assert _manifest()["stale"]["why"] == ["firmware 1.060 -> 1.070"]
    assert printers.load()["printers"]["canon"]["firmware_seen"] == "1.070"
    asleep = lambda q: {"firmware": "1.070", "source": "the print system's last reading"}
    assert updates.check(read=asleep, quick=quiet)["firmware"][0]["firmware"] == "(not answering)"

"""A rule change for one printer starts from that printer's own rules, and an "always" reply
changes the rule that stopped the job. Temporary config; ``lp`` is stubbed, nothing prints."""

import re
import shlex

import pytest
from test_guard_flow import bash, cli, decision, env, pdf, prompt  # noqa: F401 - env is a fixture

from printerkit import printers
from printerkit.guard import rules, state


def own(name):
    return printers.load()["printers"][name].get("rules", {})


def test_always_raises_the_limit_of_the_printer_that_has_its_own(env):  # noqa: F811
    f = pdf(env["tmp"] / "book.pdf", 70)
    prompt("print book.pdf on the laser")
    out = bash(f"printerkit print {f} --printer laser")
    assert decision(out) == "deny" and "to 75" in str(out)
    said = str(prompt("yes, always"))
    assert own("laser")["limits"]["max_pages"] == 75
    assert rules.load()["limits"]["max_pages"] == 20
    assert "laser:limits.max_pages 60 -> 75" in said


def test_always_never_lowers_the_shared_limit(env):  # noqa: F811
    rules.apply_change("limits.max_pages", 200, old=20)
    f = pdf(env["tmp"] / "book.pdf", 70)
    prompt("print book.pdf on the laser")
    bash(f"printerkit print {f} --printer laser")
    prompt("yes, always")
    assert rules.load()["limits"]["max_pages"] == 200


def test_always_on_a_printer_without_its_own_limit_raises_the_shared_one(env):  # noqa: F811
    f = pdf(env["tmp"] / "book.pdf", 48)
    prompt("print book.pdf")
    bash(f"printerkit print {f} --printer office")
    prompt("yes, always")
    assert rules.load()["limits"]["max_pages"] == 50
    assert own("office") == {}


@pytest.mark.parametrize("op, want", [("add", ["pdf", "svg", "epub"]), ("remove", ["pdf"])])
def test_a_list_change_for_a_printer_starts_from_its_own_list(env, op, want):  # noqa: F811
    reg = printers.load()
    printers.set_override(reg, "laser", "trigger.printable_extensions", ["pdf", "svg"])
    printers.save(reg)
    value = "epub" if op == "add" else "svg"
    prompt("add .epub as a printable extension" if op == "add" else "never print .svg")
    argv = ("rules", f"{op}-extension", value, "--printer", "laser")
    bash("printerkit " + " ".join(argv))
    cli(*argv)
    assert own("laser")["trigger"]["printable_extensions"] == want
    assert rules.load() == rules.defaults()
    last = state.ledger(1, event="rule_change")[0]
    assert (last["old"], last["new"]) == (["pdf", "svg"], want)


def test_two_extensions_added_to_a_printer_are_both_kept(env):  # noqa: F811
    for ext in ("epub", "svg"):
        prompt(f"add .{ext} as a printable extension")
        argv = ("rules", "add-extension", ext, "--printer", "laser")
        bash("printerkit " + " ".join(argv))
        cli(*argv)
    assert own("laser")["trigger"]["printable_extensions"][-2:] == ["epub", "svg"]


def test_an_impatient_yes_offers_the_change_for_that_printer(env):  # noqa: F811
    f = pdf(env["tmp"] / "book.pdf", 70)
    prompt("print book.pdf on the laser")
    bash(f"printerkit print {f} --printer laser")
    said = str(prompt("yes!! just print it already"))
    assert "set max pages to 75 for laser" in said


def test_always_on_the_day_budget_and_on_the_extensions_of_a_printer(env):  # noqa: F811
    reg = printers.load()
    printers.set_override(reg, "laser", "limits.pages_per_day", 30)
    printers.set_override(reg, "laser", "trigger.printable_extensions", ["pdf"])
    printers.save(reg)
    rules.apply_change("trigger.mode", "printable_target", old="order")
    before = rules.load()
    f = pdf(env["tmp"] / "book.pdf", 40)
    prompt("print book.pdf on the laser")
    assert "over_day_budget" in str(bash(f"printerkit print {f} --printer laser"))
    prompt("yes, always")
    assert own("laser")["limits"] == {"max_pages": 60, "pages_per_day": 40}
    drawing = env["tmp"] / "plan.png"
    drawing.write_bytes(b"\x89PNG")
    prompt("print plan.png")
    assert "extension_not_printable" in str(bash(f"printerkit print {drawing} --printer laser"))
    prompt("yes, always")
    assert own("laser")["trigger"]["printable_extensions"] == ["pdf", "png"]
    assert rules.load() == before


def _asked(env):  # noqa: F811
    f = pdf(env["tmp"] / "book.pdf", 70)
    prompt("print book.pdf on the laser")
    bash(f"printerkit print {f} --printer laser")
    return f


def _raised_since(env):  # noqa: F811
    reg = printers.load()
    printers.set_override(reg, "laser", "limits.max_pages", 200)
    printers.save(reg)


def _removed_since(env):  # noqa: F811
    reg = printers.load()
    del reg["printers"]["laser"]
    printers.save(reg)


def _all_removed_since(env):  # noqa: F811
    printers.save({**printers.load(), "printers": {}})


def _another_took_its_name_since(env):  # noqa: F811
    _removed_since(env)
    reg = printers.load()
    printers.add(reg, "photo", queue="Photo_Q", aliases=["laser"], make_default=False)
    printers.set_override(reg, "photo", "limits.max_pages", 2)
    printers.save(reg)


def _asked_by_an_older_version(env):  # noqa: F811
    item = state.pending("s1")
    del item["always"]["printer"]
    state.save_pending("s1", item)


@pytest.mark.parametrize(
    "since",
    [_raised_since, _removed_since, _all_removed_since, _another_took_its_name_since, _asked_by_an_older_version],
)
def test_always_changes_nothing_when_it_is_not_what_was_asked(env, since):  # noqa: F811
    _asked(env)
    since(env)
    before = printers.load(), rules.load()
    said = str(prompt("yes, always"))
    assert "confirmed" in said and "No rule was changed" in said  # the yes itself holds
    assert (printers.load(), rules.load()) == before


@pytest.mark.parametrize("printer", ["laser", "office"])
def test_a_telling_off_lowers_the_limit_of_the_printer_that_printed(env, printer):  # noqa: F811
    prompt("hello")
    sent = {"file": "book.pdf", "pages_total": 15, "printer": printer, "session": "s1", "allowed_by": "paper_explicit"}
    state.record("sent", **sent)
    said = str(prompt("why did you print that?! I did not ask you to print"))
    own_limit = printer == "laser"
    assert "rules set limits.max_pages 14 " in said
    assert ("--printer laser " in said) == own_limit == ("page limit to 14, on laser" in said)
    assert ("--printer" in said) == own_limit


@pytest.mark.parametrize("name", ["the big one", "a$(id)", 'big "one"', "it's", "a`id`"])
def test_the_command_to_relay_names_any_printer_as_one_word(env, name):  # noqa: F811
    reg = printers.load()
    printers.add(reg, name, queue="Odd_Q", make_default=False)
    printers.set_override(reg, name, "limits.max_pages", 40)
    printers.save(reg)
    prompt("hello")
    state.record("sent", file="b.pdf", pages_total=15, printer=name, session="s1", allowed_by="paper_explicit")
    out = prompt("why did you print that?! I did not ask you to print")
    command = re.search(r"`(printerkit rules .*) --because", out["hookSpecificOutput"]["additionalContext"]).group(1)
    assert command.endswith(shlex.quote(name))  # a shell expands nothing in it
    words = shlex.split(command)
    assert words == ["printerkit", "rules", "set", "limits.max_pages", "14", "--printer", name]
    assert cli(*words[1:]) == 0 and own(name)["limits"]["max_pages"] == 14

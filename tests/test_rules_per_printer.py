"""A rule change for one printer starts from that printer's own rules, and an "always" reply
changes the rule that stopped the job. Temporary config; ``lp`` is stubbed, nothing prints."""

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

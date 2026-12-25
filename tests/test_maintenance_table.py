"""One table of maintenance actions behind the command, the guard and the message reader, and
the ladder's next rung from what was done. Temporary config; nothing prints or cleans."""

import json

import pytest
from test_guard_flow import bash, cli, decision, env, prompt  # noqa: F401 - env is a fixture

from printerkit import maintenance
from printerkit.guard import classify, engine, state

#: What the guard asked for before the tables were one: none may ask for less.
TIERS_BEFORE = {
    "nozzle_check": 1, "test_page": 1, "head_alignment": 1, "alignment": 1, "roller_cleaning": 1,
    "bottom_plate_cleaning": 1, "cleaning": 2, "deep_cleaning": 3, "ink_flush": 4,
    "firmware_update": 4, "factory_reset": 4,
}  # fmt: skip


@pytest.fixture(autouse=True)
def _no_web_page(monkeypatch):
    monkeypatch.setattr("subprocess.Popen", lambda *a, **k: pytest.fail("nothing may be started"))


def _json(capsys, *argv):
    assert cli("--json", *argv) == 0
    return json.loads(capsys.readouterr().out)


def _next(capsys, *argv):
    return _json(capsys, "maintain", "next", *argv)["action"]


def _do(action, *argv):
    """The user orders ``action``, says yes to the question, and the agent runs it."""
    words = maintenance.ACTIONS[action].names[0]
    prompt(f"run a {words}")
    command = " ".join(["printerkit maintain", action, *argv])
    assert decision(bash(command)) == "deny"
    prompt(f"yes, {words}")
    assert decision(bash(command)) == "allow"
    assert cli("maintain", action, *argv) == 0


def test_the_ladder_goes_up_with_what_was_done(env, capsys):  # noqa: F811
    assert _next(capsys) == "nozzle_check"
    assert _next(capsys, "--after", "nozzle_check") == "cleaning"
    _do("cleaning")
    capsys.readouterr()
    assert _next(capsys, "--after", "cleaning") == "cleaning"
    _do("cleaning")
    capsys.readouterr()
    assert _next(capsys, "--after", "cleaning") == "deep_cleaning"
    # another printer has its own count
    assert _next(capsys, "--after", "cleaning", "--printer", "laser") == "cleaning"


@pytest.mark.parametrize(
    "after, times, step",
    [
        ("cleaning", 1, "cleaning"),
        ("cleaning", 2, "deep_cleaning"),
        ("deep_cleaning", 1, "deep_cleaning"),
        ("deep_cleaning", 2, "ink_flush"),
    ],
)
def test_the_user_may_say_how_many_times(env, capsys, after, times, step):  # noqa: F811
    assert _next(capsys, "--after", after, "--times", str(times)) == step


def test_a_cleaning_of_last_week_is_another_problem(env, capsys, monkeypatch):  # noqa: F811
    for _ in range(2):
        state.record("maintenance", action="cleaning", printer="office")
    assert _next(capsys, "--after", "cleaning") == "deep_cleaning"
    later = state.time.time() + 7 * 86400
    monkeypatch.setattr("printerkit.__main__.time.time", lambda: later)
    assert _next(capsys, "--after", "cleaning") == "cleaning"


def test_no_action_asks_for_less_than_before():
    assert {k: engine.MAINT_TIERS[k] for k in TIERS_BEFORE} == TIERS_BEFORE


def test_the_command_the_guard_and_the_reader_know_the_same_actions(env, capsys):  # noqa: F811
    listed = {row.split()[0]: int(row.split()[2]) for row in _json(capsys, "maintain", "list")}
    known = {k: t for k, t in engine.MAINT_TIERS.items() if k not in maintenance.ALIASES}
    assert listed == known and set(engine.MAINT_NAMES) == set(known)
    for action, tier, _names in classify.MAINTENANCE:
        assert engine.MAINT_TIERS[action] == tier
    for vendor in maintenance.REACH.values():
        assert {k for k in vendor if not k.startswith("_")} <= set(known)


@pytest.mark.parametrize("action", ["alignment_values", "test_page", "alignment"])
def test_every_listed_action_can_be_asked_for(env, capsys, action):  # noqa: F811
    prompt("print the head alignment values")
    assert decision(bash(f"printerkit maintain {action}")) == "deny"
    assert cli("maintain", action) == engine.EXIT_NEEDS_YES
    prompt("yes")
    capsys.readouterr()
    assert _json(capsys, "maintain", action)["action"] == maintenance.canonical(action)

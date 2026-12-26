"""One table of maintenance actions behind the command, the guard and the message reader, and
the ladder's next rung from what was done. Temporary config; nothing prints or cleans."""

import json

import pytest
from test_guard_flow import bash, cli, decision, env, prompt  # noqa: F401 - env is a fixture

from printerkit import maintenance, printers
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


def _started(action, printer="office", *, hours_ago=0):
    """What the direct driver leaves in the ledger once it has started ``action``."""
    entry = state.record("maintenance", action=action, printer=printer)
    path = state.ledger_path()
    rows = path.read_text().splitlines()[:-1]
    path.write_text("\n".join([*rows, json.dumps({**entry, "time": entry["time"] - hours_ago * 3600})]) + "\n")


def test_the_ladder_goes_up_with_what_was_done(env, capsys):  # noqa: F811
    assert _next(capsys) == "nozzle_check"
    assert _next(capsys, "--after", "nozzle_check") == "cleaning"
    # each cleaning is followed by a nozzle check: either may be the last step done
    for hours_ago, done, then in [
        (30, "cleaning", "cleaning"),
        (29, "cleaning", "deep_cleaning"),
        (28, "deep_cleaning", "deep_cleaning"),
        (2, "deep_cleaning", "ink_flush"),
    ]:
        _started(done, hours_ago=hours_ago)
        assert _next(capsys, "--after", done) == then
        _started("nozzle_check", hours_ago=hours_ago - 0.5)
        assert _next(capsys, "--after", "nozzle_check") == then
    # another printer has its own count
    assert _next(capsys, "--after", "cleaning", "--printer", "laser") == "cleaning"


@pytest.mark.parametrize("after", ["nozzle_check", "deep_cleaning"])
def test_a_second_deep_cleaning_waits_a_day_and_the_flush_waits_for_both(env, capsys, after):  # noqa: F811
    _started("deep_cleaning", hours_ago=2)
    answer = _json(capsys, "maintain", "next", "--after", after)
    assert answer["action"] == "deep_cleaning" and "24 hours" in answer["first"]
    _started("deep_cleaning", hours_ago=1)  # without the rest: it is as one
    assert _json(capsys, "maintain", "next", "--after", after) == answer


def test_three_deep_cleanings_with_no_rest_between_two_of_them_are_one(env, capsys):  # noqa: F811
    """Each is counted from the one before it, not from the last one that counted."""
    for hours_ago in (46, 23, 0):
        _started("deep_cleaning", hours_ago=hours_ago)
    answer = _json(capsys, "maintain", "next", "--after", "deep_cleaning")
    assert (answer["action"], answer["counted"]) == ("deep_cleaning", {"deep_cleaning": 1})


@pytest.mark.parametrize(
    "hours, times", [((46, 23, 0), 1), ((47, 23, 0), 2), ((71, 47, 23), 3), ((50, 49, 1), 2), ((1, 24, 0), 1)]
)
def test_deep_cleanings_are_counted_by_the_rest_before_each(hours, times):
    now = 1e6
    rows = [{"action": "deep_cleaning", "printer": "office", "time": now - h * 3600} for h in hours]
    assert maintenance.times_done(rows, "deep_cleaning", printer="office", now=now) == times


@pytest.mark.parametrize("hours_ago", [(1, 47, 25), (0, 1, 1)])
def test_cleanings_out_of_order_do_not_count_more_than_in_order(hours_ago):
    """Rows are written in order; one older than the row above it means the clock was set back."""
    now = 1e6
    rows = [{"action": "cleaning", "printer": "office", "time": now - h * 3600} for h in hours_ago]
    assert maintenance.times_done(rows, "cleaning", printer="office", now=now) == 1


@pytest.mark.parametrize("after, said", [("deep_cleaning", True), ("nozzle_check", True), ("cleaning", False)])
def test_the_note_says_how_deep_cleanings_are_counted(env, capsys, after, said):  # noqa: F811
    rule = "count the first in that time, and then only those that came 24 hours or more after the one before"
    for ledger in ((), ("cleaning", "deep_cleaning")):  # the user may have started them: nothing is in it then
        for action in ledger:
            _started(action)
        note = _json(capsys, "maintain", "next", "--after", after)["counted_note"]
        assert (rule in note) is said and "in the last 72 hours" in note and "if none, leave out --times" in note


def test_a_row_at_time_zero_is_a_row():
    rows = [{"action": "deep_cleaning", "printer": "office", "time": t} for t in (0, -3600, 86398)]
    assert maintenance.times_done(rows, "deep_cleaning", printer="office", now=180000) == 1


@pytest.mark.parametrize("after", ["cleaning", "deep_cleaning", "nozzle_check", "ink_flush"])
def test_a_flush_in_the_ledger_is_never_offered_again(env, capsys, after):  # noqa: F811
    _started("deep_cleaning", hours_ago=60)
    _started("deep_cleaning", hours_ago=30)
    _started("ink_flush", hours_ago=4)
    assert cli("maintain", "next", "--after", after) == 0
    out = capsys.readouterr().out
    assert "support" in out and "Ink flush" not in out
    assert _next(capsys) == "nozzle_check"  # a new look at the pattern is always there


def test_what_the_user_counted_goes_by_the_rest_too(env, capsys):  # noqa: F811
    answer = _json(capsys, "maintain", "next", "--after", "deep_cleaning", "--times", "2")
    assert answer["action"] == "ink_flush" and "24 hours" in answer["first"]
    answer = _json(capsys, "maintain", "next", "--after", "cleaning")
    assert "first" not in answer and answer["counted"] == {"cleaning": 1}
    assert "--times" in answer["counted_note"]


def test_after_a_flush_there_is_no_step_left(env, capsys):  # noqa: F811
    _started("ink_flush")
    for after in ("ink_flush", "nozzle_check"):
        assert cli("maintain", "next", "--after", after) == 0
        assert "support" in capsys.readouterr().out


def test_another_name_works_in_how_and_guided(env, capsys):  # noqa: F811
    for verb in ("how", "guided"):
        assert _json(capsys, "maintain", verb, "alignment")["action"] == "head_alignment"


@pytest.mark.parametrize("action", ["roller_cleaning", "bottom_plate_cleaning", "head_alignment"])
def test_the_question_states_the_cost_of_the_table(env, action):  # noqa: F811
    prompt("hello")
    assert f"It uses {maintenance.ACTIONS[action].cost}." in str(bash(f"printerkit maintain {action}"))


def test_instructions_shown_are_no_step_done(env, capsys):  # noqa: F811
    """The guided path only says where to click: nobody knows whether the user did."""
    for _ in range(2):
        prompt("run a deep cleaning")
        bash("printerkit maintain deep_cleaning --printer laser")
        prompt("yes")
        assert cli("maintain", "deep_cleaning", "--printer", "laser") == 0
        assert cli("maintain", "guided", "deep_cleaning", "--printer", "laser") == 0
    capsys.readouterr()
    assert _next(capsys, "--after", "deep_cleaning", "--printer", "laser") == "deep_cleaning"
    assert not state.ledger(event="maintenance")


@pytest.mark.parametrize(
    "argv",
    [
        ("--after", "clean"),
        ("--after", "head_alignment"),
        ("--after", "cleaning", "--times", "0"),
        ("--times", "2"),
    ],
)
def test_a_question_the_ladder_cannot_answer_is_an_error(env, capsys, argv):  # noqa: F811
    assert cli("maintain", "next", *argv) != 0
    assert "contact support" not in capsys.readouterr().out


@pytest.mark.parametrize("action, cost", [("firmware_update", "no way back"), ("factory_reset", "setting is lost")])
def test_an_action_without_a_way_back_says_what_it_costs(env, action, cost):  # noqa: F811
    words = maintenance.ACTIONS[action].names[0]
    prompt(f"run a {words}")
    asked = str(bash(f"printerkit maintain {action}"))
    assert f"Run a {words} on office?" in asked and cost in asked and "waste-ink" not in asked
    assert "needs the action's name" in str(prompt("yes"))
    assert "confirmed" in str(prompt(f"yes, {words}"))
    assert decision(bash(f"printerkit maintain {action}")) == "allow"


def test_an_action_the_direct_driver_lacks_is_guided(env, capsys, monkeypatch):  # noqa: F811
    reg = printers.load()
    reg["printers"]["office"].update(vendor="canon", host="printer.invalid")
    printers.save(reg)
    monkeypatch.setattr("printerkit.vendors.canon_rui.RemoteUI", lambda *a: pytest.fail("no direct call exists"))
    prompt("print a test page")
    bash("printerkit maintain test_page")
    prompt("yes")
    capsys.readouterr()
    assert _json(capsys, "maintain", "test_page")["action"] == "test_page"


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

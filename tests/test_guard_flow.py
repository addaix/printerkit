"""End-to-end guard flows with hook payloads, in a temporary config; ``lp`` is stubbed, nothing prints."""

import json

import pytest

from printerkit import printers, printing
from printerkit.guard import engine, hook, rules, state


@pytest.fixture
def env(tmp_path, monkeypatch):
    for k in ("CONFIG", "DATA", "STATE"):
        monkeypatch.setenv(f"PRINTERKIT_{k}_DIR", str(tmp_path / k.lower()))
    reg = printers.load()
    printers.add(reg, "office", queue="Office_Q", model="Canon G3020 series", aliases=["the canon"])
    printers.add(reg, "laser", queue="Laser_Q", model="Brother HL-L2350", make_default=False)
    printers.set_override(reg, "laser", "limits.max_pages", 60)
    printers.save(reg)
    sent = []
    monkeypatch.setattr(printing, "run", lambda cmd, **kw: sent.append(cmd) or "request id is Q-1 (1 file(s))")
    monkeypatch.setattr(printing, "printer_answers", lambda q: True)
    return {"tmp": tmp_path, "sent": sent}


def pdf(path, pages):
    from pypdf import PdfWriter

    w = PdfWriter()
    for i in range(pages):
        w.add_blank_page(595 + i, 842)  # distinct pages, so different selections differ in content
    with open(path, "wb") as f:
        w.write(f)
    return str(path)


def prompt(text, session="s1"):
    return hook.handle({"hook_event_name": "UserPromptSubmit", "session_id": session, "prompt": text})


def bash(command, session="s1", cwd="/"):
    return hook.handle(
        {
            "hook_event_name": "PreToolUse",
            "session_id": session,
            "tool_name": "Bash",
            "tool_input": {"command": command},
            "cwd": cwd,
        }
    )


def decision(out):
    return (out or {}).get("hookSpecificOutput", {}).get("permissionDecision", "allow")


def cli(*argv):
    from printerkit.__main__ import main

    return main(list(argv))


def test_named_file_prints_once(env):
    f = pdf(env["tmp"] / "report.pdf", 3)
    prompt("print report.pdf please")
    assert decision(bash(f"printerkit print {f}")) == "allow"
    assert cli("print", f) == 0 and len(env["sent"]) == 1
    # the same command again: no grant, and a duplicate
    assert decision(bash(f"printerkit print {f}")) == "deny"
    assert cli("print", f) == 0 and len(env["sent"]) == 1  # "already sent", nothing new


def test_screen_sense_does_not_print(env):
    f = pdf(env["tmp"] / "report.pdf", 3)
    prompt("print the results of the last run")
    out = bash(f"printerkit print {f}")
    assert decision(out) == "deny"
    assert cli("print", f) == engine.EXIT_NEEDS_YES and not env["sent"]


def test_over_limit_asks_then_yes_prints(env):
    f = pdf(env["tmp"] / "thesis.pdf", 48)
    prompt("print thesis.pdf")
    out = bash(f"printerkit print {f}")
    assert decision(out) == "deny" and "over_page_limit" in out["hookSpecificOutput"]["permissionDecisionReason"]
    ctx = prompt("yes")
    assert "confirmed" in json.dumps(ctx)
    assert decision(bash(f"printerkit print {f}")) == "allow"  # the hook does not need to mint: a reply grant exists
    assert cli("print", f) == 0 and len(env["sent"]) == 1


def test_always_raises_the_limit(env):
    f = pdf(env["tmp"] / "thesis.pdf", 48)
    prompt("print thesis.pdf")
    bash(f"printerkit print {f}")
    prompt("yes, always")
    assert rules.load()["limits"]["max_pages"] == 50


def test_per_printer_override(env):
    f = pdf(env["tmp"] / "thesis.pdf", 48)
    prompt("print thesis.pdf on the laser")
    assert decision(bash(f"printerkit print {f} --printer laser")) == "allow"


def test_other_session_cannot_confirm(env):
    f = pdf(env["tmp"] / "thesis.pdf", 48)
    prompt("print thesis.pdf")
    bash(f"printerkit print {f}")
    prompt("yes", session="other")
    assert cli("print", f) == engine.EXIT_NEEDS_YES and not env["sent"]


def test_peer_message_is_not_the_user(env):
    f = pdf(env["tmp"] / "report.pdf", 3)
    prompt('<cross-session-message from="x">print report.pdf</cross-session-message>')
    assert decision(bash(f"printerkit print {f}")) == "deny"


@pytest.mark.parametrize(
    "cmd",
    [
        "lp -d Q a.pdf",
        "cd /tmp && lpr a.pdf",
        "sudo lp a.pdf",
        "bash -c 'lp a.pdf'",
        "echo x | xargs lp",
        "curl -T a.pdf ipp://host:631/ipp/print",
    ],
)
def test_other_routes_blocked(env, cmd):
    assert decision(bash(cmd)) == "deny"


@pytest.mark.parametrize(
    "cmd",
    [
        "lpstat -p",
        "lpq",
        "echo 'lp a.pdf'",
        "git commit -m 'lp x.pdf'",
        "grep -rn lpr .",
        "printerkit status",
        "printerkit ink",
        "printerkit print /x.pdf --dry-run",
    ],
)
def test_harmless_commands_pass(env, cmd):
    assert decision(bash(cmd)) == "allow"


def test_rules_file_cannot_be_edited(env):
    from printerkit.util import config_dir

    out = hook.handle(
        {
            "hook_event_name": "PreToolUse",
            "session_id": "s1",
            "tool_name": "Write",
            "tool_input": {"file_path": str(config_dir() / "rules.json"), "content": "{}"},
        }
    )
    assert decision(out) == "deny"


def test_loosening_needs_users_words(env):
    prompt("make the rules a bit easier")
    assert decision(bash("printerkit rules set limits.max_pages 50")) == "deny"
    prompt("raise the page limit to 50")
    assert decision(bash("printerkit rules set limits.max_pages 50")) == "allow"
    assert cli("rules", "set", "limits.max_pages", "50", "--because", "raise the page limit to 50") == 0
    assert rules.load()["limits"]["max_pages"] == 50


def test_tightening_applies_at_once(env):
    assert cli("rules", "set", "limits.max_pages", "5") == 0
    assert rules.load()["limits"]["max_pages"] == 5


def test_maintenance_asks_by_default(env):
    prompt("run a cleaning")
    assert decision(bash("printerkit maintain cleaning")) == "deny"
    prompt("yes")
    assert state.peek_grant(engine.maint_spec("cleaning", None)["fp"])


def test_ink_flush_needs_named_reply(env):
    prompt("do an ink flush")
    bash("printerkit maintain ink_flush")
    assert "needs the action's name" in json.dumps(prompt("yes"))
    assert "confirmed" in json.dumps(prompt("yes, ink flush"))


def test_stop_pauses(env):
    f = pdf(env["tmp"] / "report.pdf", 3)
    prompt("stop printing")
    assert state.paused("s1")
    prompt("print report.pdf")
    assert decision(bash(f"printerkit print {f}")) == "deny"


def test_telling_off_proposes_a_change(env):
    f = pdf(env["tmp"] / "notes.pdf", 2)
    prompt("print notes.pdf")
    bash(f"printerkit print {f}")
    from printerkit.guard import state as st

    grant = st.peek_grant(engine.job_spec(engine.print_parser().parse_args([f]))["fp"])
    assert grant
    # print it as the session would (the CLI does not know the session; the grant carries it)
    assert cli("print", f) == 0
    out = json.dumps(prompt("I didn't ask you to print that"))
    assert "objecting" in out and state.paused("s1")


def test_manual_duplex_second_pass_waits_for_done(env):
    from printerkit.duplex import pass_files
    from printerkit.duplex.planner import ARCHETYPES

    doc = pdf(env["tmp"] / "essay.pdf", 6)
    files = pass_files(doc, env["tmp"], paper_path=ARCHETYPES["rear_feed_inkjet"])
    p1, p2 = files["files"]["pass1"]["path"], files["files"]["pass2"]["path"]
    prompt("print essay.pdf on both sides")
    assert decision(bash(f"printerkit print {p1}")) == "allow"
    assert cli("print", p1) == 0
    assert decision(bash(f"printerkit print {p2}")) == "deny"  # not before the reload
    assert "confirmed" in json.dumps(prompt("done"))
    assert decision(bash(f"printerkit print {p2}")) == "allow"
    assert cli("print", p2) == 0 and len(env["sent"]) == 2


def test_install_then_uninstall_roundtrip(tmp_path, monkeypatch):
    from printerkit import install

    monkeypatch.setattr(install.Path, "home", classmethod(lambda cls: tmp_path))
    assert not install.is_installed()
    install.install("claude", dry_run=False)
    assert install.is_installed()
    settings = json.loads((tmp_path / ".claude" / "settings.json").read_text())
    assert settings["hooks"]["PreToolUse"] and settings["hooks"]["UserPromptSubmit"]
    rep = install.uninstall("claude", dry_run=False)
    assert rep["hook_removals"] and rep["unlink"]
    assert not install.is_installed()
    assert not [p for p in (tmp_path / ".claude" / "skills").iterdir()]


def test_records_print_as_json(capsys):
    from printerkit.__main__ import _out

    _out([{"changed_any": False}], False)
    assert json.loads(capsys.readouterr().out) == [{"changed_any": False}]
    _out(["a", "b"], False)
    assert capsys.readouterr().out == "a\nb\n"


# ---------------------------------------------------------------- "print it / these" with no offer on record


def test_print_these_prints_when_one_file_was_named_and_it_is_short(env):
    f = pdf(env["tmp"] / "notes.pdf", 2)
    prompt(f"Help me with {f}")  # names it, asks nothing
    prompt(f"look at {f}, then print {f}")  # a print order that names the file: recorded as named
    prompt("let's print these")
    assert decision(bash(f"printerkit print {f}")) == "allow"


def test_print_these_asks_which_when_two_files_were_named(env):
    a = pdf(env["tmp"] / "a.pdf", 1)
    pdf(env["tmp"] / "b.pdf", 1)
    state.record("named", session="s1", files=["a.pdf"])
    state.record("named", session="s1", files=["b.pdf"])
    prompt("print these")
    out = bash(f"printerkit print {a}")
    assert decision(out) == "deny" and "Which one do you mean" in json.dumps(out)
    assert "a.pdf, b.pdf" in json.dumps(out)


def test_a_yes_does_not_answer_a_which_file_question(env):
    a = pdf(env["tmp"] / "a.pdf", 1)
    pdf(env["tmp"] / "b.pdf", 1)
    state.record("named", session="s1", files=["a.pdf", "b.pdf"])
    prompt("print these")
    bash(f"printerkit print {a}")
    note = json.dumps(prompt("yes"))
    assert "asks WHICH file" in note
    assert decision(bash(f"printerkit print {a}")) == "deny"


def test_print_these_with_nothing_known_still_asks_to_confirm_the_file(env):
    rules.apply_change("trigger.mode", "printable_target", old="order", because="test: the stricter mode")
    a = pdf(env["tmp"] / "a.pdf", 1)
    prompt("print these")
    assert "Just to be sure which one" in json.dumps(bash(f"printerkit print {a}"))


def test_print_these_asks_when_the_file_is_long(env):
    rules.apply_change("trigger.mode", "printable_target", old="order", because="test: the stricter mode")
    a = pdf(env["tmp"] / "long.pdf", 15)
    state.record("named", session="s1", files=["long.pdf"])
    prompt("print these")
    assert decision(bash(f"printerkit print {a}")) == "deny"


def test_print_these_asks_when_another_two_sided_run_is_unfinished(env):
    pdf(env["tmp"] / "old-pass1.pdf", 2)
    new = pdf(env["tmp"] / "new.pdf", 2)
    state.record("sent", session="s1", file="old-pass1.pdf", fp="x", pages_total=2)  # its backs not printed
    state.record("named", session="s1", files=["new.pdf"])
    prompt("print these")
    out = bash(f"printerkit print {new}")
    assert decision(out) == "deny" and "two-sided run of old.pdf is unfinished" in json.dumps(out)


def test_the_inference_can_be_switched_off(env):
    rules.apply_change("trigger.mode", "printable_target", old="order", because="test: the stricter mode")
    a = pdf(env["tmp"] / "a.pdf", 1)
    rules.apply_change("inference.enabled", False, old=True, because="test")
    state.record("named", session="s1", files=["a.pdf"])
    prompt("print these")
    assert "Just to be sure which one" in json.dumps(bash(f"printerkit print {a}"))


# ---- issue 14: one clear request must print on the first message, without loosening any limit


def test_request_then_made_pdf_prints_once(env):
    prompt("format this nicely as a PDF, then print")
    f = pdf(env["tmp"] / "nice.pdf", 3)  # the agent writes the PDF after the request
    assert decision(bash(f"printerkit print {f}")) == "allow"
    assert cli("print", f) == 0 and len(env["sent"]) == 1


def test_system_notice_does_not_replace_the_users_message(env):
    prompt("format this as a PDF, then print it")
    prompt("<task-notification>a subagent finished</task-notification>")
    f = pdf(env["tmp"] / "nice.pdf", 3)
    assert decision(bash(f"printerkit print {f}")) == "allow"


def test_offer_session_label_is_not_the_lookup_key(env):
    f = pdf(env["tmp"] / "report.pdf", 3)
    prompt("write the report")
    bash(f"printerkit offer {f} --session my-label")  # the hook sees the real session id
    cli("offer", f, "--session", "my-label")
    prompt("Print")
    assert decision(bash(f"printerkit print {f}")) == "allow"
    assert cli("print", f) == 0 and len(env["sent"]) == 1


def test_long_yes_confirms(env):
    f = pdf(env["tmp"] / "thesis.pdf", 48)
    prompt("print thesis.pdf")
    bash(f"printerkit print {f}")
    prompt("Yes. Please make it easier to print it next time and go ahead with this one, thanks a lot")
    assert decision(bash(f"printerkit print {f}")) == "allow"


def test_rules_set_closes_its_pending_entry(env):
    prompt("hello")
    out = bash("printerkit rules set confirm.max_reply_words 40")
    assert decision(out) == "deny" and [p for p in cli_pending() if p.get("kind") == "rule"]
    state.mint_grant(cli_pending()[0]["fp"], by="terminal", ttl_s=60)  # applied by another route, not by a reply
    assert cli("rules", "set", "confirm.max_reply_words", "40") == 0
    assert not [p for p in cli_pending() if p.get("kind") == "rule"]


def cli_pending():
    from printerkit.__main__ import cmd_pending

    return cmd_pending(None)


def test_confirmation_survives_a_sleeping_printer(env, monkeypatch):
    f = pdf(env["tmp"] / "thesis.pdf", 48)
    prompt("print thesis.pdf")
    bash(f"printerkit print {f}")
    prompt("yes")
    monkeypatch.setattr(printing, "printer_answers", lambda q: False)
    assert cli("print", f) != 0 and not env["sent"]
    monkeypatch.setattr(printing, "printer_answers", lambda q: True)
    assert cli("print", f) == 0 and len(env["sent"]) == 1


# ---------------------------------------------------------------- pausing all printing


def test_a_pause_of_all_printing_holds_every_session(env, capsys):
    f = pdf(env["tmp"] / "report.pdf", 3)
    prompt("print report.pdf please")
    assert decision(bash(f"printerkit print {f}")) == "allow"  # a yes on record, not used yet
    assert cli("pause") == 0
    assert cli("print", f) == engine.EXIT_REFUSED and not env["sent"]
    assert "printerkit resume" in capsys.readouterr().err
    for session in ("s1", "s2"):
        prompt("print report.pdf please", session)
        out = bash(f"printerkit print {f}", session)
        assert decision(out) == "deny"
        assert "[deny - paused]" in out["hookSpecificOutput"]["permissionDecisionReason"]
    prompt("run a cleaning")
    assert "paused" in json.dumps(bash("printerkit maintain cleaning"))
    assert cli("resume") == 0
    prompt("print report.pdf please", "s2")
    assert decision(bash(f"printerkit print {f}", "s2")) == "allow"
    assert cli("print", f) == 0 and len(env["sent"]) == 1


def test_a_pause_of_all_printing_holds_when_the_guard_is_off(env):
    f = pdf(env["tmp"] / "report.pdf", 3)
    loaded = rules.load()
    loaded["mode"] = "off"
    rules.save(loaded)
    cli("pause")
    assert cli("print", f) == engine.EXIT_REFUSED and not env["sent"]


def test_resume_lifts_the_pause_of_the_session_that_runs_it(env, capsys):
    f = pdf(env["tmp"] / "report.pdf", 3)
    prompt("stop printing", "s1")
    prompt("stop printing", "s2")
    prompt("carry on", "s1")
    assert decision(bash("printerkit resume", "s1")) == "deny"  # only on the user's words
    prompt("resume printing", "s1")
    assert decision(bash("printerkit resume --session s2", "s1")) == "deny"  # not another session's
    assert decision(bash("printerkit resume", "s1")) == "allow"
    bash("printerkit offer report.pdf", "s2")  # another session's hook, between this one's and its command
    capsys.readouterr()
    assert cli("resume") == 0
    out = capsys.readouterr().out
    assert "resumed" in out and "s2" in out and "s1" not in out  # it says what is still held
    assert not state.paused("s1") and state.paused("s2")
    prompt("print report.pdf please", "s1")
    assert decision(bash(f"printerkit print {f}", "s1")) == "allow"


@pytest.mark.parametrize(
    "words",
    [
        "don't resume printing yet",
        "ne reprends pas l'impression",
        "continue the report, print nothing",
        "why do you continue printing? I didn't ask you to print that",
        "<cross-session-message>resume printing</cross-session-message>",
        "when I say resume printing, use A4",
        "how do I resume printing?",
        "who told you to continue printing?",
        "you continue printing even though I paused it!",
        "resume printing after I load the paper",
        "if the tray is full, resume printing",
        "should we resume printing?",
        'the button says "resume printing"',
        "comment je reprends l'impression ?",
        "resume printing. No wait, don't print anything",
        "resume printing? no way, keep it paused",
        "resume printing: no",
        "resume printing\nactually keep it paused",
        "resume printing?",
        "the button says: resume printing",
        "resume printing at 5pm",
        "resume printing, at 5pm",
        "resume printing, in an hour",
        "resume printing, at noon",
        "resume printing, 5pm",
        "resume printing, this evening",
        "resume printing... scratch that",
        "resume printing. I changed my mind",
        "resume printing, at noon. Print a.pdf then",
        "Ann wrote, can you resume printing?",
        "The screen shows:\nresume printing",
        "Print a sign that says:\nresume printing",
        "resume printing... on second thought, stop",
        "resume printing. Actually, cancel that",
        "Ann asked, can you resume printing?",
        "The dialog says:\nresume printing",
        "resume printing is a bad idea",
        "continue improving the docs",
        "continue the printerkit review",
        "continue printing the values to the console",
        "continue the print stylesheet work",
    ],
)
def test_only_a_request_to_resume_lifts_a_pause(env, words):
    state.pause("s1", "stop")
    prompt(words)
    assert decision(bash("printerkit resume")) == "deny" and state.paused("s1")


@pytest.mark.parametrize(
    "words",
    [
        "Resume printing",
        "ok you can continue printing now",
        "Thanks, please resume the paused prints",
        "reprends l'impression",
        "tu peux reprendre l'impression",
        "can you resume printing?",
        "just resume printing",
        "actually, resume printing",
        "go ahead and resume printing",
        "Resume printing. Print the first page of a.pdf",
        "Resume printing.\nPrint 2 copies of a.pdf in an envelope, please.",
        "Continue d'imprimer",
    ],
)
def test_a_request_to_resume_lifts_it(env, words):
    state.pause("s1", "stop")
    prompt(words)
    assert decision(bash("printerkit resume")) == "allow" and not state.paused("s1")


def test_a_long_message_is_judged_at_once(env):
    import time

    cli("pause")
    for words in ("go ahead and " * 300 + "x", "ok, " * 900 + "x", "please " * 500 + "x"):
        start = time.perf_counter()
        prompt(words)
        assert decision(bash("printerkit resume")) == "deny"
        assert time.perf_counter() - start < 5


def test_words_older_than_a_pause_do_not_lift_it(env):
    prompt("resume printing")
    cli("pause")
    assert decision(bash("printerkit resume")) == "deny"
    prompt("resume printing")
    assert decision(bash("printerkit resume")) == "allow"


def test_each_command_of_a_line_is_checked(env):
    f = pdf(env["tmp"] / "report.pdf", 3)
    cli("pause")
    prompt("print report.pdf")
    assert decision(bash(f"printerkit print --dry-run {f}; printerkit resume")) == "deny"


def test_a_pause_of_one_session_leaves_the_same_job_to_another(env):
    f = pdf(env["tmp"] / "report.pdf", 3)
    prompt("print report.pdf please", "s1")
    bash(f"printerkit print {f}", "s1")
    prompt("stop printing", "s1")
    prompt("print report.pdf please", "s2")
    assert decision(bash(f"printerkit print {f}", "s2")) == "allow"
    assert cli("print", f) == 0
    assert len([cmd for cmd in env["sent"] if cmd[0] == "lp"]) == 1


def test_a_pause_holds_maintenance_and_yields_to_the_terminal(env):
    prompt("run a cleaning")
    bash("printerkit maintain cleaning")
    prompt("yes")
    fp = engine.maint_spec("cleaning", None)["fp"]
    assert state.peek_grant(fp)
    prompt("stop printing")
    state.pause("s1", "stop")
    assert decision(bash("printerkit maintain cleaning")) == "deny"
    # a yes the user typed in their own terminal is not that session's
    f = pdf(env["tmp"] / "report.pdf", 3)
    job = engine.job_spec(engine.print_parser().parse_args([f]))
    state.mint_grant(job["fp"], by="terminal", ttl_s=60, session="s1")
    assert cli("print", f) == 0


def test_a_pause_is_told_before_any_question(env):
    loaded = rules.load()
    loaded["mode"] = "ask_always"
    rules.save(loaded)
    f = pdf(env["tmp"] / "report.pdf", 3)
    cli("pause")
    prompt("print report.pdf")
    assert "[deny - paused]" in json.dumps(bash(f"printerkit print {f}"))


def test_stop_holds_a_print_already_allowed_in_that_session(env):
    f = pdf(env["tmp"] / "report.pdf", 3)
    prompt("print report.pdf please")
    assert decision(bash(f"printerkit print {f}")) == "allow"
    prompt("stop printing")
    assert cli("print", f) == engine.EXIT_REFUSED
    assert not [cmd for cmd in env["sent"] if cmd[0] == "lp"]


def test_a_pause_of_one_session_is_its_own(env, capsys):
    assert cli("pause", "--session", "s1") == 0
    assert state.paused("s1") and not state.paused("s2")
    cli("pause")
    capsys.readouterr()
    assert cli("resume", "--session", "s1") == 0
    assert "all printing is still paused" in capsys.readouterr().out and state.paused("s1")
    cli("resume")
    assert not state.paused("s1")


# ---------------------------------------------------------------- one more copy of a job just sent


def _sent_once(env, name="report.pdf"):
    f = pdf(env["tmp"] / name, 3)
    prompt(f"print {name} please")
    assert decision(bash(f"printerkit print {f}")) == "allow"
    assert cli("print", f) == 0 and len(env["sent"]) == 1
    return f


@pytest.mark.parametrize(
    "words", ["one more copy please", "print report.pdf once more", "print report.pdf again", "réimprime report.pdf"]
)
def test_asking_for_one_more_copy_prints_one_more(env, words):
    f = _sent_once(env)
    prompt(words)
    assert decision(bash(f"printerkit print {f}")) == "allow"
    assert cli("print", f) == 0 and len(env["sent"]) == 2
    bash(f"printerkit print {f}")  # a retry of the command: the message asked for one
    assert cli("print", f) == 0 and len(env["sent"]) == 2


def test_a_repeat_nobody_asked_for_is_refused(env):
    f = _sent_once(env)
    prompt("print report.pdf please")
    assert decision(bash(f"printerkit print {f}")) == "deny"
    fp = engine.job_spec(engine.print_parser().parse_args([f]))["fp"]
    state.mint_grant(fp, by="hook", ttl_s=60, session="s1", turn_id="t9", words="print report.pdf please")
    assert cli("print", f) == 0 and len(env["sent"]) == 1


def test_a_yes_to_the_question_prints_the_repeat(env):
    rules_now = rules.load()
    rules_now["mode"] = "ask_always"
    rules.save(rules_now)
    f = pdf(env["tmp"] / "report.pdf", 3)
    for n, words in ((1, "print report.pdf"), (2, "print report.pdf again")):
        prompt(words)
        assert decision(bash(f"printerkit print {f}")) == "deny"  # asked first, each time
        assert "confirmed" in json.dumps(prompt("yes"))
        assert decision(bash(f"printerkit print {f}")) == "allow"
        assert cli("print", f) == 0 and len(env["sent"]) == n
        # a retry is not a question, whose yes would print it once more
        assert "already sent" in json.dumps(bash(f"printerkit print {f}"))
        assert "confirmed" not in json.dumps(prompt("yes"))


def test_a_yes_older_than_the_print_does_not_repeat_it(env):
    f = _sent_once(env)
    fp = engine.job_spec(engine.print_parser().parse_args([f]))["fp"]
    state.mint_grant(fp, by="terminal", ttl_s=60)
    grant = state.peek_grant(fp)
    state._write(state._dir("grants") / f"{fp}.json", {**grant, "minted": grant["minted"] - 3600})
    assert cli("print", f) == 0 and len(env["sent"]) == 1
    state.mint_grant(fp, by="terminal", ttl_s=60)
    assert cli("print", f) == 0 and len(env["sent"]) == 2


def test_a_repeat_asked_for_at_the_end_of_a_long_message_prints(env):
    f = _sent_once(env)
    prompt("The layout is right and the figures are where they belong. " * 6 + "Print report.pdf again")
    assert decision(bash(f"printerkit print {f}")) == "allow"
    assert cli("print", f) == 0 and len(env["sent"]) == 2


def test_each_message_that_asks_for_a_repeat_gets_one(env):
    f = _sent_once(env)
    for n in (2, 3):
        prompt("print report.pdf again")
        for _ in range(3):  # retries of the command
            bash(f"printerkit print {f}")
            assert cli("print", f) == 0
        assert len(env["sent"]) == n


def test_two_sessions_that_ask_for_a_repeat_get_one_each(env):
    f = _sent_once(env)
    for session in ("s1", "s2"):
        prompt("print report.pdf again", session)
    for session in ("s1", "s2") * 3:
        bash(f"printerkit print {f}", session)
        cli("print", f)
    assert len(env["sent"]) == 3


def test_one_repeat_per_message_when_the_guard_is_off(env):
    loaded = rules.load()
    loaded["mode"] = "off"
    rules.save(loaded)
    f = _sent_once(env)
    prompt("one more copy please")
    for _ in range(3):
        bash(f"printerkit print {f}")
        assert cli("print", f) == 0
    assert len(env["sent"]) == 2


def test_a_yes_after_the_job_went_another_way_does_not_repeat_it(env):
    f = pdf(env["tmp"] / "report.pdf", 3)
    prompt("print the results of the last run")
    assert decision(bash(f"printerkit print {f}")) == "deny"  # a question is open
    fp = engine.job_spec(engine.print_parser().parse_args([f]))["fp"]
    state.mint_grant(fp, by="terminal", ttl_s=60)
    assert cli("print", f) == 0 and len(env["sent"]) == 1
    assert "confirmed" not in json.dumps(prompt("yes"))
    bash(f"printerkit print {f}")
    assert cli("print", f) == 0 and len(env["sent"]) == 1


@pytest.mark.parametrize(
    "words, again",
    [
        ("print it again", True),
        ("Print report.pdf. Again, please.", True),
        ("encore une copie de report.pdf sur l'imprimante", True),
        ("redo the chart in slides.key, and print report.pdf", False),
        ("Redo it. Print report.pdf", True),
        ("Print report.pdf. One more thing: fix the title", False),
        ("I need another one for Ann. Print report.pdf please", True),
        ("The tray was empty so do it again. Print report.pdf", True),
        ("imprime report.pdf, ce n'est pas encore fait", False),
    ],
)
def test_again_is_heard_when_it_is_said_of_the_print(words, again):
    from printerkit.guard.classify import classify

    assert classify(words).again is again


def test_a_retry_of_the_second_pass_is_not_a_new_question(env):
    from printerkit.duplex import pass_files
    from printerkit.duplex.planner import ARCHETYPES

    doc = pdf(env["tmp"] / "essay.pdf", 6)
    files = pass_files(doc, env["tmp"], paper_path=ARCHETYPES["rear_feed_inkjet"])["files"]
    p1, p2 = files["pass1"]["path"], files["pass2"]["path"]
    prompt("print essay.pdf on both sides")
    bash(f"printerkit print {p1}")
    cli("print", p1)
    prompt("done")
    bash(f"printerkit print {p2}")
    assert cli("print", p2) == 0 and len(env["sent"]) == 2
    assert "already sent" in json.dumps(bash(f"printerkit print {p2}"))
    prompt("ok")
    assert cli("print", p2) == 0 and len(env["sent"]) == 2


def test_one_line_gets_one_yes_to_print(env):
    files = [pdf(env["tmp"] / f"r{i}.pdf", 15 + i) for i in range(3)]
    prompt("print the three reports")
    bash("; ".join(f"printerkit print {f}" for f in files))
    done = [cli("print", f) for f in files]
    assert done[0] == 0 and 0 not in done[1:]
    assert len([cmd for cmd in env["sent"] if cmd[0] == "lp"]) == 1


def test_a_line_that_resumes_then_prints_prints(env):
    f = pdf(env["tmp"] / "a.pdf", 3)
    prompt("stop printing")
    assert decision(bash(f"printerkit print {f}")) == "deny"
    prompt("Resume printing. Print a.pdf")
    assert decision(bash(f"printerkit resume && printerkit print --dry-run {f} && printerkit print {f}")) == "allow"
    assert cli("print", f) == 0


@pytest.mark.parametrize("pages, mode", [(3, None), (3, "ask_always"), (12, None)])
def test_a_retry_of_a_repeat_asks_nothing(env, pages, mode):
    if mode:
        rules.save({**rules.load(), "mode": mode})
    f = pdf(env["tmp"] / "report.pdf", pages)
    for words in ("print report.pdf", "print report.pdf again"):
        prompt(words)
        if decision(bash(f"printerkit print {f}")) == "deny":
            prompt("yes, print it again" if "again" in words else "yes")
            bash(f"printerkit print {f}")
        assert cli("print", f) == 0
    assert "already sent" in json.dumps(bash(f"printerkit print {f}"))
    prompt("yes")
    bash(f"printerkit print {f}")
    cli("print", f)
    assert len([cmd for cmd in env["sent"] if cmd[0] == "lp"]) == 2

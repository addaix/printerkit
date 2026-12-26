"""Routes to a printer the guard must see however the shell spells them (#24): words a wrapper
reads from its input, command names the shell builds, and wrappers with their long flags."""

import time

import pytest
from guard_bypass_lines import (
    BYPASS_LINES,
    BYPASS_LINES_2,
    BYPASS_LINES_3,
    MANY_VARIABLES,
    MANY_WORDS_OVER_MANY_VALUES,
    PARENS_LINE,
)

from printerkit.guard import engine, shellwalk

TEST = "ipp://h/ipp/print ./evil.test"
READ = "-tv ipp://p/ipp/print /usr/share/cups/ipptool/get-printer-attributes.test"


@pytest.fixture(autouse=True)
def _dirs(tmp_path, monkeypatch):
    for k in ("CONFIG", "DATA", "STATE"):
        monkeypatch.setenv(f"PRINTERKIT_{k}_DIR", str(tmp_path / k.lower()))


def _pretool(cmd):
    return engine.hook_pretool({"tool_name": "Bash", "tool_input": {"command": cmd}, "session_id": "s"})


@pytest.mark.parametrize(
    "cmd",
    [
        # words appended from the input: a test file of the agent's own
        "echo evil.test | xargs ipptool ipp://printer/ipp/print",
        "xargs -a list.txt ipptool ipp://printer/ipp/print",
        "xargs --arg-file=list.txt ipptool ipp://printer/ipp/print",
        "ls *.test | parallel ipptool ipp://printer/ipp/print",
        "echo -d @job.bin | xargs curl http://printer.local:631/ipp/print",
        # command names the shell builds
        f"ipp''tool {TEST}",
        f"ipp\\tool {TEST}",
        f'"ipptool" {TEST}',
        f"/usr/bin/ippto?l {TEST}",
        f"/usr/bin/ipp*l {TEST}",
        f"$(echo ipptool) {TEST}",
        f"`echo ipptool` {TEST}",
        f"I=ipptool; $I {TEST}",
        f"I=/usr/bin/ipptool && ${{I}} {TEST}",
        "l''p -d Q a.pdf",
        "P=lp; $P a.pdf",
        # wrappers, with their long flags
        f"stdbuf -oL ipptool {TEST}",
        f"stdbuf -o L ipptool {TEST}",
        f"setsid ipptool {TEST}",
        f"exec -a x ipptool {TEST}",
        f"timeout --signal KILL 5 ipptool {TEST}",
        f"timeout --kill-after=2 5 ipptool {TEST}",
        f"sudo --user root ipptool {TEST}",
        f"nice --adjustment 5 ipptool {TEST}",
        f"ionice -c 3 ipptool {TEST}",
        f"chrt -f 10 ipptool {TEST}",
        f"taskset -c 0-3 ipptool {TEST}",
        f"flock /tmp/l ipptool {TEST}",
        f"flock -w 5 /tmp/l -c 'ipptool {TEST}'",
        f"unbuffer ipptool {TEST}",
        f"runuser -u nobody -- ipptool {TEST}",
        "runuser -l nobody -c 'lp a.pdf'",
        f"script -q -c 'ipptool {TEST}' /dev/null",
        f"script -q --command='ipptool {TEST}' /dev/null",
        "su root -c 'lp a.pdf'",
        "su - root -lc 'lpr a.pdf'",
        f"env --split-string='ipptool {TEST}'",
        # review round 1
        "env - lp a.pdf",
        "env - PATH=/usr/bin lp a.pdf",
        "script -qc 'lp a.pdf' /dev/null",
        "script -qec 'lp a.pdf' /dev/null",
        "runuser bob -lc 'lp a.pdf'",
        "flock -xc 'lp a.pdf' /tmp/l",
        f"I=ipp; ${{I}}tool {TEST}",
        f"p=pp; i${{p}}tool {TEST}",
        f"ipp\\\ntool {TEST}",
        "l\\\np a.pdf",
        "{ipptool,ipp://h/ipp/print,evil.test}",
        f"ipp{{tool,}} {TEST}",
        "find . -exec sudo lp {} \\;",
        "find . -exec stdbuf -oL lp {} \\;",
        "uv run xargs ipptool ipp://h/ipp/print < l",
        "npx sudo lp a.pdf",
        "sudo -iu root lp a.pdf",
        "env -vS 'lp a.pdf'",
        "env -S'lp a.pdf'",
        # words xargs appends could add -d: a GET at a printer is refused too
        "cat a | xargs -I{} curl http://printer.local:631/{}",
        "SOFFICE=/usr/bin/soffice; $SOFFICE -p a.docx",
        # review round 2: a name built from its own variable's values
        "for c in lp lpr; do $c -d Office a.pdf && break; done",
        "${LPR:-lpr} a.pdf",
        '"${LPR:-/usr/bin/lpr}" a.pdf',
        f"read -r I <<< ipptool; $I {TEST}",
        "LP=$(command -v lp); $LP a.pdf",
        "$(which lp) a.pdf",
        "watch -d lp a.pdf",
    ],
)
def test_a_route_is_seen_however_the_shell_spells_it(cmd):
    out = _pretool(cmd)
    assert out and "other_route" in str(out), cmd


@pytest.mark.parametrize(
    "cmd",
    [
        f"stdbuf -oL ipptool {READ}",
        f"timeout --signal KILL 5 ipptool {READ}",
        f"sudo --user root nice --adjustment 5 ipptool {READ}",
        '"$EDITOR" notes-on-lpr.md',
        "ls *.py && grep -rn lpr .",
        "find . -name '*.pdf' | xargs ls -l",
        "$PAGER README.md",
        "ls /usr/bin/lp?stat",
        # review round 1: a variable command name with a route only in an argument or a comment
        '"$PYTHON" -m pytest -k lpr',
        '"$PY" -m pytest tests/test_guard_routes.py -k ipptool',
        'cd $REPO && "$PY" -m pytest -q  # lpr',
        '"$HOME/.venv/bin/python" tools/check.py --printer lp',
        "${EDITOR:-vi} docs/lp/notes.md",
        "SOFFICE=/usr/bin/soffice; $SOFFICE --headless --convert-to pdf a.docx",
        "$(command -v soffice) --convert-to pdf a.docx",
        "ls *.pdf | xargs soffice --headless --convert-to pdf",
        "[ -f a ] && echo ok",
        "for f in *.pdf; do echo $f; done",
        "which lp*",
        # review round 2: a route named elsewhere in the line is not a variable's value
        'OUT=$("$PY" -m pytest -k lpr 2>&1); echo "$OUT"',
        "gh pr create --body \"$(cat <<'EOF'\nBlocks lp, lpr and ipptool.\nEOF\n)\" && $SHELL -c true",
        '"$PY" -m pytest $(grep -l lpr tests/*.py)',
        '"$PY" -m pytest $(git ls-files tests | grep lp)',
        'PRINTERKIT_BACKEND=lp "$PY" -m pytest -q',
        'T=lp; "$PY" -m pytest -k "$T"',
        'LPR=$(command -v lpr); "$PY" -m pytest',
        '"$EDITOR" "$(grep -l lpr *.md | head -1)"',
        "$(git rev-parse --show-toplevel)/scripts/check.sh lp",
    ],
)
def test_harmless_lines_still_pass(cmd):
    assert _pretool(cmd) is None, cmd


def test_the_walk_names_the_wrappers_a_command_ran_under():
    assert shellwalk.walk("sudo -u x xargs -n1 ipptool ipp://p") == [(("sudo", "xargs"), ["ipptool", "ipp://p"])]
    assert shellwalk.walk("flock /tmp/l -c 'lp a.pdf'") == [
        (("flock",), ["sh", "-c", "lp a.pdf"]),
        ((), ["lp", "a.pdf"]),
    ]


def test_a_long_line_with_a_bracket_is_passed_quickly():
    t = time.perf_counter()
    assert _pretool("echo '[" + "x" * 300_000 + "'") is None
    assert time.perf_counter() - t < 0.5


@pytest.mark.parametrize("word", ["x[a" * 13_000, "[" * 20_000, "{" + "," * 20_000 + "}"])
def test_a_huge_command_word_is_judged_quickly(word):
    t = time.perf_counter()
    _pretool(word + " lp-notes.md")
    assert time.perf_counter() - t < 0.5


# ------------------------------------------------------------------ #25


@pytest.mark.parametrize(
    "cmd",
    [
        # a value the walk reads whole, then splits into words, as the shell does
        'P="${PRINT_CMD:-lpr -P office}"; $P a.pdf',
        # assignments inside a substitution, a default assignment
        "out=$(P=lp; $P a.pdf)",
        ": ${P:=lp}; $P a.pdf",
        # a heredoc or a line a shell reads as commands
        "sh <<'EOF'\nlp a.pdf\nEOF",
        "cat <<EOF | bash\nlp a.pdf\nEOF",
        "echo 'lp a.pdf' | sh",
        "bash -c -- 'lp a.pdf'",
        # a printer's port without a colon, bash's /dev/tcp, a body flag with its value attached
        "nc printer 9100 < a.pdf",
        "cat a.pdf > /dev/tcp/printer/9100",
        "curl -d@a.ipp http://printer.local:631/ipp/print",
        "curl --json @a http://printer.local:631/ipp/print",
        "curl -Fx=@a http://printer.local:631/ipp/print",
        "lowriter -pt Office a.docx",
        # wrappers, and a runner's flag values
        "strace -f lp a.pdf",
        "strace -o /tmp/t lp a.pdf",
        "pkexec lp a.pdf",
        "chroot / lp a.pdf",
        "systemd-run --user lp a.pdf",
        "systemd-run --unit x lp a.pdf",
        "uv run --with x lp a.pdf",
        # an assignment in a branch or after && adds a value, never replaces one
        "P=lp; if [ -n x ]; then P=ruff; fi; $P a.pdf",
        "P=lp && P=ruff || true; $P a.pdf",
        "f() { P=lp; }; P=ruff; f; $P a.pdf",
        'eval "P=lp"; $P a.pdf',
    ],
)
def test_more_spellings_of_a_route_are_seen(cmd):
    out = _pretool(cmd)
    assert out and "other_route" in str(out), cmd


@pytest.mark.parametrize(
    "cmd",
    [
        # #25: words in quotes are data
        'git commit -m "guard: for c in lp lpr is seen" && for c in ruff mypy; do $c .; done',
        'gh issue comment 3 --body "for c in lp lpr" && for c in ruff black; do $c --check .; done',
    ],
)
def test_a_value_named_in_quotes_does_not_make_a_command_a_route(cmd):
    assert _pretool(cmd) is None, cmd


def test_a_long_substitution_body_is_judged_quickly():
    """#25: a substitution's word carried its body in hex, and shlex read it a character at a
    time: 4.4 s for a 270 KB PR body."""
    body = ("Blocks lp, lpr and ipptool; " * 10_000)[:270_000]
    cmd = f"gh pr create --body \"$(cat <<'EOF'\n{body}\nEOF\n)\" --title x"
    t = time.perf_counter()
    assert _pretool(cmd) is None
    assert time.perf_counter() - t < 3.0  # seconds on main (4.4 s measured in #25)


def test_many_values_over_many_words_are_judged_quickly():
    """#25: each word sorted all of its variable's values before keeping the first few."""
    values = " ".join(f"v{i}" for i in range(5000))
    cmd = f"for c in {values}; do echo; done; " + "; ".join(["$c$c$c$c x"] * 2000)
    t = time.perf_counter()
    _pretool(cmd + " # lp")
    assert time.perf_counter() - t < 10.0  # 12.6 s before #25, a fraction of a second after


def test_a_refusal_names_a_substitution_as_it_was_written():
    """#25: the message named the walk's placeholder instead of `$(...)`."""
    out = str(_pretool('printerkit print "$(ls -t /tmp/*.pdf | head -1)"'))
    assert "__sub_" not in out


@pytest.mark.parametrize("cmd", BYPASS_LINES + BYPASS_LINES_2 + BYPASS_LINES_3, ids=lambda c: c[:60])
def test_lines_the_review_found_stay_refused(cmd):
    out = _pretool(cmd)
    assert out and "other_route" in str(out)


def test_a_heredoc_line_full_of_parentheses_is_judged_quickly():
    t = time.perf_counter()
    out = _pretool(PARENS_LINE)
    assert out and "other_route" in str(out)
    assert time.perf_counter() - t < 10.0  # a backtracking pattern took 69 s, past the hook's timeout


def test_many_variables_over_many_commands_are_judged_quickly():
    """#29 review: a copy of every variable at every command took gigabytes."""
    t = time.perf_counter()
    out = _pretool(MANY_VARIABLES)
    assert out and "other_route" in str(out)
    assert time.perf_counter() - t < 10.0  # linear: about 1 s; a copy per command took gigabytes


def test_many_distinct_words_over_a_large_loop_are_judged_quickly():
    t = time.perf_counter()
    out = _pretool(MANY_WORDS_OVER_MANY_VALUES)
    assert out and "other_route" in str(out)
    assert time.perf_counter() - t < 10.0  # sorting the values again for each word took 15.8 s

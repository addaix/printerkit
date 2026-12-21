"""Routes to a printer the guard must see however the shell spells them (#24): words a wrapper
reads from its input, command names the shell builds, and wrappers with their long flags."""

import pytest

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

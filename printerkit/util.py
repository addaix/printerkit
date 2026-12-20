"""Small shared helpers: where printerkit keeps its files, and running system commands.

Stdlib only, so the guard hook can import it on every tool call without cost.

>>> config_dir({'PRINTERKIT_CONFIG_DIR': '/x/cfg'})
PosixPath('/x/cfg')
>>> data_dir({'PRINTERKIT_DATA_DIR': '/x/data'}) / 'manuals'
PosixPath('/x/data/manuals')
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

APP = "printerkit"
DEFAULT_TIMEOUT = 20.0


class PrinterkitError(RuntimeError):
    """An error worth showing to the user as is (no traceback)."""


def _env(env):
    return os.environ if env is None else env


def config_dir(env=None) -> Path:
    """Where the user's rules live: ``$PRINTERKIT_CONFIG_DIR``, else ``$XDG_CONFIG_HOME/printerkit``, else ``~/.config/printerkit``."""
    env = _env(env)
    if env.get("PRINTERKIT_CONFIG_DIR"):
        return Path(env["PRINTERKIT_CONFIG_DIR"])
    base = env.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return Path(base) / APP


def data_dir(env=None) -> Path:
    """Where manuals, device profiles and logs live: ``$PRINTERKIT_DATA_DIR``, else ``$XDG_DATA_HOME/printerkit``, else ``~/.local/share/printerkit``."""
    env = _env(env)
    if env.get("PRINTERKIT_DATA_DIR"):
        return Path(env["PRINTERKIT_DATA_DIR"])
    base = env.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")
    return Path(base) / APP


def state_dir(env=None) -> Path:
    """Short-lived per-session state (the user's last prompt, pending confirmations)."""
    env = _env(env)
    if env.get("PRINTERKIT_STATE_DIR"):
        return Path(env["PRINTERKIT_STATE_DIR"])
    base = env.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache")
    return Path(base) / APP


def have(program: str) -> bool:
    """True if ``program`` is on the PATH."""
    return shutil.which(program) is not None


#: Where CUPS keeps ipptool's own test files: only a folder the system protects, since a user-owned one
#: (Homebrew's, /usr/local) could hold a test file an agent wrote.
IPPTOOL_DIRS = ("/usr/share/cups/ipptool",)


def run(cmd, *, timeout: float = DEFAULT_TIMEOUT, check: bool = True, cwd=None) -> str:
    """Run ``cmd`` (a list) and return its stdout; raise :class:`PrinterkitError` with stderr on failure."""
    if not have(cmd[0]):
        raise PrinterkitError(f"`{cmd[0]}` is not installed or not on the PATH")
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False, cwd=cwd)
    except subprocess.TimeoutExpired as e:
        raise PrinterkitError(f"`{' '.join(cmd)}` did not answer within {timeout:g} s") from e
    if check and p.returncode != 0:
        raise PrinterkitError(f"`{' '.join(cmd)}` failed: {(p.stderr or p.stdout).strip()}")
    return p.stdout


def run_for(cmd, seconds: float) -> str:
    """Run a command that never exits (``dns-sd -B``) for ``seconds`` and return what it printed.

    macOS has no ``timeout`` command, and ``dns-sd`` buffers its output when piped, so it is
    stopped with SIGINT, which makes it flush.
    """
    if not have(cmd[0]):
        return ""
    import signal

    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    time.sleep(seconds)
    proc.send_signal(signal.SIGINT)
    try:
        out, _ = proc.communicate(timeout=3)
    except subprocess.TimeoutExpired:  # pragma: no cover
        proc.kill()
        out, _ = proc.communicate()
    return out or ""


def eprint(*args):
    print(*args, file=sys.stderr)

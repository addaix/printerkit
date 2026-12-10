"""Hook entry point for agent harnesses: ``printerkit-guard`` (or ``printerkit guard``) reads the hook JSON on stdin.

Claude Code: register it for ``UserPromptSubmit`` and for ``PreToolUse`` (``printerkit install
claude`` writes both). Any event other than those two, and any input it cannot read, produces no
output and exit 0: a broken guard must not block unrelated work, while every print still needs a
grant the CLI checks on its own.
"""

from __future__ import annotations

import json
import sys


def handle(payload: dict, env=None) -> dict | None:
    from . import engine

    event = payload.get("hook_event_name") or ""
    if event == "UserPromptSubmit":
        return engine.hook_prompt(payload, env)
    if event == "PreToolUse":
        return engine.hook_pretool(payload, env)
    return None


def main(argv=None) -> int:
    try:
        payload = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        return 0
    try:
        out = handle(payload)
    except Exception as e:  # noqa: BLE001 - never crash the harness; the CLI still refuses without a grant
        sys.stderr.write(f"printerkit guard: {type(e).__name__}: {e}\n")
        return 0
    if out:
        sys.stdout.write(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())

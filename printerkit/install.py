"""Install printerkit into an agent harness (hooks, skills, the ``printer`` agent), and check the installation.

``printerkit install claude --dry-run`` shows what would change; without ``--dry-run`` it backs up
the settings file and writes. Skills and the agent are linked, not copied, so an upgrade of the
package upgrades them.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

HOOK_MATCHER = "Bash|Write|Edit|MultiEdit|NotebookEdit|mcp__.*"


def bundled_dir(kind: str) -> Path:
    """``skills`` or ``agents``: inside the installed package, else at the repository root (editable installs)."""
    here = Path(__file__).resolve().parent
    for cand in (here / "_bundled" / kind, here.parent / kind):
        if cand.is_dir():
            return cand
    raise FileNotFoundError(f"printerkit's {kind} folder was not found")


def hook_command() -> str:
    return f"{sys.executable} -m printerkit.guard.hook"


def _claude_home(scope: str) -> Path:
    return Path.cwd() / ".claude" if scope == "project" else Path.home() / ".claude"


def _has_hook(entries: list, command: str) -> bool:
    return any(h.get("command") == command for e in entries for h in e.get("hooks", []))


def plan_claude(scope: str = "user") -> dict:
    home = _claude_home(scope)
    settings_path = home / "settings.json"
    settings = json.loads(settings_path.read_text()) if settings_path.exists() else {}
    cmd = hook_command()
    hooks = settings.setdefault("hooks", {})
    changes = []
    if not _has_hook(hooks.get("UserPromptSubmit", []), cmd):
        hooks.setdefault("UserPromptSubmit", []).append({"hooks": [{"type": "command", "command": cmd, "timeout": 10}]})
        changes.append("hook UserPromptSubmit -> printerkit guard")
    if not _has_hook(hooks.get("PreToolUse", []), cmd):
        hooks.setdefault("PreToolUse", []).append(
            {"matcher": HOOK_MATCHER, "hooks": [{"type": "command", "command": cmd, "timeout": 15}]}
        )
        changes.append(f"hook PreToolUse ({HOOK_MATCHER}) -> printerkit guard")
    links = []
    for kind, sub in (("skills", "skills"), ("agents", "agents")):
        src_dir = bundled_dir(kind)
        for src in sorted(src_dir.iterdir()):
            if src.name.startswith("."):
                continue
            dst = home / sub / src.name
            if dst.is_symlink() and os.path.realpath(dst) == str(src.resolve()):
                continue
            links.append({"from": str(src), "to": str(dst), "exists": dst.exists() or dst.is_symlink()})
    return {"settings_path": str(settings_path), "settings": settings, "changes": changes, "links": links}


def install(harness: str, *, dry_run: bool = True, scope: str = "user") -> dict:
    if harness != "claude":
        raise ValueError("only 'claude' is automated so far; see harnesses/ for the others")
    plan = plan_claude(scope)
    report = {
        "settings": plan["settings_path"],
        "hook_changes": plan["changes"],
        "links": [f"{lk['to']} -> {lk['from']}{' (exists: skipped)' if lk['exists'] else ''}" for lk in plan["links"]],
        "dry_run": dry_run,
    }
    if dry_run:
        return report
    sp = Path(plan["settings_path"])
    if plan["changes"]:
        sp.parent.mkdir(parents=True, exist_ok=True)
        if sp.exists():
            shutil.copy2(sp, sp.with_name(f"settings.json.bak-printerkit-{time.strftime('%Y%m%d%H%M%S')}"))
        sp.write_text(json.dumps(plan["settings"], indent=2) + "\n")
    for lk in plan["links"]:
        if not lk["exists"]:
            Path(lk["to"]).parent.mkdir(parents=True, exist_ok=True)
            os.symlink(lk["from"], lk["to"])
    return report


def uninstall(harness: str, *, dry_run: bool = True, scope: str = "user") -> dict:
    """Undo :func:`install`: remove printerkit's hook entries and the links that point into printerkit.

    Leaves the user's printers, rules, ledger and manuals in place (they are data, not the installation).
    """
    if harness != "claude":
        raise ValueError("only 'claude' is automated so far")
    home = _claude_home(scope)
    sp = home / "settings.json"
    settings = json.loads(sp.read_text()) if sp.exists() else {}
    cmd = hook_command()
    removed = []
    for event, entries in list(settings.get("hooks", {}).items()):
        kept = []
        for e in entries:
            hooks = [
                h
                for h in e.get("hooks", [])
                if "printerkit.guard.hook" not in str(h.get("command", "")) and h.get("command") != cmd
            ]
            if len(hooks) != len(e.get("hooks", [])):
                removed.append(f"hook {event}")
            if hooks:
                kept.append(dict(e, hooks=hooks))
        settings["hooks"][event] = kept
    links = []
    for kind in ("skills", "agents"):
        src_dir = bundled_dir(kind)
        for src in sorted(src_dir.iterdir()):
            dst = home / kind / src.name
            if dst.is_symlink() and os.path.realpath(dst) == str(src.resolve()):
                links.append(str(dst))
    report = {"settings": str(sp), "hook_removals": removed, "unlink": links, "dry_run": dry_run}
    if dry_run:
        return report
    if removed:
        shutil.copy2(sp, sp.with_name(f"settings.json.bak-printerkit-{time.strftime('%Y%m%d%H%M%S')}"))
        sp.write_text(json.dumps(settings, indent=2) + "\n")
    for link in links:
        os.unlink(link)  # a symlink this installer made; the target stays
    return report


def is_installed(scope: str = "user") -> bool:
    """True when the hooks and every link are in place (the catalogue's "is it installed" check)."""
    plan = plan_claude(scope)
    return not plan["changes"] and not plan["links"]


def _canary(payload: dict) -> dict:
    p = subprocess.run(
        [sys.executable, "-m", "printerkit.guard.hook"],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    try:
        return json.loads(p.stdout) if p.stdout.strip() else {}
    except ValueError:
        return {"error": p.stdout[:200] + p.stderr[:200]}


def doctor() -> list:
    """Checks, each ``[ok|!!] what``."""
    from . import printers
    from .guard import rules

    out = []

    def check(ok, text):
        out.append(f"{'ok' if ok else '!!'} {text}")

    plan = plan_claude("user")
    check(
        not plan["changes"],
        "Claude Code hooks installed" + (f" (missing: {plan['changes']})" if plan["changes"] else ""),
    )
    check(not [lk for lk in plan["links"] if not lk["exists"]], "skills and the printer agent linked")
    deny = _canary(
        {
            "hook_event_name": "PreToolUse",
            "session_id": "doctor",
            "tool_name": "Bash",
            "tool_input": {"command": "lp -d X /tmp/x.pdf"},
        }
    )
    check(deny.get("hookSpecificOutput", {}).get("permissionDecision") == "deny", "the guard blocks a raw `lp`")
    calm = _canary(
        {
            "hook_event_name": "PreToolUse",
            "session_id": "doctor",
            "tool_name": "Bash",
            "tool_input": {"command": "lpstat -p"},
        }
    )
    check(not calm, "the guard lets `lpstat` through")
    reg = printers.load()
    check(bool(reg.get("printers")), f"printers registered: {', '.join(reg.get('printers', {})) or 'none'}")
    r = rules.load()
    check(
        True,
        f"rules: mode {r['mode']}, {r['limits']['max_pages']} pages per request, "
        f"{r['limits']['pages_per_day']} per day",
    )
    for tool in ("lp", "lpstat", "ipptool", "curl"):
        check(shutil.which(tool) is not None, f"{tool} available")
    return out

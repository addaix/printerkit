"""The guard's working memory: the user's latest turn per session, pending questions, single-use grants, and the ledger.

Short-lived state (turns, pendings, grants, pauses) lives in the state folder; the ledger of every
decision, print and rule change lives in the data folder. Files are written with mode 0600.

A **grant** is permission for one job fingerprint, written only by the hook (from the user's words
or their reply) or by ``printerkit approve`` in the user's own terminal. The CLI prints only when it
finds an unspent grant for the exact job; it deletes the grant before sending.

>>> fp = fingerprint({'queue': 'Office', 'file_sha': 'ab12', 'copies': 1})
>>> len(fp)
16
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
import uuid
from pathlib import Path

from ..util import data_dir, state_dir


def _dir(kind: str, env=None) -> Path:
    d = state_dir(env) / kind
    d.mkdir(parents=True, exist_ok=True)
    return d


def _safe(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]", "_", s or "nosession")


def _write(path: Path, obj):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False))
    os.chmod(tmp, 0o600)
    tmp.replace(path)


def _read(path: Path):
    try:
        return json.loads(path.read_text())
    except (FileNotFoundError, ValueError):
        return None


def fingerprint(job: dict) -> str:
    """A stable id for a job: same printer, same file content, same options -> same fingerprint."""
    canon = json.dumps({k: job.get(k) for k in sorted(job) if k not in ("path", "pages", "file")}, sort_keys=True)
    return hashlib.sha256(canon.encode()).hexdigest()[:16]


# ------------------------------------------------------------------ turns


def save_turn(session: str, record: dict, env=None):
    record = dict(record, session=session, time=time.time(), turn=record.get("turn") or uuid.uuid4().hex[:8])
    _write(_dir("turns", env) / f"{_safe(session)}.json", record)
    return record


def turn(session: str, env=None) -> dict:
    return _read(_dir("turns", env) / f"{_safe(session)}.json") or {}


# ------------------------------------------------------------------ pending questions and offers


def save_pending(session: str, item: dict, env=None) -> dict:
    """One open question (or offer) per session: a new one replaces the old."""
    item = dict(item, id=item.get("id") or "pk-" + uuid.uuid4().hex[:4], session=session, time=time.time())
    _write(_dir("pending", env) / f"{_safe(session)}.json", item)
    return item


def pending(session: str, env=None) -> dict:
    return _read(_dir("pending", env) / f"{_safe(session)}.json") or {}


def find_pending(pid: str, env=None) -> dict:
    for p in _dir("pending", env).glob("*.json"):
        item = _read(p) or {}
        if item.get("id") == pid:
            return item
    return {}


def close_pending(session: str, env=None):
    p = _dir("pending", env) / f"{_safe(session)}.json"
    if p.exists():
        p.unlink()


def close_pending_where(match, env=None) -> list:
    """Close every pending item for which ``match(item)`` is true; the ids closed."""
    closed = []
    for f in _dir("pending", env).glob("*.json"):
        item = _read(f) or {}
        if item and match(item):
            f.unlink(missing_ok=True)
            closed.append(item.get("id"))
    return closed


def note_hook_session(session: str, env=None):
    """Remember the session id a hook just saw, so a CLI call from that session can file under it."""
    _write(_dir("turns", env) / "_hook_session.json", {"session": session, "time": time.time()})


def hook_session(*, max_age_s: float = 60, env=None) -> str:
    """The session id the last hook saw within ``max_age_s`` seconds, or ``""``."""
    rec = _read(_dir("turns", env) / "_hook_session.json") or {}
    return rec.get("session", "") if time.time() - rec.get("time", 0) <= max_age_s else ""


def restore_grant(permit: dict, env=None):
    """Put back a grant that a send consumed but did not use (the printer check stopped it)."""
    if permit.get("fp") and permit.get("expires", 0) > time.time():
        _write(_dir("grants", env) / f"{permit['fp']}.json", permit)


# ------------------------------------------------------------------ grants


def mint_grant(
    fp: str,
    *,
    by: str,
    ttl_s: int,
    session: str = "",
    turn_id: str = "",
    words: str = "",
    again: bool = False,
    env=None,
):
    """Store a single-use yes for ``fp``. ``again``: the words ask for a repeat of a job already sent."""
    _write(
        _dir("grants", env) / f"{fp}.json",
        {
            "fp": fp,
            "by": by,
            "session": session,
            "turn": turn_id,
            "words": words[:300],
            "again": again,
            "minted": time.time(),
            "expires": time.time() + ttl_s,
        },
    )


def take_grant(fp: str, env=None) -> dict:
    """The unspent, unexpired grant for ``fp``, deleted as it is returned (single use); ``{}`` if none."""
    p = _dir("grants", env) / f"{fp}.json"
    g = _read(p)
    if not g:
        return {}
    p.unlink(missing_ok=True)
    return g if g.get("expires", 0) > time.time() else {}


def peek_grant(fp: str, env=None) -> dict:
    g = _read(_dir("grants", env) / f"{fp}.json") or {}
    return g if g.get("expires", 0) > time.time() else {}


# ------------------------------------------------------------------ pause


#: the session name a pause of all printing is filed under
_ALL_SESSIONS = "all"


def pause(session: str, why: str, env=None):
    _write(_dir("paused", env) / f"{_safe(session)}.json", {"since": time.time(), "why": why})


def resume(session: str, env=None):
    p = _dir("paused", env) / f"{_safe(session)}.json"
    if p.exists():
        p.unlink()


def paused(session: str, env=None) -> dict:
    """The pause that holds ``session``: its own, else the one of all printing; ``{}`` if neither."""
    folder = _dir("paused", env)
    return _read(folder / f"{_safe(session)}.json") or _read(folder / f"{_ALL_SESSIONS}.json") or {}


def _paused_sessions(env=None) -> list:
    """The sessions with a pause of their own (as their file names spell them), not the pause of all."""
    return sorted(p.stem for p in _dir("paused", env).glob("*.json") if p.stem != _ALL_SESSIONS)


# ------------------------------------------------------------------ ledger


def ledger_path(env=None) -> Path:
    d = data_dir(env)
    d.mkdir(parents=True, exist_ok=True)
    return d / "ledger.jsonl"


def record(event: str, env=None, **fields) -> dict:
    entry = dict(fields, event=event, time=time.time(), when=time.strftime("%Y-%m-%dT%H:%M:%S"))
    with open(ledger_path(env), "a") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry


def ledger(n: int = 50, *, event: str | None = None, env=None) -> list:
    try:
        lines = ledger_path(env).read_text().splitlines()
    except FileNotFoundError:
        return []
    rows = [json.loads(x) for x in lines if x.strip()]
    if event:
        rows = [r for r in rows if r.get("event") == event]
    return rows[-n:]


def sends(*, since_s: float, env=None) -> list:
    cutoff = time.time() - since_s
    return [r for r in ledger(100000, event="sent", env=env) if r.get("time", 0) >= cutoff]


def pages_sent(*, since_s: float = 86400, turn_id: str | None = None, env=None) -> int:
    rows = sends(since_s=since_s, env=env)
    if turn_id is not None:
        rows = [r for r in rows if r.get("turn") == turn_id]
    return sum(int(r.get("pages_total") or 0) for r in rows)


def last_send(fp: str, *, within_s: float, env=None) -> dict:
    for r in reversed(sends(since_s=within_s, env=env)):
        if r.get("fp") == fp:
            return r
    return {}

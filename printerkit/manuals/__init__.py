"""Printer manuals: fetch them per model, keep them on this machine, refresh them, and find the page that answers a question.

Manuals are the manufacturer's copyright, so printerkit never ships them: it fetches them into the
user's own data folder (``~/.local/share/printerkit/manuals/<vendor>/<model>/``) and shows the user
the manual's own words and pictures from there.

A manual folder holds the fetched files and ``manifest.json`` (each URL with its sha256, size,
ETag and Last-Modified). :func:`refresh` asks the server only for what changed (conditional GETs)
and returns the difference, which is what a scheduled refresh job reports.

Sources (one function per kind, picked by :func:`fetch`):

- ``canon-ij``: Canon's inkjet web manuals (``ij.manual.canon``), crawled within the model's pages.
- ``url``: any list of direct URLs (a PDF user guide, a protocol spec).

>>> canon_seed_urls('G3020 series')[0]
'https://ij.manual.canon/ij/webmanual/Manual/All/G3020%20series/EN/CNT/Top.html'
>>> slug('Canon', 'G3020 series')
'canon/g3020-series'
"""

from __future__ import annotations

import hashlib
import html
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from ..util import PrinterkitError, data_dir

USER_AGENT = "printerkit (manual mirror; +https://github.com/addaix/printerkit)"
CANON_ROOT = "https://ij.manual.canon/ij/webmanual/"
DEFAULT_DELAY = 0.3  # seconds between requests: be polite to the manufacturer's server
MAX_FILES = 5000
ASSET = re.compile(r"\.(png|gif|jpe?g|svg|css)$", re.IGNORECASE)


def slug(vendor: str, model: str) -> str:
    norm = lambda s: re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")
    return f"{norm(vendor)}/{norm(model)}"


def manuals_dir(env=None) -> Path:
    return data_dir(env) / "manuals"


def manual_dir(vendor: str, model: str, *, env=None) -> Path:
    return manuals_dir(env) / slug(vendor, model)


# ---------------------------------------------------------------- fetching


def _get(url, *, etag=None, modified=None, timeout=30):
    """``(status, body, headers)``; 304 when unchanged since ``etag``/``modified``."""
    headers = {"User-Agent": USER_AGENT}
    if etag:
        headers["If-None-Match"] = etag
    if modified:
        headers["If-Modified-Since"] = modified
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=timeout) as r:
            return r.status, r.read(), dict(r.headers)
    except urllib.error.HTTPError as e:
        return e.code, b"", dict(e.headers or {})


def _looks_like_error_page(body: bytes, url: str) -> bool:
    """Canon's file server answers a dead PDF link with HTTP 200 and a tiny "AccessDeny" HTML page."""
    return url.lower().endswith(".pdf") and not body.startswith(b"%PDF")


def canon_seed_urls(model: str, *, lang: str = "EN") -> list[str]:
    q = urllib.parse.quote(model)
    return [
        f"{CANON_ROOT}Manual/All/{q}/{lang}/CNT/Top.html",
        f"{CANON_ROOT}PrinterDriver/M/{q}/1.0/{lang}/PPG/Top.html",
        f"{CANON_ROOT}PrinterDriver/W/{q}/1.0/{lang}/PPG/Top.html",
        f"{CANON_ROOT}ErrorCode/{q}/{lang}/ERR/err_contents0100.html",
    ]


def _store(root: Path, rel: str, body: bytes) -> str:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body)
    return hashlib.sha256(body).hexdigest()


def crawl(seeds, out_dir, *, in_scope, root_url, delay=DEFAULT_DELAY, max_files=MAX_FILES, previous=None):
    """Breadth-first mirror of the pages reachable from ``seeds`` for which ``in_scope(url)`` holds, plus their images.

    ``previous`` (an earlier manifest's ``files``) turns it into a refresh: each URL is asked with its
    ETag/Last-Modified and a 304 keeps the stored copy.
    """
    out_dir = Path(out_dir)
    previous = previous or {}
    todo, seen, files = list(seeds), set(), {}
    while todo and len(files) < max_files:
        url = todo.pop(0).split("#")[0]
        if url in seen:
            continue
        seen.add(url)
        old = previous.get(url, {})
        status, body, headers = _get(url, etag=old.get("etag"), modified=old.get("last_modified"))
        rel = (
            urllib.parse.unquote(url[len(root_url) :]) if url.startswith(root_url) else urllib.parse.quote(url, safe="")
        )
        if status == 304 and old.get("sha256"):
            files[url] = dict(old, checked=_now())
            body = (out_dir / old["path"]).read_bytes() if (out_dir / old["path"]).exists() else b""
        elif status == 200 and not _looks_like_error_page(body, url):
            files[url] = {
                "path": rel,
                "sha256": _store(out_dir, rel, body),
                "bytes": len(body),
                "etag": headers.get("ETag", ""),
                "last_modified": headers.get("Last-Modified", ""),
                "checked": _now(),
            }
        else:
            files[url] = {"error": f"HTTP {status}"}
            continue
        if url.endswith((".html", ".htm")) or b"<html" in body[:2000].lower():
            for ref in re.findall(rb'(?:href|src)="([^"]+)"', body):
                nxt = urllib.parse.urljoin(url, ref.decode("utf-8", "ignore").replace(" ", "%20")).split("#")[0]
                if nxt not in seen and (in_scope(nxt) or (nxt.startswith(root_url) and ASSET.search(nxt))):
                    todo.append(nxt)
        time.sleep(delay)
    return files


def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def fetch(
    vendor: str,
    model: str,
    *,
    source: str = "auto",
    urls=None,
    lang: str = "EN",
    env=None,
    delay: float = DEFAULT_DELAY,
    max_files: int = MAX_FILES,
) -> dict:
    """Fetch (or refresh) a model's manual into the user's data folder; returns the change report."""
    d = manual_dir(vendor, model, env=env)
    man_path = d / "manifest.json"
    old = json.loads(man_path.read_text()) if man_path.exists() else {}
    previous = old.get("files", {})
    if source == "auto":
        source = "canon-ij" if vendor.lower() == "canon" and not urls else "url"
    if source == "canon-ij":
        q = urllib.parse.quote(model)
        scope = lambda u: u.startswith(CANON_ROOT) and q in u and f"/{lang}/" in u
        files = crawl(
            canon_seed_urls(model, lang=lang),
            d / "web",
            in_scope=scope,
            root_url=CANON_ROOT,
            delay=delay,
            max_files=max_files,
            previous=previous,
        )
    elif source == "url":
        urls = list(urls or old.get("urls") or [])
        if not urls:
            raise PrinterkitError("give the manual's URL(s): printerkit manuals fetch VENDOR MODEL --url URL")
        files = crawl(
            urls,
            d / "files",
            in_scope=lambda u: False,
            root_url="\x00",
            delay=delay,
            max_files=max_files,
            previous=previous,
        )
    else:
        raise PrinterkitError(f"unknown manual source {source!r} (canon-ij, url)")
    report = diff(previous, files)
    manifest = {
        "vendor": vendor,
        "model": model,
        "source": source,
        "lang": lang,
        "urls": urls or [],
        "fetched": _now(),
        "files": files,
        "last_change": report if report["changed_any"] else old.get("last_change"),
    }
    d.mkdir(parents=True, exist_ok=True)
    man_path.write_text(json.dumps(manifest, indent=1))
    if source == "canon-ij":
        build_index(d)
    return dict(report, folder=str(d))


def diff(old: dict, new: dict) -> dict:
    """What changed between two manifests' ``files``: added, changed, removed, failed URLs."""
    ok = lambda m: {u: v["sha256"] for u, v in m.items() if "sha256" in v}
    a, b = ok(old), ok(new)
    added = sorted(set(b) - set(a))
    removed = sorted(set(a) - set(b))
    changed = sorted(u for u in set(a) & set(b) if a[u] != b[u])
    failed = sorted(u for u, v in new.items() if "error" in v)
    return {
        "files": len(b),
        "added": added,
        "changed": changed,
        "removed": removed,
        "failed": failed,
        "changed_any": bool(old) and bool(added or changed or removed),
    }


# ---------------------------------------------------------------- reading


def html_to_text(raw: str) -> tuple[str, str]:
    """``(title, text)`` of a manual page: the main content only, one line per block."""
    title = re.search(r"<title>(.*?)</title>", raw, re.DOTALL)
    main = re.search(r'id="main"(.*)', raw, re.DOTALL)
    t = main.group(1) if main else raw
    t = re.sub(r"<script.*?</script>|<style.*?</style>", "", t, flags=re.DOTALL)
    t = re.sub(r"<img[^>]*alt=\"([^\"]+)\"[^>]*>", r" [image: \1] ", t)
    t = re.sub(r"<(br|p|li|h\d|tr|div|dt|dd)[^>]*>", "\n", t)
    t = html.unescape(re.sub(r"<[^>]+>", " ", t))
    t = re.sub(r"[ \t]+", " ", t)
    lines = [line.strip() for line in t.splitlines() if line.strip() and line.strip() not in {">", "<"}]
    if "Page top" in lines:  # Canon pages end with "Page top", a breadcrumb and the copyright
        lines = lines[: lines.index("Page top")]
    t = "\n".join(line for line in lines if not line.startswith("\u00a9"))
    name = html.unescape(re.sub(r"\s+", " ", title.group(1))).strip() if title else ""
    return name, t


def build_index(folder) -> Path:
    """``index.json``: each HTML page's title, path and first lines, for search."""
    folder = Path(folder)
    rows = []
    for p in sorted((folder / "web").rglob("*.htm*")):
        title, text = html_to_text(p.read_text(encoding="utf-8", errors="ignore"))
        if text:
            rows.append({"path": str(p.relative_to(folder)), "title": title, "text": text[:4000]})
    out = folder / "index.json"
    out.write_text(json.dumps(rows, indent=0))
    return out


def search(vendor: str, model: str, query: str, *, limit: int = 5, env=None) -> list[dict]:
    """Manual pages that best match ``query`` (word overlap, title words count triple)."""
    folder = manual_dir(vendor, model, env=env)
    idx = folder / "index.json"
    if not idx.exists():
        raise PrinterkitError(
            f"no manual stored for {vendor} {model}: run `printerkit manuals fetch {vendor} '{model}'`"
        )
    words = [w for w in re.findall(r"\w+", query.lower()) if len(w) > 2]
    scored = []
    for row in json.loads(idx.read_text()):
        title, text = row["title"].lower(), row["text"].lower()
        score = sum(3 * title.count(w) + min(text.count(w), 5) for w in words)
        if score:
            scored.append((score, row))
    scored.sort(key=lambda s: -s[0])
    return [{"score": s, "title": r["title"], "path": str(folder / r["path"])} for s, r in scored[:limit]]


def show(page_path) -> dict:
    """A manual page's own words and its pictures (local files), to quote verbatim and show the user."""
    p = Path(page_path)
    raw = p.read_text(encoding="utf-8", errors="ignore")
    title, text = html_to_text(raw)
    main = re.search(r'id="main"(.*)', raw, re.DOTALL)
    imgs = []
    for src in re.findall(r'<img[^>]*src="([^"]+)"', main.group(1) if main else raw):
        local = (p.parent / urllib.parse.unquote(src)).resolve()
        if local.exists() and not re.search(
            r"(icon|arrow|btn|logo|spacer|note|important|page_top)", local.name, re.IGNORECASE
        ):
            imgs.append(str(local))
    return {"title": title, "text": text, "images": imgs, "path": str(p)}


def contents_urls(man: dict) -> list[str]:
    """The pages whose change means the manual changed: the contents pages (Canon) or the listed documents."""
    if man.get("source") == "canon-ij":
        return canon_seed_urls(man["model"], lang=man.get("lang", "EN"))
    return list(man.get("urls") or [])


def quick_check(vendor: str, model: str, *, env=None, delay: float = DEFAULT_DELAY) -> dict:
    """Did the manual change? Asks only about its contents pages (a handful of requests) and downloads nothing.

    A change does not trigger a download: it marks the stored manual ``stale`` (with why and when), and
    :func:`fetch` clears the mark. Re-crawl when a problem needs the manual, not on a schedule.
    """
    d = manual_dir(vendor, model, env=env)
    man_path = d / "manifest.json"
    if not man_path.exists():
        return {"model": f"{vendor} {model}", "stored": False, "changed": [], "why": "not fetched yet"}
    man = json.loads(man_path.read_text())
    files = man.get("files", {})
    changed, failed = [], []
    for url in contents_urls(man):
        old = files.get(url, {})
        status, body, _ = _get(url, etag=old.get("etag"), modified=old.get("last_modified"))
        if status == 304 or (status == 200 and hashlib.sha256(body).hexdigest() == old.get("sha256")):
            pass
        elif status == 200:
            changed.append(url)
        else:
            failed.append(url)
        time.sleep(delay)
    if changed:
        mark_stale(vendor, model, f"{len(changed)} contents page(s) changed", env=env)
    man = json.loads(man_path.read_text())
    return {
        "model": f"{vendor} {model}",
        "asked": len(contents_urls(man)),
        "changed": changed,
        "failed": failed,
        "last_full_refresh": man.get("fetched"),
        "stale": man.get("stale"),
    }


def mark_stale(vendor: str, model: str, why: str, *, env=None) -> None:
    """Note that the stored manual may be out of date (kept until the next :func:`fetch`)."""
    man_path = manual_dir(vendor, model, env=env) / "manifest.json"
    if not man_path.exists():
        return
    man = json.loads(man_path.read_text())
    man.setdefault("stale", {"since": _now(), "why": []})
    if why not in man["stale"]["why"]:
        man["stale"]["why"].append(why)
    man_path.write_text(json.dumps(man, indent=1))


def stored() -> list[dict]:
    """Every manual on this machine, with when it was last fetched and what last changed."""
    out = []
    for man in sorted(manuals_dir().glob("*/*/manifest.json")):
        m = json.loads(man.read_text())
        out.append(
            {
                "vendor": m.get("vendor"),
                "model": m.get("model"),
                "fetched": m.get("fetched"),
                "stale": m.get("stale"),
                "files": sum(1 for v in m.get("files", {}).values() if "sha256" in v),
                "last_change": (m.get("last_change") or {}).get("files")
                and {k: len(m["last_change"][k]) for k in ("added", "changed", "removed")},
            }
        )
    return out


def refresh_all(*, delay: float = DEFAULT_DELAY) -> list[dict]:
    """Refresh every stored manual (what the scheduled job runs); returns one change report each."""
    reports = []
    for m in stored():
        try:
            r = fetch(m["vendor"], m["model"], delay=delay)
            reports.append(
                {
                    "model": f"{m['vendor']} {m['model']}",
                    **{k: (len(v) if isinstance(v, list) else v) for k, v in r.items()},
                }
            )
        except PrinterkitError as e:
            reports.append({"model": f"{m['vendor']} {m['model']}", "error": str(e)})
    return reports

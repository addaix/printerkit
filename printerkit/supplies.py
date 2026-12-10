"""Ink and other consumables: what is low, the exact product code, and links to buy it.

printerkit never buys anything. It gets the user to the checkout fast: which supplies are low
(from the printer), the exact product code for *this* printer (the same model takes different
bottles in different regions), and links, direct product pages when one is known, otherwise
searches at the user's preferred shops.

Where a product code comes from, first match wins (the ``resolvers`` seam):

1. the printer's profile (``supplies.codes``), set by the user or cached from a previous lookup;
2. the vendor's own answer: Canon printers link their web page to Canon's ink-ID page for the
   printer's sales region, which lists the bottles (:func:`canon_codes`);
3. the stored manual (maintenance cartridges, for instance ``MC-G02``).

>>> color_key('Black(PGBK)', '#000000'), color_key('MC', '#008080'), color_key('Cyan', '')
('black', 'maintenance', 'cyan')
>>> parse_canon_ink_page('Black : GI-51 < PGBK > Cyan : GI-51 < C > Magenta : GI-51 < M > Yellow : GI-51 < Y >')
{'black': 'GI-51 PGBK', 'cyan': 'GI-51 C', 'magenta': 'GI-51 M', 'yellow': 'GI-51 Y'}
>>> search_url('amazon', 'Canon GI-51 PGBK', country='fr')
'https://www.amazon.fr/s?k=Canon+GI-51+PGBK'
"""

from __future__ import annotations

import html
import os
import re
import subprocess
import time
import urllib.parse
import urllib.request
import webbrowser

from .util import PrinterkitError

TIMEOUT = 10
COLORS = ("black", "cyan", "magenta", "yellow", "photo black", "gray", "red", "blue", "green")

SUPPLIERS = {  # name -> URL template: {q} the query, {part} the maker's part number, {tld} the shop's country domain
    "canon": "https://www.canon.{tld}/store/{part}/",  # Canon's own store, addressed by part number (e.g. 4529C001)
    "amazon": "https://www.amazon.{tld}/s?k={q}",
    "google": "https://www.google.com/search?tbm=shop&q={q}",
    "ebay": "https://www.ebay.{tld}/sch/i.html?_nkw={q}",
}
TLD = {
    "canon": {
        "fr": "fr",
        "uk": "co.uk",
        "gb": "co.uk",
        "de": "de",
        "es": "es",
        "it": "it",
        "ie": "ie",
        "nl": "nl",
        "be": "be",
        "se": "se",
        "fi": "fi",
        "dk": "dk",
        "no": "no",
        "at": "at",
        "ch": "ch",
        "pt": "pt",
        "pl": "pl",
    },
    "amazon": {
        "us": "com",
        "fr": "fr",
        "uk": "co.uk",
        "gb": "co.uk",
        "de": "de",
        "es": "es",
        "it": "it",
        "ca": "ca",
        "nl": "nl",
        "be": "com.be",
        "jp": "co.jp",
        "au": "com.au",
        "mx": "com.mx",
        "br": "com.br",
        "in": "in",
        "se": "se",
        "pl": "pl",
    },
    "ebay": {
        "us": "com",
        "fr": "fr",
        "uk": "co.uk",
        "gb": "co.uk",
        "de": "de",
        "es": "es",
        "it": "it",
        "ca": "ca",
        "au": "com.au",
        "nl": "nl",
        "be": "be",
        "pl": "pl",
    },
}
DEFAULT_SUPPLIERS = ["vendor", "amazon", "google"]  # "vendor": the printer maker's own store, when printerkit knows it


def color_key(name: str, color: str = "") -> str:
    """A plain key for a supply: ``black``, ``cyan``... ``maintenance`` (waste ink) or the name itself."""
    n = name.lower()
    if n in ("mc", "maintenance cartridge", "waste ink", "waste toner") or "waste" in n or "maint" in n:
        return "maintenance"
    for c in COLORS:
        if c in n:
            return c
    return {"#000000": "black", "#00ffff": "cyan", "#ff00ff": "magenta", "#ffff00": "yellow"}.get(color.lower(), n)


def needs(status: dict, *, which: str = "low") -> list[dict]:
    """The supplies to buy: ``which`` is ``low`` (flagged low, empty, near full or full) or ``all``."""
    out = []
    for s in status.get("supplies", []):
        if which == "low" and s.get("flag") not in ("low", "empty", "near full", "full"):
            continue
        out.append(
            {
                "supply": s["name"],
                "key": color_key(s["name"], s.get("color", "")),
                "level": s.get("level"),
                "flag": s.get("flag", ""),
                "kind": s.get("kind", ""),
            }
        )
    return out


# ------------------------------------------------------------------ product codes: resolvers


def parse_canon_ink_page(text: str) -> dict:
    """``{'black': 'GI-51 PGBK', ...}`` from the text of a Canon ink-ID page."""
    out = {}
    for color, series, variant in re.findall(
        r"\b(Black|Cyan|Magenta|Yellow|Gray|Grey|Red|Photo Black)\s*:\s*"
        r"([A-Z]{1,4}-?\d+[A-Z]*)\s*<\s*([A-Z]+)\s*>",
        text,
    ):
        out.setdefault(color.lower().replace("grey", "gray"), f"{series} {variant}")
    return out


def _text(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "printerkit"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        raw = r.read().decode("utf-8", "ignore")
    raw = re.sub(r"<script.*?</script>|<style.*?</style>", " ", raw, flags=re.DOTALL)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", raw)))


def canon_ink_page_url(host: str) -> str:
    """The ink-ID link a Canon printer's own web page carries (it encodes the model and the sales region)."""
    with urllib.request.urlopen(f"http://{host}/JS_MDL/model.js", timeout=TIMEOUT) as r:
        js = r.read().decode("utf-8", "ignore")
    m = re.search(r"g_ink_url\s*=\s*'([^']+)'", js)
    if not m:
        raise PrinterkitError("this Canon printer's web page carries no ink link")
    return html.unescape(m.group(1))


def canon_codes(profile: dict) -> dict:
    """Ask the printer which bottles it takes (via Canon's ink-ID page for its region)."""
    host = profile.get("host")
    if not host:
        return {}
    url = canon_ink_page_url(host)
    codes = parse_canon_ink_page(_text(url))
    return {k: {"code": v, "source": url} for k, v in codes.items()}


def manual_codes(profile: dict) -> dict:
    """Maintenance-cartridge codes named in the stored manual (Canon ``MC-G02``, Epson ``C9345``...)."""
    from . import manuals

    vendor, model = profile.get("vendor", ""), profile.get("manual_model") or profile.get("model", "")
    try:
        d = manuals.manual_dir(vendor, model)
    except Exception:  # noqa: BLE001 - no manual stored is a normal case
        return {}
    pattern = {"canon": r"\bMC-G\d+\b", "epson": r"\bC(?:9345|9344|12C934591|13T\d{6})\b"}.get(vendor)
    if not pattern or not d.exists():
        return {}
    for path in sorted(d.rglob("*.html")):
        m = re.search(pattern, path.read_text("utf-8", "ignore"))
        if m:
            return {"maintenance": {"code": m.group(0), "source": f"manual: {path.name}"}}
    return {}


DEFAULT_RESOLVERS = {"canon": [canon_codes, manual_codes]}


def resolve_codes(profile: dict, keys, *, resolvers=None) -> dict:
    """``{key: {'code', 'source'}}`` for the supply keys asked, profile first, then the vendor's resolvers."""
    known = dict(profile.get("supplies", {}).get("codes", {}))
    missing = [k for k in keys if k not in known]
    chain = (resolvers if resolvers is not None else DEFAULT_RESOLVERS).get(profile.get("vendor", ""), [])
    for resolver in chain:
        if not missing:
            break
        try:
            found = resolver(profile)
        except Exception as e:  # noqa: BLE001 - a resolver that cannot reach its source just yields nothing
            found = {"_error": {"code": "", "source": f"{resolver.__name__}: {type(e).__name__}"}}
        for k, v in found.items():
            if k not in known:
                known[k] = dict(v, found=time.strftime("%Y-%m-%d"))
        missing = [k for k in keys if k not in known]
    return known


# ------------------------------------------------------------------ links


def country_guess(env=None) -> str:
    env = os.environ if env is None else env
    for var in ("PRINTERKIT_COUNTRY", "LC_ALL", "LC_MONETARY", "LANG"):
        m = re.search(r"_([A-Z]{2})", env.get(var, ""))
        if m:
            return m.group(1).lower()
    return "us"


def search_url(supplier, query: str, *, country: str = "us", part: str = "") -> str:
    """A link at ``supplier`` (a known name, or ``{'name', 'url'}`` with ``{q}`` or ``{part}`` in the url).

    Returns ``''`` when the shop needs a part number and none is known.
    """
    template = supplier["url"] if isinstance(supplier, dict) else SUPPLIERS.get(supplier)
    if not template:
        raise PrinterkitError(f"unknown shop {supplier!r}; known: {', '.join(SUPPLIERS)} (or give a url with {{q}})")
    name = supplier.get("name", "") if isinstance(supplier, dict) else supplier
    if "{part}" in template and not part:
        return ""
    if "{tld}" in template and name in TLD and country not in TLD[name] and "{part}" in template:
        return ""  # a maker's store that has no site for this country
    tld = TLD.get(name, {}).get(country, "com")
    return (
        template.replace("{tld}", tld)
        .replace("{q}", urllib.parse.quote_plus(query))
        .replace("{part}", urllib.parse.quote(part))
    )


def _supplier_name(s) -> str:
    return s.get("name", "custom") if isinstance(s, dict) else s


def shopping_list(
    profile: dict, status: dict, *, which: str = "low", shopping: dict | None = None, resolvers=None
) -> dict:
    """What to buy for one printer, with links. Pure planning: nothing is ordered, nothing is opened."""
    shopping = shopping or {}
    country = shopping.get("country") or country_guess()
    suppliers = shopping.get("suppliers") or DEFAULT_SUPPLIERS
    wanted = needs(status, which=which)
    codes = resolve_codes(profile, [w["key"] for w in wanted], resolvers=resolvers)
    direct = profile.get("supplies", {}).get("links", {})
    vendor = (profile.get("vendor") or "").capitalize()
    items = []
    for w in wanted:
        c = codes.get(w["key"], {})
        code = c.get("code", "")
        query = f"{vendor} {code}".strip() if code else f"{vendor} {profile.get('model', '')} {w['key']} ink".strip()
        part = c.get("part", "")
        links = [{"shop": "direct", "url": u, "kind": "product"} for u in _as_list(direct.get(code))] if code else []
        for s in suppliers:
            s = profile.get("vendor", "") if s == "vendor" else s
            if not s or (isinstance(s, str) and s not in SUPPLIERS):
                continue
            url = search_url(s, query, country=country, part=part)
            if url:
                kind = "product" if isinstance(s, str) and "{part}" in SUPPLIERS[s] else "search"
                links.append({"shop": _supplier_name(s), "url": url, "kind": kind})
        items.append(dict(w, code=code, part=part, code_source=c.get("source", ""), query=query, links=links))
    return {
        "printer": profile.get("name", ""),
        "country": country,
        "items": items,
        "vendor_page": next((c["source"] for c in codes.values() if str(c.get("source", "")).startswith("http")), ""),
        "note": "printerkit does not buy: the links open a product or a search; the checkout is yours.",
    }


def _as_list(v):
    return [] if not v else (v if isinstance(v, list) else [v])


def open_links(urls):
    """Open the links in the user's browser (never a checkout action: just the pages)."""
    for u in urls:
        if not webbrowser.open(u):
            subprocess.run(["open" if os.uname().sysname == "Darwin" else "xdg-open", u], check=False)

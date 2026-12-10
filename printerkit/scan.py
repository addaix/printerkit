"""Scan over the network with eSCL (AirScan / Mopria Scan): find scanners, read their status, scan the glass or the feeder.

Stdlib only (``urllib`` + ``xml.etree``). Pillow, when installed, stamps the scan's dpi into the image.
Scanning moves hardware: scan only when the user says the original is in place.

>>> xml = scan_settings_xml(region=(0, 0, 2480, 3508), dpi=300).decode()
>>> '<scan:XResolution>300</scan:XResolution>' in xml and '<pwg:InputSource>Platen</pwg:InputSource>' in xml
True
>>> mm_to_escl(210)
2480
"""

from __future__ import annotations

import re
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

from .devices import browse
from .util import PrinterkitError

MM_PER_INCH = 25.4
ESCL_UNITS_PER_INCH = 300  # eSCL regions are always in 1/300 inch, whatever the scan dpi
HTTP_TIMEOUT = 20
SCAN_TIMEOUT = 180
BUSY_RETRIES = 10
BUSY_WAIT = 2.0
ESCL_NS = {"scan": "http://schemas.hp.com/imaging/escl/2011/05/03", "pwg": "http://www.pwg.org/schemas/2010/12/sm"}
FORMATS = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".pdf": "application/pdf", ".png": "image/png"}


@dataclass
class Scanner:
    name: str
    base_url: str  # http://host:port/eSCL


def mm_to_escl(mm: float) -> int:
    return round(mm / MM_PER_INCH * ESCL_UNITS_PER_INCH)


def scanners(*, seconds: float = 2.5) -> list[Scanner]:
    """eSCL scanners on the local network now (Bonjour ``_uscan._tcp``)."""
    return [Scanner(d.name, d.url.rstrip("/")) for d in browse("_uscan._tcp", seconds=seconds)]


def resolve_scanner(spec: str | None = None) -> Scanner:
    """A URL, or a name fragment; default: the only scanner found."""
    if spec and spec.startswith("http"):
        return Scanner(spec, spec.rstrip("/"))
    found = scanners()
    if spec:
        found = [s for s in found if spec.lower() in s.name.lower() or spec.lower() in s.base_url.lower()]
    if not found:
        raise PrinterkitError("no scanner found: is it switched on and on this network?")
    if len(found) > 1:
        raise PrinterkitError("several scanners, pass one: " + ", ".join(s.name for s in found))
    return found[0]


def _http(url, *, data=None, method=None, headers=None, timeout=HTTP_TIMEOUT):
    req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    return urllib.request.urlopen(req, timeout=timeout)


def scanner_status(scanner: Scanner) -> dict:
    """``{'state': 'Idle'|'Processing'|..., 'adf': ...}``, read-only."""
    with _http(scanner.base_url + "/ScannerStatus") as r:
        root = ET.fromstring(r.read())
    return {
        "state": root.findtext("pwg:State", default="unknown", namespaces=ESCL_NS),
        "adf": root.findtext("scan:AdfState", default="", namespaces=ESCL_NS),
    }


def capabilities(scanner: Scanner) -> dict:
    """What the scanner offers: sources (Platen, Feeder), sizes in 1/300 in, resolutions, colour modes, formats."""
    with _http(scanner.base_url + "/ScannerCapabilities") as r:
        root = ET.fromstring(r.read())
    out = {"model": root.findtext("pwg:MakeAndModel", default="", namespaces=ESCL_NS), "sources": {}}
    for src, path in (
        ("Platen", ".//scan:Platen/scan:PlatenInputCaps"),
        ("Feeder", ".//scan:Adf/scan:AdfSimplexInputCaps"),
    ):
        caps = root.find(path, ESCL_NS)
        if caps is None:
            continue
        num = lambda tag, c=caps: int(c.findtext(f"scan:{tag}", default="0", namespaces=ESCL_NS))
        out["sources"][src] = {
            "max_width": num("MaxWidth"),
            "max_height": num("MaxHeight"),
            "resolutions": sorted(
                {int(e.text) for e in caps.iterfind(".//scan:DiscreteResolution/scan:XResolution", ESCL_NS)}
            ),
            "color_modes": sorted({e.text for e in caps.iterfind(".//scan:ColorMode", ESCL_NS)}),
            "formats": sorted(
                {e.text for e in caps.iterfind(".//pwg:DocumentFormat", ESCL_NS)}
                | {e.text for e in caps.iterfind(".//scan:DocumentFormatExt", ESCL_NS)}
            ),
        }
    out["duplex_feeder"] = root.find(".//scan:Adf/scan:AdfDuplexInputCaps", ESCL_NS) is not None
    return out


def scan_settings_xml(
    *, region=(0, 0, 2550, 3508), dpi=300, color="RGB24", fmt="image/jpeg", source="Platen", duplex=False
) -> bytes:
    """The eSCL ScanSettings document; ``region`` is ``(x, y, w, h)`` in 1/300 inch."""
    x, y, w, h = (int(v) for v in region)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<scan:ScanSettings xmlns:pwg="{ESCL_NS["pwg"]}" xmlns:scan="{ESCL_NS["scan"]}">'
        "<pwg:Version>2.0</pwg:Version><pwg:ScanRegions><pwg:ScanRegion>"
        "<pwg:ContentRegionUnits>escl:ThreeHundredthsOfInches</pwg:ContentRegionUnits>"
        f"<pwg:XOffset>{x}</pwg:XOffset><pwg:YOffset>{y}</pwg:YOffset>"
        f"<pwg:Width>{w}</pwg:Width><pwg:Height>{h}</pwg:Height>"
        "</pwg:ScanRegion></pwg:ScanRegions>"
        f"<pwg:InputSource>{source}</pwg:InputSource>"
        + ("<scan:Duplex>true</scan:Duplex>" if duplex else "")
        + f"<scan:ColorMode>{color}</scan:ColorMode>"
        f"<scan:XResolution>{dpi}</scan:XResolution><scan:YResolution>{dpi}</scan:YResolution>"
        f"<pwg:DocumentFormat>{fmt}</pwg:DocumentFormat></scan:ScanSettings>"
    ).encode()


def scan(
    out,
    *,
    scanner: Scanner | None = None,
    dpi: int = 300,
    color: str = "RGB24",
    source: str = "Platen",
    region_mm=None,
    duplex: bool = False,
) -> list[Path]:
    """Scan to ``out`` (format from its suffix: .jpg, .png, .pdf). Returns the files written.

    From the feeder, every page is fetched: ``out`` becomes ``name-1.jpg``, ``name-2.jpg``... (one PDF holds them all).
    """
    scanner = scanner or resolve_scanner()
    out = Path(out)
    fmt = FORMATS.get(out.suffix.lower())
    if not fmt:
        raise PrinterkitError(f"cannot scan to {out.suffix!r}: use .jpg, .png or .pdf")
    state = scanner_status(scanner)["state"]
    if state not in ("Idle", "unknown"):
        raise PrinterkitError(f"the scanner is {state}, not Idle: wait, or check its screen")
    caps = capabilities(scanner)["sources"].get(source)
    if caps is None:
        raise PrinterkitError(f"this scanner has no {source}")
    if caps["resolutions"] and dpi not in caps["resolutions"]:
        raise PrinterkitError(f"{dpi} dpi not offered; choose one of {caps['resolutions']}")
    region = (
        (0, 0, caps["max_width"], caps["max_height"]) if region_mm is None else tuple(mm_to_escl(v) for v in region_mm)
    )
    body = scan_settings_xml(region=region, dpi=dpi, color=color, fmt=fmt, source=source, duplex=duplex)
    job = _start_job(scanner, body)
    pages = []
    try:
        while True:
            data = _next_document(job)
            if data is None:
                break
            pages.append(data)
            if source == "Platen" or fmt == "application/pdf":
                break
    finally:
        try:
            _http(job, method="DELETE").close()
        except Exception:  # noqa: BLE001, S110 - the job usually ends by itself
            pass
    if not pages:
        raise PrinterkitError("the scanner returned no page")
    written = []
    for i, data in enumerate(pages, 1):
        path = out if len(pages) == 1 else out.with_name(f"{out.stem}-{i}{out.suffix}")
        path.write_bytes(data)
        _stamp_dpi(path, dpi)
        written.append(path)
    return written


def _start_job(scanner, body) -> str:
    for _ in range(BUSY_RETRIES):
        try:
            resp = _http(scanner.base_url + "/ScanJobs", data=body, method="POST", headers={"Content-Type": "text/xml"})
            break
        except urllib.error.HTTPError as e:
            if e.code != 503:
                raise PrinterkitError(f"the scanner refused the job: HTTP {e.code}") from e
            time.sleep(BUSY_WAIT)
    else:
        raise PrinterkitError("the scanner stayed busy (HTTP 503)")
    job = resp.headers.get("Location")
    if not job:
        raise PrinterkitError("the scanner gave no job address")
    if job.startswith("/"):
        job = re.match(r"https?://[^/]+", scanner.base_url).group(0) + job
    return job.rstrip("/")


def _next_document(job):
    """The next page's bytes, or ``None`` when there are no more (HTTP 404 after at least one page)."""
    for attempt in range(BUSY_RETRIES):
        try:
            with _http(job + "/NextDocument", timeout=SCAN_TIMEOUT) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code == 404 and attempt > 0:
                return None
            if e.code not in (503, 404) or attempt == BUSY_RETRIES - 1:
                if e.code == 404:
                    return None
                raise PrinterkitError(f"the scanner gave no page: HTTP {e.code}") from e
            time.sleep(BUSY_WAIT)
    return None


def _stamp_dpi(path: Path, dpi: int):
    """Record the scan dpi in the image (scanners often write none, or 72), so later steps measure right."""
    if path.suffix.lower() == ".pdf":
        return
    try:
        from PIL import Image

        with Image.open(path) as im:
            fmt, kw = im.format, ({"quality": "keep"} if im.format == "JPEG" else {})
            im.load()
            im.save(path, fmt, dpi=(dpi, dpi), **kw)
    except Exception:  # noqa: BLE001, S110 - no Pillow, or not an image Pillow knows
        pass

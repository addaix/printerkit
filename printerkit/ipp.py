"""A read-only IPP client: Get-Printer-Attributes, and nothing else.

printerkit asks a printer what it reports about itself (its output tray, its bins) with one
IPP operation, Get-Printer-Attributes (RFC 8011 §4.2.5, operation ``0x000B``). The operation
is a constant here: no function takes another, so this module cannot submit, cancel or hold a
job, and the guard can treat a call to it as a read. Stdlib only (``urllib``); the encoding is
RFC 8010.

>>> req = encode_request("ipp://printer.local/ipp/print", requested=("printer-output-tray",), request_id=7)
>>> req[:8].hex()  # version 2.0, operation 0x000B, request id 7
'0200000b00000007'
>>> attrs = parse_response(_fake_response({"printer-output-tray": [b"type=unRemovableBin;stackingorder=lastToFirst;pagedelivery=faceUp;"],
...                                        "output-bin-default": ["face-up"]}))
>>> attrs["output-bin-default"], attrs["printer-output-tray"]
('face-up', 'type=unRemovableBin;stackingorder=lastToFirst;pagedelivery=faceUp;')
>>> output_face_up(attrs)["value"], output_face_up(attrs)["source"]
(True, 'ipp printer-output-tray pagedelivery=faceUp')
"""

from __future__ import annotations

import http.client
import re
import ssl
import struct
import threading
import time
import urllib.request
from collections.abc import Callable, Iterable
from typing import Any

from .util import PrinterkitError

#: The one operation this client sends: Get-Printer-Attributes (RFC 8011 §4.2.5).
GET_PRINTER_ATTRIBUTES = 0x000B
IPP_VERSION = (2, 0)
IPP_PORT = 631
TIMEOUT = 10.0
#: The most an answer may hold, and the deepest collection nesting read.
MAX_RESPONSE_BYTES = 1 << 20
MAX_DEPTH = 32
#: What printerkit asks for by default: the output tray and bins (PWG 5100.13, 5100.2).
OUTPUT_ATTRIBUTES = ("printer-output-tray", "output-bin-supported", "output-bin-default")

# delimiter tags (RFC 8010 §3.5.1)
_OPERATION, _END = 0x01, 0x03
# value tags (RFC 8010 §3.5.2)
_INTEGER, _BOOLEAN, _ENUM = 0x21, 0x22, 0x23
_OCTET, _DATETIME, _RESOLUTION, _RANGE = 0x30, 0x31, 0x32, 0x33
_BEGIN_COLLECTION, _TEXT_LANG, _NAME_LANG, _END_COLLECTION = 0x34, 0x35, 0x36, 0x37
_URI, _CHARSET, _NATURAL_LANGUAGE, _KEYWORD = 0x45, 0x47, 0x48, 0x44
_MEMBER_NAME = 0x4A

Post = Callable[[str, bytes, float], bytes]


def encode_request(uri: str, *, requested: Iterable[str] = OUTPUT_ATTRIBUTES, request_id: int = 1) -> bytes:
    """A Get-Printer-Attributes request for ``uri``, asking for ``requested`` attributes."""

    def attr(tag: int, name: str, value: str) -> bytes:
        n, v = name.encode(), value.encode()
        return struct.pack(">BH", tag, len(n)) + n + struct.pack(">H", len(v)) + v

    body = struct.pack(">BBHI", *IPP_VERSION, GET_PRINTER_ATTRIBUTES, request_id)
    body += bytes([_OPERATION])
    body += attr(_CHARSET, "attributes-charset", "utf-8")
    body += attr(_NATURAL_LANGUAGE, "attributes-natural-language", "en")
    body += attr(_URI, "printer-uri", uri)
    for i, name in enumerate(requested):
        body += attr(_KEYWORD, "requested-attributes" if i == 0 else "", name)
    return body + bytes([_END])


def parse_response(data: bytes) -> dict[str, Any]:
    """The printer attributes of a Get-Printer-Attributes response: one value as itself,
    several as a list, a collection as a dict. Raises when the status is not a success.

    >>> parse_response(_fake_response({}, status=0x0400))
    Traceback (most recent call last):
    ...
    printerkit.util.PrinterkitError: the printer answered IPP status 0x0400 (client-error-bad-request)
    """
    try:
        return _parse(data)
    except PrinterkitError:
        raise
    except (struct.error, IndexError, ValueError, RecursionError) as error:
        raise PrinterkitError(f"a malformed IPP response ({type(error).__name__}: {error})") from error


def _parse(data: bytes) -> dict[str, Any]:
    if len(data) < 8:
        raise PrinterkitError(f"not an IPP response ({len(data)} bytes)")
    status = struct.unpack(">H", data[2:4])[0]
    if status > 0x00FF:
        raise PrinterkitError(f"the printer answered IPP status 0x{status:04x} ({_STATUS.get(status, 'error')})")
    reader = _Reader(data, 8)
    attrs: dict[str, list] = {}
    group, last = None, ""
    while not reader.done():
        tag = reader.byte()
        if tag == _END:
            break
        if tag < 0x10:  # a new attribute group
            group = tag
            continue
        name, value = reader.attribute(tag)
        last = name or last  # an empty name is another value of the attribute before
        if group == 0x04 and last:  # only the printer-attributes group
            attrs.setdefault(last, []).append(value)
    return {k: v[0] if len(v) == 1 else v for k, v in attrs.items()}


_STATUS = {0x0400: "client-error-bad-request", 0x0403: "client-error-not-authorized",
           0x0406: "client-error-not-found", 0x0500: "server-error-internal-error"}  # fmt: skip


class _Reader:
    """Reads RFC 8010 attributes from a byte string."""

    def __init__(self, data: bytes, pos: int):
        self.data, self.pos = data, pos

    def done(self) -> bool:
        return self.pos >= len(self.data)

    def take(self, n: int) -> bytes:
        if self.pos + n > len(self.data):
            raise PrinterkitError("a truncated IPP response")
        out = self.data[self.pos : self.pos + n]
        self.pos += n
        return out

    def byte(self) -> int:
        return self.take(1)[0]

    def short(self) -> int:
        return struct.unpack(">H", self.take(2))[0]

    def attribute(self, tag: int, depth: int = 0) -> tuple[str, Any]:
        name = self.take(self.short()).decode("utf-8", "replace")
        raw = self.take(self.short())
        if tag == _BEGIN_COLLECTION:
            if depth >= MAX_DEPTH:
                raise PrinterkitError(f"IPP collections nested deeper than {MAX_DEPTH}")
            return name, self.collection(depth + 1)
        return name, _value(tag, raw)

    def collection(self, depth: int = 1) -> dict[str, Any]:
        members: dict[str, list] = {}
        key = ""
        while True:
            tag = self.byte()
            _, value = self.attribute(tag, depth)
            if tag == _END_COLLECTION:
                break
            if tag == _MEMBER_NAME:
                key = value
                continue
            members.setdefault(key, []).append(value)
        return {k: v[0] if len(v) == 1 else v for k, v in members.items()}


def _value(tag: int, raw: bytes) -> Any:
    if tag in (_INTEGER, _ENUM) and len(raw) == 4:
        return struct.unpack(">i", raw)[0]
    if tag == _BOOLEAN and len(raw) == 1:
        return bool(raw[0])
    if tag == _RANGE and len(raw) == 8:
        return struct.unpack(">ii", raw)
    if tag == _RESOLUTION and len(raw) == 9:
        return struct.unpack(">iib", raw)
    if tag in (_TEXT_LANG, _NAME_LANG) and len(raw) >= 4:  # language, then the text
        n = struct.unpack(">H", raw[:2])[0]
        if 4 + n > len(raw):
            raise PrinterkitError("a text-with-language value longer than its attribute")
        m = struct.unpack(">H", raw[2 + n : 4 + n])[0]
        return raw[4 + n : 4 + n + m].decode("utf-8", "replace")
    if tag == _DATETIME:
        return raw.hex()
    return raw.decode("utf-8", "replace")  # octetString and the character-string tags


def http_url(uri: str) -> str:
    """The HTTP URL an ``ipp://`` or ``ipps://`` URI is reached at (port 631 when none).

    >>> http_url("ipp://printer.local/ipp/print"), http_url("ipps://10.0.0.5:443/ipp/print")
    ('http://printer.local:631/ipp/print', 'https://10.0.0.5:443/ipp/print')
    >>> http_url("ipp://[fe80::1]/ipp/print")
    'http://[fe80::1]:631/ipp/print'
    """
    m = re.match(r"^(ipps?)://(\[[0-9A-Fa-f:.%\w]+\]|[^/:\[\]\s]+)(?::(\d+))?(/\S*)?$", uri)
    if not m:
        raise PrinterkitError(f"not an ipp:// or ipps:// URI: {uri}")
    scheme = "https" if m.group(1) == "ipps" else "http"
    host = m.group(2).replace("%25", "%") if m.group(2).startswith("[") else m.group(2)  # an IPv6 zone
    return f"{scheme}://{host}:{m.group(3) or IPP_PORT}{m.group(4) or '/'}"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise PrinterkitError("the printer answered with a redirect; printerkit does not follow it")


def http_post(url: str, body: bytes, timeout: float) -> bytes:
    """POST an IPP request straight to the printer: no proxy, no redirect, at most
    :data:`MAX_RESPONSE_BYTES` read, and ``timeout`` for the whole exchange. A printer's TLS
    certificate is self-signed, and the request only reads, so it is not verified."""
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/ipp"}, method="POST")
    handlers: list = [urllib.request.ProxyHandler({}), _NoRedirect()]
    if url.startswith("https:"):
        handlers.append(urllib.request.HTTPSHandler(context=ssl._create_unverified_context()))
    opener = urllib.request.build_opener(*handlers)
    deadline = time.monotonic() + timeout
    try:
        with opener.open(req, timeout=timeout) as resp:
            chunks, size = [], 0
            while chunk := (resp.read1(65536) if hasattr(resp, "read1") else resp.read(65536)):
                size += len(chunk)
                if size > MAX_RESPONSE_BYTES:
                    raise PrinterkitError(f"the IPP answer from {url} is larger than {MAX_RESPONSE_BYTES} bytes")
                if time.monotonic() > deadline:
                    raise PrinterkitError(f"the IPP answer from {url} took longer than {timeout:g} s")
                chunks.append(chunk)
            return b"".join(chunks)
    except PrinterkitError:
        raise
    except (OSError, ValueError, http.client.HTTPException) as error:
        raise PrinterkitError(f"no IPP answer from {url}: {error}") from error


def get_printer_attributes(
    uri: str, *, requested: Iterable[str] = OUTPUT_ATTRIBUTES, timeout: float = TIMEOUT, post: Post = http_post
) -> dict[str, Any]:
    """What the printer at ``uri`` reports about ``requested`` (``post`` is the transport seam).
    The whole exchange, connecting and headers included, gets ``timeout`` seconds."""
    url, body = http_url(uri), encode_request(uri, requested=tuple(requested))
    done: dict[str, Any] = {}

    def exchange():
        try:
            done["data"] = post(url, body, timeout)
        except BaseException as error:  # noqa: BLE001 - handed to the caller's thread
            done["error"] = error

    worker = threading.Thread(target=exchange, daemon=True)
    worker.start()
    worker.join(timeout + 0.5)
    if worker.is_alive():
        raise PrinterkitError(f"no IPP answer from {url} within {timeout:g} s")
    if "error" in done:
        raise done["error"]
    return parse_response(done["data"])


def _trays(attrs: dict) -> list[dict[str, str]]:
    """Each ``printer-output-tray`` value (PWG 5100.13: ``key=value;`` pairs) as a dict."""
    values = attrs.get("printer-output-tray")
    values = values if isinstance(values, list) else [values] if values else []
    return [
        {k.strip().lower(): v.strip() for k, _, v in (p.partition("=") for p in str(t).split(";")) if k.strip()}
        for t in values
    ]


def output_face_up(attrs: dict) -> dict | None:
    """Whether the default output delivers sheets face up, read from what the printer reports,
    or ``None`` when it does not say.

    In order: the output tray's ``pagedelivery`` (``faceUp`` / ``faceDown``), then its
    ``stackingorder`` (RFC 3805: ``lastToFirst`` puts each page's back against the front of
    the one before, which is face-up delivery; ``firstToLast`` face-down; CUPS reads
    ``stackingorder=lastToFirst`` the same way for a bin's page order), then an ``output-bin-default``
    named ``face-up`` / ``face-down``. With several trays, the one at the default bin's position
    in ``output-bin-supported`` (CUPS pairs them the same way), else the one named like it.

    >>> output_face_up({"printer-output-tray": "type=x;stackingorder=firstToLast;"})["value"]
    False
    >>> output_face_up({"output-bin-default": "face-down"})["source"]
    'ipp output-bin-default face-down'
    >>> output_face_up({"printer-output-tray": ["name=top;pagedelivery=faceDown;", "name=rear;pagedelivery=faceUp;"],
    ...                 "output-bin-default": "rear"})["value"]
    True
    >>> output_face_up({"printer-output-tray": ["name=a;stackingorder=lastToFirst;", "name=b;"]}) is None
    True
    >>> output_face_up({"printer-output-tray": ["name=OutBin1;pagedelivery=faceDown;", "name=OutBin2;pagedelivery=faceUp;"],
    ...                 "output-bin-supported": ["top", "rear"], "output-bin-default": "rear"})["value"]
    True
    """
    trays = _trays(attrs)
    default = str(attrs.get("output-bin-default") or "")
    if len(trays) > 1:
        bins = attrs.get("output-bin-supported")
        bins = [str(b) for b in (bins if isinstance(bins, list) else [bins] if bins else [])]
        if default and len(bins) == len(trays) and default in bins:
            trays = [trays[bins.index(default)]]
        else:
            trays = [t for t in trays if default and t.get("name", "").lower().replace(" ", "-") == default.lower()]
    if len(trays) == 1:
        tray = trays[0]
        delivery = tray.get("pagedelivery", "").lower()
        if delivery.startswith(("faceup", "facedown")):
            return _fact(delivery.startswith("faceup"), f"ipp printer-output-tray pagedelivery={tray['pagedelivery']}")
        order = tray.get("stackingorder", "").lower()
        if order in ("lasttofirst", "firsttolast"):
            return _fact(order == "lasttofirst", f"ipp printer-output-tray stackingorder={tray['stackingorder']}")
    if default.lower() in ("face-up", "face-down"):
        return _fact(default.lower() == "face-up", f"ipp output-bin-default {default}")
    return None


def _fact(value: bool, source: str) -> dict:
    return {"value": value, "source": source, "confidence": "read"}


def _fake_response(attrs: dict[str, list], *, status: int = 0, request_id: int = 1) -> bytes:
    """A Get-Printer-Attributes response holding ``attrs`` (bytes values as octetString,
    str as keyword), for tests and doctests."""

    def one(tag: int, name: str, value: bytes) -> bytes:
        n = name.encode()
        return struct.pack(">BH", tag, len(n)) + n + struct.pack(">H", len(value)) + value

    body = struct.pack(">BBHI", *IPP_VERSION, status, request_id) + bytes([_OPERATION])
    body += one(_CHARSET, "attributes-charset", b"utf-8") + bytes([0x04])
    for name, values in attrs.items():
        for i, v in enumerate(values):
            tag, raw = (_OCTET, v) if isinstance(v, bytes) else (_KEYWORD, str(v).encode())
            body += one(tag, name if i == 0 else "", raw)
    return body + bytes([_END])

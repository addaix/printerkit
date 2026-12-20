"""Find printers and scanners: the system's print queues (CUPS) and devices on the network (Bonjour).

Read-only. Nothing here sends a job.

>>> parse_lpstat_v('device for Office_Laser: dnssd://Office%20Laser._ipp._tcp.local./?uuid=1\\n')
{'Office_Laser': 'dnssd://Office%20Laser._ipp._tcp.local./?uuid=1'}
>>> parse_dnssd_lookup('Office Laser._ipps._tcp.local. can be reached at office.local.:631 (interface 14)\\n rp=ipp/print ty=Laser')
('office.local', 631, {'rp': 'ipp/print', 'ty': 'Laser'})
>>> split_dnssd_uri('dnssd://Office%20Laser._ipps._tcp.local./?uuid=1')
('Office Laser', '_ipps._tcp')
"""

from __future__ import annotations

import re
import shlex
import urllib.parse
from dataclasses import dataclass, field

from .util import PrinterkitError, have, run, run_for

DISCOVERY_SECONDS = 2.5


@dataclass
class Queue:
    """A print queue the operating system knows (what ``lp -d`` takes)."""

    name: str
    device_uri: str = ""
    state: str = ""
    is_default: bool = False


@dataclass
class NetDevice:
    """A printer or scanner announcing itself on the local network."""

    name: str
    service: str  # _ipp._tcp, _ipps._tcp, _uscan._tcp, _uscans._tcp
    host: str = ""
    port: int = 0
    txt: dict = field(default_factory=dict)

    @property
    def url(self) -> str:
        scheme = {"_ipp._tcp": "ipp", "_ipps._tcp": "ipps", "_uscan._tcp": "http", "_uscans._tcp": "https"}.get(
            self.service, "http"
        )
        path = self.txt.get("rp") or self.txt.get("rs") or ""
        host = f"[{self.host}]" if ":" in self.host and not self.host.startswith("[") else self.host  # IPv6
        return f"{scheme}://{host}:{self.port}/{path.strip('/')}"


def parse_lpstat_v(text: str) -> dict:
    """``{queue: device_uri}`` from ``lpstat -v``."""
    out = {}
    for line in text.splitlines():
        m = re.match(r"device for (\S+): (\S+)", line.strip())
        if m:
            out[m.group(1)] = m.group(2)
    return out


def queues() -> list[Queue]:
    """The system's print queues, default first."""
    if not have("lpstat"):
        raise PrinterkitError("no CUPS tools (lpstat): printing is not set up on this machine")
    uris = parse_lpstat_v(run(["lpstat", "-v"], check=False))
    states = {}
    for line in run(["lpstat", "-p"], check=False).splitlines():
        m = re.match(r"printer (\S+) (?:is )?(\w+)", line)
        if m:
            states[m.group(1)] = m.group(2)
    m = re.search(r"system default destination: (\S+)", run(["lpstat", "-d"], check=False))
    default = m.group(1) if m else None
    qs = [Queue(n, uris.get(n, ""), states.get(n, ""), n == default) for n in sorted(set(uris) | set(states))]
    return sorted(qs, key=lambda q: (not q.is_default, q.name))


def default_queue() -> str:
    """The default queue's name; raises if there is none."""
    qs = queues()
    for q in qs:
        if q.is_default:
            return q.name
    if len(qs) == 1:
        return qs[0].name
    raise PrinterkitError("no default printer: pass the queue name (see `printerkit printers`)")


def resolve_queue(spec: str | None) -> str:
    """A queue name from a name or a case-insensitive fragment (``canon``); default queue if ``spec`` is empty."""
    if not spec:
        return default_queue()
    names = [q.name for q in queues()]
    if spec in names:
        return spec
    hits = [n for n in names if spec.lower() in n.lower()]
    if len(hits) == 1:
        return hits[0]
    if not hits:
        raise PrinterkitError(f"no printer matches {spec!r}; known: {', '.join(names) or 'none'}")
    raise PrinterkitError(f"{spec!r} matches several printers: {', '.join(hits)}")


def parse_dnssd_browse(text: str) -> list[str]:
    """Instance names from ``dns-sd -B`` output (the ``Add`` lines)."""
    names = []
    for line in text.splitlines():
        parts = line.split(None, 6)
        if len(parts) == 7 and parts[1] == "Add":
            names.append(parts[6].strip())
    return sorted(set(names))


def parse_dnssd_lookup(text: str):
    """``(host, port, txt)`` from ``dns-sd -L`` output, or ``None``."""
    m = re.search(r"can be reached at (\S+?)\.?:(\d+)", text)
    if not m:
        return None
    txt = {}
    tail = text[m.end() :]
    try:
        words = shlex.split(tail.replace("\\ ", "\x00"))
    except ValueError:
        words = tail.split()
    for w in words:
        if "=" in w:
            k, v = w.split("=", 1)
            txt[k] = v.replace("\x00", " ")
    return m.group(1).rstrip("."), int(m.group(2)), txt


def split_dnssd_uri(uri: str):
    """``(instance name, service type)`` from a CUPS ``dnssd://`` device URI."""
    host = urllib.parse.unquote(urllib.parse.urlparse(uri).netloc)
    m = re.match(r"(.+?)\.(_[a-z]+\._tcp)\.", host)
    if not m:
        raise PrinterkitError(f"not a dnssd URI: {uri}")
    return m.group(1), m.group(2)


def lookup(name: str, service: str, *, seconds: float = DISCOVERY_SECONDS) -> NetDevice | None:
    """Resolve one Bonjour instance to host, port and TXT record (``None`` if it is not on the network now)."""
    if have("dns-sd"):
        info = parse_dnssd_lookup(run_for(["dns-sd", "-L", name, service, "local"], seconds))
        return NetDevice(name, service, *info) if info else None
    if have("avahi-browse"):
        for dev in browse(service, seconds=seconds):
            if dev.name == name:
                return dev
        return None
    raise PrinterkitError("no Bonjour tool: macOS has dns-sd; on Linux install avahi-utils")


def browse(service: str, *, seconds: float = DISCOVERY_SECONDS) -> list[NetDevice]:
    """Devices announcing ``service`` (``_ipps._tcp``, ``_uscan._tcp``...) on the local network now."""
    if have("dns-sd"):
        found = []
        for name in parse_dnssd_browse(run_for(["dns-sd", "-B", service, "local"], seconds)):
            dev = lookup(name, service, seconds=seconds)
            if dev:
                found.append(dev)
        return found
    if have("avahi-browse"):
        out = run_for(["avahi-browse", "-rtp", service], seconds)
        found, seen = [], set()
        for line in out.splitlines():
            f = line.split(";")
            if f[0] == "=" and len(f) > 9 and f[3] not in seen:  # one record per interface and IP version
                seen.add(f[3])
                txt = dict(re.findall(r'"([^"=]+)=([^"]*)"', f[9]))
                found.append(NetDevice(f[3], service, f[6], int(f[8]), txt))
        return found
    raise PrinterkitError("no Bonjour tool: macOS has dns-sd; on Linux install avahi-utils")


def device_for_queue(queue: str, *, seconds: float = DISCOVERY_SECONDS) -> NetDevice | None:
    """The network device behind a queue whose URI is ``dnssd://...`` (``None`` if it is off or not a network queue)."""
    uri = parse_lpstat_v(run(["lpstat", "-v", queue], check=False)).get(queue, "")
    if uri.startswith("dnssd://"):
        name, service = split_dnssd_uri(uri)
        return lookup(name, service, seconds=seconds)
    m = re.match(r"(ipps?)://(\[[^\]/]+\]|[^/:]+)(?::(\d+))?(/.*)?", uri)
    if m:
        scheme, host, port, path = m.groups()
        return NetDevice(queue, f"_{scheme}._tcp", host, int(port or 631), {"rp": (path or "").lstrip("/")})
    return None

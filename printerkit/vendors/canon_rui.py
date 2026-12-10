"""Canon "Remote UI" (the printer's own web page): the direct maintenance driver for Canon PIXMA / MegaTank printers.

Written from protocol notes (public descriptions of the web page's calls, observed on other
PIXMA models), not from any vendor or GPL code. The calls:

- log in: ``POST /rui/sendpw.cgi`` with the SHA-256 (hex) of the printer's password -> a session cookie;
  a CSRF token is read from the pages that follow;
- start: ``POST /rui/ut_nozzle_check.cgi``, ``/rui/ut_normal_cln.cgi`` (``CLN_PATTERN=ALL``),
  ``/rui/ut_deep_cln.cgi``;
- follow: ``GET /rui/get_job_status.cgi``.

Firmware differs between models, so nothing is sent until :func:`probe` has found these names in
the printer's own pages (a read-only check). The login page is https with the printer's
self-signed certificate: the certificate is pinned on first use (its SHA-256 is stored in the
printer's profile) and any later change is refused, the way ssh treats host keys. The https
calls go through the system ``curl``, because some printers refuse recent OpenSSL handshakes.

Observed on a G3020 (firmware 1.060): ``/index.html?page=PAGE_UTIL`` redirects to
``https://<host>/rui/login_manager.html``, whose form posts ``NAMAE`` (SHA-256 hex of the
password) and ``IDTYPE=2`` to ``/rui/sendpw.cgi``. The maintenance calls behind the login are
not visible before it, so on this model :func:`probe` finds nothing until a logged-in probe.

The password is never stored by printerkit: it is read from ``$PRINTERKIT_PRINTER_PASSWORD`` or,
on macOS, from the login keychain (service ``printerkit``, account = the printer's host name).

>>> sorted(ACTION_CGI)
['cleaning', 'deep_cleaning', 'nozzle_check']
>>> found_endpoints('... "ut_normal_cln.cgi" ... ut_deep_cln.cgi ...')
['cleaning', 'deep_cleaning']
"""

from __future__ import annotations

import base64
import hashlib
import http.cookiejar
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request

from ..util import PrinterkitError, data_dir

ACTION_CGI = {
    "nozzle_check": ("ut_nozzle_check.cgi", {}),
    "cleaning": ("ut_normal_cln.cgi", {"CLN_PATTERN": "ALL"}),
    "deep_cleaning": ("ut_deep_cln.cgi", {"CLN_PATTERN": "ALL"}),
}
PROBE_PAGES = ["/index.html", "/rui/login_manager.html", "/index.html?page=PAGE_UTIL"]
TIMEOUT = 15


def found_endpoints(text: str) -> list[str]:
    """Which maintenance actions a page's HTML/JS refers to."""
    return sorted(a for a, (cgi, _) in ACTION_CGI.items() if cgi in text)


def _profile_path(host: str):
    return data_dir() / "devices" / f"canon-rui-{re.sub(r'[^A-Za-z0-9_.-]', '_', host)}.json"


def _load_profile(host: str) -> dict:
    p = _profile_path(host)
    return json.loads(p.read_text()) if p.exists() else {}


def _save_profile(host: str, prof: dict):
    p = _profile_path(host)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(prof, indent=1))


def _curl_certs(url: str) -> str:
    """The certificate chain curl saw for ``url`` (PEM text), read without verifying it."""
    p = subprocess.run(
        ["curl", "-sk", "-m", str(TIMEOUT), "-o", os.devnull, "-w", "%{certs}", url],
        capture_output=True,
        text=True,
        check=False,
    )
    return p.stdout


def cert_fingerprint(host: str) -> str:
    """SHA-256 of the printer's TLS certificate (DER), to pin it.

    Read through curl: some printers' embedded servers refuse the handshakes of recent OpenSSL
    builds (seen with Python on OpenSSL 3.6 against a G3020) while the system curl gets through.
    """
    pem = _curl_certs(f"https://{host}/")
    m = re.search(r"-----BEGIN CERTIFICATE-----(.+?)-----END CERTIFICATE-----", pem, re.DOTALL)
    if not m:
        raise PrinterkitError(f"could not read {host}'s certificate (is the printer on and reachable?)")
    return hashlib.sha256(base64.b64decode("".join(m.group(1).split()))).hexdigest()


def check_pin(host: str) -> str:
    """Pin the certificate on first use; refuse a changed one, the way ssh treats host keys."""
    fp = cert_fingerprint(host)
    prof = _load_profile(host)
    if not prof.get("cert_sha256"):
        prof["cert_sha256"] = fp
        _save_profile(host, prof)
    elif prof["cert_sha256"] != fp:
        raise PrinterkitError(
            f"{host}'s certificate changed since it was pinned (was {prof['cert_sha256'][:16]}..., now {fp[:16]}...). "
            "If the printer was reset or replaced, remove `cert_sha256` from its device profile; otherwise stop."
        )
    return fp


def password_for(host: str) -> str:
    pw = os.environ.get("PRINTERKIT_PRINTER_PASSWORD")
    if pw:
        return pw
    if sys.platform == "darwin":
        p = subprocess.run(
            ["security", "find-generic-password", "-s", "printerkit", "-a", host, "-w"],
            capture_output=True,
            text=True,
            check=False,
        )
        if p.returncode == 0 and p.stdout.strip():
            return p.stdout.strip()
    raise PrinterkitError(
        "the printer's web-page password is needed. Store it once in the keychain with: "
        f"security add-generic-password -s printerkit -a {host} -w"
    )


class RemoteUI:
    """A session with one Canon printer's web page."""

    def __init__(self, host: str):
        self.host = host
        self.jar = http.cookiejar.CookieJar()  # http pages
        self._curl_jar = ""  # https pages (a cookie file for curl, made on first use)
        self._pinned = False
        self.token = ""

    def _https(self, path: str, fields: dict | None = None) -> str:
        if not self._pinned:
            check_pin(self.host)
            self._pinned = True
        if not self._curl_jar:
            fd, self._curl_jar = tempfile.mkstemp(prefix="printerkit-rui-")
            os.close(fd)
        cmd = ["curl", "-sk", "-m", str(TIMEOUT), "-b", self._curl_jar, "-c", self._curl_jar, "-L", "--max-redirs", "3"]
        for k, v in (fields or {}).items():
            cmd += ["--data-urlencode", f"{k}={v}"]
        p = subprocess.run(cmd + [f"https://{self.host}{path}"], capture_output=True, text=True, check=False)
        if p.returncode:
            raise PrinterkitError(f"https request to the printer failed (curl exit {p.returncode})")
        return p.stdout

    def get(self, path: str, *, https: bool = False) -> str:
        if https:
            return self._https(path)
        opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))
        with opener.open(f"http://{self.host}{path}", timeout=TIMEOUT) as r:
            return r.read().decode("utf-8", "ignore")

    def post(self, path: str, fields: dict) -> str:
        """POST over https (every state-changing call on these pages is https)."""
        if self.token:
            fields = dict(fields, CSRF_TOKEN=self.token)
        body = self._https(path, fields)
        m = re.search(r'name="CSRF_TOKEN"\s+value="([^"]+)"', body)
        if m:
            self.token = m.group(1)
        return body

    def close(self):
        if self._curl_jar and os.path.exists(self._curl_jar):
            os.unlink(self._curl_jar)  # our own temp cookie file
        self._curl_jar = ""

    def probe(self) -> dict:
        """Read-only: which maintenance calls this printer's pages refer to. Sends no command."""
        seen, pages = set(), {}
        for path in PROBE_PAGES:
            for https in (False, True):
                try:
                    text = self.get(path, https=https)
                except Exception as e:  # noqa: BLE001 - a missing page is information too
                    pages[f"{'https' if https else 'http'}:{path}"] = f"no ({type(e).__name__})"
                    continue
                pages[f"{'https' if https else 'http'}:{path}"] = f"{len(text)} bytes"
                seen.update(found_endpoints(text))
                for js in re.findall(r'src="([^"?]+\.js)', text)[:12]:
                    try:
                        seen.update(found_endpoints(self.get(urllib.parse.urljoin(path, js), https=https)))
                    except Exception:  # noqa: BLE001, S110 - a missing script is not an error
                        pass
        prof = _load_profile(self.host)
        prof["probed_actions"] = sorted(seen)
        _save_profile(self.host, prof)
        return {"host": self.host, "actions_found": sorted(seen), "pages": pages}

    def login(self):
        digest = hashlib.sha256(password_for(self.host).encode()).hexdigest()
        # Observed on a G3020 (firmware 1.060): the form posts NAMAE=<sha256 hex> and IDTYPE=2 (administrator).
        body = self.post("/rui/sendpw.cgi", {"NAMAE": digest, "IDTYPE": "2"})
        if re.search(r"incorrect|error|invalid", body, re.IGNORECASE) and "logout" not in body.lower():
            raise PrinterkitError("the printer refused the password")

    def start(self, action: str) -> str:
        """Start a maintenance action. Callers must hold the user's yes (the CLI checks it)."""
        if action not in ACTION_CGI:
            raise PrinterkitError(f"no direct call for {action!r} on Canon; use the guided path")
        prof = _load_profile(self.host)
        if action not in prof.get("probed_actions", []):
            raise PrinterkitError(
                f"{action} was not found on this printer's web page (run `printerkit maintain probe` first)"
            )
        cgi, fields = ACTION_CGI[action]
        self.login()
        return self.post(f"/rui/{cgi}", fields)

    def job_status(self) -> str:
        return self.get("/rui/get_job_status.cgi", https=True)

"""The read-only IPP client against a fake printer: a local HTTP server that answers IPP.

No printer is needed: the fake parses each request, refuses any operation but
Get-Printer-Attributes, and answers with the attributes a test gives it, in RFC 8010 encoding
(collections and several values included).
"""

import struct
import threading
import typing
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from printerkit import duplex, ipp
from printerkit.guard import engine
from printerkit.util import PrinterkitError


def _attr(tag, name, value):
    n = name.encode()
    return struct.pack(">BH", tag, len(n)) + n + struct.pack(">H", len(value)) + value


def _response(printer_group: bytes, *, status=0):
    head = struct.pack(">BBHI", 2, 0, status, 1) + b"\x01" + _attr(0x47, "attributes-charset", b"utf-8")
    return head + b"\x04" + printer_group + b"\x03"


TRAY = b"type=unRemovableBin;maxcapacity=100;stackingorder=lastToFirst;pagedelivery=faceUpTopOutput;name=Rear;"
PRINTER_GROUP = (
    _attr(0x30, "printer-output-tray", TRAY)
    + _attr(0x44, "output-bin-supported", b"face-up")
    + _attr(0x44, "", b"rear")  # an additional value of the same attribute
    + _attr(0x44, "output-bin-default", b"face-up")
    + _attr(0x21, "queued-job-count", struct.pack(">i", 2))
    + _attr(0x34, "media-col-default", b"")  # a collection with a nested collection
    + _attr(0x4A, "", b"media-size")
    + _attr(0x34, "", b"")
    + _attr(0x4A, "", b"x-dimension")
    + _attr(0x21, "", struct.pack(">i", 21000))
    + _attr(0x37, "", b"")
    + _attr(0x4A, "", b"media-type")
    + _attr(0x44, "", b"stationery")
    + _attr(0x37, "", b"")
)


class _FakePrinter(BaseHTTPRequestHandler):
    seen: typing.ClassVar[list] = []
    answer = _response(PRINTER_GROUP)

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        operation = struct.unpack(">H", body[2:4])[0]
        type(self).seen.append((self.path, operation, self.headers.get("Content-Type"), body))
        reply = self.answer if operation == ipp.GET_PRINTER_ATTRIBUTES else _response(b"", status=0x0501)
        self.send_response(200)
        self.send_header("Content-Type", "application/ipp")
        self.send_header("Content-Length", str(len(reply)))
        self.end_headers()
        self.wfile.write(reply)

    def log_message(self, *args):
        pass


@pytest.fixture
def printer():
    _FakePrinter.seen = []
    server = HTTPServer(("127.0.0.1", 0), _FakePrinter)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"ipp://127.0.0.1:{server.server_port}/ipp/print"
    server.shutdown()


def test_the_client_asks_only_for_printer_attributes_and_reads_the_answer(printer):
    attrs = ipp.get_printer_attributes(printer, timeout=5)
    [(path, operation, content_type, body)] = _FakePrinter.seen
    assert (path, operation, content_type) == ("/ipp/print", 0x000B, "application/ipp")
    assert b"printer-output-tray" in body and printer.encode() in body
    assert attrs["printer-output-tray"] == TRAY.decode()
    assert attrs["output-bin-supported"] == ["face-up", "rear"]
    assert attrs["queued-job-count"] == 2
    assert attrs["media-col-default"] == {"media-size": {"x-dimension": 21000}, "media-type": "stationery"}


def test_the_printer_s_tray_is_preferred_over_the_ppd_inference(printer):
    class Dev:
        url = printer

    attrs = duplex.printer_output_attrs("q", find_device=lambda q: Dev())
    ppd = '*NickName: "X-AirPrint"\n*DefaultOutputOrder: Normal\n'
    face = duplex.paper_facts("q", ppd_dir="/nonexistent", ppd_text=ppd, printer_attrs=attrs)["output_face_up"]
    assert face == {"value": True, "source": "ipp printer-output-tray pagedelivery=faceUpTopOutput",
                    "confidence": "read"}  # fmt: skip


def test_a_printer_that_is_off_or_refuses_leaves_the_ppd_facts():
    class Dev:
        url = "ipp://127.0.0.1:9/ipp/print"  # nothing listens on the discard port

    assert duplex.printer_output_attrs("q", find_device=lambda q: Dev(), get=lambda u: ipp.get_printer_attributes(u, timeout=2)) is None  # fmt: skip

    def refuse(uri):
        raise PrinterkitError("the printer answered IPP status 0x0403")

    assert duplex.printer_output_attrs("q", find_device=lambda q: Dev(), get=refuse) is None
    facts = duplex.paper_facts(
        "q", ppd_dir="/nonexistent", ppd_text="*DefaultOutputOrder: Reverse\n", printer_attrs=None
    )
    assert facts["output_face_up"]["source"].startswith("PPD")


@pytest.mark.parametrize(
    "data",
    [b"", b"\x02\x00\x00\x00\x00\x00\x00\x01\x04\x44\x00\x10short", _response(b"", status=0x0406)],
)
def test_a_broken_or_failed_answer_is_an_error_not_a_guess(data):
    with pytest.raises(PrinterkitError):
        ipp.parse_response(data)


def test_no_function_of_the_client_takes_an_operation():
    import inspect

    for name, fn in inspect.getmembers(ipp, inspect.isfunction):
        assert "operation" not in inspect.signature(fn).parameters, name
    assert ipp.encode_request("ipp://p/ipp/print")[2:4] == b"\x00\x0b"


@pytest.mark.parametrize(
    "cmd",
    [
        "printerkit duplex calibrate --printer office",
        "printerkit duplex plan /x.pdf --printer office",
        "python -m printerkit duplex plan /x.pdf --offline",
        "ipptool -T 15 -tv ipp://printer.local/ipp/print /usr/share/cups/ipptool/get-printer-attributes.test",
    ],
)
def test_the_guard_reads_asking_the_printer_as_a_read(cmd):
    assert engine.hook_pretool({"tool_name": "Bash", "tool_input": {"command": cmd}, "session_id": "s"}) is None


@pytest.mark.parametrize(
    "cmd",
    [
        "ipptool -tf a.pdf ipp://printer.local/ipp/print print-job.test",
        "curl --data-binary @req.bin -H 'Content-Type: application/ipp' http://printer.local:631/ipp/print",
    ],
)
def test_the_guard_still_blocks_other_ipp_routes(cmd):
    out = engine.hook_pretool({"tool_name": "Bash", "tool_input": {"command": cmd}, "session_id": "s"})
    assert out and "other_route" in str(out)


# --- review round 1: a hostile or broken printer never crashes printerkit


@pytest.mark.parametrize(
    "group",
    [
        _attr(0x35, "printer-info", b"\x00\x10ab\x00\x00"),  # a language longer than the value
        _attr(0x34, "deep", b"") * 3000,  # collections nested without end
        _attr(0x21, "queued-job-count", b"\x00\x01"),  # an integer of the wrong size: kept as text, no crash
    ],
)
def test_a_hostile_answer_is_an_error_or_a_value_never_a_crash(group):
    try:
        ipp.parse_response(_response(group))
    except PrinterkitError:
        pass


def _serve(handler_body):
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            handler_body(self)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"ipp://127.0.0.1:{server.server_port}/ipp/print"


def test_a_redirect_is_refused_not_followed():
    def redirect(h):
        h.send_response(302)
        h.send_header("Location", "http://127.0.0.1:9/elsewhere?x=1")
        h.end_headers()

    server, uri = _serve(redirect)
    try:
        with pytest.raises(PrinterkitError, match="redirect"):
            ipp.get_printer_attributes(uri, timeout=5)
    finally:
        server.shutdown()


def test_a_huge_or_endless_answer_is_cut_off(monkeypatch):
    def flood(h):
        h.send_response(200)
        h.send_header("Content-Type", "application/ipp")
        h.end_headers()
        for _ in range(64):
            h.wfile.write(b"\x00" * 65536)

    monkeypatch.setattr(ipp, "MAX_RESPONSE_BYTES", 1 << 18)
    server, uri = _serve(flood)
    try:
        with pytest.raises(PrinterkitError, match="larger than"):
            ipp.get_printer_attributes(uri, timeout=5)
    finally:
        server.shutdown()


def test_an_ipv6_printer_is_reached_at_its_bracketed_address():
    assert ipp.http_url("ipps://[fe80::1%25en0]:443/ipp/print") == "https://[fe80::1%en0]:443/ipp/print"
    with pytest.raises(PrinterkitError):
        ipp.http_url("ipp://[fe80::1/ipp/print")


@pytest.mark.parametrize(
    "cmd",
    [
        "ipptool -f/abs/doc.pdf ipp://printer.local/ipp/print ipp_submit.test",
        # ipptool reads a test file from the current directory first: a bare name may be the agent's own
        "cd /tmp/x && ipptool ipp://printer.local/ipp/print get-printer-attributes.test",
        "ipptool ipp://printer.local/ipp/print /tmp/x/get-printer-attributes.test",
        # ipptool reads flags letter by letter, and a value-taking letter eats the next argument
        "ipptool ipp://h/ipp/print 7",
        "ipptool ipp://h/ipp/print -P -d evil.test",
        "ipptool ipp://h/ipp/print --ippserver -d evil.test",
        "ipptool ipp://h/ipp/print -tf -d evil.test",
        "ipptool ipp://h/ipp/print -tP -d evil.test",
        "ipptool ipp://h/ipp/print -td -f evil.test",
        # the shell turns one word into others, or a quoted '>' looks like a redirection
        "ipptool ipp://h/ipp/print '2>' evil.test",
        "ipptool ipp://h/ipp/print \\>evil.test",
        "ipptool ipp://h/ipp/print -d *",
        "ipptool ipp://h/ipp/print -d {a=b,evil.test}",
        "ipptool ipp://h/ipp/print -d $T",
        "ipptool ipp://h/ipp/print -d $(echo a=b evil.test)",
    ],
)
def test_the_guard_blocks_an_ipptool_test_file_of_the_agent_s_own(cmd):
    out = engine.hook_pretool({"tool_name": "Bash", "tool_input": {"command": cmd}, "session_id": "s"})
    assert out and "other_route" in str(out)


def test_a_printer_that_drips_its_headers_is_given_up_on_in_time():
    import time

    def drip(h):
        h.wfile.write(b"HTTP/1.0 200 OK\r\n")
        for _ in range(12):
            h.wfile.write(b"X-Slow: y\r\n")
            h.wfile.flush()
            time.sleep(0.2)

    server, uri = _serve(drip)
    try:
        start = time.monotonic()
        with pytest.raises(PrinterkitError):
            ipp.get_printer_attributes(uri, timeout=1)
        assert time.monotonic() - start < 2.5
    finally:
        server.shutdown()

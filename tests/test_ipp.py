"""The read-only IPP client against a fake printer: a local HTTP server that answers IPP.

No printer is needed: the fake parses each request, refuses any operation but
Get-Printer-Attributes, and answers with the attributes a test gives it, in RFC 8010 encoding
(collections and several values included).
"""

import struct
import typing
import threading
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
        "ipptool -tv ipp://printer.local/ipp/print get-printer-attributes.test",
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

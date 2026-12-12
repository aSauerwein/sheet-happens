import io
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch
from probe import check


@patch("probe.check.http.client.HTTPConnection")
class ProbeTests(unittest.TestCase):
    def test_formats(self, client):
        conn = client.return_value
        response = conn.getresponse.return_value
        response.status = 200
        response.read.return_value = (bytes.fromhex("010100000000000104")
            + check.field(73, b"document-format-supported", b"image/urf")
            + check.field(73, b"", b"application/pdf") + b"\x03")
        with redirect_stdout(io.StringIO()) as out:
            check.attributes("192.0.2.1", "/ipp/print")
        self.assertIn("document-format-supported image/urf", out.getvalue())
        self.assertIn("document-format-supported application/pdf", out.getvalue())
        self.assertEqual(conn.request.call_args.args[2][2:4], b"\x00\x0b")

    def test_sources(self, client):
        conn = client.return_value
        response = conn.getresponse.return_value
        response.status = 200
        response.read.return_value = b'<ScannerCapabilities xmlns="urn:scan"><Platen/><Adf/><DocumentFormat>image/jpeg</DocumentFormat></ScannerCapabilities>'
        with redirect_stdout(io.StringIO()) as out:
            check.scanner("192.0.2.1", 80)
        conn.request.assert_called_once_with("GET", "/eSCL/ScannerCapabilities")
        self.assertIn("Adf present", out.getvalue())
        self.assertIn("image/jpeg", out.getvalue())

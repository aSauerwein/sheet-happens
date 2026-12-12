import os
os.environ["PRINTER_IP"] = "192.0.2.1"
import io
import unittest
from unittest.mock import patch, Mock
from app import app, PdfWriter, PdfReader

headers = {"X-Printer":"1"}


class Jobs(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()
        writer = PdfWriter()
        writer.add_blank_page(595,842)
        buf = io.BytesIO()
        writer.write(buf)
        self.pdf = buf.getvalue()

    @patch("app.submit")
    def test_conversion(self, submit):
        def receive(job):
            data = job.read()
            self.assertIn(b"application/PCLm",data)
            self.assertIn(b"%PDF-",data)
            return "Accepted"
        submit.side_effect = receive
        result = self.client.post("/print", headers=headers, data=self.pdf, content_type="application/pdf")
        self.assertEqual(result.status_code,200)
        submit.assert_called_once()

    @patch("app.net")
    def test_feeder(self, net):
        net.post.return_value = Mock(status_code=201,headers={"Location":"/eSCL/ScanJobs/1"})
        net.get.side_effect = [Mock(status_code=200,content=self.pdf)]*2+[Mock(status_code=404)]
        r = self.client.post("/scan?source=Feeder",headers=headers)
        self.assertEqual(len(PdfReader(io.BytesIO(r.data)).pages),2)
        net.delete.assert_called_once()

    def test_reject(self):
        self.assertEqual(self.client.post("/scan").status_code,403)
        self.assertEqual(self.client.post("/print",headers=headers,data=b"bad").status_code,400)

    @patch("app.submit")
    def test_reject_truncated_pdf(self, submit):
        response = self.client.post(
            "/print", headers=headers, data=b"%PDF-1.7\n", content_type="application/pdf"
        )
        self.assertEqual(response.status_code, 400)
        submit.assert_not_called()

    @patch("app.net")
    def test_status_requires_successful_http_response(self, net):
        net.get.return_value = Mock(
            status_code=503, content=b"<ScannerStatus><State>Idle</State></ScannerStatus>"
        )
        self.assertEqual(self.client.get("/status").get_json(), {"state": "Offline", "loaded": False})

    @patch("app.net")
    def test_print_requires_matching_ipp_response(self, net):
        net.post.side_effect = [
            Mock(status_code=200, content=b"\x01\x01\x00\x00\x00\x00\x00\x02\x03"),
            Mock(status_code=200, content=b"\x01\x01\x00\x00\x00\x00\x00\x01\x03"),
        ]
        for expected_status in (502, 200):
            with self.subTest(expected_status=expected_status):
                response = self.client.post(
                    "/print", headers=headers, data=self.pdf, content_type="application/pdf"
                )
                self.assertEqual(response.status_code, expected_status)

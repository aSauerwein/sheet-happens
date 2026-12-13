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

    @patch("app.native", True)
    @patch("hp.subprocess.run")
    def test_native_scan(self, run):
        from PIL import Image
        def scanner(cmd, cwd, **kwargs):
            self.assertIn("--output-file=page-001.png", cmd)
            self.assertNotIn("-y", cmd)
            Image.new("RGB", (8, 8)).save(cwd / "page-001.png")
            return Mock(returncode=0)
        run.side_effect = scanner
        result = self.client.post("/scan?source=Platen", headers=headers)
        self.assertEqual(result.status_code, 200)
        self.assertEqual(len(PdfReader(io.BytesIO(result.data)).pages), 1)

    @patch("app.native", True)
    @patch("hp.time.sleep")
    @patch("hp.socket.create_connection")
    @patch("hp.state")
    @patch("hp.subprocess.run")
    def test_native_print(self, run, state, connect, sleep):
        def convert(cmd, stdout, **kwargs):
            stdout.write(b"%PDF-1.7\n%PCLm 1.0")
        run.side_effect = convert
        state.side_effect = ["processing", "ready", "processing", "ready"]
        for code in (409, 200):
            result = self.client.post("/print", headers=headers, data=self.pdf, content_type="application/pdf")
            self.assertEqual(result.status_code, code)
        connect.assert_called_once_with(("192.0.2.1", 9100), timeout=60)
        connect.return_value.__enter__.return_value.sendall.assert_called_once()

    def test_scan_controls_and_logo(self):
        with self.client.get("/") as page:
            self.assertIn(b'data-source="Platen"', page.data)
            self.assertIn(b'data-source="Feeder"', page.data)
            self.assertNotIn(b"<select", page.data)
            self.assertIn(b'src="./logo.png"', page.data)
        with self.client.get("/logo.png") as logo:
            self.assertEqual(logo.mimetype, "image/png")
            self.assertTrue(logo.data.startswith(b"\x89PNG"))

    @patch("app.native", True)
    @patch("hp.state", return_value="scannerAdfLoaded")
    @patch("app.net")
    def test_hp_feeder_loaded(self, net, state):
        net.get.return_value = Mock(status_code=200, content=(
            b"<ScannerStatus><State>Idle</State><AdfState>ScannerAdfEmpty</AdfState></ScannerStatus>"
        ))
        self.assertEqual(self.client.get("/status").json, {"state": "Idle", "loaded": True})

    def test_shared_scan_history(self):
        import tempfile
        from history import History, TTL
        from flask import Response
        with tempfile.TemporaryDirectory() as tmp, patch("app.history", History(tmp)), \
                patch("history.time.time") as clock, patch("app.scan") as scan:
            clock.return_value = 1800000000
            scan.return_value = Response(self.pdf, mimetype="application/pdf")
            self.client.post("/scan?source=Platen", headers=headers)
            clock.return_value += 30
            self.client.post("/scan?source=Feeder", headers=headers)
            other = app.test_client()
            rows = other.get("/history").json["scans"]
            self.assertEqual([r["source"] for r in rows], ["Feeder", "Platen"])
            self.assertEqual([r["pages"] for r in rows], [1, 1])
            self.assertRegex(rows[0]["name"], r"^\d{8}-\d{6}-scan\.pdf$")
            self.assertNotIn("path", rows[0])
            link = "/history/" + rows[1]["id"]
            with other.get(link) as r:
                self.assertEqual(r.data, self.pdf)
                self.assertIn(rows[1]["name"], r.headers["Content-Disposition"])
                self.assertTrue(r.headers["Content-Disposition"].startswith("attachment"))
                self.assertTrue(r.cache_control.no_store)
            with other.get(link + "/view") as r:
                self.assertEqual(r.data, self.pdf)
                self.assertTrue(r.headers["Content-Disposition"].startswith("inline"))
                self.assertIn(rows[1]["name"], r.headers["Content-Disposition"])
            self.assertTrue(rows[1]["thumb"])
            with other.get(link + "/thumb") as r:
                self.assertEqual(r.mimetype, "image/jpeg")
                self.assertTrue(r.data.startswith(b"\xff\xd8"))
                self.assertEqual(r.cache_control.max_age, 3600)
            clock.return_value = 1800000000 + TTL
            self.assertEqual(other.get(link).status_code, 404)
            self.assertEqual(other.get(link + "/thumb").status_code, 404)
            self.assertEqual(len(History(tmp).entries()), 1)
            clock.return_value += 30
            self.assertEqual(other.get("/history").json["scans"], [])
            self.assertEqual(os.listdir(tmp), [])

    def test_scan_name_and_pages(self):
        from flask import Response
        writer = PdfWriter()
        for _ in range(3):
            writer.add_blank_page(595, 842)
        buf = io.BytesIO()
        writer.write(buf)
        with patch.dict(os.environ, TZ="UTC"), patch("app.history", None), \
                patch("app.time.time", return_value=1797172205.5), \
                patch("app.scan", return_value=Response(buf.getvalue(), mimetype="application/pdf")):
            import time
            time.tzset()
            r = self.client.post("/scan?source=Feeder", headers=headers)
        time.tzset()
        self.assertEqual(r.headers["X-Scan-Pages"], "3")
        self.assertEqual(r.headers["Content-Disposition"], 'attachment; filename="20261213-143005-scan.pdf"')

    def test_scan_without_thumbnail_still_saved(self):
        import tempfile
        import subprocess
        from history import History
        with tempfile.TemporaryDirectory() as tmp, \
                patch("history.subprocess.run", side_effect=subprocess.CalledProcessError(1, "gs")):
            store = History(tmp)
            key = store.save(self.pdf, "Platen", 1)
            rows = store.entries()
            self.assertEqual([r["id"] for r in rows], [key])
            self.assertIsNone(rows[0]["thumb"])
            self.assertEqual(len(os.listdir(tmp)), 1)

    def test_legacy_history_files_listed(self):
        import tempfile
        from history import History
        with tempfile.TemporaryDirectory() as tmp, patch("history.time.time", return_value=1800000001):
            name = f"1800000000000-Platen-{'a'*32}.pdf"
            with open(os.path.join(tmp, name), "wb") as out:
                out.write(self.pdf)
            rows = History(tmp).entries()
            self.assertEqual(len(rows), 1)
            self.assertIsNone(rows[0]["pages"])

    def test_no_failed_scans_or_prints_saved(self):
        with patch("app.history") as history, patch("app.scan", return_value=("Failed", 502)), \
                patch("app.print_pdf", return_value="Sent"):
            self.client.post("/scan", headers=headers)
            self.client.post("/print", headers=headers)
            history.save.assert_not_called()

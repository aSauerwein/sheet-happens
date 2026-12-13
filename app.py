import io
import ipaddress
import os
import re
import shutil
import struct
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit
from xml.etree import ElementTree

from history import History, scan_name
import hp
import requests
from flask import Flask, Response, request, send_file, jsonify, abort
from pypdf import PdfReader, PdfWriter
from pypdf.errors import PyPdfError
from probe.check import field

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 30 * 1024**2
host = str(ipaddress.IPv4Address(os.environ["PRINTER_IP"]))
base = f"http://{host}/eSCL"
native = os.getenv("HP_M127FN") == "1"
lock = threading.Lock()
net = requests.Session()
net.trust_env = False


history = History(os.environ["SCAN_HISTORY_DIR"]) if os.getenv("SCAN_HISTORY_DIR") else None
if history:
    history.start()


@app.get("/history")
def list_history():
    rows = history.entries() if history else []
    response = jsonify(enabled=history is not None, scans=[
        {key: value for key, value in row.items() if key not in ("path", "thumb")}
        | {"thumb": row["thumb"] is not None} for row in rows
    ])
    response.headers["Cache-Control"] = "no-store"
    return response


def find_scan(key):
    for row in history.entries() if history else []:
        if row["id"] == key:
            return row
    abort(404)


def send_scan_file(path, **options):
    try:
        response = send_file(path.resolve(), conditional=False, etag=False, **options)
    except FileNotFoundError:
        abort(404)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.get("/history/<key>")
def download_history(key):
    row = find_scan(key)
    return send_scan_file(row["path"], mimetype="application/pdf", as_attachment=True,
                          download_name=row["name"])


@app.get("/history/<key>/view")
def view_history(key):
    row = find_scan(key)
    return send_scan_file(row["path"], mimetype="application/pdf", download_name=row["name"])


@app.get("/history/<key>/thumb")
def thumb_history(key):
    row = find_scan(key)
    if not row["thumb"]:
        abort(404)
    response = send_scan_file(row["thumb"], mimetype="image/jpeg")
    # Keys are random and the file never changes; avoid refetching on every list refresh.
    response.headers["Cache-Control"] = "private, max-age=3600"
    return response


@app.get("/")
def index():
    return send_file("index.html")


@app.get("/logo.png")
def logo():
    return send_file("docs/sheet-happens.png", max_age=86400)


@app.get("/status")
def status():
    try:
        r = net.get(base + "/ScannerStatus", timeout=4, allow_redirects=False)
        if r.status_code != 200:
            return dict(state="Offline", loaded=False)
        root = ElementTree.fromstring(r.content)
        state = root.findtext(".//{*}State") or "Unknown"
        loaded = root.findtext(".//{*}AdfState") == "ScannerAdfLoaded"
        if native:
            engine = hp.state(net, host)
            loaded = engine == "scannerAdfLoaded" or loaded
            state = {"ready": "Idle", "processing": "Printing", "scanProcessing": "Scanning",
                     "scannerAdfLoaded": "Idle"}.get(engine, engine)
        return dict(state=state, loaded=loaded)
    except (requests.RequestException, ElementTree.ParseError):
        return dict(state="Offline", loaded=False)


def ipp_header(operation):
    return (struct.pack(">HHIB", 0x101, operation, 1, 1)
            + field(71, b"attributes-charset", b"utf-8")
            + field(72, b"attributes-natural-language", b"en")
            + field(69, b"printer-uri", f"ipp://{host}:631/ipp/print".encode())
            + field(73, b"document-format", b"application/PCLm") + b"\x03")


def submit(data):
    response = net.post(f"http://{host}:631/ipp/print", data=data,
                        headers={"Content-Type": "application/ipp"},
                        timeout=90, allow_redirects=False)
    reply = response.content
    if (response.status_code != 200 or len(reply) < 9
            or reply[0] not in (1, 2) or reply[2] != 0
            or reply[4:8] != b"\x00\x00\x00\x01" or reply[-1] != 3):
        return "Printer did not confirm acceptance. Check its queue before retrying.", 502
    return "Accepted by printer"


def print_pdf(folder):
    if request.mimetype != "application/pdf":
        return "Choose a PDF.", 400
    pdf = request.get_data()
    if not pdf.startswith(b"%PDF-"):
        return "Choose a PDF.", 400
    source = folder / "input.pdf"
    source.write_bytes(pdf)
    try:
        reader = PdfReader(source)
        if reader.is_encrypted or not 1 <= len(reader.pages) <= 50:
            return "Use an unlocked PDF with 1–50 pages.", 400
    except (PyPdfError, ValueError):
        return "Choose a valid PDF.", 400
    if native:
        return hp.print_file(net, host, source, folder)
    output = folder / "output.pclm"
    subprocess.run(["gs", "-q", "-dSAFER", "-dBATCH", "-dNOPAUSE", "-dPDFSTOPONERROR",
                    "-sDEVICE=pclm8", "-dStripHeight=128", "-sCompression=RLE", "-r600", "-sPAPERSIZE=a4", "-dFIXEDMEDIA",
                    "-dPDFFitPage", f"-sOutputFile={output}", str(source)],
                   check=True, timeout=120, stdin=subprocess.DEVNULL)
    with (folder / "job").open("w+b") as job:
        job.write(ipp_header(2))
        with output.open("rb") as converted:
            shutil.copyfileobj(converted, job)
        job.seek(0)
        return submit(job)


def scan(folder):
    source = request.args.get("source", "Platen")
    if source not in ("Platen", "Feeder"):
        return "Invalid source", 400
    if native:
        try:
            pdf = hp.scan_pdf(host, source, folder)
        except RuntimeError as err:
            return f"{err}. Check the paper source and printer display.", 502
        return Response(pdf, mimetype="application/pdf", headers={"Cache-Control": "no-store"})
    settings = f"""<scan:ScanSettings xmlns:scan="http://schemas.hp.com/imaging/escl/2011/05/03"
      xmlns:pwg="http://www.pwg.org/schemas/2010/12/sm">
      <pwg:Version>1.0</pwg:Version><scan:Intent>Document</scan:Intent>
      <pwg:ScanRegions><pwg:ScanRegion><pwg:Height>3508</pwg:Height><pwg:Width>2480</pwg:Width>
      <pwg:XOffset>0</pwg:XOffset><pwg:YOffset>0</pwg:YOffset></pwg:ScanRegion></pwg:ScanRegions>
      <pwg:InputSource>{source}</pwg:InputSource><scan:InputSource>{source}</scan:InputSource>
      <pwg:DocumentFormat>application/pdf</pwg:DocumentFormat>
      <scan:ColorMode>RGB24</scan:ColorMode>
      <scan:XResolution>300</scan:XResolution><scan:YResolution>300</scan:YResolution>
      </scan:ScanSettings>"""
    result = net.post(base + "/ScanJobs", data=settings, timeout=20,
                      headers={"Content-Type": "text/xml"}, allow_redirects=False)
    path = urlsplit(result.headers.get("Location", "")).path.rstrip("/")
    if result.status_code != 201 or not re.fullmatch(r"/eSCL/ScanJobs/[\w.-]+", path):
        return f"Scanner refused the job (HTTP {result.status_code}). Check eSCL support and paper source.", 502
    job = f"http://{host}{path}"
    writer = PdfWriter()
    try:
        for i in range(35 if source == "Feeder" else 1):
            page = net.get(job + "/NextDocument", timeout=90, allow_redirects=False)
            if i and page.status_code in (404, 410):
                break
            if page.status_code != 200 or not page.content.startswith(b"%PDF-"):
                return "No complete PDF received. Check the feeder and display.", 502
            part = folder / f"{i}.pdf"
            part.write_bytes(page.content)
            writer.append(part)
        if not len(writer.pages):
            return "No pages received.", 502
        output = folder / "scan.pdf"
        writer.write(output)
        return Response(output.read_bytes(), mimetype="application/pdf",
                        headers={"Cache-Control": "no-store"})
    finally:
        try:
            net.delete(job, timeout=4, allow_redirects=False)
        except requests.RequestException:
            pass


def count_pages(data):
    try:
        return len(PdfReader(io.BytesIO(data)).pages)
    except (PyPdfError, ValueError):
        app.logger.exception("Could not count scanned pages")
        return None


@app.post("/<any(scan,print):action>")
def run(action):
    if request.headers.get("X-Printer") != "1":
        return "Use the printer page.", 403
    if not lock.acquire(False):
        return "Printer busy. Try again shortly.", 409
    try:
        with tempfile.TemporaryDirectory() as tmp:
            if action == "print":
                return print_pdf(Path(tmp))
            result = scan(Path(tmp))
            if not (isinstance(result, Response) and result.status_code == 200):
                return result
            created = time.time()
            data = result.get_data()
            pages = count_pages(data)
            result.headers["Content-Disposition"] = f'attachment; filename="{scan_name(created)}"'
            if pages:
                result.headers["X-Scan-Pages"] = str(pages)
            if history:
                try:
                    key = history.save(data, request.args.get("source", "Platen"), pages, created)
                    result.headers["X-Scan-Id"] = key
                except OSError:
                    app.logger.exception("Could not save scan history")
                    result.headers["X-History-Error"] = "1"
            return result
    except (requests.RequestException, subprocess.SubprocessError, PyPdfError, OSError, ValueError, ElementTree.ParseError):
        app.logger.exception("Job failed")
        return "Job failed. Check the printer before retrying.", 502
    finally:
        lock.release()

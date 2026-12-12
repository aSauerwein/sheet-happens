"""Optional M127fn backend. HP binary plug-ins must be installed separately."""
import io
import os
import socket
import subprocess
import time
from xml.etree import ElementTree

import requests
from PIL import Image
from pypdf import PdfWriter

PPD = "/app/m127fn.ppd"


def device(host):
    return f"hpaio:/net/HP_LaserJet_Pro_MFP_M127fn?ip={host}"


def state(net, host):
    r = net.get(f"http://{host}/DevMgmt/ProductStatusDyn.xml", timeout=4, allow_redirects=False)
    r.raise_for_status()
    return ElementTree.fromstring(r.content).findtext(".//{*}StatusCategory", "unknown")


def print_file(net, host, source, folder):
    output = folder / "hp.pclm"
    with output.open("wb") as stream:
        subprocess.run(["/usr/sbin/cupsfilter", "-p", PPD, "-e", "-m", "printer/hp",
                        "-o", "PageSize=A4", str(source)], check=True, stdout=stream,
                       stderr=subprocess.PIPE, timeout=150, stdin=subprocess.DEVNULL)
    with output.open("rb") as stream:
        if b"%PCLm" not in stream.read(80):
            return "HP driver returned no printable document.", 502
        stream.seek(0)
        if state(net, host) != "ready":
            return "Printer is busy or needs attention. No document sent.", 409
        with socket.create_connection((host, 9100), timeout=60) as connection:
            while chunk := stream.read(65536):
                connection.sendall(chunk)
            connection.shutdown(socket.SHUT_WR)
    # JetDirect has no IPP job receipt. Wait for the engine before the next file.
    for _ in range(45):
        time.sleep(2)
        try:
            if state(net, host) == "ready":
                return "Sent to printer"
        except (requests.RequestException, ElementTree.ParseError):
            break
    return "Sent, but the printer has not reported ready. Check its display before retrying.", 502


def scan_pdf(host, source, folder):
    feeder = source == "Feeder"
    command = ["scanimage", "-d", device(host), "--source", "ADF" if feeder else "Flatbed",
               "--mode", "Color", "--resolution", "300", "-x", "210", "--format=png"]
    # The M127fn flatbed maximum is 296.926 mm. Leave the height at its default.
    if feeder:
        command.extend(["--batch=page-%03d.png", "--batch-count=35"])
    else:
        command.append("--output-file=page-001.png")
    result = subprocess.run(command, cwd=folder, stdin=subprocess.DEVNULL, capture_output=True,
                            timeout=480, env=dict(os.environ, DBUS_FATAL_WARNINGS="0"))
    pages = sorted(folder.glob("page-*.png"))
    # SANE_STATUS_NO_DOCS (7) signals the end of the feeder.
    if not pages or (result.returncode and not (feeder and result.returncode == 7)):
        raise RuntimeError(f"HP scan failed (SANE status {result.returncode})")
    writer = PdfWriter()
    for path in pages:
        with Image.open(path) as image:
            data = io.BytesIO()
            image.convert("RGB").save(data, "PDF", resolution=300)
            writer.append(data)
        path.unlink()
    pdf = io.BytesIO()
    writer.write(pdf)
    return pdf.getvalue()

"""One private directory per installation. Only completed scan PDFs are indexed."""
import logging
import os
import re
import subprocess
import tempfile
import threading
import time
import uuid
from pathlib import Path

TTL = 86400
NAME = re.compile(r"(\d{13})-(Platen|Feeder)(?:-(\d+)p)?-([0-9a-f]{32})\.pdf")


def scan_name(created):
    """Download name in server local time (set TZ), e.g. 20261213-143005-scan.pdf."""
    return time.strftime("%Y%m%d-%H%M%S", time.localtime(created)) + "-scan.pdf"


class History:
    def __init__(self, directory):
        self.root = Path(directory)
        self.root.mkdir(parents=True, exist_ok=True)

    def start(self):
        for partial in self.root.glob(".scan-*.tmp"):
            partial.unlink(missing_ok=True)
        self.entries()
        threading.Thread(target=self._cleanup, daemon=True).start()

    def _cleanup(self):
        while True:
            time.sleep(60)
            try:
                self.entries()
            except OSError:
                logging.exception("History cleanup failed")

    def save(self, data, source, pages=None, created=None):
        with tempfile.NamedTemporaryFile(dir=self.root, prefix=".scan-", suffix=".tmp",
                                         delete=False) as out:
            partial = Path(out.name)
            try:
                out.write(data)
                out.close()
                stamp = int((time.time() if created is None else created) * 1000)
                count = f"-{pages}p" if pages else ""
                filename = f"{stamp}-{source}{count}-{uuid.uuid4().hex}.pdf"
                os.replace(partial, self.root / filename)
            finally:
                partial.unlink(missing_ok=True)
        self._thumbnail(self.root / filename)
        return NAME.fullmatch(filename).group(4)

    def _thumbnail(self, pdf):
        """Small JPEG of the first page. Optional: the scan stays usable without it."""
        with tempfile.NamedTemporaryFile(dir=self.root, prefix=".scan-", suffix=".tmp",
                                         delete=False) as out:
            partial = Path(out.name)
        try:
            subprocess.run(["gs", "-q", "-dSAFER", "-dBATCH", "-dNOPAUSE", "-dPDFSTOPONERROR",
                            "-sDEVICE=jpeg", "-dJPEGQ=80", "-r20", "-dFirstPage=1", "-dLastPage=1",
                            "-dTextAlphaBits=4", "-dGraphicsAlphaBits=4",
                            f"-sOutputFile={partial}", str(pdf)],
                           check=True, timeout=30, stdin=subprocess.DEVNULL, capture_output=True)
            if partial.stat().st_size:
                os.replace(partial, pdf.with_suffix(".jpg"))
        except (OSError, subprocess.SubprocessError):
            logging.exception("Could not create scan thumbnail")
        finally:
            partial.unlink(missing_ok=True)

    def entries(self):
        now = time.time()
        rows = []
        for path in self.root.glob("*.pdf"):
            match = NAME.fullmatch(path.name)
            if not match or path.is_symlink():
                continue
            stamp, source, pages, key = match.groups()
            created = int(stamp) / 1000
            thumb = path.with_suffix(".jpg")
            if now >= created + TTL:
                path.unlink(missing_ok=True)
                thumb.unlink(missing_ok=True)
                continue
            try:
                size = path.stat().st_size
            except FileNotFoundError:
                continue
            rows.append(dict(id=key, source=source, created=created, expires=created + TTL,
                             size=size, pages=int(pages) if pages else None,
                             name=scan_name(created), path=path,
                             thumb=thumb if thumb.is_file() and not thumb.is_symlink() else None))
        for thumb in self.root.glob("*.jpg"):
            if not thumb.with_suffix(".pdf").exists():
                thumb.unlink(missing_ok=True)
        return sorted(rows, key=lambda row: row["created"], reverse=True)

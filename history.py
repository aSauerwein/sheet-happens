"""One private directory per installation. Only completed scan PDFs are indexed."""
import logging
import os
import re
import tempfile
import threading
import time
import uuid
from pathlib import Path

TTL = 86400
NAME = re.compile(r"(\d{13})-(Platen|Feeder)-([0-9a-f]{32})\.pdf")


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

    def save(self, data, source):
        with tempfile.NamedTemporaryFile(dir=self.root, prefix=".scan-", suffix=".tmp",
                                         delete=False) as out:
            partial = Path(out.name)
            try:
                out.write(data)
                out.close()
                filename = f"{int(time.time()*1000)}-{source}-{uuid.uuid4().hex}.pdf"
                os.replace(partial, self.root / filename)
            finally:
                partial.unlink(missing_ok=True)

    def entries(self):
        now = time.time()
        rows = []
        for path in self.root.glob("*.pdf"):
            match = NAME.fullmatch(path.name)
            if not match or path.is_symlink():
                continue
            stamp, source, key = match.groups()
            created = int(stamp) / 1000
            if now >= created + TTL:
                path.unlink(missing_ok=True)
                continue
            try:
                size = path.stat().st_size
            except FileNotFoundError:
                continue
            rows.append(dict(id=key, source=source, created=created, expires=created + TTL,
                             size=size, path=path))
        return sorted(rows, key=lambda row: row["created"], reverse=True)

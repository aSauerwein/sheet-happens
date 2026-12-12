"""Install HP's M127fn plug-ins locally for the pinned Linux amd64 image."""
import hashlib
import io
from pathlib import Path
import tarfile
import tempfile
import urllib.request

URL = "https://www.openprinting.org/download/printdriver/auxfiles/HP/plugins/hplip-3.22.10-plugin.run"
# Verified against HP's detached signature (4ABA2F66DBD5A95894910E0673D770CDA59047B9).
SHA256 = "bb9648ea0626a9b3cfa29e260348d5d617f328c55b66eda346384c04f4740b1f"
ROOT = Path(__file__).resolve().parents[1] / ".hp-plugins"


def install(payload, target):
    if hashlib.sha256(payload).hexdigest() != SHA256:
        raise SystemExit("Unexpected HP archive digest. Nothing installed.")
    # Read only specific files from the signed archive. Never run its shell code.
    with tarfile.open(fileobj=io.BytesIO(payload[-11479272:]), mode="r:gz") as archive:
        terms = archive.extractfile("./license.txt").read()
        print(terms.decode())
        if input("Type ACCEPT to agree to HP's terms and install locally: ").strip() != "ACCEPT":
            raise SystemExit("Nothing installed.")
        with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
            stage = Path(tmp)
            for name in ("bb_soapht", "hbpl1"):
                data = archive.extractfile(f"./{name}-x86_64.so").read()
                (stage / f"{name}.so").write_bytes(data)
            (stage / "license.txt").write_bytes(terms)
            (stage / "hplip.state").write_text("[plugin]\ninstalled=1\neula=1\nversion=3.22.10\n")
            # The container runs as UID 65534. Mount individual files read-only.
            for path in stage.iterdir():
                path.chmod(0o644)
            stage.rename(target)
    print("HP plug-ins installed locally. Keep .hp-plugins private.")


if __name__ == "__main__":
    if ROOT.exists():
        raise SystemExit("Found .hp-plugins. Reuse it or move it aside before reinstalling.")
    print("Fetching HP's HPLIP 3.22.10 plug-in archive from OpenPrinting.")
    with urllib.request.urlopen(URL, timeout=100) as response:
        install(response.read(12000000), ROOT)

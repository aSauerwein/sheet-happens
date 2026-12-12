"""Read device capabilities without submitting a job or starting a scan."""
import http.client
import ipaddress
import os
import struct
import xml.etree.ElementTree as ET


def field(tag, name, value):
    return struct.pack(">BH", tag, len(name)) + name + struct.pack(">H", len(value)) + value


def attributes(host, path):
    payload = (struct.pack(">HHIB", 0x101, 11, 1, 1)
               + field(71, b"attributes-charset", b"utf-8")
               + field(72, b"attributes-natural-language", b"en")
               + field(69, b"printer-uri", f"ipp://{host}:631{path}".encode()) + b"\x03")
    conn = http.client.HTTPConnection(host, 631, timeout=6)
    try:
        conn.request("POST", path, payload, {"Content-Type": "application/ipp"})
        response = conn.getresponse()
        data = response.read(1048576)
        if response.status != 200 or len(data) < 9 or data[2] != 0:
            raise ValueError(f"HTTP {response.status}, IPP header {data[:8].hex()}")
        pos, name = 8, b""
        while pos < len(data):
            tag = data[pos]
            pos += 1
            if tag == 3:
                return
            if tag < 16:
                continue
            size = struct.unpack_from(">H", data, pos)[0]
            pos += 2
            name = data[pos:pos+size] or name
            pos += size
            size = struct.unpack_from(">H", data, pos)[0]
            pos += 2
            if name in (b"printer-make-and-model", b"document-format-supported", b"urf-supported"):
                print(path, name.decode(), data[pos:pos+size].decode(errors="replace"))
            pos += size
        raise ValueError("Incomplete IPP response")
    finally:
        conn.close()


def scanner(host, port):
    conn = http.client.HTTPConnection(host, port, timeout=6)
    try:
        conn.request("GET", "/eSCL/ScannerCapabilities")
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError(f"HTTP {response.status}")
        root = ET.fromstring(response.read(1048576))
        if not root.tag.endswith("ScannerCapabilities"):
            raise ValueError("Unexpected capabilities response")
        print("eSCL port", port)
        for key in ("Platen", "Adf", "DocumentFormat", "DocumentFormatExt", "XResolution", "ColorMode"):
            values = {item.text.strip() if item.text else "" for item in root.iter()
                      if item.tag.split("}")[-1] == key}
            if values:
                print(key, sorted(values) if any(values) else "present")
    finally:
        conn.close()


if __name__ == "__main__":
    host = str(ipaddress.IPv4Address(os.environ["PRINTER_IP"]))
    for check, endpoints in [(attributes, ["/ipp/print", "/ipp/printer", "/ipp"]),
                             (scanner, [80, 8080, 631])]:
        for endpoint in endpoints:
            try:
                check(host, endpoint)
                break
            except (OSError, ValueError, ET.ParseError, struct.error, http.client.HTTPException) as exc:
                print(check.__name__, endpoint, exc)
        else:
            print(check.__name__, "inconclusive")

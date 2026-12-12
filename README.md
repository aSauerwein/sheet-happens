![Sheet Happens — browser-based scanning and printing](docs/sheet-happens.png)

[![Container build and tests](https://github.com/aSauerwein/sheet-happens/actions/workflows/image.yaml/badge.svg)](https://github.com/aSauerwein/sheet-happens/actions/workflows/image.yaml)

**Scan paper to PDF and print PDFs from a browser.** Sheet Happens is a self-hosted web app for network multifunction printers. Put a document on the flatbed or in the automatic document feeder, click **Scan & download**, and save the PDF. Drop one or more PDFs on **Print** to send them straight to the printer.

For the **HP LaserJet Pro MFP M127fn (CZ181A)** over Ethernet, use the HP backend below. The default generic backend uses eSCL (AirScan) and IPP with Ghostscript PCLm conversion. Neither backend requires a running CUPS server or a cloud account.

### HP LaserJet Pro MFP M127fn

On this model, the eSCL status endpoint works but job creation returned HTTP 404. Generic IPP jobs stalled even though Validate-Job succeeded. **Use HP_M127FN=1 with the matching HP plug-ins** for this printer. We verified a 300 dpi flatbed scan and one printed page using HPAIO and HPCUPS on Linux. Feeder behavior is unverified.

The container includes open-source HPLIP tools. HP's separately licensed binary plug-ins are excluded. After accepting HP's terms, install the matching plug-ins privately for your HPLIP version (3.22.10 on Debian trixie). Mount the scan and print plug-in directories at `/usr/share/hplip/scan/plugins` (bb_soapht.so) and `/usr/share/hplip/prnt/plugins` (hbpl1.so), plus the matching HP installation state at `/var/lib/hp/hplip.state`. Set HP_M127FN=1 in the app container environment. Allow TCP ports 80, 8289 and 9100 and UDP 161 to the printer. Use a single replica. The HP path uses scanimage for capture and cupsfilter with the model PPD for JetDirect printing.

> **Printing starts immediately**, including when you choose files in the file picker. There is no confirmation dialog. Start with a one-page test document.

## Will my printer work?

The server needs network access to a single printer at a stable IPv4 address. Run the read-only compatibility check from a machine on that network. Replace the example address throughout this guide with your printer's address.

```sh
git clone https://github.com/aSauerwein/sheet-happens.git
cd sheet-happens
export PRINTER_IP=192.0.2.1
python3 probe/check.py
```

The check uses only the Python standard library. It reads device capabilities without printing or scanning.

| Feature | What to look for |
| --- | --- |
| Scan | eSCL on port 80, PDF output, RGB24 color and 300 dpi |
| Flatbed or feeder | Platen or Adf in scanner capabilities |
| Print | /ipp/print on port 631 with application/PCLm in document-format-supported |

The checker tries several endpoints for diagnosis. The app currently uses only the endpoints listed above. AirPrint support alone doesn't guarantee PCLm. Printers that only accept URF, PWG Raster or native PDF need a different print path.

These checks are for the generic backend. Advertised capabilities alone do not confirm hardware compatibility. [Report compatibility](https://github.com/aSauerwein/sheet-happens/issues) with your model, firmware and results. Remove IP addresses, serial numbers and document contents first.

## Generic backend quick start with Docker Compose

From the checkout above, with PRINTER_IP exported, run:

```sh
docker compose up --build -d
curl http://127.0.0.1:8080/status
```

Open **[Sheet Happens](http://127.0.0.1:8080)**. Compose builds from source and binds to localhost. To stop it, run `docker compose down`. You can also put `PRINTER_IP=192.0.2.1` with your own address in a local .env file.

### Defaults and limits

- **Scan** uses A4, 300 dpi and color. The feeder reads up to 35 single-sided sheets into one PDF. Check the page count before discarding originals.
- **Print** fits each page to A4, one copy, monochrome on the M127fn. Use unlocked PDFs up to 30 MiB and 50 pages each. Files are submitted sequentially.
- **Status** reflects scanner availability in generic mode and device state in HP mode. A print acceptance means the printer acknowledged the job. Check its display or queue before retrying a stalled job.
- **Storage** is temporary. There is no document library or durable queue. Large jobs can require substantial temporary space.

## Network and privacy

There is **no built-in authentication**. Anyone who can reach the app can start scans, retrieve paper documents and use toner. Keep it on localhost or behind an authenticated reverse proxy with network restrictions. Use trusted PDFs and a trusted LAN. Traffic from the app to the device is unencrypted HTTP. Do not expose port 8080 directly to the internet.

## Kubernetes and k3s

The [image workflow](.github/workflows/image.yaml) builds Linux amd64 containers at `ghcr.io/asauerwein/sheet-happens`. Main builds use `sha-<commit>` tags and version tags such as v0.2.0 publish 0.2.0. If registry access is unavailable, build the Dockerfile and push it to your own registry.

Use one replica, one Gunicorn worker and a Recreate deployment strategy. The job lock is local to the process. Set PRINTER_IP, expose TCP 8080 through a ClusterIP Service and mount writable scratch space at /tmp. The image runs as UID 65534. No persistent volume is required. Allow outbound TCP 80 and 631 to the device.

To test connectivity from a pod, edit the example address in [probe/kustomization.yaml](probe/kustomization.yaml), then run in your intended namespace:

```sh
kubectl apply -k probe
kubectl wait --for=condition=complete job/printer-check --timeout=130s
kubectl logs job/printer-check
kubectl delete -k probe
```

## Development and troubleshooting

Install Python 3.13 or 3.14 and Ghostscript with the pclm output device. Check with `gs -h | grep -w pclm`.

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m unittest -v
.venv/bin/gunicorn -b 127.0.0.1:8080 --threads 4 --workers 1 app:app
```

Tests use simulated device responses and real PDF conversion. CI runs them inside the built container with networking disabled. If the device shows Offline, check the address and routing from the server. If printing works but scanning fails, check eSCL access and the selected paper source separately.

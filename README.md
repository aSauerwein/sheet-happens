![Sheet Happens — browser-based scanning and printing](docs/sheet-happens.png)

[![Container build and tests](https://github.com/aSauerwein/sheet-happens/actions/workflows/image.yaml/badge.svg)](https://github.com/aSauerwein/sheet-happens/actions/workflows/image.yaml)

**Scan paper to PDF and print PDFs from a browser.** Sheet Happens is a self-hosted web app for network multifunction printers. Put a document on the flatbed or in the automatic document feeder, click **Scan flatbed** or **Scan document feeder**, and save the PDF. Drop one or more PDFs on **Print** to send them straight to the printer.

For the **HP LaserJet Pro MFP M127fn (CZ181A)** over Ethernet, use the HP backend below. The default generic backend uses eSCL (AirScan) and IPP with Ghostscript PCLm conversion. Neither backend requires a running CUPS server or a cloud account.

## Home Assistant

[![Add the Sheet Happens app repository to Home Assistant](https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg)](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2FaSauerwein%2Fhassio-addons)

Confirm **Add**, find **Sheet Happens** in the app store and install it. See the [app guide](https://github.com/aSauerwein/hassio-addons/tree/main/sheet-happens) to connect to an existing server or run it directly inside Home Assistant.

## HP LaserJet Pro MFP M127fn

**Scan refused with HTTP 404? Stuck on “Printing”?** On our M127fn, the scanner reported Idle and the printer accepted IPP Validate-Job, but neither operation worked through the generic backend. Use the HP setup below. It produced a one-page flatbed PDF and a physical test print. The automatic document feeder is still unverified.

### Quick start for the M127fn

Use Linux amd64, Python 3 and Docker Compose v2. Replace the example IPv4 address with your printer's address. Run these commands on the Docker host.

```sh
git clone https://github.com/aSauerwein/sheet-happens.git
cd sheet-happens
export PRINTER_IP=192.0.2.1
python3 scripts/setup-hp.py
docker compose -f compose.hp.yaml up -d
curl http://127.0.0.1:8080/status
```

Open [Sheet Happens](http://127.0.0.1:8080), click **Scan flatbed** to scan one sheet. Then drop a one-page PDF to check printing. If an earlier job is stuck, follow the recovery steps below first.

The [setup helper](scripts/setup-hp.py) downloads HP's HPLIP 3.22.10 archive from OpenPrinting, checks its SHA-256 against the HP-signed copy, and displays the license. Type `ACCEPT` only if you agree. The helper reads the archive without executing its installer. HP's terms restrict redistribution, so the binaries stay in the local, Git-ignored `.hp-plugins/` directory. **Keep this folder private.** The [HP Compose file](compose.hp.yaml) mounts the files read-only and sets `HP_M127FN=1`. Reuse the same Compose file for subsequent starts and stops. The default Compose file selects the generic backend.

### What fixed the M127fn

| Symptom | Working path |
| --- | --- |
| eSCL status works but POST /eSCL/ScanJobs returns 404 | HPAIO via scanimage and HP's bb_soapht.so over TCP 8289. The app combines the images into a PDF. |
| The printer stays on “Printing” with zero completed pages and spool-area-full-report | HPCUPS via cupsfilter, the M127fn PPD and HP's hbpl1.so. Send the resulting printer data over JetDirect on TCP 9100. |
| The scanner reports Idle while a print job is stuck | HP mode reads the device's overall status from /DevMgmt/ProductStatusDyn.xml on TCP 80. |
| scanimage rejects 297 mm as an invalid height | Set width to 210 mm and leave height at the flatbed default. Our scanner reported a maximum of 296.926 mm. |

**Recover a stuck queue.** Stop submitting files. Cancel the stalled job at the printer, check for other pending jobs and wait for Ready. If it stays stuck, power-cycle the printer after checking that no one else is using it. In our tests a restart cleared the blocked connection. Changing the print driver and transport fixed subsequent output. Check for an existing print before retrying to avoid duplicates.

**Network and Kubernetes.** Allow the container to reach the printer on TCP 80, 8289 and 9100 and UDP 161. Use a single replica. For Kubernetes, provision the files privately and use the exact mount paths in [compose.hp.yaml](compose.hp.yaml). Match plug-in versions to the image's HPLIP version when upgrading. The pinned image uses Debian trixie and HPLIP 3.22.10.

> **Printing starts immediately**, including when you choose files in the file picker. There is no confirmation dialog. Start with a one-page test document.

## Generic printer compatibility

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
- **Storage** is temporary by default. Large jobs can require substantial scratch space.

## Shared scan history

Set `SCAN_HISTORY_DIR` to a dedicated writable directory to enable history. Mount a persistent volume there if scans should survive restarts. Keep it out of backups. Everyone who can open the site can download all successful scans from the last 24 hours. Print uploads are never saved to history. Direct links expire after 24 hours. While running, the service removes expired files at least once per minute and also cleans up on startup. Files downloaded to your own device are unaffected.

Each entry shows a first-page thumbnail, the scan source, time, page count and file size. **View** opens the PDF in the browser's built-in viewer, **Download** saves it. Thumbnails are small JPEGs stored next to each scan and deleted with it.

After a scan finishes, the page shows it with **View** and **Download** instead of downloading it automatically. The thumbnail appears there only when history is enabled.

## Scan file names

Scans download as `YYYYMMDD-HHMMSS-scan.pdf`, for example `20261213-143005-scan.pdf`, both right after scanning and from the history. The time comes from the server clock. Set `TZ` to your time zone (for example `TZ=Europe/Berlin`), otherwise it is UTC.

## Network and privacy

There is **no built-in authentication**. Anyone who can reach the app can start scans, retrieve paper documents and use toner. Keep it on localhost or behind an authenticated reverse proxy with network restrictions. Use trusted PDFs and a trusted LAN. Traffic from the app to the device is unencrypted HTTP. Do not expose port 8080 directly to the internet.

## Kubernetes and k3s

The [image workflow](.github/workflows/image.yaml) builds Linux amd64 containers at `ghcr.io/asauerwein/sheet-happens`. Main builds use `sha-<commit>` tags and version tags such as v0.2.0 publish 0.2.0. If registry access is unavailable, build the Dockerfile and push it to your own registry.

Use one replica, one Gunicorn worker and a Recreate deployment strategy. The job lock is local to the process. Set PRINTER_IP, expose TCP 8080 through a ClusterIP Service and mount writable scratch space at /tmp. The image runs as UID 65534. No persistent volume is required. In generic mode, allow outbound TCP 80 and 631 to the device. For the M127fn, use the HP network settings above.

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

Tests use simulated device responses and real PDF conversion. CI runs them inside the built container with networking disabled. If the device shows Offline, check the address and routing from the server. If printing works but scanning fails, check the selected paper source and the scan protocol for your backend.

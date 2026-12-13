FROM python:3.13-slim-trixie
RUN apt-get update && apt-get install -y --no-install-recommends ghostscript cups cups-filters printer-driver-hpcups sane-utils libsane-hpaio tzdata && rm -rf /var/lib/apt/lists/* && gs -h | grep -w pclm
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY probe/check.py probe/check.py
RUN /usr/lib/cups/daemon/cups-driverd cat drv:///hpcups.drv/hp-laserjet_pro_mfp_m127fn.ppd > m127fn.ppd && grep -q hpcups m127fn.ppd && test -x /usr/sbin/cupsfilter && test -x /usr/bin/scanimage
COPY docs/sheet-happens.png docs/sheet-happens.png
COPY app.py hp.py history.py index.html ./
ENV HOME=/tmp PYTHONDONTWRITEBYTECODE=1
USER 65534:65534
CMD ["gunicorn","--bind=0.0.0.0:8080","--workers=1","--threads=4","--timeout=300","app:app"]

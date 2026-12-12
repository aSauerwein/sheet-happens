FROM python:3.13-slim-trixie
RUN apt-get update && apt-get install -y --no-install-recommends ghostscript && rm -rf /var/lib/apt/lists/* && gs -h | grep -w pclm
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY probe/check.py probe/check.py
COPY app.py index.html ./
ENV HOME=/tmp PYTHONDONTWRITEBYTECODE=1
USER 65534:65534
CMD ["gunicorn","--bind=0.0.0.0:8080","--workers=1","--threads=4","--timeout=300","app:app"]

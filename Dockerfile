FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1 TZ=Europe/Stockholm
# pecron-monitor är låst till exakt den granskade versionen (v0.8.9). Uppdateras inte av sig själv.
RUN apt-get update && apt-get install -y --no-install-recommends tzdata && rm -rf /var/lib/apt/lists/* \
 && pip install flask==3.1.* waitress==3.* \
    "https://github.com/attractify-logan/pecron-monitor/archive/9d31a5e4a647b9c2db1c9073bebd55b2ac2a195a.tar.gz"
WORKDIR /app
COPY *.py ./
COPY static ./static
HEALTHCHECK --interval=60s --timeout=5s CMD python -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8080/api/lage', timeout=4)"
CMD ["python", "app.py"]

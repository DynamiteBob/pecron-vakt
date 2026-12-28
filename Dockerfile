FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 TZ=Europe/Stockholm
# Låst till exakt den granskade versionen (v0.8.9). Uppdateras inte av sig själv.
RUN pip install "https://github.com/attractify-logan/pecron-monitor/archive/9d31a5e4a647b9c2db1c9073bebd55b2ac2a195a.tar.gz"
WORKDIR /app
COPY vakt.py hamta_nyckel.py ./
CMD ["python", "vakt.py"]

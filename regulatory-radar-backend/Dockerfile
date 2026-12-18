# RegRadar backend — obraz dlya lokalnogo/prod zapuska
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt \
    && groupadd --system regradar \
    && useradd --system --gid regradar --home-dir /app --shell /usr/sbin/nologin regradar

COPY app ./app
COPY run.py ./

ENV RADAR_DB=/data/radar.db \
    RADAR_UPLOADS=/data/uploads

RUN mkdir -p /data && chown -R regradar:regradar /data /app

USER regradar

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)"

CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]

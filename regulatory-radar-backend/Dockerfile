# RegRadar backend — production-ish obraz
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# Tolko kod prilozheniya; testy i .venv v obraz ne kladyom
COPY app ./app
COPY run.py ./

# DB i uploads zhyvut v /data (mount volume v compose)
ENV RADAR_DB=/data/radar.db \
    RADAR_UPLOADS=/data/uploads

RUN mkdir -p /data

EXPOSE 8000

CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]

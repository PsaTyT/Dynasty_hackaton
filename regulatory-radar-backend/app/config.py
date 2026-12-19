# config.py — tut zhivut vse nastrojki radar-a
import os
from pathlib import Path

from dotenv import load_dotenv

# koren' backend-a (roditel' papki app)
BASE_DIR = Path(__file__).resolve().parent.parent

# podhvatyvaem .env (klyuch AI i proch.), esli on est
load_dotenv(BASE_DIR / ".env")

# kuda kladyom fajly i bazu (moжno perebit cherez env dlya testov)
UPLOAD_DIR = Path(os.environ.get("RADAR_UPLOADS", BASE_DIR / "uploads"))
TMP_DIR = UPLOAD_DIR / "tmp"
DB_PATH = Path(os.environ.get("RADAR_DB", BASE_DIR / "radar.db"))

# PostgreSQL (opt-in): DATABASE_URL=postgresql://user:pass@host:5432/db
# Esli ne zadan — ispolzuetsya SQLite iz DB_PATH.
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()

# limit razmera fajla v megabajtah
MAX_FILE_SIZE_MB = int(os.environ.get("RADAR_MAX_MB", 15))
MAX_FILE_SIZE_BYTES = MAX_FILE_SIZE_MB * 1024 * 1024
_PORTABLE_OCR = BASE_DIR / ".ocr"
_PORTABLE_TESSERACT = _PORTABLE_OCR / ("tesseract.exe" if os.name == "nt" else "tesseract")
OCR_TESSERACT = os.environ.get("RADAR_OCR_TESSERACT", "").strip()
OCR_TESSDATA = os.environ.get("RADAR_OCR_TESSDATA", "").strip()
if not OCR_TESSERACT and _PORTABLE_TESSERACT.is_file():
    OCR_TESSERACT = str(_PORTABLE_TESSERACT)
    OCR_TESSDATA = OCR_TESSDATA or str(_PORTABLE_OCR / "tessdata")
OCR_TESSERACT = OCR_TESSERACT or "tesseract"

# kakie rasshireniya puskaem v sistemu
ALLOWED_EXT = {"pdf", "doc", "docx"}

# mimy tipy dlya skachivaniya
MIME_MAP = {
    "pdf": "application/pdf",
    "doc": "application/msword",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}

# statusy obrabotki dokumenta (zhiznennyj cikl)
STATUSY = ("pending", "processing", "ready", "failed")

# skolko zhivet sessiya (token) v chasah
SESSION_TTL_HOURS = int(os.environ.get("RADAR_SESSION_TTL_H", 24 * 7))

# --- AI ---
AI_API_KEY = os.environ.get("AI_API_KEY", "").strip()
AI_BASE_URL = os.environ.get("AI_BASE_URL", "").strip().rstrip("/") or "https://api.giga.chat/v1"
AI_MODEL = os.environ.get("AI_MODEL", "").strip() or "GigaChat-2-Pro"
AI_SCOPE = os.environ.get("AI_SCOPE", "").strip() or "GIGACHAT_API_PERS"
AI_CA_BUNDLE = os.environ.get("AI_CA_BUNDLE", "").strip()

# statusy normativnogo trebovaniya (monitoring)
REQUIREMENT_STATUSES = ("new", "reviewing", "processed")

# statusy i prioritety zadach (plan dejstvij)
TASK_STATUSES = ("new", "in_progress", "review", "done")
TASK_PRIORITIES = ("low", "medium", "high")

# skolko zhivet priglashenie v dnyah
INVITATION_TTL_DAYS = int(os.environ.get("RADAR_INVITE_TTL_D", 7))

# --- pochta (SMTP); esli ne zadana, pisma pishem v outbox.log ---
SMTP_HOST = os.environ.get("SMTP_HOST", "").strip()
SMTP_PORT = int(os.environ.get("SMTP_PORT", 587))
SMTP_USER = os.environ.get("SMTP_USER", "").strip()
SMTP_PASSWORD = os.environ.get("SMTP_PASSWORD", "").strip()
SMTP_FROM = os.environ.get("SMTP_FROM", "").strip() or SMTP_USER
SMTP_TLS = os.environ.get("SMTP_TLS", "1") == "1"
FRONTEND_URL = os.environ.get("FRONTEND_URL", "http://localhost:5173").rstrip("/")

# --- monitoring istochnikov ---
MONITORING_SCHEDULER = os.environ.get("RADAR_MONITORING_SCHEDULER", "1") == "1"
NORM_RECHECK_GIGACHAT = os.environ.get("RADAR_NORM_RECHECK_GIGACHAT", "0") == "1"
MONITORING_TICK_SECONDS = int(os.environ.get("RADAR_MONITORING_TICK_S", 60))
SOURCE_DEFAULT_INTERVAL_HOURS = int(os.environ.get("RADAR_SOURCE_INTERVAL_H", 24))

# vremya zhizni tokenov podtverzhdeniya pochty / sbrosa parolya
AUTH_TOKEN_TTL_HOURS = int(os.environ.get("RADAR_AUTH_TOKEN_TTL_H", 24))

# --- zashchita ot perebora (schetchiki v pamyati processa) ---
LOGIN_MAX_FAILS = int(os.environ.get("RADAR_LOGIN_MAX_FAILS", 5))
LOGIN_WINDOW_SECONDS = int(os.environ.get("RADAR_LOGIN_WINDOW_S", 900))
LOGIN_IP_MAX_FAILS = int(os.environ.get("RADAR_LOGIN_IP_MAX_FAILS", 30))
REGISTER_LIMIT = int(os.environ.get("RADAR_REGISTER_LIMIT", 100))
REGISTER_WINDOW_SECONDS = int(os.environ.get("RADAR_REGISTER_WINDOW_S", 3600))
FORGOT_LIMIT = int(os.environ.get("RADAR_FORGOT_LIMIT", 5))
FORGOT_WINDOW_SECONDS = int(os.environ.get("RADAR_FORGOT_WINDOW_S", 3600))
RESEND_LIMIT = int(os.environ.get("RADAR_RESEND_LIMIT", 5))
RESEND_WINDOW_SECONDS = int(os.environ.get("RADAR_RESEND_WINDOW_S", 3600))

# --- CORS: spisok originov cherez zapyatuyu, "*" = razreshit vse (dlya razrabotki) ---
CORS_ORIGINS = [
    o.strip() for o in os.environ.get("RADAR_CORS_ORIGINS", "*").split(",") if o.strip()
] or ["*"]

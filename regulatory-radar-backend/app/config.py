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

# limit razmera fajla v megabajtah
MAX_FILE_SIZE_MB = int(os.environ.get("RADAR_MAX_MB", 15))
MAX_FILE_SIZE_BYTES = MAX_FILE_SIZE_MB * 1024 * 1024

# kakie rasshireniya puskaem v sistemu
ALLOWED_EXT = {"pdf", "docx"}

# mimy tipy dlya skachivaniya
MIME_MAP = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}

# statusy obrabotki dokumenta (zhiznennyj cikl)
STATUSY = ("pending", "processing", "ready", "failed")

# skolko zhivet sessiya (token) v chasah
SESSION_TTL_HOURS = int(os.environ.get("RADAR_SESSION_TTL_H", 24 * 7))

# --- AI ---
# klyuch i adres LLM-provajdera; zapolnyaet ekspert po vnedreniyu II cherez .env
AI_API_KEY = os.environ.get("AI_API_KEY", "")
AI_BASE_URL = os.environ.get("AI_BASE_URL", "")
AI_MODEL = os.environ.get("AI_MODEL", "")

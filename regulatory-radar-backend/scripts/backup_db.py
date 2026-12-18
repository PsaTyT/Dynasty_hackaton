# scripts/backup_db.py — rezervnaya kopiya SQLite i uploads
# Zapusk (iz kornya backend): .\.venv\Scripts\python.exe scripts\backup_db.py
import shutil
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import config  # noqa: E402


def main():
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out = ROOT / "backups"
    out.mkdir(parents=True, exist_ok=True)

    db_src = Path(config.DB_PATH)
    if db_src.exists():
        dst = out / f"radar_{stamp}.db"
        src = sqlite3.connect(str(db_src))
        target = sqlite3.connect(str(dst))
        try:
            src.backup(target)
        finally:
            target.close()
            src.close()
        print("DB backup:", dst)
    else:
        print("DB ne najdena:", db_src)

    uploads = Path(config.UPLOAD_DIR)
    if uploads.exists():
        dst_dir = out / f"uploads_{stamp}"
        shutil.copytree(uploads, dst_dir)
        print("Uploads backup:", dst_dir)

    print("Gotovo. Papka backups:", out)


if __name__ == "__main__":
    main()

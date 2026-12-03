# storage.py — hranim fajly na diske
import shutil
import uuid
from pathlib import Path

from .config import TMP_DIR, UPLOAD_DIR


def sozdaj_katalogi():
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    TMP_DIR.mkdir(parents=True, exist_ok=True)


def novyj_id() -> str:
    # unikalnyj id dokumenta — hex bez defisov, koroche i proshche
    return uuid.uuid4().hex


def sohrani_vremennyj(content: bytes, ext: str) -> Path:
    # snachala v tmp, potom perevedyom v postoyannoe mesto (posle vseh proverok)
    tmp = TMP_DIR / f"tmp_{novyj_id()}.{ext}"
    tmp.write_bytes(content)
    return tmp


def perenes_fajl(tmp_path: Path, doc_id: str, ext: str) -> Path:
    final = UPLOAD_DIR / f"{doc_id}.{ext}"
    shutil.move(str(tmp_path), str(final))
    return final


def udali_fajl(path: Path):
    if path and path.exists():
        path.unlink()


def udali_vremennye():
    for f in TMP_DIR.glob("*"):
        try:
            f.unlink()
        except Exception:
            pass

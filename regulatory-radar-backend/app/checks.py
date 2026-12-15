# checks.py — proverki fajla pered tem kak polozhit ego v hranilishe
from pathlib import Path

from .config import ALLOWED_EXT, MAX_FILE_SIZE_BYTES


def poluchi_rasshirenie(imya: str) -> str:
    """Vernyom rasshirenie bez tochki, v nizhnem registre."""
    tochka = imya.rfind(".")
    if tochka == -1 or tochka == len(imya) - 1:
        return ""
    return imya[tochka + 1 :].lower()


def prover_format(imya: str) -> str:
    """Vozvrashchaet rasshirenie, ili kidaet ValueError."""
    ext = poluchi_rasshirenie(imya)
    if ext not in ALLOWED_EXT:
        dopustimo = ", ".join(sorted(ALLOWED_EXT))
        raise ValueError(f"Nedopustimyj format: .{ext or '?'}. Nuzhno: {dopustimo}")
    return ext


def prover_razmer(size_bytes: int) -> None:
    if size_bytes <= 0:
        raise ValueError("Fajl pustoj (0 bajt) — net chto hranit")
    if size_bytes > MAX_FILE_SIZE_BYTES:
        raise ValueError(
            f"Fajl slishkom bolshoj: {size_bytes} bajt. Limit {MAX_FILE_SIZE_BYTES // (1024 * 1024)} MB"
        )


def prover_chitaemost(path: Path, ext: str) -> dict:
    """Probuem real'no otkryt fajl. Vozvrashchaet metainfu (stranicy/abzacy)."""
    try:
        if ext == "pdf":
            return _chitaj_pdf(path)
        if ext == "docx":
            return _chitaj_docx(path)
        if ext == "doc":
            from .legacy_word import read_legacy_word

            return {"pages_or_paras": sum(bool(text.strip()) for text in read_legacy_word(path))}
        raise ValueError(f"Nepodderzhivaemyj tip: {ext}")
    except ValueError:
        raise
    except Exception as e:
        # lyubaya oshibka parsera = fajl nelzya prochitat
        raise ValueError(f"Ne udalos prochitat fajl: {e}")


def _chitaj_pdf(path: Path) -> dict:
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    if reader.is_encrypted:
        try:
            reader.decrypt("")
        except Exception:
            pass
    stranicy = len(reader.pages)
    if stranicy == 0:
        raise ValueError("PDF bez stranic — nelzya prochitat")
    return {"pages_or_paras": stranicy}


def _chitaj_docx(path: Path) -> dict:
    import docx

    doc = docx.Document(str(path))
    abzacy = [p for p in doc.paragraphs if p.text and p.text.strip()]
    return {"pages_or_paras": len(abzacy)}

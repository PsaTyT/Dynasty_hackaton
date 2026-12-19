"""Local OCR fallback for PDF pages that lack usable embedded text."""

import io
import logging
import os
import re
import shutil
import subprocess
import time
from collections.abc import Callable, Iterator
from contextlib import ExitStack
from threading import Lock

import pypdfium2 as pdfium
from pypdf import PdfReader

from . import config

logger = logging.getLogger(__name__)
_PDFIUM_LOCK = Lock()
_MAX_SCAN_PAGES = 60
_SCAN_TIMEOUT = 150
_PAGE_TIMEOUT = 25
_MAX_IMAGE_SIDE = 4000


class PdfOcrError(ValueError):
    pass


def usable_text(text: str, *, min_words: int = 1) -> bool:
    words = re.findall(r"[a-zа-яё]{3,}", text, re.I)
    mixed = sum(bool(re.search("[a-z]", word, re.I) and re.search("[а-яё]", word, re.I)) for word in words)
    return len(words) >= min_words and mixed * 10 < len(words)


def _page_png(document: pdfium.PdfDocument, index: int) -> bytes:
    with _PDFIUM_LOCK, ExitStack() as resources:
        page = document[index]
        resources.callback(page.close)
        scale = min(300 / 72, _MAX_IMAGE_SIDE / max(page.get_size()))
        bitmap = page.render(scale=scale, grayscale=True)
        resources.callback(bitmap.close)
        image = bitmap.to_pil()
        resources.callback(image.close)
        with io.BytesIO() as output:
            image.save(output, format="PNG")
            return output.getvalue()


def _recognize_page(command: list[str], png: bytes, timeout: float) -> str:
    env = os.environ.copy()
    env["OMP_THREAD_LIMIT"] = "1"
    result = subprocess.run(
        command, input=png, capture_output=True, timeout=timeout, check=True, env=env,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )
    return result.stdout.decode("utf-8").strip()


def page_texts(reader: PdfReader, usable: Callable[[str], bool]) -> Iterator[str]:
    executable = shutil.which(config.OCR_TESSERACT)
    command = [executable, "stdin", "stdout", "-l", "rus+eng", "--psm", "3"] if executable else []
    if command and config.OCR_TESSDATA:
        command.extend(["--tessdata-dir", config.OCR_TESSDATA])

    document = None
    ocr_pages = 0
    deadline = 0.0
    try:
        for index, page in enumerate(reader.pages):
            embedded = page.extract_text() or ""
            if not command or usable(embedded):
                yield embedded
                continue
            if document is None:
                deadline = time.monotonic() + _SCAN_TIMEOUT
                with _PDFIUM_LOCK:
                    document = pdfium.PdfDocument(reader.stream, password="")
            ocr_pages += 1
            if ocr_pages > _MAX_SCAN_PAGES or time.monotonic() >= deadline:
                raise PdfOcrError("Превышен лимит распознавания PDF. Разделите скан на части.")
            image = _page_png(document, index)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise PdfOcrError("Превышено время распознавания PDF. Разделите скан на части.")
            recognized = _recognize_page(command, image, min(_PAGE_TIMEOUT, remaining))
            yield recognized if usable(recognized) else embedded
    except (OSError, subprocess.SubprocessError, pdfium.PdfiumError, UnicodeError) as error:
        logger.warning("OCR PDF failed (%s).", type(error).__name__)
        raise PdfOcrError("Не удалось распознать скан PDF. Проверьте качество скана и настройку OCR.") from error
    finally:
        if document is not None:
            with _PDFIUM_LOCK:
                document.close()

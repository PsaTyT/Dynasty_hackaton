from reportlab.pdfgen import canvas

from app import document_analysis, official_editions, pdf_ocr


def test_ocr_keeps_text_layer_and_page_number(tmp_path, monkeypatch):
    path = tmp_path / "mixed.pdf"
    embedded = "This page already contains a readable text layer and should remain untouched by optical recognition."
    recognized = (
        "Настоящее указание вступает в силу с первого января следующего календарного года "
        "после официального опубликования на сайте Банка России."
    )
    pdf = canvas.Canvas(str(path))
    pdf.drawString(40, 780, embedded)
    pdf.showPage()
    pdf.rect(40, 780, 100, 20)
    pdf.save()

    calls = []

    def recognize(command, image, timeout):
        assert command[:3] == ["test-tesseract", "stdin", "stdout"]
        assert image.startswith(b"\x89PNG")
        calls.append(timeout)
        return recognized

    monkeypatch.setattr(pdf_ocr.shutil, "which", lambda binary: "test-tesseract")
    monkeypatch.setattr(pdf_ocr, "_recognize_page", recognize)
    pages = list(document_analysis._text_blocks(path, "pdf"))
    assert [(text.strip(), kind, number) for text, kind, number in pages] == [
        (embedded, "page", 1),
        (recognized, "page", 2),
    ]
    assert len(calls) == 1
    official = official_editions._pdf_text(official_editions._pdf_reader(path.read_bytes()))
    assert tuple(text.strip() for text in official) == (embedded, recognized)
    assert len(calls) == 2

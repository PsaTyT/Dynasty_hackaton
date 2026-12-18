# pdf_report.py — eksport svodnogo otcheta po organizacii v PDF
from io import BytesIO
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

FONT_CANDIDATES = [
    r"C:\Windows\Fonts\arial.ttf",
    r"C:\Windows\Fonts\calibri.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
]

_font = None


def _font_name() -> str:
    global _font
    if _font:
        return _font
    for path in FONT_CANDIDATES:
        if Path(path).exists():
            try:
                pdfmetrics.registerFont(TTFont("RegRadarSans", path))
                _font = "RegRadarSans"
                return _font
            except Exception:
                continue
    _font = "Helvetica"
    return _font


def _esc(value) -> str:
    text = "" if value is None else str(value)
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _block(story, title, data, h_style, body_style, font):
    story.append(Paragraph(_esc(title), h_style))
    rows = [[Paragraph("Показатель", body_style), Paragraph("Значение", body_style)]]
    by_status = data.get("by_status") or {}
    for key in sorted(by_status):
        rows.append([Paragraph(_esc(key), body_style), Paragraph(_esc(by_status[key]), body_style)])
    rows.append([Paragraph("Всего", body_style), Paragraph(_esc(data.get("total", 0)), body_style)])

    table = Table(rows, colWidths=[90 * mm, 60 * mm])
    table.setStyle(
        TableStyle(
            [
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#B7D7BF")),
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#EAF5EC")),
                ("FONTNAME", (0, 0), (-1, -1), font),
                ("FONTSIZE", (0, 0), (-1, -1), 9),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ]
        )
    )
    story.append(table)
    story.append(Spacer(1, 3 * mm))


def build_summary_pdf(org: dict, summary: dict) -> bytes:
    font = _font_name()
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("rr-title", parent=styles["Title"], fontName=font, fontSize=18)
    h_style = ParagraphStyle("rr-h", parent=styles["Heading2"], fontName=font, fontSize=13, spaceBefore=8)
    body_style = ParagraphStyle(
        "rr-body", parent=styles["BodyText"], fontName=font, fontSize=10, leading=14
    )

    buffer = BytesIO()
    document = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=16 * mm,
        bottomMargin=16 * mm,
    )

    story = []
    story.append(Paragraph("RegRadar — сводный отчёт", title_style))
    story.append(Spacer(1, 4 * mm))
    story.append(Paragraph(f"Организация: <b>{_esc(org.get('name'))}</b>", body_style))
    story.append(Paragraph(f"ИНН: {_esc(org.get('inn') or '—')}", body_style))
    story.append(Paragraph(f"Сформирован: {_esc(summary.get('generated_at'))}", body_style))
    story.append(Paragraph(f"Участников: {_esc(summary.get('members'))}", body_style))

    _block(story, "Документы", summary.get("documents", {}), h_style, body_style, font)

    story.append(Paragraph("Результаты анализа", h_style))
    analyses = summary.get("analyses", {})
    story.append(
        Paragraph(
            f"Документов с отчётом: {_esc(analyses.get('documents_with_report', 0))}",
            body_style,
        )
    )
    story.append(Paragraph(f"Находок всего: {_esc(analyses.get('findings_total', 0))}", body_style))
    for key in sorted(analyses.get("by_status") or {}):
        story.append(Paragraph(f"• {_esc(key)}: {_esc(analyses['by_status'][key])}", body_style))
    story.append(Spacer(1, 3 * mm))

    _block(story, "Нормативные требования", summary.get("requirements", {}), h_style, body_style, font)
    _block(story, "Задачи", summary.get("tasks", {}), h_style, body_style, font)

    document.build(story)
    return buffer.getvalue()


def build_document_report_pdf(doc: dict, report: dict) -> bytes:
    """PDF po otchetu analiza dokumenta (DocumentReport v vide dict)."""
    font = _font_name()
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("rr-title", parent=styles["Title"], fontName=font, fontSize=16)
    h_style = ParagraphStyle("rr-h", parent=styles["Heading2"], fontName=font, fontSize=12, spaceBefore=8)
    body_style = ParagraphStyle(
        "rr-body", parent=styles["BodyText"], fontName=font, fontSize=9.5, leading=13
    )

    buffer = BytesIO()
    document = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=16 * mm,
        bottomMargin=16 * mm,
    )
    story = []
    story.append(Paragraph("RegRadar — отчёт анализа документа", title_style))
    story.append(Spacer(1, 3 * mm))
    story.append(Paragraph(f"Документ: <b>{_esc(doc.get('original_name'))}</b>", body_style))
    story.append(Paragraph(f"Модель: {_esc(report.get('model') or '—')}", body_style))
    story.append(Paragraph(f"Проверено: {_esc(report.get('checked_at') or '—')}", body_style))
    story.append(Paragraph(f"Область: {_esc(report.get('scope') or '—')}", body_style))
    story.append(Paragraph(f"Фрагментов: {_esc(report.get('extracted_fragments', 0))}", body_style))

    summary = report.get("summary") or {}
    story.append(Paragraph("Итоги", h_style))
    for key in sorted(summary):
        story.append(Paragraph(f"• {_esc(key)}: {_esc(summary[key])}", body_style))

    findings = report.get("findings") or []
    story.append(Paragraph(f"Находки ({len(findings)})", h_style))
    for f in findings:
        story.append(
            Paragraph(
                f"<b>{_esc(f.get('title'))}</b> — {_esc(f.get('status'))}", body_style
            )
        )
        if f.get("reference"):
            story.append(Paragraph(f"Ссылка: {_esc(f.get('reference'))}", body_style))
        if f.get("explanation"):
            story.append(Paragraph(_esc(f.get("explanation")), body_style))
        for rec in f.get("recommendations") or []:
            story.append(Paragraph(f"• {_esc(rec)}", body_style))
        story.append(Spacer(1, 2 * mm))

    checks = report.get("document_checks") or []
    if checks:
        story.append(Paragraph(f"Проверки документа ({len(checks)})", h_style))
        for c in checks:
            story.append(
                Paragraph(
                    f"<b>{_esc(c.get('title'))}</b> — {_esc(c.get('status'))}: "
                    f"{_esc(c.get('explanation'))}",
                    body_style,
                )
            )
            story.append(Spacer(1, 1 * mm))

    document.build(story)
    return buffer.getvalue()

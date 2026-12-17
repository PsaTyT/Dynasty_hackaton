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

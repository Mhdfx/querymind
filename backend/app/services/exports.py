"""Exports of a query result: CSV, XLSX (openpyxl) and PDF report (reportlab)."""

from __future__ import annotations

import csv
import io
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any
from xml.sax.saxutils import escape

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import LongTable, Paragraph, SimpleDocTemplate, Spacer, TableStyle

PDF_MAX_ROWS = 200
MEDIA_TYPES = {
    "csv": "text/csv; charset=utf-8",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pdf": "application/pdf",
}
BRAND = colors.HexColor("#1E3A5F")


def _cell_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float):
        return (
            f"{value:,.2f}".replace(",", " ")
            if abs(value) >= 1000
            else f"{value:.2f}".rstrip("0").rstrip(".")
        )
    return str(value)


def to_csv(columns: list[str], rows: list[list[Any]]) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf, delimiter=",", lineterminator="\r\n")
    writer.writerow(columns)
    for row in rows:
        writer.writerow(["" if v is None else v for v in row])
    return buf.getvalue().encode("utf-8-sig")  # BOM so Excel opens accents correctly


def _xlsx_value(value: Any) -> Any:
    if value is None or isinstance(value, (int, float, bool, datetime, date)):
        return value
    if isinstance(value, Decimal):
        return float(value)
    return ILLEGAL_CHARACTERS_RE.sub("", str(value))


def to_xlsx(columns: list[str], rows: list[list[Any]], meta: dict[str, str | None]) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Résultats"
    ws.append([_xlsx_value(c) for c in columns])
    header_fill = PatternFill("solid", fgColor="1E3A5F")
    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = header_fill
    for row in rows:
        ws.append([_xlsx_value(v) for v in row])
    for idx, col in enumerate(columns, start=1):
        width = max([len(str(col))] + [len(_cell_text(r[idx - 1])) for r in rows[:200] if idx - 1 < len(r)])
        ws.column_dimensions[get_column_letter(idx)].width = min(max(10, width + 2), 50)
    ws.freeze_panes = "A2"

    info = wb.create_sheet("Requête")
    for key, label in (
        ("title", "Titre"),
        ("question", "Question"),
        ("sql", "SQL"),
        ("explanation", "Explication"),
        ("summary", "Résumé"),
        ("generated_at", "Généré le"),
    ):
        info.append([label, _xlsx_value(meta.get(key) or "")])
    info.column_dimensions["A"].width = 16
    info.column_dimensions["B"].width = 100
    for row in info.iter_rows():
        row[0].font = Font(bold=True)
        row[1].alignment = Alignment(wrap_text=True, vertical="top")
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _p(text: str | None, style: ParagraphStyle) -> Paragraph:
    return Paragraph(escape(text or "").replace("\n", "<br/>"), style)


def to_pdf(columns: list[str], rows: list[list[Any]], meta: dict[str, str | None]) -> bytes:
    buf = io.BytesIO()
    wide = len(columns) > 5
    pagesize = landscape(A4) if wide else A4
    doc = SimpleDocTemplate(
        buf,
        pagesize=pagesize,
        leftMargin=15 * mm,
        rightMargin=15 * mm,
        topMargin=15 * mm,
        bottomMargin=18 * mm,
        title=meta.get("title") or "QueryMind",
        author="QueryMind",
    )
    styles = getSampleStyleSheet()
    h1 = ParagraphStyle("qm-h1", parent=styles["Title"], textColor=BRAND, alignment=0, fontSize=18)
    label = ParagraphStyle(
        "qm-label", parent=styles["Heading4"], textColor=BRAND, spaceBefore=6, spaceAfter=2
    )
    body = ParagraphStyle("qm-body", parent=styles["BodyText"], fontSize=9.5, leading=12)
    code = ParagraphStyle(
        "qm-code",
        parent=body,
        fontName="Courier",
        fontSize=8,
        leading=10,
        backColor=colors.HexColor("#F3F5F8"),
        borderPadding=4,
    )
    cell = ParagraphStyle("qm-cell", parent=body, fontSize=7.5, leading=9)
    head = ParagraphStyle("qm-head", parent=cell, textColor=colors.white, fontName="Helvetica-Bold")

    story: list[Any] = [_p(meta.get("title") or "Rapport QueryMind", h1), Spacer(1, 4)]
    for key, title in (("question", "Question"), ("summary", "Résumé"), ("explanation", "Explication")):
        if meta.get(key):
            story += [_p(title, label), _p(meta[key], body)]
    if meta.get("sql"):
        story += [_p("SQL", label), _p(meta["sql"], code)]

    shown = rows[:PDF_MAX_ROWS]
    story += [_p(f"Résultats ({len(shown)} / {len(rows)} lignes)", label)]
    if columns:
        data = [[_p(str(c), head) for c in columns]]
        data += [[_p(_cell_text(v), cell) for v in r] for r in shown]
        avail = pagesize[0] - doc.leftMargin - doc.rightMargin
        table = LongTable(data, colWidths=[avail / len(columns)] * len(columns), repeatRows=1)
        table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), BRAND),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F3F5F8")]),
                    ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#C9D1DC")),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ]
            )
        )
        story.append(table)
    else:
        story.append(_p("Aucune donnée.", body))

    generated = meta.get("generated_at") or datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")

    def _footer(canvas, doc_):  # noqa: ANN001
        canvas.saveState()
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(colors.HexColor("#6B7785"))
        canvas.drawString(
            doc_.leftMargin, 10 * mm, f"QueryMind — assistant BI conversationnel · généré le {generated}"
        )
        canvas.drawRightString(pagesize[0] - doc_.rightMargin, 10 * mm, f"Page {doc_.page}")
        canvas.restoreState()

    doc.build(story, onFirstPage=_footer, onLaterPages=_footer)
    return buf.getvalue()


def render(fmt: str, columns: list[str], rows: list[list[Any]], meta: dict[str, str | None]) -> bytes:
    if fmt == "csv":
        return to_csv(columns, rows)
    if fmt == "xlsx":
        return to_xlsx(columns, rows, meta)
    if fmt == "pdf":
        return to_pdf(columns, rows, meta)
    raise ValueError(f"unsupported format: {fmt}")

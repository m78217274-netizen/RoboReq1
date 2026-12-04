"""PDF (ReportLab) and Excel (openpyxl) requisition document generators."""

from io import BytesIO
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from config import Config
from services.serializers import serialize_requisition
from utils.formatting import format_pkr


def generate_requisition_pdf(reqn_obj) -> tuple[bytes, str]:
    """Generate a formatted PDF procurement requisition document using ReportLab."""
    data = serialize_requisition(reqn_obj)
    buf = BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=16 * mm,
        rightMargin=16 * mm,
        topMargin=16 * mm,
        bottomMargin=16 * mm,
        title=f"RoboReq Requisition {data['code']}",
    )
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "RoboTitle",
        parent=styles["Heading1"],
        fontSize=18,
        textColor=colors.HexColor("#1e293b"),
        spaceAfter=4,
    )
    sub_style = ParagraphStyle(
        "RoboSub",
        parent=styles["Normal"],
        fontSize=9,
        textColor=colors.HexColor("#475569"),
        spaceAfter=10,
    )
    cell_style = ParagraphStyle("Cell", parent=styles["Normal"], fontSize=8.5, leading=11)

    elements = [
        Paragraph(f"RoboReq Procurement Requisition — {data['code']}", title_style),
        Paragraph(
            f"Project: <b>{data['project_name'] or 'Workspace Procurement'}</b> &nbsp;|&nbsp; "
            f"Status: <b>{data['display_status']}</b> &nbsp;|&nbsp; "
            f"Currency: <b>{data['currency']}</b>",
            sub_style,
        ),
    ]

    meta_rows = [
        ["Created By", data["creator_name"] or "—", "Created At", (data["created_at"] or "")[:19].replace("T", " ")],
        ["Approved By", data["approver_name"] or "Pending Human Approval", "Approved At", (data["approved_at"] or "—")[:19].replace("T", " ")],
        ["Requesting Teams", data["requesting_team"], "Estimated Total", data["formatted_total"]],
    ]
    meta_table = Table(meta_rows, colWidths=[32 * mm, 60 * mm, 32 * mm, 54 * mm])
    meta_table.setStyle(
        TableStyle([
            ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#f1f5f9")),
            ("BACKGROUND", (2, 0), (2, -1), colors.HexColor("#f1f5f9")),
            ("FONTNAME", (0, 0), (-1, -1), "Helvetica"),
            ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
            ("FONTNAME", (2, 0), (2, -1), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, -1), 8.5),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("PADDING", (0, 0), (-1, -1), 5),
        ])
    )
    elements.extend([meta_table, Spacer(1, 10)])

    item_rows = [["#", "Item & Team Breakdown", "Supplier", "Qty", "Unit Price", "Line Total"]]
    for idx, item in enumerate(data["items"], start=1):
        breakdown = ""
        if item["source_requirements"]:
            parts = [f"{s.get('team', 'Team')}: {s.get('quantity', '')}" for s in item["source_requirements"]]
            breakdown = "<br/><i>Teams: " + ", ".join(parts) + "</i>"
        elif item["description"]:
            breakdown = f"<br/><i>{item['description'][:120]}</i>"
        url_note = f"<br/><font size='7' color='#2563eb'>{item['source_url'][:70]}</font>" if item.get("source_url") else ""

        item_rows.append([
            str(idx),
            Paragraph(f"<b>{item['item_name']}</b>{breakdown}{url_note}", cell_style),
            Paragraph(item.get("supplier_name") or "Unassigned / Verify", cell_style),
            f"{item['quantity']:g} {item['unit']}",
            format_pkr(item["unit_price"], item["currency"]),
            format_pkr(item["line_total"], item["currency"]),
        ])

    item_rows.append(["", "", "", "", "Estimated Total", data["formatted_total"]])
    items_table = Table(item_rows, colWidths=[10 * mm, 76 * mm, 32 * mm, 18 * mm, 21 * mm, 21 * mm])
    items_table.setStyle(
        TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1e293b")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
            ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#f8fafc")),
            ("FONTSIZE", (0, 0), (-1, -1), 8.5),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
            ("ALIGN", (3, 1), (-1, -1), "RIGHT"),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("PADDING", (0, 0), (-1, -1), 5),
        ])
    )
    elements.extend([items_table, Spacer(1, 10)])

    if data["notes"]:
        elements.append(Paragraph(f"<b>Notes:</b> {data['notes']}", sub_style))

    elements.append(
        Paragraph(
            "<i>Disclaimer: RoboReq AI agents assist with requirement structuring, supplier research, and consolidation. "
            "Human administrator verification and approval is required before issuing purchase orders or payments.</i>",
            sub_style,
        )
    )

    doc.build(elements)
    pdf_bytes = buf.getvalue()
    _save_copy(pdf_bytes, f"{data['code']}.pdf")
    return pdf_bytes, f"{data['code']}.pdf"


def generate_requisition_excel(reqn_obj) -> tuple[bytes, str]:
    """Generate a formatted Excel (.xlsx) procurement requisition workbook using openpyxl."""
    data = serialize_requisition(reqn_obj)
    wb = Workbook()
    ws = wb.active
    ws.title = "Requisition Summary"

    header_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    sub_fill = PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid")
    bold_font = Font(bold=True)
    white_bold = Font(bold=True, color="FFFFFF")

    ws["A1"] = f"RoboReq Procurement Requisition — {data['code']}"
    ws["A1"].font = Font(bold=True, size=14)
    ws.merge_cells("A1:H1")

    meta = [
        ("Project", data["project_name"]),
        ("Status", data["display_status"]),
        ("Created By", data["creator_name"]),
        ("Approved By", data["approver_name"] or "Pending Human Approval"),
        ("Requesting Teams", data["requesting_team"]),
        ("Currency", data["currency"]),
    ]
    for row_idx, (k, v) in enumerate(meta, start=3):
        ws.cell(row=row_idx, column=1, value=k).font = bold_font
        ws.cell(row=row_idx, column=1).fill = sub_fill
        ws.cell(row=row_idx, column=2, value=v)

    start_row = 10
    headers = ["#", "Item Name", "Supplier", "Team Breakdown", "Quantity", "Unit", "Unit Price", "Line Total", "Source URL"]
    for col_idx, h in enumerate(headers, start=1):
        cell = ws.cell(row=start_row, column=col_idx, value=h)
        cell.font = white_bold
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center")

    for idx, item in enumerate(data["items"], start=1):
        r = start_row + idx
        breakdown = "; ".join(
            f"{s.get('team', 'Team')}: {s.get('quantity', '')}" for s in (item.get("source_requirements") or [])
        ) or item.get("description", "")
        ws.cell(row=r, column=1, value=idx)
        ws.cell(row=r, column=2, value=item["item_name"])
        ws.cell(row=r, column=3, value=item.get("supplier_name") or "Unassigned")
        ws.cell(row=r, column=4, value=breakdown)
        ws.cell(row=r, column=5, value=item["quantity"])
        ws.cell(row=r, column=6, value=item["unit"])
        ws.cell(row=r, column=7, value=item["unit_price"])
        ws.cell(row=r, column=8, value=item["line_total"])
        ws.cell(row=r, column=9, value=item.get("source_url") or "")

    total_row = start_row + len(data["items"]) + 1
    ws.cell(row=total_row, column=7, value="Estimated Total").font = bold_font
    total_cell = ws.cell(row=total_row, column=8, value=data["estimated_total"])
    total_cell.font = bold_font
    total_cell.number_format = "#,##0.00"

    widths = [5, 32, 22, 34, 10, 10, 14, 14, 42]
    for i, w in enumerate(widths, start=1):
        col_letter = ws.cell(row=start_row, column=i).column_letter
        ws.column_dimensions[col_letter].width = w

    out = BytesIO()
    wb.save(out)
    xlsx_bytes = out.getvalue()
    _save_copy(xlsx_bytes, f"{data['code']}.xlsx")
    return xlsx_bytes, f"{data['code']}.xlsx"


def _save_copy(content: bytes, filename: str) -> None:
    try:
        target_dir: Path = Config.GENERATED_DOCS_DIR
        target_dir.mkdir(parents=True, exist_ok=True)
        (target_dir / filename).write_bytes(content)
    except OSError:
        # Non-fatal in read-only serverless containers; download still streams from memory
        pass

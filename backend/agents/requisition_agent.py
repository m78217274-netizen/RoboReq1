"""Agent 5 — Requisition Agent.

Collects administrator-selected or consolidated products and quantities, calculates
line totals and overall procurement cost, preserves team-wise breakdowns, and
generates ReportLab PDF and openpyxl Excel documents for human review/approval.
"""

from decimal import Decimal

from models.entities import AgentLog, Consolidation, Quotation, Requirement, Requisition, RequisitionItem
from services.document_service import generate_requisition_excel, generate_requisition_pdf
from services.serializers import serialize_requisition
from utils.formatting import format_code, format_pkr, to_float


def _next_code(db) -> str:
    last = db.query(Requisition).order_by(Requisition.requisition_id.desc()).first()
    num = (last.requisition_id + 1) if last else 1
    code = format_code("RQN", num)
    while db.query(Requisition).filter(Requisition.requisition_code == code).first():
        num += 1
        code = format_code("RQN", num)
    return code


def prepare_requisition_from_project(db, project, user_id: int, notes: str | None = None) -> dict:
    """Create a pending-approval Requisition from project consolidations and generate PDF/Excel."""
    consolidations = (
        db.query(Consolidation)
        .filter(Consolidation.project_id == project.project_id)
        .order_by(Consolidation.consolidation_id.asc())
        .all()
    )

    items_payload = []
    for c in consolidations:
        if c.compatibility_status == "incompatible":
            continue
        qty = to_float(c.combined_quantity, 1.0)
        unit_price = to_float(c.estimated_unit_price, 0.0)
        items_payload.append({
            "product_id": c.selected_product_id,
            "quotation_id": c.selected_quotation_id,
            "item_name": c.normalized_item,
            "description": f"Consolidated across {len(c.team_breakdown or [])} team(s)",
            "source_requirements": c.team_breakdown or [],
            "quantity": qty,
            "unit": c.unit or "units",
            "unit_price": unit_price,
            "line_total": round(qty * unit_price, 2),
        })

    if not items_payload:
        reqs = (
            db.query(Requirement)
            .filter(Requirement.team.has(project_id=project.project_id))
            .all()
        )
        for r in reqs:
            quo = (
                db.query(Quotation)
                .filter(Quotation.requirement_id == r.requirement_id)
                .order_by(Quotation.unit_price.asc())
                .first()
            )
            qty = to_float(r.quantity, 1.0)
            unit_price = to_float(quo.unit_price if quo else 0.0)
            items_payload.append({
                "product_id": quo.product_id if quo else None,
                "quotation_id": quo.quotation_id if quo else None,
                "requirement_id": r.requirement_id,
                "item_name": r.item_name,
                "description": r.description or "",
                "source_requirements": [{"team": r.team.team_name if r.team else "Team", "requirement_id": r.requirement_id, "quantity": qty}],
                "quantity": qty,
                "unit": r.unit or "units",
                "unit_price": unit_price,
                "line_total": round(qty * unit_price, 2),
            })

    if not items_payload:
        raise ValueError("No project requirements or consolidated items available to create a requisition.")

    est_total = round(sum(i["line_total"] for i in items_payload), 2)
    reqn = Requisition(
        project_id=project.project_id,
        requisition_code=_next_code(db),
        created_by=user_id,
        status="pending_approval",
        currency="PKR",
        estimated_total=Decimal(f"{est_total:.2f}"),
        notes=notes or f"Prepared by Agent 5 (Requisition Agent) for {project.project_name}. Pending administrator approval.",
    )
    db.add(reqn)
    db.flush()

    for item in items_payload:
        db.add(
            RequisitionItem(
                requisition_id=reqn.requisition_id,
                product_id=item["product_id"],
                selected_quotation_id=item["quotation_id"],
                requirement_id=item.get("requirement_id"),
                item_name_snapshot=item["item_name"][:180],
                description=item["description"],
                source_requirements=item["source_requirements"],
                quantity=Decimal(f"{item['quantity']:.2f}"),
                unit=item["unit"][:30],
                unit_price=Decimal(f"{item['unit_price']:.2f}"),
                currency="PKR",
                line_total=Decimal(f"{item['line_total']:.2f}"),
            )
        )
        for src in item["source_requirements"]:
            rid = src.get("requirement_id")
            if rid:
                req_row = db.query(Requirement).filter(Requirement.requirement_id == rid).first()
                if req_row:
                    req_row.workflow_status = "requisition_generated"

    db.flush()
    db.refresh(reqn)
    _, pdf_filename = generate_requisition_pdf(reqn)
    _, xlsx_filename = generate_requisition_excel(reqn)

    db.add(
        AgentLog(
            project_id=project.project_id,
            user_id=user_id,
            action_type="agent_5_requisition_prepared",
            input_data={"project_id": project.project_id, "items": len(items_payload)},
            output_data={
                "requisition_code": reqn.requisition_code,
                "estimated_total": est_total,
                "pdf": pdf_filename,
                "excel": xlsx_filename,
                "message": f"Prepared {reqn.requisition_code} ({format_pkr(est_total)}) with PDF & Excel documents",
            },
            status="needs_review",
            model_name="requisition-agent",
        )
    )
    db.commit()
    db.refresh(reqn)

    return {
        "agent": "Requisition Agent",
        "requisition": serialize_requisition(reqn),
        "pdf_url": f"/api/requisitions/{reqn.requisition_code}/pdf",
        "excel_url": f"/api/requisitions/{reqn.requisition_code}/excel",
    }

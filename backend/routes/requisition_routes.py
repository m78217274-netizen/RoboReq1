"""Requisition creation, consolidation-to-requisition generation, human approval/rejection, and PDF/Excel downloads."""

from datetime import datetime, timezone
from decimal import Decimal

from flask import Blueprint, Response, g, jsonify, request

from models.entities import (
    AgentLog,
    Consolidation,
    Project,
    Quotation,
    Requirement,
    Requisition,
    RequisitionItem,
)
from services.document_service import generate_requisition_excel, generate_requisition_pdf
from services.serializers import serialize_requisition
from utils.auth import APPROVER_ROLES, require_auth, require_roles
from utils.formatting import format_code, parse_entity_id, to_float

requisition_bp = Blueprint("requisitions", __name__, url_prefix="/api")


def _get_org_requisition(db, raw_id, org_id: int) -> Requisition | None:
    s = str(raw_id).strip()
    reqn = db.query(Requisition).filter(Requisition.requisition_code == s.upper()).first()
    if not reqn:
        rid = parse_entity_id(s)
        if rid is not None:
            reqn = db.query(Requisition).filter(Requisition.requisition_id == rid).first()
    if reqn and reqn.project and reqn.project.organization_id == org_id:
        return reqn
    return None


def _next_requisition_code(db) -> str:
    last = db.query(Requisition).order_by(Requisition.requisition_id.desc()).first()
    next_num = (last.requisition_id + 1) if last else 1
    code = format_code("RQN", next_num)
    while db.query(Requisition).filter(Requisition.requisition_code == code).first():
        next_num += 1
        code = format_code("RQN", next_num)
    return code


@requisition_bp.get("/requisitions")
@require_auth
def list_requisitions():
    project_ids = [
        p.project_id
        for p in g.db.query(Project).filter(Project.organization_id == g.current_user.organization_id).all()
    ]
    if not project_ids:
        return jsonify({"requisitions": []}), 200
    rows = (
        g.db.query(Requisition)
        .filter(Requisition.project_id.in_(project_ids))
        .order_by(Requisition.requisition_id.desc())
        .all()
    )
    return jsonify({"requisitions": [serialize_requisition(r) for r in rows]}), 200


@requisition_bp.post("/requisitions")
@require_auth
def create_requisition():
    """Create a manual requisition directly from the UI modal or API."""
    data = request.get_json(silent=True) or {}
    item_name = (data.get("item_name") or data.get("item") or "").strip()
    if not item_name:
        return jsonify({"error": "Item or service name is required"}), 400

    projects = (
        g.db.query(Project)
        .filter(Project.organization_id == g.current_user.organization_id)
        .order_by(Project.project_id.desc())
        .all()
    )
    if not projects:
        return jsonify({"error": "Create a project before creating a requisition"}), 400

    project_id = parse_entity_id(data.get("project_id"))
    project = next((p for p in projects if p.project_id == project_id), projects[0])

    qty = to_float(data.get("quantity"), 1.0)
    if qty <= 0:
        qty = 1.0
    amount = to_float(data.get("estimated_amount") or data.get("amount") or data.get("unit_price"), 0.0)
    if amount < 0:
        return jsonify({"error": "Estimated amount must be non-negative"}), 400

    unit_price = amount / qty if qty > 0 else amount
    team_name = (data.get("team") or data.get("requesting_team") or "General Procurement").strip()
    justification = (data.get("justification") or data.get("notes") or "").strip()

    reqn = Requisition(
        project_id=project.project_id,
        requisition_code=_next_requisition_code(g.db),
        created_by=g.current_user.user_id,
        status="pending_approval",
        currency=(data.get("currency") or "PKR")[:3].upper(),
        estimated_total=Decimal(f"{amount:.2f}"),
        notes=justification or None,
    )
    g.db.add(reqn)
    g.db.flush()

    g.db.add(
        RequisitionItem(
            requisition_id=reqn.requisition_id,
            item_name_snapshot=item_name[:180],
            description=justification or None,
            source_requirements=[{"team": team_name, "quantity": qty}],
            quantity=Decimal(f"{qty:.2f}"),
            unit=(data.get("unit") or "units")[:30],
            unit_price=Decimal(f"{unit_price:.2f}"),
            currency=reqn.currency,
            line_total=Decimal(f"{amount:.2f}"),
        )
    )
    g.db.add(
        AgentLog(
            project_id=project.project_id,
            user_id=g.current_user.user_id,
            action_type="requisition_created",
            input_data={"item": item_name, "amount": amount},
            output_data={"message": f"Created requisition {reqn.requisition_code} ({item_name})"},
            status="succeeded",
            model_name="api",
        )
    )
    g.db.commit()
    g.db.refresh(reqn)
    return jsonify({"requisition": serialize_requisition(reqn)}), 201


@requisition_bp.post("/requisitions/generate")
@require_auth
def generate_requisition():
    """Agent 5 endpoint: Generate a consolidated procurement requisition from selected items or project consolidations."""
    data = request.get_json(silent=True) or {}
    projects = (
        g.db.query(Project)
        .filter(Project.organization_id == g.current_user.organization_id)
        .order_by(Project.project_id.desc())
        .all()
    )
    if not projects:
        return jsonify({"error": "No projects available in your organization"}), 400

    project_id = parse_entity_id(data.get("project_id"))
    project = next((p for p in projects if p.project_id == project_id), projects[0])
    selected_items = data.get("items") or []

    # If no explicit items supplied, build from latest consolidations or requirements + lowest quotations
    line_specs = []
    if selected_items:
        for entry in selected_items:
            qty = to_float(entry.get("quantity"), 1.0)
            if qty <= 0:
                continue
            quo_id = parse_entity_id(entry.get("quotation_id"))
            quo = g.db.query(Quotation).filter(Quotation.quotation_id == quo_id).first() if quo_id else None
            unit_price = to_float(entry.get("unit_price"), to_float(quo.unit_price if quo else 0.0))
            line_specs.append({
                "product_id": quo.product_id if quo else parse_entity_id(entry.get("product_id")),
                "quotation_id": quo.quotation_id if quo else None,
                "requirement_id": parse_entity_id(entry.get("requirement_id")),
                "item_name": (entry.get("item_name") or (quo.product.product_name if quo and quo.product else "Procurement Item"))[:180],
                "description": entry.get("description") or "",
                "source_requirements": entry.get("source_requirements") or [],
                "quantity": qty,
                "unit": (entry.get("unit") or "units")[:30],
                "unit_price": unit_price,
                "line_total": round(qty * unit_price, 2),
            })
    else:
        consolidations = (
            g.db.query(Consolidation)
            .filter(Consolidation.project_id == project.project_id)
            .order_by(Consolidation.consolidation_id.desc())
            .all()
        )
        seen_names = set()
        for c in consolidations:
            if c.normalized_item in seen_names or c.compatibility_status == "incompatible":
                continue
            seen_names.add(c.normalized_item)
            qty = to_float(c.combined_quantity, 1.0)
            unit_price = to_float(c.estimated_unit_price, 0.0)
            line_specs.append({
                "product_id": c.selected_product_id,
                "quotation_id": c.selected_quotation_id,
                "requirement_id": None,
                "item_name": c.normalized_item[:180],
                "description": f"Consolidated request across {len(c.team_breakdown or [])} team(s)",
                "source_requirements": c.team_breakdown or [],
                "quantity": qty,
                "unit": c.unit or "units",
                "unit_price": unit_price,
                "line_total": round(qty * unit_price, 2),
            })

        if not line_specs:
            # Fall back to project requirements with available quotations
            reqs = (
                g.db.query(Requirement)
                .join(Requirement.team)
                .filter(Requirement.team.has(project_id=project.project_id))
                .all()
            )
            for r in reqs:
                quo = (
                    g.db.query(Quotation)
                    .filter(Quotation.requirement_id == r.requirement_id)
                    .order_by(Quotation.unit_price.asc())
                    .first()
                )
                qty = to_float(r.quantity, 1.0)
                unit_price = to_float(quo.unit_price if quo else 0.0)
                line_specs.append({
                    "product_id": quo.product_id if quo else None,
                    "quotation_id": quo.quotation_id if quo else None,
                    "requirement_id": r.requirement_id,
                    "item_name": r.item_name[:180],
                    "description": r.description or "",
                    "source_requirements": [{"team": r.team.team_name if r.team else "Team", "requirement_id": r.requirement_id, "quantity": qty}],
                    "quantity": qty,
                    "unit": r.unit or "units",
                    "unit_price": unit_price,
                    "line_total": round(qty * unit_price, 2),
                })

    if not line_specs:
        return jsonify({"error": "No requirements or consolidated items found to generate a requisition"}), 400

    estimated_total = round(sum(item["line_total"] for item in line_specs), 2)
    reqn = Requisition(
        project_id=project.project_id,
        requisition_code=_next_requisition_code(g.db),
        created_by=g.current_user.user_id,
        status="pending_approval",
        currency=(data.get("currency") or "PKR")[:3].upper(),
        estimated_total=Decimal(f"{estimated_total:.2f}"),
        notes=data.get("notes") or f"Generated by RoboReq Requisition Agent for {project.project_name}. Pending human administrator approval.",
    )
    g.db.add(reqn)
    g.db.flush()

    for item in line_specs:
        g.db.add(
            RequisitionItem(
                requisition_id=reqn.requisition_id,
                product_id=item["product_id"],
                selected_quotation_id=item["quotation_id"],
                requirement_id=item["requirement_id"],
                item_name_snapshot=item["item_name"],
                description=item["description"],
                source_requirements=item["source_requirements"],
                quantity=Decimal(f"{item['quantity']:.2f}"),
                unit=item["unit"],
                unit_price=Decimal(f"{item['unit_price']:.2f}"),
                currency=reqn.currency,
                line_total=Decimal(f"{item['line_total']:.2f}"),
            )
        )
        for src in item["source_requirements"]:
            rid = src.get("requirement_id")
            if rid:
                req_row = g.db.query(Requirement).filter(Requirement.requirement_id == rid).first()
                if req_row:
                    req_row.workflow_status = "pending_approval"

    g.db.add(
        AgentLog(
            project_id=project.project_id,
            user_id=g.current_user.user_id,
            action_type="agent_requisition_generated",
            input_data={"project_id": project.project_id, "item_count": len(line_specs)},
            output_data={
                "requisition_code": reqn.requisition_code,
                "estimated_total": estimated_total,
                "message": f"Requisition {reqn.requisition_code} generated (PKR {estimated_total:,.2f}) — awaiting human approval",
            },
            status="needs_review",
            model_name="requisition-agent",
        )
    )
    g.db.commit()
    g.db.refresh(reqn)

    return jsonify({
        "requisition": serialize_requisition(reqn),
        "pdf_url": f"/api/requisitions/{reqn.requisition_code}/pdf",
        "excel_url": f"/api/requisitions/{reqn.requisition_code}/excel",
    }), 201


@requisition_bp.post("/requisitions/approve")
@require_auth
@require_roles(APPROVER_ROLES)
def approve_or_reject_requisition():
    """Human administrator approval or rejection of a requisition."""
    data = request.get_json(silent=True) or {}
    raw_id = data.get("requisition_id") or data.get("id") or data.get("code")
    if not raw_id:
        return jsonify({"error": "requisition_id is required"}), 400

    reqn = _get_org_requisition(g.db, raw_id, g.current_user.organization_id)
    if not reqn:
        return jsonify({"error": f"Requisition {raw_id} not found"}), 404

    decision = (data.get("decision") or data.get("action") or "approve").strip().lower()
    if decision in ("approve", "approved"):
        reqn.status = "approved"
        wf_status = "approved"
    elif decision in ("reject", "rejected"):
        reqn.status = "rejected"
        wf_status = "rejected"
    else:
        return jsonify({"error": "Decision must be 'approve' or 'reject'"}), 400

    reqn.approved_by = g.current_user.user_id
    reqn.approved_at = datetime.now(timezone.utc).replace(tzinfo=None)
    if data.get("notes"):
        reqn.notes = f"{reqn.notes + ' | ' if reqn.notes else ''}Review ({reqn.status}): {str(data['notes']).strip()}"

    for item in reqn.items:
        for src in item.source_requirements or []:
            rid = src.get("requirement_id")
            if rid:
                req_row = g.db.query(Requirement).filter(Requirement.requirement_id == rid).first()
                if req_row:
                    req_row.workflow_status = wf_status
                    if wf_status == "approved":
                        req_row.status = "fulfilled"
                    elif wf_status == "rejected":
                        req_row.status = "rejected"

    g.db.add(
        AgentLog(
            project_id=reqn.project_id,
            user_id=g.current_user.user_id,
            action_type=f"requisition_{reqn.status}",
            input_data={"requisition_code": reqn.requisition_code, "decision": decision},
            output_data={
                "message": f"Requisition {reqn.requisition_code} {reqn.status} by {g.current_user.full_name}"
            },
            status="succeeded",
            model_name="human-approval",
        )
    )
    g.db.commit()
    g.db.refresh(reqn)
    return jsonify({"requisition": serialize_requisition(reqn)}), 200


@requisition_bp.delete("/requisitions/<raw_id>")
@require_auth
@require_roles(APPROVER_ROLES)
def delete_requisition(raw_id):
    reqn = _get_org_requisition(g.db, raw_id, g.current_user.organization_id)
    if not reqn:
        return jsonify({"error": "Requisition not found"}), 404
    g.db.delete(reqn)
    g.db.commit()
    return jsonify({"deleted": True, "code": reqn.requisition_code}), 200


@requisition_bp.get("/requisitions/<raw_id>/pdf")
@require_auth
def download_requisition_pdf(raw_id):
    reqn = _get_org_requisition(g.db, raw_id, g.current_user.organization_id)
    if not reqn:
        return jsonify({"error": "Requisition not found"}), 404
    pdf_bytes, filename = generate_requisition_pdf(reqn)
    return Response(
        pdf_bytes,
        mimetype="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@requisition_bp.get("/requisitions/<raw_id>/excel")
@require_auth
def download_requisition_excel(raw_id):
    reqn = _get_org_requisition(g.db, raw_id, g.current_user.organization_id)
    if not reqn:
        return jsonify({"error": "Requisition not found"}), 404
    xlsx_bytes, filename = generate_requisition_excel(reqn)
    return Response(
        xlsx_bytes,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )

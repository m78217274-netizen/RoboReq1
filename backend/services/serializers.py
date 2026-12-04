"""Model serializers converting ORM records into consistent JSON payloads."""

from models.entities import (
    AgentLog,
    Consolidation,
    Organization,
    Product,
    Project,
    Quotation,
    Requirement,
    Requisition,
    RequisitionItem,
    Supplier,
    Team,
    User,
)
from utils.auth import display_role
from utils.formatting import (
    format_code,
    format_date_display,
    format_pkr,
    format_relative_time,
    to_float,
    workflow_label,
)


def serialize_user(user: User, org: Organization | None = None) -> dict:
    return {
        "user_id": user.user_id,
        "organization_id": user.organization_id,
        "organization_name": org.name if org else (user.organization.name if user.organization else "RoboReq Workspace"),
        "full_name": user.full_name,
        "name": user.full_name,
        "email": user.email,
        "role": user.role,
        "display_role": display_role(user.role),
        "is_active": bool(user.is_active),
        "created_at": user.created_at.isoformat() if user.created_at else None,
    }


def serialize_project(project: Project) -> dict:
    status_display = {
        "draft": "Planning",
        "active": "In Progress",
        "completed": "Completed",
        "archived": "Archived",
    }.get(project.status, project.status.title())
    return {
        "project_id": project.project_id,
        "code": format_code("PRJ", project.project_id),
        "organization_id": project.organization_id,
        "project_name": project.project_name,
        "description": project.description or "",
        "project_type": project.project_type or "General",
        "status": project.status,
        "display_status": status_display,
        "start_date": project.start_date.isoformat() if project.start_date else None,
        "end_date": project.end_date.isoformat() if project.end_date else None,
        "display_date": format_date_display(project.end_date or project.created_at),
        "created_by": project.created_by,
        "created_at": project.created_at.isoformat() if project.created_at else None,
    }


def serialize_team(team: Team) -> dict:
    member_count = len(team.members) if team.members is not None else 0
    lead = next((m.user.full_name for m in (team.members or []) if m.team_role == "lead" and m.user), None)
    return {
        "team_id": team.team_id,
        "code": format_code("TEAM", team.team_id, width=2),
        "project_id": team.project_id,
        "project_name": team.project.project_name if team.project else None,
        "team_name": team.team_name,
        "description": team.description or "",
        "member_count": member_count,
        "members_label": f"{member_count} member{'s' if member_count != 1 else ''}",
        "team_lead": lead,
        "created_at": team.created_at.isoformat() if team.created_at else None,
    }


def serialize_requirement(req: Requirement) -> dict:
    project_name = req.team.project.project_name if req.team and req.team.project else ""
    project_id = req.team.project_id if req.team else None
    qty = to_float(req.quantity, 1.0)
    qty_display = f"{int(qty) if qty.is_integer() else qty} {req.unit or 'units'}"
    return {
        "requirement_id": req.requirement_id,
        "code": format_code("REQ", req.requirement_id),
        "team_id": req.team_id,
        "team_name": req.team.team_name if req.team else "",
        "project_id": project_id,
        "project_name": project_name,
        "submitted_by": req.submitted_by,
        "submitter_name": req.submitter.full_name if req.submitter else "",
        "item_name": req.item_name,
        "description": req.description or "",
        "reference_note": req.reference_note or "",
        "specifications": req.specifications or {},
        "ai_analysis": req.ai_analysis,
        "quantity": qty,
        "unit": req.unit or "units",
        "quantity_display": qty_display,
        "priority": req.priority,
        "needed_by": req.needed_by.isoformat() if req.needed_by else None,
        "status": req.status,
        "workflow_status": req.workflow_status or "pending_analysis",
        "workflow_label": workflow_label(req.workflow_status),
        "created_at": req.created_at.isoformat() if req.created_at else None,
    }


def serialize_supplier(sup: Supplier) -> dict:
    category = "Robotics / Electronics"
    if sup.products:
        cats = [p.category for p in sup.products if p.category]
        if cats:
            category = cats[0]
    return {
        "supplier_id": sup.supplier_id,
        "code": format_code("SUP", sup.supplier_id),
        "organization_id": sup.organization_id,
        "supplier_name": sup.supplier_name,
        "contact_name": sup.contact_name or "",
        "category": category,
        "email": sup.email or "—",
        "phone": sup.phone or "",
        "website": sup.website or "",
        "address": sup.address or "",
        "verification_status": sup.verification_status,
        "display_status": sup.verification_status.replace("_", " ").title(),
        "created_at": sup.created_at.isoformat() if sup.created_at else None,
    }


def serialize_product(prod: Product) -> dict:
    return {
        "product_id": prod.product_id,
        "supplier_id": prod.supplier_id,
        "supplier_name": prod.supplier.supplier_name if prod.supplier else "",
        "product_name": prod.product_name,
        "category": prod.category or "General",
        "description": prod.description or "",
        "specifications": prod.specifications or {},
        "product_url": prod.product_url or "",
        "created_at": prod.created_at.isoformat() if prod.created_at else None,
    }


def serialize_quotation(q: Quotation) -> dict:
    prod = q.product
    sup = prod.supplier if prod else None
    unit_price = to_float(q.unit_price, 0.0)
    req_code = format_code("REQ", q.requirement_id) if q.requirement_id else "General"
    return {
        "quotation_id": q.quotation_id,
        "code": format_code("QUO", q.quotation_id),
        "product_id": q.product_id,
        "product_name": prod.product_name if prod else "",
        "specifications": prod.specifications if prod else {},
        "supplier_id": sup.supplier_id if sup else None,
        "supplier_name": sup.supplier_name if sup else "Unknown Supplier",
        "supplier_verification": sup.verification_status if sup else "unverified",
        "requirement_id": q.requirement_id,
        "requirement_code": req_code,
        "unit_price": unit_price,
        "currency": q.currency or "PKR",
        "formatted_price": format_pkr(unit_price, q.currency or "PKR"),
        "available_quantity": to_float(q.available_quantity) if q.available_quantity is not None else None,
        "availability_status": q.availability_status,
        "shipping_cost": to_float(q.shipping_cost) if q.shipping_cost is not None else None,
        "source_url": q.source_url or (prod.product_url if prod else ""),
        "quoted_at": q.quoted_at.isoformat() if q.quoted_at else None,
        "valid_until": q.valid_until.isoformat() if q.valid_until else None,
        "notes": q.notes or "",
        "verification_label": (
            "Verified Quotation"
            if (sup and sup.verification_status == "verified" and "manual" not in (q.notes or "").lower())
            else "Published Listing (Verify Before PO)"
        ),
    }


def serialize_requisition_item(item: RequisitionItem) -> dict:
    supplier_name = None
    source_url = None
    if item.product and item.product.supplier:
        supplier_name = item.product.supplier.supplier_name
    if item.quotation and item.quotation.source_url:
        source_url = item.quotation.source_url
    elif item.product and item.product.product_url:
        source_url = item.product.product_url
    return {
        "requisition_item_id": item.requisition_item_id,
        "product_id": item.product_id,
        "selected_quotation_id": item.selected_quotation_id,
        "requirement_id": item.requirement_id,
        "item_name": item.item_name_snapshot,
        "description": item.description or "",
        "source_requirements": item.source_requirements or [],
        "quantity": to_float(item.quantity, 1.0),
        "unit": item.unit or "units",
        "unit_price": to_float(item.unit_price, 0.0),
        "currency": item.currency or "PKR",
        "line_total": to_float(item.line_total, 0.0),
        "supplier_name": supplier_name,
        "source_url": source_url,
    }


def serialize_requisition(reqn: Requisition) -> dict:
    items = [serialize_requisition_item(i) for i in (reqn.items or [])]
    summary_name = items[0]["item_name"] if len(items) == 1 else (
        f"{items[0]['item_name']} (+{len(items) - 1} more)" if items else (reqn.notes or "Procurement Requisition")[:48]
    )
    teams = []
    for item in items:
        for src in item.get("source_requirements") or []:
            t = src.get("team")
            if t and t not in teams:
                teams.append(t)
    team_label = ", ".join(teams) if teams else (reqn.project.project_name if reqn.project else "Procurement Team")
    total_val = to_float(reqn.estimated_total, 0.0)
    status_display = {
        "draft": "Draft",
        "pending_approval": "Pending",
        "approved": "Approved",
        "rejected": "Rejected",
        "ordered": "Ordered",
        "completed": "Completed",
        "cancelled": "Cancelled",
    }.get(reqn.status, reqn.status.title())

    return {
        "requisition_id": reqn.requisition_id,
        "code": reqn.requisition_code or format_code("RQN", reqn.requisition_id),
        "project_id": reqn.project_id,
        "project_name": reqn.project.project_name if reqn.project else "",
        "summary_title": summary_name,
        "requesting_team": team_label,
        "created_by": reqn.created_by,
        "creator_name": reqn.creator.full_name if reqn.creator else "",
        "approved_by": reqn.approved_by,
        "approver_name": reqn.approver.full_name if reqn.approver else None,
        "approved_at": reqn.approved_at.isoformat() if reqn.approved_at else None,
        "status": reqn.status,
        "display_status": status_display,
        "currency": reqn.currency or "PKR",
        "estimated_total": total_val,
        "formatted_total": format_pkr(total_val, reqn.currency or "PKR"),
        "notes": reqn.notes or "",
        "items": items,
        "created_at": reqn.created_at.isoformat() if reqn.created_at else None,
    }


def serialize_consolidation(c: Consolidation) -> dict:
    return {
        "consolidation_id": c.consolidation_id,
        "project_id": c.project_id,
        "normalized_item": c.normalized_item,
        "specifications": c.specifications or {},
        "combined_quantity": to_float(c.combined_quantity, 0.0),
        "unit": c.unit or "units",
        "selected_product_id": c.selected_product_id,
        "selected_quotation_id": c.selected_quotation_id,
        "estimated_unit_price": to_float(c.estimated_unit_price, 0.0) if c.estimated_unit_price is not None else None,
        "estimated_total": to_float(c.estimated_total, 0.0) if c.estimated_total is not None else None,
        "currency": c.currency or "PKR",
        "team_breakdown": c.team_breakdown or [],
        "compatibility_status": c.compatibility_status,
        "warnings": c.warnings or [],
        "created_at": c.created_at.isoformat() if c.created_at else None,
    }


def serialize_agent_log(log: AgentLog) -> dict:
    summary = ""
    if isinstance(log.output_data, dict):
        summary = log.output_data.get("message") or log.output_data.get("summary") or ""
    if not summary:
        summary = log.action_type.replace("_", " ").title()
    return {
        "agent_log_id": log.agent_log_id,
        "project_id": log.project_id,
        "user_id": log.user_id,
        "action_type": log.action_type,
        "input_data": log.input_data,
        "output_data": log.output_data,
        "status": log.status,
        "model_name": log.model_name or "",
        "text": f"[{log.action_type}] {summary}",
        "time": format_relative_time(log.created_at),
        "created_at": log.created_at.isoformat() if log.created_at else None,
    }

"""Core workspace CRUD endpoints: health, dashboard, projects, teams, requirements, suppliers, products, quotations, activity."""

from datetime import date, datetime, timezone
from decimal import Decimal

from flask import Blueprint, g, jsonify, request
from sqlalchemy import text

from config import Config
from models.entities import (
    AgentLog,
    Consolidation,
    Product,
    Project,
    Quotation,
    Requirement,
    Requisition,
    Supplier,
    Team,
    TeamMember,
)
from services.serializers import (
    serialize_agent_log,
    serialize_consolidation,
    serialize_product,
    serialize_project,
    serialize_quotation,
    serialize_requirement,
    serialize_requisition,
    serialize_supplier,
    serialize_team,
)
from utils.auth import ADMIN_OR_LEAD_ROLES, require_auth, require_roles
from utils.formatting import format_pkr, parse_entity_id, to_float

workspace_bp = Blueprint("workspace", __name__, url_prefix="/api")


def _log_action(db, project_id: int | None, user_id: int, action_type: str, summary: str, payload: dict | None = None):
    if not project_id:
        return
    db.add(
        AgentLog(
            project_id=project_id,
            user_id=user_id,
            action_type=action_type,
            input_data=payload or {},
            output_data={"message": summary},
            status="succeeded",
            model_name="api",
        )
    )


def _org_projects_query(db, org_id: int):
    return db.query(Project).filter(Project.organization_id == org_id).order_by(Project.project_id.desc())


@workspace_bp.get("/health")
def health():
    from database import get_session

    db = get_session()
    db_ok = False
    try:
        db.execute(text("SELECT 1"))
        db_ok = True
    except Exception:
        db_ok = False
    finally:
        db.close()

    ai_configured = bool(Config.GEMINI_API_KEY or Config.GOOGLE_GENAI_USE_VERTEXAI)
    return jsonify({
        "status": "healthy" if db_ok else "degraded",
        "database": "connected" if db_ok else "error",
        "ai_configured": ai_configured,
        "gemini_model": Config.GEMINI_MODEL,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }), 200 if db_ok else 503


@workspace_bp.get("/dashboard")
@require_auth
def dashboard_stats():
    db = g.db
    org_id = g.current_user.organization_id
    projects = _org_projects_query(db, org_id).all()
    project_ids = [p.project_id for p in projects]

    teams = db.query(Team).filter(Team.project_id.in_(project_ids)).all() if project_ids else []
    team_ids = [t.team_id for t in teams]
    requirements = (
        db.query(Requirement).filter(Requirement.team_id.in_(team_ids)).order_by(Requirement.requirement_id.desc()).all()
        if team_ids
        else []
    )
    suppliers = db.query(Supplier).filter(Supplier.organization_id == org_id).order_by(Supplier.supplier_id.desc()).all()
    requisitions = (
        db.query(Requisition).filter(Requisition.project_id.in_(project_ids)).order_by(Requisition.requisition_id.desc()).all()
        if project_ids
        else []
    )
    logs = (
        db.query(AgentLog).filter(AgentLog.project_id.in_(project_ids)).order_by(AgentLog.agent_log_id.desc()).limit(10).all()
        if project_ids
        else []
    )

    pending_reqs = [r for r in requisitions if r.status in ("draft", "pending_approval")]
    total_req_value = sum(to_float(r.estimated_total) for r in requisitions)

    # Monthly 6-month procurement activity series from real DB timestamps
    now = datetime.utcnow()
    months = []
    for offset in range(5, -1, -1):
        m = (now.month - 1 - offset) % 12 + 1
        y = now.year + ((now.month - 1 - offset) // 12)
        label = datetime(y, m, 1).strftime("%b")
        req_count = sum(1 for r in requirements if r.created_at and r.created_at.year == y and r.created_at.month == m)
        rqn_count = sum(1 for r in requisitions if r.created_at and r.created_at.year == y and r.created_at.month == m)
        months.append({"label": label, "requirements": req_count, "requisitions": rqn_count})

    max_val = max([max(m["requirements"], m["requisitions"]) for m in months] + [1])
    for m in months:
        m["req_pct"] = max(18, int((m["requirements"] / max_val) * 95)) if m["requirements"] else 12
        m["rqn_pct"] = max(14, int((m["requisitions"] / max_val) * 95)) if m["requisitions"] else 8

    return jsonify({
        "kpis": {
            "projects_count": len(projects),
            "teams_count": len(teams),
            "requirements_count": len(requirements),
            "suppliers_count": len(suppliers),
            "pending_requisitions_count": len(pending_reqs),
            "total_requisition_value": total_req_value,
            "formatted_total_value": format_pkr(total_req_value),
        },
        "chart_months": months,
        "recent_requisitions": [serialize_requisition(r) for r in requisitions[:5]],
        "recent_activity": [serialize_agent_log(l) for l in logs[:6]],
        "ai_ready": bool(Config.GEMINI_API_KEY or Config.GOOGLE_GENAI_USE_VERTEXAI),
        "gemini_model": Config.GEMINI_MODEL,
    }), 200


# ---------------- PROJECTS ----------------
@workspace_bp.get("/projects")
@require_auth
def list_projects():
    projects = _org_projects_query(g.db, g.current_user.organization_id).all()
    return jsonify({"projects": [serialize_project(p) for p in projects]}), 200


@workspace_bp.post("/projects")
@require_auth
def create_project():
    data = request.get_json(silent=True) or {}
    name = (data.get("project_name") or data.get("name") or "").strip()
    if not name:
        return jsonify({"error": "Project name is required"}), 400

    status = (data.get("status") or "active").strip().lower()
    if status not in ("draft", "active", "completed", "archived"):
        status = "active"

    end_date_val = None
    raw_date = data.get("end_date") or data.get("target_date")
    if raw_date:
        try:
            end_date_val = date.fromisoformat(str(raw_date)[:10])
        except ValueError:
            return jsonify({"error": "Invalid target date format (expected YYYY-MM-DD)"}), 400

    project = Project(
        organization_id=g.current_user.organization_id,
        project_name=name[:160],
        description=(data.get("description") or "").strip() or None,
        project_type=(data.get("project_type") or data.get("department") or "General").strip()[:80],
        status=status,
        end_date=end_date_val,
        created_by=g.current_user.user_id,
    )
    g.db.add(project)
    g.db.flush()
    _log_action(g.db, project.project_id, g.current_user.user_id, "project_created", f"Project created: {project.project_name}")
    g.db.commit()
    g.db.refresh(project)
    return jsonify({"project": serialize_project(project)}), 201


@workspace_bp.put("/projects/<raw_id>")
@require_auth
def update_project(raw_id):
    pid = parse_entity_id(raw_id)
    project = (
        g.db.query(Project)
        .filter(Project.project_id == pid, Project.organization_id == g.current_user.organization_id)
        .first()
    )
    if not project:
        return jsonify({"error": "Project not found"}), 404

    data = request.get_json(silent=True) or {}
    if "project_name" in data and str(data["project_name"]).strip():
        project.project_name = str(data["project_name"]).strip()[:160]
    if "description" in data:
        project.description = str(data["description"]).strip() or None
    if "project_type" in data:
        project.project_type = str(data["project_type"]).strip()[:80]
    if "status" in data and data["status"] in ("draft", "active", "completed", "archived"):
        project.status = data["status"]
    if "end_date" in data and data["end_date"]:
        try:
            project.end_date = date.fromisoformat(str(data["end_date"])[:10])
        except ValueError:
            return jsonify({"error": "Invalid end_date"}), 400

    _log_action(g.db, project.project_id, g.current_user.user_id, "project_updated", f"Updated project {project.project_name}")
    g.db.commit()
    return jsonify({"project": serialize_project(project)}), 200


@workspace_bp.delete("/projects/<raw_id>")
@require_auth
@require_roles(ADMIN_OR_LEAD_ROLES)
def delete_project(raw_id):
    pid = parse_entity_id(raw_id)
    project = (
        g.db.query(Project)
        .filter(Project.project_id == pid, Project.organization_id == g.current_user.organization_id)
        .first()
    )
    if not project:
        return jsonify({"error": "Project not found"}), 404
    if project.requisitions:
        return jsonify({"error": "Cannot delete a project with existing requisitions; archive it instead."}), 409
    g.db.delete(project)
    g.db.commit()
    return jsonify({"deleted": True, "project_id": pid}), 200


# ---------------- TEAMS ----------------
@workspace_bp.get("/teams")
@require_auth
def list_teams():
    project_ids = [p.project_id for p in _org_projects_query(g.db, g.current_user.organization_id).all()]
    if not project_ids:
        return jsonify({"teams": []}), 200
    teams = g.db.query(Team).filter(Team.project_id.in_(project_ids)).order_by(Team.team_id.desc()).all()
    return jsonify({"teams": [serialize_team(t) for t in teams]}), 200


@workspace_bp.post("/teams")
@require_auth
def create_team():
    data = request.get_json(silent=True) or {}
    team_name = (data.get("team_name") or data.get("name") or "").strip()
    if not team_name:
        return jsonify({"error": "Team name is required"}), 400

    projects = _org_projects_query(g.db, g.current_user.organization_id).all()
    if not projects:
        return jsonify({"error": "Create a project first before adding a team"}), 400

    project_id = parse_entity_id(data.get("project_id"))
    project = None
    if project_id:
        project = next((p for p in projects if p.project_id == project_id), None)
    elif data.get("project_name"):
        pname = str(data["project_name"]).strip().lower()
        project = next((p for p in projects if pname in p.project_name.lower()), None)
    if not project:
        project = projects[0]

    existing = g.db.query(Team).filter(Team.project_id == project.project_id, Team.team_name == team_name).first()
    if existing:
        return jsonify({"error": f"Team '{team_name}' already exists in project '{project.project_name}'"}), 409

    team = Team(
        project_id=project.project_id,
        team_name=team_name[:120],
        description=(data.get("description") or "").strip() or None,
    )
    g.db.add(team)
    g.db.flush()

    g.db.add(TeamMember(team_id=team.team_id, user_id=g.current_user.user_id, team_role="lead"))
    _log_action(g.db, project.project_id, g.current_user.user_id, "team_created", f"Created team {team.team_name}")
    g.db.commit()
    g.db.refresh(team)
    return jsonify({"team": serialize_team(team)}), 201


@workspace_bp.delete("/teams/<raw_id>")
@require_auth
@require_roles(ADMIN_OR_LEAD_ROLES)
def delete_team(raw_id):
    tid = parse_entity_id(raw_id)
    project_ids = [p.project_id for p in _org_projects_query(g.db, g.current_user.organization_id).all()]
    team = g.db.query(Team).filter(Team.team_id == tid, Team.project_id.in_(project_ids)).first()
    if not team:
        return jsonify({"error": "Team not found"}), 404
    if team.requirements:
        return jsonify({"error": "Cannot delete team with submitted requirements"}), 409
    g.db.delete(team)
    g.db.commit()
    return jsonify({"deleted": True, "team_id": tid}), 200


# ---------------- REQUIREMENTS ----------------
@workspace_bp.get("/requirements")
@require_auth
def list_requirements():
    project_ids = [p.project_id for p in _org_projects_query(g.db, g.current_user.organization_id).all()]
    if not project_ids:
        return jsonify({"requirements": []}), 200
    team_ids = [t.team_id for t in g.db.query(Team).filter(Team.project_id.in_(project_ids)).all()]
    if not team_ids:
        return jsonify({"requirements": []}), 200

    reqs = (
        g.db.query(Requirement)
        .filter(Requirement.team_id.in_(team_ids))
        .order_by(Requirement.requirement_id.desc())
        .all()
    )
    return jsonify({"requirements": [serialize_requirement(r) for r in reqs]}), 200


@workspace_bp.post("/requirements")
@require_auth
def create_requirement():
    data = request.get_json(silent=True) or {}
    item_name = (data.get("item_name") or data.get("title") or "").strip()
    if not item_name:
        return jsonify({"error": "Requirement item name is required"}), 400

    projects = _org_projects_query(g.db, g.current_user.organization_id).all()
    if not projects:
        return jsonify({"error": "Create a project before submitting requirements"}), 400

    project_ids = [p.project_id for p in projects]
    teams = g.db.query(Team).filter(Team.project_id.in_(project_ids)).all()
    team = None
    if data.get("team_id"):
        tid = parse_entity_id(data["team_id"])
        team = next((t for t in teams if t.team_id == tid), None)
    elif data.get("team_name"):
        tname = str(data["team_name"]).strip().lower()
        team = next((t for t in teams if tname in t.team_name.lower()), None)
    elif data.get("project_name"):
        pname = str(data["project_name"]).strip().lower()
        proj = next((p for p in projects if pname in p.project_name.lower()), None)
        if proj:
            team = next((t for t in teams if t.project_id == proj.project_id), None)

    if not team:
        if teams:
            team = teams[0]
        else:
            team = Team(project_id=projects[0].project_id, team_name="General Procurement Team")
            g.db.add(team)
            g.db.flush()

    raw_qty = str(data.get("quantity", 1)).strip()
    qty_num = to_float("".join(ch for ch in raw_qty if ch.isdigit() or ch == ".") or "1", 1.0)
    if qty_num <= 0:
        return jsonify({"error": "Quantity must be greater than zero"}), 400

    unit = (data.get("unit") or "units").strip()[:30]
    if " " in raw_qty and not data.get("unit"):
        parts = raw_qty.split(None, 1)
        if len(parts) == 2 and parts[1]:
            unit = parts[1][:30]

    specs = data.get("specifications") if isinstance(data.get("specifications"), dict) else {}
    if data.get("intended_use"):
        specs["intended_use"] = str(data["intended_use"]).strip()

    priority = (data.get("priority") or "normal").strip().lower()
    if priority not in ("low", "normal", "high", "urgent"):
        priority = "normal"

    req = Requirement(
        team_id=team.team_id,
        submitted_by=g.current_user.user_id,
        item_name=item_name[:180],
        description=(data.get("description") or "").strip() or None,
        reference_note=(data.get("reference_note") or "").strip() or None,
        specifications=specs or None,
        quantity=Decimal(str(qty_num)),
        unit=unit,
        priority=priority,
        status="submitted",
        workflow_status="pending_analysis",
    )
    g.db.add(req)
    g.db.flush()
    _log_action(
        g.db,
        team.project_id,
        g.current_user.user_id,
        "requirement_submitted",
        f"Requirement submitted: {req.item_name} ({qty_num:g} {unit}) by {team.team_name}",
    )
    g.db.commit()
    g.db.refresh(req)
    return jsonify({"requirement": serialize_requirement(req)}), 201


@workspace_bp.put("/requirements/<raw_id>")
@require_auth
def update_requirement(raw_id):
    rid = parse_entity_id(raw_id)
    project_ids = [p.project_id for p in _org_projects_query(g.db, g.current_user.organization_id).all()]
    team_ids = [t.team_id for t in g.db.query(Team).filter(Team.project_id.in_(project_ids)).all()] if project_ids else []
    req = g.db.query(Requirement).filter(Requirement.requirement_id == rid, Requirement.team_id.in_(team_ids)).first()
    if not req:
        return jsonify({"error": "Requirement not found"}), 404

    data = request.get_json(silent=True) or {}
    if "item_name" in data and str(data["item_name"]).strip():
        req.item_name = str(data["item_name"]).strip()[:180]
    if "description" in data:
        req.description = str(data["description"]).strip() or None
    if "quantity" in data:
        q = to_float(data["quantity"], 0)
        if q <= 0:
            return jsonify({"error": "Quantity must be greater than zero"}), 400
        req.quantity = Decimal(str(q))
    if "unit" in data and str(data["unit"]).strip():
        req.unit = str(data["unit"]).strip()[:30]
    if "specifications" in data and isinstance(data["specifications"], dict):
        req.specifications = data["specifications"]
    if "status" in data and data["status"] in ("submitted", "under_review", "consolidated", "rejected", "fulfilled"):
        req.status = data["status"]

    g.db.commit()
    return jsonify({"requirement": serialize_requirement(req)}), 200


@workspace_bp.delete("/requirements/<raw_id>")
@require_auth
def delete_requirement(raw_id):
    rid = parse_entity_id(raw_id)
    project_ids = [p.project_id for p in _org_projects_query(g.db, g.current_user.organization_id).all()]
    team_ids = [t.team_id for t in g.db.query(Team).filter(Team.project_id.in_(project_ids)).all()] if project_ids else []
    req = g.db.query(Requirement).filter(Requirement.requirement_id == rid, Requirement.team_id.in_(team_ids)).first()
    if not req:
        return jsonify({"error": "Requirement not found"}), 404
    g.db.delete(req)
    g.db.commit()
    return jsonify({"deleted": True, "requirement_id": rid}), 200


# ---------------- SUPPLIERS & PRODUCTS ----------------
@workspace_bp.get("/suppliers")
@require_auth
def list_suppliers():
    suppliers = (
        g.db.query(Supplier)
        .filter(Supplier.organization_id == g.current_user.organization_id)
        .order_by(Supplier.supplier_id.desc())
        .all()
    )
    return jsonify({"suppliers": [serialize_supplier(s) for s in suppliers]}), 200


@workspace_bp.post("/suppliers")
@require_auth
def create_supplier():
    data = request.get_json(silent=True) or {}
    name = (data.get("supplier_name") or data.get("name") or "").strip()
    if not name:
        return jsonify({"error": "Supplier name is required"}), 400

    verif = (data.get("verification_status") or "pending").strip().lower()
    if verif not in ("unverified", "pending", "verified", "rejected"):
        verif = "pending"

    sup = Supplier(
        organization_id=g.current_user.organization_id,
        supplier_name=name[:160],
        contact_name=(data.get("contact_name") or data.get("category") or "").strip()[:120] or None,
        email=(data.get("email") or "").strip()[:150] or None,
        phone=(data.get("phone") or "").strip()[:30] or None,
        website=(data.get("website") or "").strip()[:255] or None,
        address=(data.get("address") or "").strip() or None,
        verification_status=verif,
    )
    g.db.add(sup)
    g.db.flush()

    if data.get("category"):
        g.db.add(
            Product(
                supplier_id=sup.supplier_id,
                product_name=f"{name} General Catalog",
                category=str(data["category"]).strip()[:100],
                product_url=sup.website,
            )
        )
    g.db.commit()
    g.db.refresh(sup)
    return jsonify({"supplier": serialize_supplier(sup)}), 201


@workspace_bp.delete("/suppliers/<raw_id>")
@require_auth
@require_roles(ADMIN_OR_LEAD_ROLES)
def delete_supplier(raw_id):
    sid = parse_entity_id(raw_id)
    sup = (
        g.db.query(Supplier)
        .filter(Supplier.supplier_id == sid, Supplier.organization_id == g.current_user.organization_id)
        .first()
    )
    if not sup:
        return jsonify({"error": "Supplier not found"}), 404
    if sup.products:
        return jsonify({"error": "Cannot delete supplier that has linked catalog products/quotations"}), 409
    g.db.delete(sup)
    g.db.commit()
    return jsonify({"deleted": True, "supplier_id": sid}), 200


@workspace_bp.get("/products")
@require_auth
def list_products():
    sup_ids = [
        s.supplier_id
        for s in g.db.query(Supplier).filter(Supplier.organization_id == g.current_user.organization_id).all()
    ]
    if not sup_ids:
        return jsonify({"products": []}), 200
    products = g.db.query(Product).filter(Product.supplier_id.in_(sup_ids)).order_by(Product.product_id.desc()).all()
    return jsonify({"products": [serialize_product(p) for p in products]}), 200


# ---------------- QUOTATIONS ----------------
@workspace_bp.get("/quotations")
@require_auth
def list_quotations():
    sup_ids = [
        s.supplier_id
        for s in g.db.query(Supplier).filter(Supplier.organization_id == g.current_user.organization_id).all()
    ]
    if not sup_ids:
        return jsonify({"quotations": []}), 200
    prod_ids = [p.product_id for p in g.db.query(Product).filter(Product.supplier_id.in_(sup_ids)).all()]
    if not prod_ids:
        return jsonify({"quotations": []}), 200
    quos = g.db.query(Quotation).filter(Quotation.product_id.in_(prod_ids)).order_by(Quotation.quotation_id.desc()).all()
    return jsonify({"quotations": [serialize_quotation(q) for q in quos]}), 200


@workspace_bp.post("/quotations")
@require_auth
def create_quotation():
    data = request.get_json(silent=True) or {}
    supplier_name = (data.get("supplier_name") or data.get("supplier") or "").strip()
    if not supplier_name:
        return jsonify({"error": "Supplier name is required"}), 400

    unit_price = to_float(data.get("unit_price") or data.get("amount"), -1)
    if unit_price < 0:
        return jsonify({"error": "Valid non-negative unit_price in PKR is required"}), 400

    sup = (
        g.db.query(Supplier)
        .filter(
            Supplier.organization_id == g.current_user.organization_id,
            Supplier.supplier_name.ilike(f"%{supplier_name}%"),
        )
        .first()
    )
    if not sup:
        sup = Supplier(
            organization_id=g.current_user.organization_id,
            supplier_name=supplier_name[:160],
            verification_status="pending",
        )
        g.db.add(sup)
        g.db.flush()

    req_id = parse_entity_id(data.get("requirement_id"))
    prod_name = (data.get("product_name") or "").strip()
    if not prod_name and req_id:
        req_obj = g.db.query(Requirement).filter(Requirement.requirement_id == req_id).first()
        prod_name = req_obj.item_name if req_obj else "Quoted Product"
    prod_name = prod_name or "Quoted Product"

    prod = g.db.query(Product).filter(Product.supplier_id == sup.supplier_id, Product.product_name == prod_name).first()
    if not prod:
        prod = Product(
            supplier_id=sup.supplier_id,
            product_name=prod_name[:180],
            product_url=(data.get("source_url") or sup.website or "")[:500] or None,
        )
        g.db.add(prod)
        g.db.flush()

    valid_until = None
    if data.get("valid_until"):
        try:
            valid_until = date.fromisoformat(str(data["valid_until"])[:10])
        except ValueError:
            return jsonify({"error": "Invalid valid_until date"}), 400

    quo = Quotation(
        product_id=prod.product_id,
        requirement_id=req_id,
        unit_price=Decimal(str(unit_price)),
        currency=(data.get("currency") or "PKR")[:3].upper(),
        availability_status=data.get("availability_status") or "unknown",
        source_url=(data.get("source_url") or prod.product_url or "")[:500] or None,
        valid_until=valid_until,
        notes=(data.get("notes") or "Manually recorded supplier quotation.")[:500],
    )
    g.db.add(quo)
    g.db.commit()
    g.db.refresh(quo)
    return jsonify({"quotation": serialize_quotation(quo)}), 201


@workspace_bp.delete("/quotations/<raw_id>")
@require_auth
@require_roles(ADMIN_OR_LEAD_ROLES)
def delete_quotation(raw_id):
    qid = parse_entity_id(raw_id)
    quo = g.db.query(Quotation).filter(Quotation.quotation_id == qid).first()
    if not quo or not quo.product or quo.product.supplier.organization_id != g.current_user.organization_id:
        return jsonify({"error": "Quotation not found"}), 404
    g.db.delete(quo)
    g.db.commit()
    return jsonify({"deleted": True, "quotation_id": qid}), 200


# ---------------- CONSOLIDATIONS & ACTIVITY ----------------
@workspace_bp.get("/consolidations")
@require_auth
def list_consolidations():
    project_ids = [p.project_id for p in _org_projects_query(g.db, g.current_user.organization_id).all()]
    if not project_ids:
        return jsonify({"consolidations": []}), 200
    rows = (
        g.db.query(Consolidation)
        .filter(Consolidation.project_id.in_(project_ids))
        .order_by(Consolidation.consolidation_id.desc())
        .all()
    )
    return jsonify({"consolidations": [serialize_consolidation(c) for c in rows]}), 200


@workspace_bp.get("/activity")
@require_auth
def list_activity():
    project_ids = [p.project_id for p in _org_projects_query(g.db, g.current_user.organization_id).all()]
    if not project_ids:
        return jsonify({"activity": []}), 200
    logs = (
        g.db.query(AgentLog)
        .filter(AgentLog.project_id.in_(project_ids))
        .order_by(AgentLog.agent_log_id.desc())
        .limit(50)
        .all()
    )
    return jsonify({"activity": [serialize_agent_log(l) for l in logs]}), 200

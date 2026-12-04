"""AI Agent REST API endpoints (/api/agents/*)."""

from flask import Blueprint, g, jsonify, request

from agents.adk_orchestrator import ADK_AVAILABLE, handle_agent_chat, run_full_workflow
from agents.comparison_agent import compare_products_for_requirement
from agents.consolidation_agent import consolidate_project_requirements
from agents.gemini_helper import is_gemini_configured
from agents.requirement_agent import analyze_requirements
from agents.research_agent import research_suppliers_for_requirements
from config import Config
from models.entities import Project, Quotation, Requirement, Supplier, Team
from utils.auth import require_auth
from utils.formatting import parse_entity_id

agent_bp = Blueprint("agents", __name__, url_prefix="/api/agents")


def _resolve_project(db, org_id: int, raw_project_id=None) -> Project | None:
    projects = (
        db.query(Project)
        .filter(Project.organization_id == org_id)
        .order_by(Project.project_id.desc())
        .all()
    )
    if not projects:
        return None
    if raw_project_id:
        pid = parse_entity_id(raw_project_id)
        found = next((p for p in projects if p.project_id == pid), None)
        if found:
            return found
    return projects[0]


def _resolve_requirements(db, project: Project, requirement_ids: list | None = None) -> list[Requirement]:
    team_ids = [t.team_id for t in db.query(Team).filter(Team.project_id == project.project_id).all()]
    if not team_ids:
        return []
    query = db.query(Requirement).filter(Requirement.team_id.in_(team_ids))
    if requirement_ids:
        parsed = [parse_entity_id(x) for x in requirement_ids if parse_entity_id(x) is not None]
        if parsed:
            query = query.filter(Requirement.requirement_id.in_(parsed))
    return query.order_by(Requirement.requirement_id.asc()).all()


@agent_bp.get("/status")
@require_auth
def agent_status():
    return jsonify({
        "adk_installed": ADK_AVAILABLE,
        "gemini_configured": is_gemini_configured(),
        "vertex_ai": Config.GOOGLE_GENAI_USE_VERTEXAI,
        "model": Config.GEMINI_MODEL,
        "agents": [
            {"id": 1, "name": "RequirementAnalysisAgent", "role": "Extract specs & detect missing info"},
            {"id": 2, "name": "SupplierResearchAgent", "role": "Search live Pakistani suppliers"},
            {"id": 3, "name": "ProductComparisonAgent", "role": "Compare technical specs & PKR prices"},
            {"id": 4, "name": "ConsolidationAgent", "role": "Group compatible team requests"},
            {"id": 5, "name": "RequisitionAgent", "role": "Generate PDF/Excel requisitions for human review"},
        ],
    }), 200


@agent_bp.post("/analyze")
@require_auth
def run_analyze():
    data = request.get_json(silent=True) or {}
    project = _resolve_project(g.db, g.current_user.organization_id, data.get("project_id"))
    if not project:
        return jsonify({"error": "No project found in your organization"}), 404

    req_ids = data.get("requirement_ids") or ([data["requirement_id"]] if data.get("requirement_id") else None)
    reqs = _resolve_requirements(g.db, project, req_ids)
    if not reqs:
        return jsonify({"error": "No requirements found to analyze"}), 400

    res = analyze_requirements(g.db, reqs, user_id=g.current_user.user_id, project_id=project.project_id)
    return jsonify(res), 200


@agent_bp.post("/research")
@require_auth
def run_research():
    data = request.get_json(silent=True) or {}
    project = _resolve_project(g.db, g.current_user.organization_id, data.get("project_id"))
    if not project:
        return jsonify({"error": "No project found in your organization"}), 404

    req_ids = data.get("requirement_ids") or ([data["requirement_id"]] if data.get("requirement_id") else None)
    reqs = _resolve_requirements(g.db, project, req_ids)
    custom_query = (data.get("query") or "").strip() or None
    if not reqs and not custom_query:
        return jsonify({"error": "Provide a requirement_id or query to research suppliers"}), 400

    res = research_suppliers_for_requirements(
        g.db,
        reqs,
        organization_id=g.current_user.organization_id,
        user_id=g.current_user.user_id,
        project_id=project.project_id,
        custom_query=custom_query,
    )
    return jsonify(res), 200


@agent_bp.post("/compare")
@require_auth
def run_compare():
    data = request.get_json(silent=True) or {}
    project = _resolve_project(g.db, g.current_user.organization_id, data.get("project_id"))
    if not project:
        return jsonify({"error": "No project found in your organization"}), 404

    rid = parse_entity_id(data.get("requirement_id"))
    req = g.db.query(Requirement).filter(Requirement.requirement_id == rid).first() if rid else None

    sup_ids = [
        s.supplier_id
        for s in g.db.query(Supplier).filter(Supplier.organization_id == g.current_user.organization_id).all()
    ]
    all_quos = g.db.query(Quotation).all()
    quos = [
        q for q in all_quos
        if q.product and q.product.supplier_id in sup_ids and (rid is None or q.requirement_id == rid)
    ]
    if not quos and rid is not None:
        quos = [q for q in all_quos if q.product and q.product.supplier_id in sup_ids]

    res = compare_products_for_requirement(g.db, req, quos, user_id=g.current_user.user_id, project_id=project.project_id)
    return jsonify(res), 200


@agent_bp.post("/consolidate")
@require_auth
def run_consolidate():
    data = request.get_json(silent=True) or {}
    project = _resolve_project(g.db, g.current_user.organization_id, data.get("project_id"))
    if not project:
        return jsonify({"error": "No project found in your organization"}), 404

    reqs = _resolve_requirements(g.db, project)
    if not reqs:
        return jsonify({"error": "No requirements found in project to consolidate"}), 400

    res = consolidate_project_requirements(g.db, project.project_id, reqs, user_id=g.current_user.user_id)
    return jsonify(res), 200


@agent_bp.post("/workflow")
@require_auth
def run_pipeline():
    data = request.get_json(silent=True) or {}
    project = _resolve_project(g.db, g.current_user.organization_id, data.get("project_id"))
    if not project:
        return jsonify({"error": "No project found in your organization"}), 404

    res = run_full_workflow(g.db, project, user_id=g.current_user.user_id, use_live_adk=bool(data.get("use_live_adk", True)))
    return jsonify(res), 200


@agent_bp.post("/chat")
@require_auth
def agent_chat():
    data = request.get_json(silent=True) or {}
    query = (data.get("query") or data.get("message") or "").strip()
    if not query:
        return jsonify({"error": "Query message is required"}), 400

    project = _resolve_project(g.db, g.current_user.organization_id, data.get("project_id"))
    if not project:
        return jsonify({"error": "Create a project first before running the procurement agent"}), 400

    res = handle_agent_chat(g.db, g.current_user, project, query)
    return jsonify(res), 200

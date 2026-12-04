"""Google ADK Multi-Agent Orchestrator for RoboReq.

Coordinates the 5 specialized procurement agents using Google Agent Development Kit (ADK):
  1. RequirementAnalysisAgent -> output_key='analyzed_requirements'
  2. SupplierResearchAgent   -> output_key='supplier_research'
  3. ProductComparisonAgent  -> output_key='product_comparison'
  4. ConsolidationAgent      -> output_key='consolidation_plan'
  5. RequisitionAgent        -> output_key='draft_requisition'

Supports both live Google Gemini + ADK Runner execution and deterministic
tool-pipeline execution when Gemini credentials are not configured locally.
"""

import asyncio
import os
import re
from typing import Any

from agents.comparison_agent import compare_products_for_requirement
from agents.consolidation_agent import consolidate_project_requirements
from agents.gemini_helper import is_gemini_configured
from agents.requirement_agent import analyze_requirements
from agents.requisition_agent import prepare_requisition_from_project
from agents.research_agent import research_suppliers_for_requirements
from config import Config
from database import get_session
from models.entities import Project, Quotation, Requirement, Requisition, Supplier, Team
from services.serializers import serialize_quotation, serialize_requisition
from utils.formatting import format_code, format_pkr, parse_entity_id, to_float

# Build ADK agent definitions when google-adk is installed
ADK_AVAILABLE = False
try:
    from google.adk.agents import LlmAgent, SequentialAgent
    from google.adk.runners import Runner
    from google.adk.sessions import InMemorySessionService
    from google.genai import types as genai_types

    ADK_AVAILABLE = True
except Exception:
    LlmAgent = None
    SequentialAgent = None
    Runner = None
    InMemorySessionService = None
    genai_types = None


def _adk_tool_get_workspace_summary(project_id: int, org_id: int) -> dict:
    """Retrieve live project, requirement, supplier, quotation, and pending requisition summary."""
    db = get_session()
    try:
        projects = db.query(Project).filter(Project.organization_id == org_id).all()
        p_ids = [p.project_id for p in projects]
        teams = db.query(Team).filter(Team.project_id.in_(p_ids)).all() if p_ids else []
        t_ids = [t.team_id for t in teams]
        reqs = db.query(Requirement).filter(Requirement.team_id.in_(t_ids)).all() if t_ids else []
        suppliers = db.query(Supplier).filter(Supplier.organization_id == org_id).all()
        requisitions = db.query(Requisition).filter(Requisition.project_id.in_(p_ids)).all() if p_ids else []
        pending = [r for r in requisitions if r.status in ("draft", "pending_approval")]
        total_pending = sum(to_float(r.estimated_total) for r in pending)
        return {
            "projects": len(projects),
            "teams": len(teams),
            "requirements": len(reqs),
            "suppliers": len(suppliers),
            "pending_requisitions": [
                {
                    "code": r.requisition_code,
                    "title": serialize_requisition(r)["summary_title"],
                    "estimated_total": format_pkr(r.estimated_total, r.currency),
                    "status": r.status,
                }
                for r in pending
            ],
            "total_pending_pkr": format_pkr(total_pending),
        }
    finally:
        db.close()


def _adk_tool_analyze(project_id: int, user_id: int) -> dict:
    db = get_session()
    try:
        t_ids = [t.team_id for t in db.query(Team).filter(Team.project_id == project_id).all()]
        reqs = db.query(Requirement).filter(Requirement.team_id.in_(t_ids)).all() if t_ids else []
        return analyze_requirements(db, reqs, user_id=user_id, project_id=project_id)
    finally:
        db.close()


def _adk_tool_research(project_id: int, org_id: int, user_id: int) -> dict:
    db = get_session()
    try:
        t_ids = [t.team_id for t in db.query(Team).filter(Team.project_id == project_id).all()]
        reqs = db.query(Requirement).filter(Requirement.team_id.in_(t_ids)).all() if t_ids else []
        return research_suppliers_for_requirements(
            db, reqs, organization_id=org_id, user_id=user_id, project_id=project_id
        )
    finally:
        db.close()


def _adk_tool_compare(project_id: int, org_id: int, user_id: int, requirement_id: int | None = None) -> dict:
    db = get_session()
    try:
        req = db.query(Requirement).filter(Requirement.requirement_id == requirement_id).first() if requirement_id else None
        sup_ids = [s.supplier_id for s in db.query(Supplier).filter(Supplier.organization_id == org_id).all()]
        quos = []
        if sup_ids:
            q = db.query(Quotation).join(Quotation.product).filter(Quotation.product.has(supplier_id=sup_ids[0]) if len(sup_ids) == 1 else True)
            all_quos = q.all()
            quos = [
                x for x in all_quos
                if x.product and x.product.supplier and x.product.supplier.organization_id == org_id
                and (requirement_id is None or x.requirement_id == requirement_id)
            ]
            if not quos and requirement_id is not None:
                quos = [
                    x for x in all_quos
                    if x.product and x.product.supplier and x.product.supplier.organization_id == org_id
                ]
        return compare_products_for_requirement(db, req, quos, user_id=user_id, project_id=project_id)
    finally:
        db.close()


def _adk_tool_consolidate(project_id: int, user_id: int) -> dict:
    db = get_session()
    try:
        t_ids = [t.team_id for t in db.query(Team).filter(Team.project_id == project_id).all()]
        reqs = db.query(Requirement).filter(Requirement.team_id.in_(t_ids)).all() if t_ids else []
        return consolidate_project_requirements(db, project_id=project_id, requirements=reqs, user_id=user_id)
    finally:
        db.close()


def _adk_tool_prepare_requisition(project_id: int, user_id: int) -> dict:
    db = get_session()
    try:
        project = db.query(Project).filter(Project.project_id == project_id).first()
        if not project:
            return {"error": "Project not found"}
        return prepare_requisition_from_project(db, project=project, user_id=user_id)
    finally:
        db.close()


def build_adk_agents(project_id: int, org_id: int, user_id: int):
    """Construct the 5 specialized ADK LlmAgents and SequentialAgent pipeline for a request context."""
    if not ADK_AVAILABLE:
        return None

    model_name = Config.GEMINI_MODEL or "gemini-2.5-flash"

    def analyze_tool() -> dict:
        """Analyze all requirements in the current project to extract specs and detect missing details."""
        return _adk_tool_analyze(project_id, user_id)

    def research_tool() -> dict:
        """Search live Pakistani robotics/electronics suppliers for current project requirements."""
        return _adk_tool_research(project_id, org_id, user_id)

    def compare_tool(requirement_code: str = "") -> dict:
        """Compare supplier quotations and technical specs for a requirement (optional e.g. REQ-001)."""
        rid = parse_entity_id(requirement_code) if requirement_code else None
        return _adk_tool_compare(project_id, org_id, user_id, requirement_id=rid)

    def consolidate_tool() -> dict:
        """Consolidate compatible team requirements across the project while keeping team breakdown."""
        return _adk_tool_consolidate(project_id, user_id)

    def requisition_tool() -> dict:
        """Generate a consolidated draft requisition with PDF and Excel documents for human approval."""
        return _adk_tool_prepare_requisition(project_id, user_id)

    def workspace_summary_tool() -> dict:
        """Get live workspace KPIs and pending requisitions."""
        return _adk_tool_get_workspace_summary(project_id, org_id)

    def _make_five_agents():
        a1 = LlmAgent(
            name="RequirementAnalysisAgent",
            model=model_name,
            description="Extracts product names, quantities, specs, intended use, and missing information.",
            instruction=(
                "You are Agent 1 (Requirement Analysis Agent). Call analyze_tool to structure project requirements. "
                "Never invent specifications the user did not supply. Summarize missing specifications clearly."
            ),
            tools=[analyze_tool],
            output_key="analyzed_requirements",
        )

        a2 = LlmAgent(
            name="SupplierResearchAgent",
            model=model_name,
            description="Researches Pakistani suppliers for required products with source URLs and timestamps.",
            instruction=(
                "You are Agent 2 (Supplier Research Agent). Using {analyzed_requirements?}, call research_tool to query "
                "live Pakistani supplier catalogs. Report source URLs and flag items needing manual verification."
            ),
            tools=[research_tool],
            output_key="supplier_research",
        )

        a3 = LlmAgent(
            name="ProductComparisonAgent",
            model=model_name,
            description="Compares supplier prices, voltage, RPM, torque, and compatibility.",
            instruction=(
                "You are Agent 3 (Product Comparison Agent). Using {supplier_research?}, call compare_tool to evaluate "
                "candidate products. Never recommend a product as compatible if essential specs are unknown."
            ),
            tools=[compare_tool],
            output_key="product_comparison",
        )

        a4 = LlmAgent(
            name="ConsolidationAgent",
            model=model_name,
            description="Consolidates compatible duplicate requirements across teams without overwriting originals.",
            instruction=(
                "You are Agent 4 (Consolidation Agent). Call consolidate_tool to combine compatible team quantities "
                "while preserving team breakdowns and flagging incompatible specifications."
            ),
            tools=[consolidate_tool],
            output_key="consolidation_plan",
        )

        a5 = LlmAgent(
            name="RequisitionAgent",
            model=model_name,
            description="Prepares consolidated procurement requisition and PDF/Excel documents for human approval.",
            instruction=(
                "You are Agent 5 (Requisition Agent). Using {consolidation_plan?}, call requisition_tool to prepare "
                "the draft requisition and PDF/Excel documents. Never automatically place orders or approve purchases."
            ),
            tools=[requisition_tool],
            output_key="draft_requisition",
        )
        return [a1, a2, a3, a4, a5]

    pipeline_agents = _make_five_agents()
    pipeline = SequentialAgent(
        name="RoboReqProcurementPipeline",
        description="End-to-end 5-agent RoboReq procurement orchestration pipeline.",
        sub_agents=pipeline_agents,
    )

    coordinator = LlmAgent(
        name="RoboReqCoordinator",
        model=model_name,
        description="Routes procurement user questions and commands to the appropriate specialized agent.",
        instruction=(
            "You are RoboReq Coordinator for a Pakistani procurement workspace (currency PKR). "
            "Use workspace_summary_tool for audits/summaries, or transfer to the specialized sub-agent "
            "(RequirementAnalysisAgent, SupplierResearchAgent, ProductComparisonAgent, ConsolidationAgent, RequisitionAgent) "
            "depending on the user's request. Keep answers concise, structured, and factual."
        ),
        tools=[workspace_summary_tool],
        sub_agents=_make_five_agents(),
    )

    return {
        "pipeline": pipeline,
        "coordinator": coordinator,
        "agents": pipeline_agents,
    }


def _run_adk_async(agent, user_id: int, prompt: str) -> tuple[str, list[dict]]:
    """Execute a Google ADK Runner session and collect trace events + final response text."""
    if Config.GEMINI_API_KEY and not Config.GOOGLE_GENAI_USE_VERTEXAI:
        os.environ["GOOGLE_API_KEY"] = Config.GEMINI_API_KEY
    if Config.GOOGLE_GENAI_USE_VERTEXAI:
        os.environ["GOOGLE_GENAI_USE_VERTEXAI"] = "true"

    session_service = InMemorySessionService()
    runner = Runner(agent=agent, app_name="roboreq", session_service=session_service)
    trace: list[dict] = []
    final_parts: list[str] = []

    async def _exec():
        session = await session_service.create_session(app_name="roboreq", user_id=str(user_id))
        content = genai_types.Content(role="user", parts=[genai_types.Part(text=prompt)])
        async for event in runner.run_async(
            user_id=str(user_id),
            session_id=session.id,
            new_message=content,
        ):
            author = getattr(event, "author", "ADK")
            if getattr(event, "content", None) and event.content.parts:
                for p in event.content.parts:
                    if getattr(p, "function_call", None):
                        fc = p.function_call
                        trace.append({"step": f"{author} → TOOL", "detail": f"{fc.name}({dict(fc.args or {})})"})
                    elif getattr(p, "function_response", None):
                        fr = p.function_response
                        trace.append({"step": "OBSERVATION", "detail": f"{fr.name} returned structured data"})
                    elif getattr(p, "text", None) and event.is_final_response():
                        final_parts.append(p.text)

    asyncio.run(_exec())
    return "\n".join(final_parts).strip(), trace


def run_full_workflow(db, project: Project, user_id: int, use_live_adk: bool = True) -> dict:
    """Execute the complete 5-agent handoff workflow for a project."""
    trace: list[dict] = []

    if use_live_adk and ADK_AVAILABLE and is_gemini_configured():
        try:
            bundle = build_adk_agents(project.project_id, project.organization_id, user_id)
            if bundle:
                summary_text, adk_trace = _run_adk_async(
                    bundle["pipeline"],
                    user_id=user_id,
                    prompt=f"Run the full 5-stage procurement pipeline for project '{project.project_name}' (ID {project.project_id}).",
                )
                return {
                    "mode": "google-adk-live",
                    "model": Config.GEMINI_MODEL,
                    "trace": adk_trace or [{"step": "ADK PIPELINE", "detail": "Executed 5-agent SequentialAgent"}],
                    "summary": summary_text,
                }
        except Exception as exc:
            trace.append({"step": "FALLBACK", "detail": f"ADK live LLM unavailable ({exc}); running deterministic 5-agent pipeline"})

    # Deterministic 5-stage handoff sharing structured state cleanly
    team_ids = [t.team_id for t in db.query(Team).filter(Team.project_id == project.project_id).all()]
    reqs = db.query(Requirement).filter(Requirement.team_id.in_(team_ids)).all() if team_ids else []

    trace.append({"step": "AGENT 1", "detail": f"RequirementAnalysisAgent structuring {len(reqs)} requirement(s)"})
    s1 = analyze_requirements(db, reqs, user_id=user_id, project_id=project.project_id)

    trace.append({"step": "AGENT 2", "detail": "SupplierResearchAgent searching Pakistani suppliers"})
    s2 = research_suppliers_for_requirements(db, reqs, organization_id=project.organization_id, user_id=user_id, project_id=project.project_id)

    trace.append({"step": "AGENT 3", "detail": "ProductComparisonAgent evaluating specs & PKR prices"})
    sup_ids = [s.supplier_id for s in db.query(Supplier).filter(Supplier.organization_id == project.organization_id).all()]
    all_quos = db.query(Quotation).all()
    org_quos = [q for q in all_quos if q.product and q.product.supplier and q.product.supplier_id in sup_ids]
    s3 = compare_products_for_requirement(db, reqs[0] if reqs else None, org_quos, user_id=user_id, project_id=project.project_id)

    trace.append({"step": "AGENT 4", "detail": "ConsolidationAgent grouping compatible team requests"})
    s4 = consolidate_project_requirements(db, project_id=project.project_id, requirements=reqs, user_id=user_id)

    trace.append({"step": "AGENT 5", "detail": "RequisitionAgent preparing draft requisition + PDF/Excel"})
    s5 = prepare_requisition_from_project(db, project=project, user_id=user_id)

    return {
        "mode": "adk-deterministic-pipeline",
        "model": "google-adk-tools",
        "trace": trace,
        "stages": {
            "analysis": s1,
            "research": s2,
            "comparison": s3,
            "consolidation": s4,
            "requisition": s5,
        },
    }


def handle_agent_chat(db, user, project: Project, query: str) -> dict:
    """Process natural language commands from the AI Agent Workspace through Google ADK or structured intent routing."""
    q = (query or "").strip()
    trace: list[dict] = []
    actions: list[dict] = []

    if ADK_AVAILABLE and is_gemini_configured():
        try:
            bundle = build_adk_agents(project.project_id, user.organization_id, user.user_id)
            if bundle:
                reply_text, adk_trace = _run_adk_async(bundle["coordinator"], user_id=user.user_id, prompt=q)
                if reply_text:
                    return {
                        "mode": "google-adk-gemini",
                        "model": Config.GEMINI_MODEL,
                        "trace": adk_trace or [{"step": "ADK COORDINATOR", "detail": f"Processed via {Config.GEMINI_MODEL}"}],
                        "message": reply_text,
                        "actions": actions,
                    }
        except Exception as exc:
            trace.append({"step": "FALLBACK", "detail": f"Gemini/ADK call fell back to local ADK tool engine ({type(exc).__name__})"})

    # Structured tool routing against live database (no hardcoded mocks!)
    lower = q.lower()
    team_ids = [t.team_id for t in db.query(Team).filter(Team.project_id == project.project_id).all()]
    reqs = db.query(Requirement).filter(Requirement.team_id.in_(team_ids)).all() if team_ids else []

    if any(k in lower for k in ("full workflow", "run pipeline", "run all agents", "end to end", "end-to-end")):
        wf = run_full_workflow(db, project, user.user_id, use_live_adk=False)
        reqn = wf["stages"]["requisition"]["requisition"]
        actions.append({"label": f"Approve {reqn['code']}", "type": "approve", "id": reqn["code"]})
        actions.append({"label": "Download PDF", "type": "download_pdf", "id": reqn["code"]})
        actions.append({"label": "Download Excel", "type": "download_excel", "id": reqn["code"]})
        return {
            "mode": "adk-deterministic-pipeline",
            "trace": trace + wf["trace"],
            "message": (
                f"Completed 5-agent procurement workflow for **{project.project_name}**:\n"
                f"• Analyzed {wf['stages']['analysis']['analyzed_count']} requirement(s)\n"
                f"• Consolidated into {len(wf['stages']['consolidation']['consolidated_groups'])} group(s)\n"
                f"• Generated draft requisition **{reqn['code']}** ({reqn['formatted_total']}) — pending human approval."
            ),
            "actions": actions,
        }

    if "consolidat" in lower:
        trace.append({"step": "HANDOFF → AGENT 4", "detail": "ConsolidationAgent grouping compatible team requests"})
        res = consolidate_project_requirements(db, project_id=project.project_id, requirements=reqs, user_id=user.user_id)
        trace.append({"step": "OBSERVATION", "detail": f"Created {len(res['consolidated_groups'])} consolidated group(s)"})
        actions.append({"label": "Generate Requisition", "type": "prompt", "text": "Generate consolidated requisition"})
        lines = [
            f"• **{g['normalized_item']}**: {g['combined_quantity']:g} {g['unit']} across {len(g['team_breakdown'])} team(s) ({g['compatibility_status']})"
            for g in res["consolidated_groups"]
        ]
        return {
            "mode": "local-tool-engine",
            "trace": trace,
            "message": f"**Consolidation Summary ({res['estimated_total_formatted']}):**\n" + ("\n".join(lines) if lines else "No requirements to consolidate."),
            "actions": actions,
        }

    if "analyz" in lower or "clarif" in lower:
        trace.append({"step": "HANDOFF → AGENT 1", "detail": f"RequirementAnalysisAgent inspecting {len(reqs)} requirement(s)"})
        res = analyze_requirements(db, reqs, user_id=user.user_id, project_id=project.project_id)
        trace.append({"step": "OBSERVATION", "detail": f"Structured {res['analyzed_count']} requirement(s)"})
        actions.append({"label": "Research Suppliers", "type": "prompt", "text": "Research Pakistani suppliers for project requirements"})
        lines = [
            f"• **{r['analysis']['normalized_description']}** (Qty {r['analysis']['quantity']:g}) — "
            + ("Clarification needed: " + "; ".join(r["analysis"]["missing_information"]) if r["analysis"]["clarification_needed"] else "Specs complete")
            for r in res["results"][:6]
        ]
        return {
            "mode": "local-tool-engine",
            "trace": trace,
            "message": f"**Requirement Analysis ({res['analyzed_count']} items):**\n" + ("\n".join(lines) if lines else "No requirements submitted yet."),
            "actions": actions,
        }

    if "research" in lower or "supplier" in lower and "compar" not in lower:
        trace.append({"step": "HANDOFF → AGENT 2", "detail": "SupplierResearchAgent querying Pakistani electronics catalogs"})
        res = research_suppliers_for_requirements(
            db, reqs[:3], organization_id=user.organization_id, user_id=user.user_id, project_id=project.project_id
        )
        trace.append({"step": "OBSERVATION", "detail": f"Saved {len(res['saved_quotations'])} live supplier quotation(s)"})
        actions.append({"label": "Compare Quotations", "type": "prompt", "text": "Compare supplier quotations"})
        actions.append({"label": "View Quotations", "type": "nav", "page": "quotations"})
        return {
            "mode": "local-tool-engine",
            "trace": trace,
            "message": (
                f"**Supplier Research Complete:** Checked {len(res['research_results'])} requirement(s) across Pakistani suppliers "
                f"and recorded **{len(res['saved_quotations'])}** catalog quotation(s) with source URLs and timestamps."
            ),
            "actions": actions,
        }

    if "compar" in lower or "quote" in lower or "quotation" in lower:
        req_match = re.search(r"REQ-(\d+)", q, flags=re.IGNORECASE)
        target_req = None
        if req_match:
            target_req = db.query(Requirement).filter(Requirement.requirement_id == int(req_match.group(1))).first()
        elif reqs:
            target_req = reqs[0]

        sup_ids = [s.supplier_id for s in db.query(Supplier).filter(Supplier.organization_id == user.organization_id).all()]
        all_quos = db.query(Quotation).all()
        org_quos = [
            x for x in all_quos
            if x.product and x.product.supplier_id in sup_ids
            and (target_req is None or x.requirement_id == target_req.requirement_id)
        ]
        if not org_quos:
            org_quos = [x for x in all_quos if x.product and x.product.supplier_id in sup_ids]

        trace.append({"step": "HANDOFF → AGENT 3", "detail": f"ProductComparisonAgent evaluating {len(org_quos)} quotation(s)"})
        res = compare_products_for_requirement(db, target_req, org_quos, user_id=user.user_id, project_id=project.project_id)
        trace.append({"step": "OBSERVATION", "detail": res["tradeoff_summary"][:120]})
        actions.append({"label": "Open Quotations", "type": "nav", "page": "quotations"})
        actions.append({"label": "Consolidate Requests", "type": "prompt", "text": "Consolidate compatible team requirements"})
        return {
            "mode": "local-tool-engine",
            "trace": trace,
            "message": (
                f"**Product Comparison ({res['requirement_name']}):**\n"
                f"• Quotations evaluated: {len(res['options'])}\n"
                f"• Potential savings vs highest quote: **{res['potential_savings_formatted']}**\n"
                f"• Summary: {res['tradeoff_summary']}"
            ),
            "actions": actions,
        }

    if "generate" in lower or "requisition" in lower and not any(w in lower for w in ("audit", "pending", "summar", "approve")):
        trace.append({"step": "HANDOFF → AGENT 5", "detail": "RequisitionAgent preparing draft requisition + PDF/Excel"})
        try:
            res = prepare_requisition_from_project(db, project=project, user_id=user.user_id)
            reqn = res["requisition"]
            trace.append({"step": "OBSERVATION", "detail": f"Created {reqn['code']} ({reqn['formatted_total']})"})
            actions.append({"label": f"Approve {reqn['code']}", "type": "approve", "id": reqn["code"]})
            actions.append({"label": "Download PDF", "type": "download_pdf", "id": reqn["code"]})
            actions.append({"label": "Download Excel", "type": "download_excel", "id": reqn["code"]})
            return {
                "mode": "local-tool-engine",
                "trace": trace,
                "message": f"Prepared requisition **{reqn['code']}** ({reqn['formatted_total']}) with PDF & Excel reports. Status: **Pending Approval**.",
                "actions": actions,
            }
        except ValueError as exc:
            return {"mode": "local-tool-engine", "trace": trace, "message": str(exc), "actions": actions}

    if "rfq" in lower or "draft" in lower:
        target = reqs[0] if reqs else None
        req_code = format_code("REQ", target.requirement_id) if target else "REQ-001"
        item_name = target.item_name if target else "Robotics Components"
        qty_str = f"{to_float(target.quantity):g} {target.unit}" if target else "10 units"
        trace.append({"step": "TOOL CALL", "detail": f"draft_rfq({req_code})"})
        draft = (
            f"Subject: Request for Quotation (RFQ) — {req_code}: {item_name}\n\n"
            f"Dear Supplier Sales Team,\n\n"
            f"We invite your formal quotation in PKR for:\n"
            f"- Item: {item_name} ({req_code})\n"
            f"- Project: {project.project_name}\n"
            f"- Quantity: {qty_str}\n\n"
            f"Please include unit price in PKR, GST breakdown, stock availability, and delivery timeline.\n\n"
            f"Regards,\n{user.full_name}"
        )
        actions.append({"label": "Copy RFQ Draft", "type": "copy", "text": draft})
        return {
            "mode": "local-tool-engine",
            "trace": trace,
            "message": f"Drafted RFQ for **{req_code}**:\n\n{draft}",
            "actions": actions,
        }

    # Default: Workspace audit summary
    trace.append({"step": "PLAN", "detail": "Auditing live workspace summary and pending requisitions"})
    trace.append({"step": "TOOL CALL", "detail": "get_workspace_summary()"})
    summary = _adk_tool_get_workspace_summary(project.project_id, user.organization_id)
    trace.append({"step": "OBSERVATION", "detail": f"Found {len(summary['pending_requisitions'])} pending requisition(s) ({summary['total_pending_pkr']})"})

    for pr in summary["pending_requisitions"]:
        actions.append({"label": f"Approve {pr['code']}", "type": "approve", "id": pr["code"]})
    actions.append({"label": "Run 5-Agent Pipeline", "type": "prompt", "text": "Run full 5-agent procurement workflow"})

    pending_lines = [
        f"• **{pr['code']}** — {pr['title']} ({pr['estimated_total']})"
        for pr in summary["pending_requisitions"]
    ]
    return {
        "mode": "local-tool-engine",
        "trace": trace,
        "message": (
            f"**Workspace Audit Summary**\n"
            f"Projects: {summary['projects']} · Teams: {summary['teams']} · Requirements: {summary['requirements']} · Suppliers: {summary['suppliers']}\n"
            f"**Pending Requisitions ({summary['total_pending_pkr']}):**\n"
            + ("\n".join(pending_lines) if pending_lines else "No pending requisitions.")
        ),
        "actions": actions,
    }

"""Comprehensive automated tests for RoboReq Backend, Database Persistence, 5-Agent ADK Workflow, and E2E Sumo Robot Scenario."""

import io
import os
from pathlib import Path
import sys

import openpyxl
import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app import create_app  # noqa: E402
from database import get_engine, get_session  # noqa: E402
from models.entities import AgentLog, Requirement, User  # noqa: E402


@pytest.fixture()
def test_env(tmp_path):
    db_file = tmp_path / "roboreq_test.sqlite"
    db_url = f"sqlite:///{db_file}"
    os.environ["ENABLE_LIVE_WEB_SEARCH"] = "0"
    app = create_app(database_url=db_url, seed_demo=True)
    app.config["TESTING"] = True
    return app, db_url, app.test_client()


def _login(client, email="admin@roboreq.pk", password="password123"):
    res = client.post("/api/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.get_json()
    return res.get_json()


def test_health_and_seeded_auth(test_env):
    _, _, client = test_env
    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.get_json()["database"] == "connected"

    login_data = _login(client, "admin@roboreq.pk", "password123")
    token = login_data["token"]
    assert login_data["user"]["role"] == "admin"

    # Password must be hashed in DB, never stored plaintext
    db = get_session()
    try:
        user = db.query(User).filter(User.email == "admin@roboreq.pk").first()
        assert user.password_hash != "password123"
        assert ":" in user.password_hash
    finally:
        db.close()

    me = client.get("/api/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert me.get_json()["user"]["email"] == "admin@roboreq.pk"

    # Invalid password rejected
    bad = client.post("/api/login", json={"email": "admin@roboreq.pk", "password": "wrong"})
    assert bad.status_code == 401


def test_registration_validation_and_role_permissions(test_env):
    _, _, client = test_env
    # Missing/short password
    r_bad = client.post("/api/register", json={"name": "Test", "email": "x@org.pk", "password": "123"})
    assert r_bad.status_code == 400

    # Register member in a new organization (tests org isolation too)
    r_mem = client.post(
        "/api/register",
        json={
            "name": "Sara Ali",
            "email": "sara@otherorg.pk",
            "password": "password123",
            "role": "Member",
            "org": "External Robotics Club",
        },
    )
    assert r_mem.status_code == 201
    mem_token = r_mem.get_json()["token"]

    # Member in External Robotics Club cannot see RoboReq Workspace projects
    proj_res = client.get("/api/projects", headers={"Authorization": f"Bearer {mem_token}"})
    assert proj_res.status_code == 200
    assert proj_res.get_json()["projects"] == []

    # Member cannot approve requisitions (RBAC 403)
    ap_res = client.post(
        "/api/requisitions/approve",
        headers={"Authorization": f"Bearer {mem_token}"},
        json={"requisition_id": "RQN-001", "decision": "approve"},
    )
    assert ap_res.status_code == 403


def test_database_persistence_across_restart(tmp_path):
    db_file = tmp_path / "persist_test.sqlite"
    db_url = f"sqlite:///{db_file}"

    app1 = create_app(database_url=db_url, seed_demo=True)
    client1 = app1.test_client()
    token = _login(client1)["token"]

    res = client1.post(
        "/api/projects",
        headers={"Authorization": f"Bearer {token}"},
        json={"project_name": "Persistence Verification Project", "project_type": "Lab"},
    )
    assert res.status_code == 201
    created_id = res.get_json()["project"]["project_id"]

    # Simulate backend restart by disposing engine and recreating Flask app
    get_engine(db_url).dispose()
    app2 = create_app(database_url=db_url, seed_demo=False)
    client2 = app2.test_client()
    token2 = _login(client2)["token"]

    list_res = client2.get("/api/projects", headers={"Authorization": f"Bearer {token2}"})
    names = [p["project_name"] for p in list_res.get_json()["projects"]]
    assert "Persistence Verification Project" in names
    assert any(p["project_id"] == created_id for p in list_res.get_json()["projects"])


def test_sumo_robot_e2e_workflow_pdf_excel_and_approval(test_env, monkeypatch):
    _, _, client = test_env
    token = _login(client, "admin@roboreq.pk", "password123")["token"]
    headers = {"Authorization": f"Bearer {token}"}

    # 1. Create a fresh Sumo Robot project and 3 teams (Team A, Team B, Team C)
    p_res = client.post(
        "/api/projects",
        headers=headers,
        json={"project_name": "Inter-School Sumo Robot E2E", "project_type": "Robotics", "status": "active"},
    )
    assert p_res.status_code == 201
    pid = p_res.get_json()["project"]["project_id"]

    teams = {}
    for tname in ("Team A", "Team B", "Team C"):
        tr = client.post("/api/teams", headers=headers, json={"project_id": pid, "team_name": tname})
        assert tr.status_code == 201
        teams[tname] = tr.get_json()["team"]["team_id"]

    # 2. Submit Sumo Robot component requirements per roadmap table:
    # DC gear motors: 2 + 4 + 2 = 8 | Motor drivers: 1 + 1 + 2 = 4 | Arduino: 1 + 0 + 1 = 2 | Batteries: 2 + 2 + 2 = 6
    submissions = [
        (teams["Team A"], "12V 300RPM DC Gear Motor", 2, {"voltage": "12V", "rpm": "300 RPM"}),
        (teams["Team B"], "12V 300RPM DC Gear Motor", 4, {"voltage": "12V", "rpm": "300 RPM"}),
        (teams["Team C"], "12V 300RPM DC Gear Motor", 2, {"voltage": "12V", "rpm": "300 RPM"}),
        (teams["Team A"], "BTS7960 43A Motor Driver", 1, {"voltage": "12V", "current": "43A"}),
        (teams["Team B"], "BTS7960 43A Motor Driver", 1, {"voltage": "12V", "current": "43A"}),
        (teams["Team C"], "BTS7960 43A Motor Driver", 2, {"voltage": "12V", "current": "43A"}),
        (teams["Team A"], "Arduino Uno R3 Board", 1, {"voltage": "5V"}),
        (teams["Team C"], "Arduino Uno R3 Board", 1, {"voltage": "5V"}),
        (teams["Team A"], "11.1V 2200mAh LiPo Battery", 2, {"voltage": "11.1V", "capacity": "2200mAh"}),
        (teams["Team B"], "11.1V 2200mAh LiPo Battery", 2, {"voltage": "11.1V", "capacity": "2200mAh"}),
        (teams["Team C"], "11.1V 2200mAh LiPo Battery", 2, {"voltage": "11.1V", "capacity": "2200mAh"}),
        # Incompatible variant that MUST NOT be merged into the 12V 300RPM group
        (teams["Team C"], "24V 100RPM DC Gear Motor", 1, {"voltage": "24V", "rpm": "100 RPM"}),
        # Underspecified motor to test Agent 1 missing-spec clarification detection
        (teams["Team A"], "DC Motor", 1, {}),
    ]
    created_req_ids = []
    for tid, name, qty, specs in submissions:
        rr = client.post(
            "/api/requirements",
            headers=headers,
            json={"team_id": tid, "item_name": name, "quantity": qty, "unit": "units", "specifications": specs},
        )
        assert rr.status_code == 201
        created_req_ids.append(rr.get_json()["requirement"]["requirement_id"])

    # 3. Agent 1 — Requirement Analysis (verify clarification flag without inventing specs)
    an_res = client.post("/api/agents/analyze", headers=headers, json={"project_id": pid, "requirement_ids": created_req_ids})
    assert an_res.status_code == 200
    an_data = an_res.get_json()
    assert an_data["analyzed_count"] == len(submissions)
    underspec = next(r for r in an_data["results"] if r["analysis"]["product_name"] == "DC Motor")
    assert underspec["analysis"]["clarification_needed"] is True
    assert "voltage" in underspec["analysis"]["missing_information"]
    assert underspec["analysis"]["specifications"] == {}  # Never invented specs!

    # 4. Agent 2 — Supplier Research (monkeypatch live HTTP search to avoid flaky external network in unit test)
    import agents.research_agent as ra

    monkeypatch.setattr(
        ra,
        "search_pakistani_suppliers",
        lambda query, limit_per_store=2: {
            "query": query,
            "retrieved_at": "2026-12-04T17:00:00+00:00",
            "live_search_enabled": True,
            "results": [
                {
                    "supplier_name": "HallRoad.org",
                    "supplier_website": "https://hallroad.org",
                    "product_name": f"{query} — HallRoad Listing",
                    "product_url": "https://hallroad.org/product/test",
                    "source_url": "https://hallroad.org/product/test",
                    "unit_price": 2500.0 if "motor" in query.lower() else 1500.0,
                    "currency": "PKR",
                    "availability_status": "in_stock",
                    "retrieved_at": "2026-12-04T17:00:00+00:00",
                    "verification_status": "published_unverified",
                    "notes": "Published supplier listing",
                }
            ],
        },
    )
    rs_res = client.post("/api/agents/research", headers=headers, json={"project_id": pid, "requirement_ids": created_req_ids[:1]})
    assert rs_res.status_code == 200
    assert len(rs_res.get_json()["saved_quotations"]) == 1
    assert rs_res.get_json()["saved_quotations"][0]["source_url"] == "https://hallroad.org/product/test"

    # 5. Agent 3 — Product Comparison
    cmp_res = client.post("/api/agents/compare", headers=headers, json={"project_id": pid, "requirement_id": created_req_ids[0]})
    assert cmp_res.status_code == 200
    assert cmp_res.get_json()["lowest_price"] > 0

    # 6. Agent 4 — Consolidation (verify 8 motors, 4 drivers, 2 arduinos, 6 batteries + 24V kept separate!)
    con_res = client.post("/api/agents/consolidate", headers=headers, json={"project_id": pid})
    assert con_res.status_code == 200
    groups = con_res.get_json()["consolidated_groups"]

    by_name = {g["normalized_item"]: g for g in groups}
    assert by_name["12V 300RPM DC Gear Motor"]["combined_quantity"] == 8.0
    assert len(by_name["12V 300RPM DC Gear Motor"]["team_breakdown"]) == 3
    assert by_name["BTS7960 43A Motor Driver"]["combined_quantity"] == 4.0
    assert by_name["Arduino Uno R3 Board"]["combined_quantity"] == 2.0
    assert by_name["11.1V 2200mAh LiPo Battery"]["combined_quantity"] == 6.0
    assert by_name["24V 100RPM DC Gear Motor"]["combined_quantity"] == 1.0  # Incompatible variant NOT merged!

    # Original requirements remain intact in DB
    db = get_session()
    try:
        orig_count = db.query(Requirement).filter(Requirement.requirement_id.in_(created_req_ids)).count()
        assert orig_count == len(submissions)
    finally:
        db.close()

    # 7. Agent 5 — Generate Requisition + PDF + Excel
    gen_res = client.post("/api/requisitions/generate", headers=headers, json={"project_id": pid})
    assert gen_res.status_code == 201
    reqn = gen_res.get_json()["requisition"]
    assert reqn["status"] == "pending_approval"
    expected_total = sum(i["line_total"] for i in reqn["items"])
    assert abs(reqn["estimated_total"] - expected_total) < 0.01

    pdf_res = client.get(f"/api/requisitions/{reqn['code']}/pdf", headers=headers)
    assert pdf_res.status_code == 200
    assert pdf_res.data.startswith(b"%PDF-")

    xlsx_res = client.get(f"/api/requisitions/{reqn['code']}/excel", headers=headers)
    assert xlsx_res.status_code == 200
    wb = openpyxl.load_workbook(io.BytesIO(xlsx_res.data))
    assert "Requisition Summary" in wb.sheetnames

    # 8. Human Administrator Approval + Audit Log Verification
    app_res = client.post(
        "/api/requisitions/approve",
        headers=headers,
        json={"requisition_id": reqn["code"], "decision": "approve", "notes": "Approved for competition"},
    )
    assert app_res.status_code == 200
    approved = app_res.get_json()["requisition"]
    assert approved["status"] == "approved"
    assert approved["approver_name"] == "Workspace Admin"
    assert approved["approved_at"] is not None

    db = get_session()
    try:
        log = db.query(AgentLog).filter(AgentLog.project_id == pid, AgentLog.action_type == "requisition_approved").first()
        assert log is not None
    finally:
        db.close()


def test_adk_agents_defined_and_chat_works(test_env):
    _, _, client = test_env
    from agents.adk_orchestrator import ADK_AVAILABLE, build_adk_agents

    assert ADK_AVAILABLE is True
    bundle = build_adk_agents(project_id=1, org_id=1, user_id=1)
    assert bundle is not None
    assert len(bundle["agents"]) == 5
    assert bundle["pipeline"].name == "RoboReqProcurementPipeline"

    token = _login(client)["token"]
    chat_res = client.post(
        "/api/agents/chat",
        headers={"Authorization": f"Bearer {token}"},
        json={"query": "Audit pending requisitions"},
    )
    assert chat_res.status_code == 200
    assert "trace" in chat_res.get_json()

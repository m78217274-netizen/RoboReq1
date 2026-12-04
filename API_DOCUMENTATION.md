# RoboReq — REST API Documentation

Base URL:
- Local development: `http://127.0.0.1:5000/api`
- Production (Cloud Run): `https://<your-service>.run.app/api`

Authentication: Protected endpoints require header `Authorization: Bearer <jwt_token>`.  
All request and response bodies use `Content-Type: application/json` (except PDF/Excel download endpoints).

---

## 1. Health & Authentication

### `GET /api/health`
- **Auth:** Public
- **Response `200`:** `{ "status": "healthy", "database": "connected", "ai_configured": true, "gemini_model": "gemini-2.5-flash", "timestamp": "..." }`
- **Errors:** `503` if database connectivity fails.

### `POST /api/register`
- **Auth:** Public
- **Body:** `{ "name": "Ayesha Khan", "email": "ayesha@org.pk", "password": "password123", "role": "Administrator", "org": "NUST Robotics" }`
- **Roles accepted:** `Administrator`, `Procurement Lead`, `Team Lead`, `Finance Reviewer`, `Member` (mapped to `admin`, `project_manager`, `team_lead`, `approver`, `member`).
- **Response `201`:** `{ "token": "<jwt>", "user": { ... } }`
- **Errors:** `400` validation error, `409` email already exists.

### `POST /api/login`
- **Auth:** Public
- **Body:** `{ "email": "admin@roboreq.pk", "password": "password123" }`
- **Response `200`:** `{ "token": "<jwt>", "user": { ... } }`
- **Errors:** `400` missing fields, `401` invalid credentials, `403` disabled user.

### `POST /api/logout`
- **Auth:** Bearer token
- **Response `200`:** `{ "message": "Signed out successfully" }`

### `GET /api/me`
- **Auth:** Bearer token
- **Response `200`:** `{ "user": { ... } }`

### `POST /api/auth/reset-password`
- **Auth:** Public (enabled only when `ALLOW_DIRECT_PASSWORD_RESET=true` for local/demo)
- **Body:** `{ "email": "...", "new_password": "..." }`
- **Response `200`:** `{ "message": "Password updated. You can sign in now." }`
- **Errors:** `403` disabled in production, `404` unknown email.

---

## 2. Organizations & Dashboard

### `GET /api/organizations`
- **Auth:** Bearer token
- **Response `200`:** `{ "organization": { "organization_id": 1, "name": "...", ... } }`

### `PUT /api/organizations/current`
- **Auth:** Bearer token (`admin` or `project_manager`)
- **Body:** `{ "name": "...", "organization_type": "...", "email": "...", "phone": "...", "address": "..." }`
- **Response `200`:** `{ "organization": { ... } }`

### `GET /api/dashboard`
- **Auth:** Bearer token
- **Response `200`:** `{ "kpis": { "projects_count", "teams_count", "requirements_count", "suppliers_count", "pending_requisitions_count", "total_requisition_value", "formatted_total_value" }, "chart_months": [...], "recent_requisitions": [...], "recent_activity": [...], "ai_ready": true }`

---

## 3. Projects, Teams & Requirements

### `GET /api/projects` | `POST /api/projects` | `PUT /api/projects/<id>` | `DELETE /api/projects/<id>`
- **Auth:** Bearer token (`DELETE` requires `admin` / `project_manager` / `team_lead` / `approver`)
- **`POST` Body:** `{ "project_name": "Sumo Robot Competition", "project_type": "Robotics", "status": "active", "end_date": "2026-12-22", "description": "..." }`
- **Response:** `200`/`201` `{ "project": { ... } }` or `{ "projects": [...] }`

### `GET /api/teams` | `POST /api/teams` | `DELETE /api/teams/<id>`
- **Auth:** Bearer token
- **`POST` Body:** `{ "project_id": 1, "team_name": "Team A", "description": "..." }`
- **Errors:** `409` duplicate team name within project or deleting team with existing requirements.

### `GET /api/requirements` | `POST /api/requirements` | `PUT /api/requirements/<id>` | `DELETE /api/requirements/<id>`
- **Auth:** Bearer token
- **`POST` Body:** `{ "team_id": 1, "item_name": "12V 300RPM DC Gear Motor", "quantity": 2, "unit": "units", "description": "...", "specifications": { "voltage": "12V", "rpm": "300 RPM" }, "reference_note": "..." }`
- **Response:** `201` `{ "requirement": { ... } }`

---

## 4. Suppliers, Products & Quotations

### `GET /api/suppliers` | `POST /api/suppliers` | `DELETE /api/suppliers/<id>`
- **Auth:** Bearer token
- **`POST` Body:** `{ "supplier_name": "HallRoad.org", "category": "Robotics", "email": "...", "phone": "...", "website": "https://hallroad.org" }`

### `GET /api/products`
- **Auth:** Bearer token

### `GET /api/quotations` | `POST /api/quotations` | `DELETE /api/quotations/<id>`
- **Auth:** Bearer token
- **`POST` Body:** `{ "supplier_name": "HallRoad.org", "requirement_id": 1, "unit_price": 2450, "currency": "PKR", "source_url": "https://...", "notes": "..." }`

### `GET /api/consolidations` & `GET /api/activity`
- **Auth:** Bearer token

---

## 5. Five Specialized AI Agents (`/api/agents/*`)

### `GET /api/agents/status`
- **Auth:** Bearer token
- **Response `200`:** ADK availability, Gemini configuration status, active model, and 5 agent descriptors.

### `POST /api/agents/analyze` (Agent 1)
- **Auth:** Bearer token
- **Body:** `{ "project_id": 1, "requirement_ids": [1, 2] }`
- **Response `200`:** `{ "agent": "Requirement Analysis Agent", "analyzed_count": 2, "results": [...] }`

### `POST /api/agents/research` (Agent 2)
- **Auth:** Bearer token
- **Body:** `{ "project_id": 1, "requirement_id": 1, "query": "optional search override" }`
- **Response `200`:** `{ "agent": "Supplier Research Agent", "research_results": [...], "saved_quotations": [...], "verification_notice": "..." }`

### `POST /api/agents/compare` (Agent 3)
- **Auth:** Bearer token
- **Body:** `{ "project_id": 1, "requirement_id": 1 }`
- **Response `200`:** `{ "agent": "Product Comparison Agent", "options": [...], "recommended": {...}, "potential_savings": 0, "tradeoff_summary": "..." }`

### `POST /api/agents/consolidate` (Agent 4)
- **Auth:** Bearer token
- **Body:** `{ "project_id": 1 }`
- **Response `200`:** `{ "agent": "Consolidation Agent", "consolidated_groups": [...], "warnings": [...], "estimated_total": ... }`

### `POST /api/agents/workflow` (Full 5-Agent Pipeline)
- **Auth:** Bearer token
- **Body:** `{ "project_id": 1, "use_live_adk": true }`

### `POST /api/agents/chat` (ADK Coordinator Chat)
- **Auth:** Bearer token
- **Body:** `{ "project_id": 1, "query": "Consolidate compatible team requirements" }`
- **Response `200`:** `{ "mode": "...", "trace": [...], "message": "...", "actions": [...] }`

---

## 6. Requisitions, Approval & Document Downloads

### `GET /api/requisitions` | `POST /api/requisitions`
- **Auth:** Bearer token

### `POST /api/requisitions/generate` (Agent 5)
- **Auth:** Bearer token
- **Body:** `{ "project_id": 1, "items": [...] }` (if `items` omitted, builds from latest project consolidations/requirements)
- **Response `201`:** `{ "requisition": { ... }, "pdf_url": "/api/requisitions/RQN-002/pdf", "excel_url": "/api/requisitions/RQN-002/excel" }`

### `POST /api/requisitions/approve`
- **Auth:** Bearer token (`admin`, `approver`, or `project_manager` ONLY — `member` receives `403`)
- **Body:** `{ "requisition_id": "RQN-001", "decision": "approve", "notes": "Approved for Sumo Robot teams" }`
- **Response `200`:** `{ "requisition": { ... } }`

### `GET /api/requisitions/<id>/pdf` & `GET /api/requisitions/<id>/excel`
- **Auth:** Bearer token
- **Response `200`:** Binary ReportLab PDF (`application/pdf`) or openpyxl Excel (`application/vnd.openxmlformats-officedocument.spreadsheetml.sheet`).

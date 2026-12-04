# RoboReq — AI-Powered Procurement & Requisition Management Platform

RoboReq centralizes organizational procurement by collecting team-wise component requirements, analyzing technical specifications, researching Pakistani suppliers, comparing options, consolidating compatible requests without losing team traceability, calculating budgets, and generating PDF/Excel requisitions for **human administrator approval**.

---

## Architecture Overview

| Layer | Technology | Location |
|---|---|---|
| Frontend | Existing HTML, CSS, JavaScript SPA | `frontend/` |
| Backend API | Python 3.12 + Flask REST API + SQLAlchemy | `backend/` |
| Database | MySQL 8.0+ (`schema.sql` + additive migration) | `database/` |
| AI Orchestration | Google Gemini + Google Agent Development Kit (ADK) | `backend/agents/` |
| Document Generation | ReportLab (PDF) + openpyxl (Excel) | `backend/services/document_service.py` |
| Mobile Packaging | Capacitor (Android reusing `frontend/`) | `capacitor.config.json` |
| Hosting | Netlify (Frontend) + Google Cloud Run (Backend) + Cloud SQL (MySQL) | `netlify.toml`, `backend/Dockerfile` |

---

## Five Specialized Google ADK Agents

1. **Agent 1 — Requirement Analysis Agent (`backend/agents/requirement_agent.py`)**: Extracts product names, quantities, technical specs, and intended use; flags missing specifications for clarification without inventing details.
2. **Agent 2 — Supplier Research Agent (`backend/agents/research_agent.py`)**: Queries live Pakistani electronics/robotics storefronts (`HallRoad.org`, `Digilog.pk`, `EVS Electro`, `Epro.pk`) and optional search providers, recording `source_url`, UTC retrieval timestamp, PKR pricing, and explicit verification status.
3. **Agent 3 — Product Comparison Agent (`backend/agents/comparison_agent.py`)**: Compares price, voltage, RPM, current, capacity, and availability; distinguishes technically compatible items from merely similar ones.
4. **Agent 4 — Consolidation Agent (`backend/agents/consolidation_agent.py`)**: Combines compatible team requests across teams while keeping original `requirements` intact and separating incompatible specs.
5. **Agent 5 — Requisition Agent (`backend/agents/requisition_agent.py`)**: Computes line totals and overall budget, prepares draft requisitions (`pending_approval`), and generates downloadable PDF and Excel files. **Never places automated purchases or payments.**

---

## Local Setup & Run Instructions

### 1. Database Setup (MySQL 8.0+)
```sql
mysql -u root -p < database/schema.sql
mysql -u root -p roboreq_db < database/migrations/001_incremental_enhancements.sql
```

### 2. Backend Setup
```bash
cd backend
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
# Edit .env with your MySQL credentials and optional GEMINI_API_KEY
python app.py
```
Backend runs at `http://127.0.0.1:5000` (health check: `http://127.0.0.1:5000/api/health`).

> **Offline / Quick Test Mode (without local MySQL):** Set `DB_ENGINE=sqlite` in `backend/.env` to run against a local SQLite file while keeping full SQLAlchemy schema parity.

### 3. Frontend Setup
Open `frontend/index.html` using VS Code **Live Server** (`http://127.0.0.1:5500`) or any static HTTP server:
```bash
npx serve frontend -l 5500
```
Sign in with **Demo Admin** (`admin@roboreq.pk` / `password123`) or **Procurement Lead** (`lead@roboreq.pk` / `password123`), or register a new account.

---

## Buildathon Demonstration Script (Sumo Robot Competition)

1. Sign in as **Demo Admin** (`admin@roboreq.pk`).
2. Open **Overview** to inspect live KPIs, 6-month procurement activity chart, and database audit feed.
3. Open **Projects** and **Teams** to view *School Sumo Robot Competition 2026* with *Team A*, *Team B*, and *Team C*.
4. Open **Requirements**:
   - View team-wise requirements (e.g., Team A: 2 motors, Team B: 4 motors, Team C: 2 motors).
   - Click **Analyze** on a requirement (Agent 1 extracts specs and detects missing info).
   - Click **Research** (Agent 2 searches Pakistani supplier catalogs with source URLs and timestamps).
   - Click **Consolidate Compatible** (Agent 4 combines compatible requests to 8 motors while preserving every team's original submission).
5. Open **Quotations** and click **AI Compare** (Agent 3 compares PKR quotations and flags unverified specs).
6. Open **Requisitions**, click **Generate Consolidated** (Agent 5), download the **PDF** and **Excel** files, and click **Approve** or **Reject** to record human administrator sign-off.
7. Open **AI Agent** to demonstrate Google ADK `Plan → Handoff → Tool Call → Observation` traces live.

---

## Deployment & Reference Guides

- **Frontend (Netlify):** [NETLIFY_DEPLOYMENT_GUIDE.md](NETLIFY_DEPLOYMENT_GUIDE.md)
- **Backend & MySQL (Google Cloud Run & Cloud SQL):** [CLOUD_RUN_AND_SQL_DEPLOYMENT_GUIDE.md](CLOUD_RUN_AND_SQL_DEPLOYMENT_GUIDE.md)
- **Android App (Capacitor):** [ANDROID_CAPACITOR_GUIDE.md](ANDROID_CAPACITOR_GUIDE.md)
- **API Reference:** [API_DOCUMENTATION.md](API_DOCUMENTATION.md)

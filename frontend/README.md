# RoboReq — Intelligent Procurement Agent (Buildathon '26 Edition)

## What's Included
- **Authentication Screen**: Sign In, Create Account (with role & organization), Password Reset, Show/Hide Password, and One-Click Demo Login (`admin@roboreq.pk` / `password123`).
- **Autonomous AI Procurement Agent**:
  - **Tool-Calling Engine**: Executes real tools (`get_workspace_summary`, `compare_quotations`, `create_requisition`, `approve_requisition`, `draft_rfq`) against live workspace data with a visible **Plan → Tool Call → Observation** execution trace.
  - **Google Gemini API Ready**: Enter a Gemini API key in **Settings** to run live `gemini-2.5-flash` function calling, or test immediately with the built-in local tool engine.
- **Mobile-Responsive UI**: Collapsible drawer navigation with backdrop, responsive grids/cards, scrollable tables, in-page Global Search (`Ctrl+K`), and `localStorage` persistence.

## Run Locally
1. Extract the ZIP and open `RoboReq_Final` in VS Code.
2. Open `index.html` with **Live Server** (or directly in a browser).
3. Click **Demo Admin** or create an account to enter the workspace.

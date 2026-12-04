# RoboReq — Netlify Frontend Deployment Guide

This beginner-friendly guide explains step by step how to deploy the **RoboReq** web frontend to **Netlify**, while hosting the **Flask REST API** separately on **Google Cloud Run** and the **MySQL database** on **Google Cloud SQL** (or another managed MySQL host).

> **Important Architecture Note:**  
> Netlify hosts **only the static frontend** (`frontend/index.html`, `style.css`, `app.js`, `runtime-config.js`). Netlify does **not** run your Python Flask backend or MySQL database.  
> Your Flask backend must be deployed separately to **Google Cloud Run**, and your MySQL database must be hosted separately on **Google Cloud SQL** (see [CLOUD_RUN_AND_SQL_DEPLOYMENT_GUIDE.md](CLOUD_RUN_AND_SQL_DEPLOYMENT_GUIDE.md)).

---

## 1. What Gets Deployed to Netlify

Only the contents of the `frontend/` folder are published to Netlify:
- `frontend/index.html` — Single-page application shell (Auth screen + Workspace UI)
- `frontend/style.css` — Complete stylesheet
- `frontend/app.js` — Application logic and Flask REST API integration
- `frontend/runtime-config.js` — Runtime API URL configuration (auto-generated at build time by `scripts/write-config.js`)

The `backend/`, `database/`, and `docs/` folders stay in your Git repository, while Netlify publishes only `frontend/`.

---

## 2. Which Folder Should Be Deployed

- **Publish directory:** `frontend`
- **Build configuration file:** `netlify.toml` (already included at the repository root!)

---

## 3. Connect Your GitHub Repository to Netlify

1. Push your `RoboReq` folder to a GitHub repository (making sure `.env` is **not** committed — `.gitignore` already excludes it).
2. Sign in to [https://app.netlify.com](https://app.netlify.com).
3. Click **Add new site** → **Import an existing project**.
4. Choose **Deploy with GitHub** and authorize Netlify to access your repository.
5. Select your `RoboReq` repository.

---

## 4. Choose the Correct Build Command

Because `RoboReq` uses plain HTML, CSS, and JavaScript (no React, Vite, or Next.js bundler), there is **no framework build step**. However, we use a tiny 15-line Node script (`scripts/write-config.js`) to inject your deployed Flask backend URL from a Netlify environment variable into `frontend/runtime-config.js` without hardcoding URLs in source code.

In Netlify's **Build settings**:
- **Base directory:** *(leave empty)*
- **Build command:** `node scripts/write-config.js`
- **Publish directory:** `frontend`

*(These are also pre-configured in `netlify.toml`, so Netlify picks them up automatically!)*

---

## 5. Choose the Correct Publish Directory

Set **Publish directory** to:
```text
frontend
```
Do **not** set it to `dist`, `build`, or `.` — those would either fail or expose backend files.

---

## 6. Configure Environment Variables on Netlify

1. Before or after creating the site, go to **Site configuration** → **Environment variables** → **Add a variable**.
2. Add:
   - **Key:** `ROBOREQ_API_URL`
   - **Value:** `https://<your-cloud-run-service-url>/api`  
     *(Example: `https://roboreq-api-123456-uc.a.run.app/api` — do **not** put a trailing slash after `/api`.)*
3. **Never** add `GEMINI_API_KEY`, `MYSQL_PASSWORD`, or `JWT_SECRET_KEY` to Netlify environment variables! Those secrets belong **only** on the Google Cloud Run backend.

---

## 7. How Frontend/Backend Communication Works

1. During Netlify deployment, `node scripts/write-config.js` reads `process.env.ROBOREQ_API_URL` and writes:
   ```js
   window.ROBOREQ_CONFIG = {
     API_BASE_URL: "https://roboreq-api-123456-uc.a.run.app/api"
   };
   ```
   into `frontend/runtime-config.js`.
2. `frontend/index.html` loads `runtime-config.js` before `app.js`.
3. Every `fetch()` request in `app.js` calls `getApiBaseUrl()`, attaching the user's `Authorization: Bearer <jwt>` header.
4. For testing or switching backends without redeploying, signed-in users can also temporarily override the API URL under **Settings → Backend API Base URL**.

---

## 8. Configure CORS on the Flask Backend

Browsers block cross-origin requests from `https://your-site.netlify.app` to `https://your-backend.run.app` unless Flask explicitly allows your Netlify origin.

1. Copy your live Netlify site URL (e.g., `https://roboreq-pk.netlify.app`).
2. Update the `CORS_ORIGINS` environment variable on your **Google Cloud Run** backend service:
   ```text
   CORS_ORIGINS=https://roboreq-pk.netlify.app,http://localhost:5500,http://127.0.0.1:5500,capacitor://localhost,http://localhost
   ```
   *(Do **not** include a trailing `/` on the Netlify origin URL!)*
3. Redeploy or update the Cloud Run revision so the new `CORS_ORIGINS` takes effect.

---

## 9. Handling Frontend Routing and Page Refreshes

RoboReq is a client-side Single-Page Application (SPA) driven by `frontend/index.html` and `app.js`.  
`netlify.toml` already includes a catch-all redirect rule:
```toml
[[redirects]]
  from = "/*"
  to = "/index.html"
  status = 200
```
This ensures refreshing any URL path returns `index.html` cleanly with HTTP `200` instead of a Netlify `404 Not Found` page.

---

## 10. Deploy and Verify the Live Site

1. Click **Deploy site** (or **Trigger deploy** → **Clear cache and deploy site** after setting `ROBOREQ_API_URL`).
2. Open your Netlify URL (e.g. `https://roboreq-pk.netlify.app`).
3. Open Browser DevTools (`F12`) → **Network** and **Console** tabs:
   - Verify `runtime-config.js` loads with HTTP `200` and contains your Cloud Run `/api` URL.
   - Click **Demo Admin** (or sign in with `admin@roboreq.pk` / `password123`) and verify `POST /api/login` returns HTTP `200`.
   - Verify the Overview KPIs, Projects, Teams, Requirements, Suppliers, Quotations, Requisitions, PDF/Excel download, and AI Agent Workspace all work with zero console or CORS errors.

---

## 11. Troubleshooting Common Deployment Errors

| Symptom | Likely Cause | Fix |
|---|---|---|
| `Cannot reach RoboReq API (http://127.0.0.1:5000/api)` | `ROBOREQ_API_URL` was not set before deploy | Add `ROBOREQ_API_URL` in Netlify Environment Variables, then **Clear cache and deploy site**. |
| `CORS policy: No 'Access-Control-Allow-Origin' header` | Netlify domain missing from Cloud Run `CORS_ORIGINS` | Add exact `https://your-site.netlify.app` (no trailing slash) to Cloud Run `CORS_ORIGINS`. |
| `404 Page Not Found` on refresh | `publish` directory wrong or `netlify.toml` ignored | Ensure `publish = "frontend"` and `netlify.toml` is at repo root. |
| `401 Invalid or expired authentication token` | `JWT_SECRET_KEY` differs across Cloud Run instances or expired | Set a fixed `JWT_SECRET_KEY` in Cloud Run Secret Manager / env vars, then sign out and sign in again. |
| PDF/Excel download fails | Backend unreachable or missing auth header | Check Network tab for `/api/requisitions/RQN-.../pdf` status code and Cloud Run logs. |

---

## 12. Updating the Deployed Frontend After Code Changes

1. Edit files locally in `RoboReq/frontend/`.
2. Test locally against your Flask server.
3. Commit and push to your connected GitHub branch:
   ```bash
   git add frontend/
   git commit -m "Update RoboReq frontend"
   git push origin main
   ```
4. Netlify automatically detects the push, runs `node scripts/write-config.js`, and publishes the updated `frontend/` directory within ~30 seconds.

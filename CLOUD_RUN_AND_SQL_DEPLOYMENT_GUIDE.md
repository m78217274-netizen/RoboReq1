# RoboReq — Google Cloud Run & Cloud SQL Deployment Guide

This guide covers deploying the **Flask REST API** to **Google Cloud Run**, hosting **MySQL 8.0** on **Google Cloud SQL**, and configuring **Google Gemini / Vertex AI** and **Google Secret Manager**.

---

## 1. Cost & Competition Credits Notice

Before provisioning resources, review potential charges against your Buildathon credits:
- **Google Cloud SQL (`db-f1-micro` / Enterprise edition):** Cloud SQL instances bill continuously per hour while running (even when idle). Stop the instance when not testing/demoing to conserve credits.
- **Google Cloud Run:** Serverless, scales to zero when idle (generous free tier; minimal cost for Buildathon traffic).
- **Artifact Registry / Cloud Build:** Small storage/build charges if many large container images are kept; clean up old images periodically.
- **Google Gemini API vs Vertex AI:**
  - Using `GEMINI_API_KEY` (Google AI Studio free/pay-as-you-go tier) works immediately on Cloud Run without Vertex AI billing surprises.
  - Using Vertex AI (`GOOGLE_GENAI_USE_VERTEXAI=true`) bills your GCP project / competition credits per token. Confirm your Buildathon credit coverage before enabling high-volume Vertex AI usage.

---

## 2. Prerequisites

1. Install Google Cloud CLI (`gcloud`) and authenticate:
   ```bash
   gcloud auth login
   gcloud config set project YOUR_GCP_PROJECT_ID
   ```
2. Enable required Google Cloud APIs:
   ```bash
   gcloud services enable \
     run.googleapis.com \
     sqladmin.googleapis.com \
     cloudbuild.googleapis.com \
     secretmanager.googleapis.com \
     aiplatform.googleapis.com
   ```

---

## 3. Provision Google Cloud SQL (MySQL 8.0)

1. Create a MySQL 8.0 instance (do **not** expose `0.0.0.0/0` publicly):
   ```bash
   gcloud sql instances create roboreq-mysql \
     --database-version=MYSQL_8_0 \
     --tier=db-f1-micro \
     --region=us-central1 \
     --storage-type=SSD \
     --storage-size=10GB
   ```
2. Create the database and dedicated application user:
   ```bash
   gcloud sql databases create roboreq_db --instance=roboreq-mysql
   gcloud sql users create roboreq_user \
     --instance=roboreq-mysql \
     --password="STRONG_DB_PASSWORD"
   ```
3. Import the supplied schema and incremental migration using Cloud SQL Auth Proxy (recommended secure method — no public IP opening required):
   ```bash
   # In Terminal 1: start Cloud SQL Auth Proxy
   cloud-sql-proxy YOUR_GCP_PROJECT_ID:us-central1:roboreq-mysql --port=3307

   # In Terminal 2: import schema and migration
   mysql -h 127.0.0.1 -P 3307 -u roboreq_user -p < database/schema.sql
   mysql -h 127.0.0.1 -P 3307 -u roboreq_user -p roboreq_db < database/migrations/001_incremental_enhancements.sql
   ```
4. **Backups:** Enable automated daily backups on Cloud SQL:
   ```bash
   gcloud sql instances patch roboreq-mysql --backup-start-time=02:00
   ```

---

## 4. Store Secrets in Google Secret Manager

Never pass database passwords, JWT secrets, or Gemini API keys directly in source code or GitHub.

```bash
echo -n "YOUR_STRONG_JWT_SECRET" | gcloud secrets create roboreq-jwt-secret --data-file=-
echo -n "STRONG_DB_PASSWORD" | gcloud secrets create roboreq-db-password --data-file=-
echo -n "YOUR_GEMINI_API_KEY" | gcloud secrets create roboreq-gemini-key --data-file=-
```

Grant your Cloud Run service account access to read secrets and connect to Cloud SQL (`roles/cloudsql.client`, `roles/secretmanager.secretAccessor`, and `roles/aiplatform.user` if using Vertex AI).

---

## 5. Deploy Flask Backend to Google Cloud Run

From inside the `RoboReq/backend` directory:

```bash
gcloud run deploy roboreq-api \
  --source . \
  --region us-central1 \
  --platform managed \
  --allow-unauthenticated \
  --add-cloudsql-instances YOUR_GCP_PROJECT_ID:us-central1:roboreq-mysql \
  --set-env-vars "FLASK_ENV=production,FLASK_DEBUG=0,DB_ENGINE=mysql,MYSQL_DATABASE=roboreq_db,MYSQL_USER=roboreq_user,CLOUD_SQL_CONNECTION_NAME=YOUR_GCP_PROJECT_ID:us-central1:roboreq-mysql,GEMINI_MODEL=gemini-2.5-flash,GOOGLE_GENAI_USE_VERTEXAI=false,ALLOW_DIRECT_PASSWORD_RESET=false,AUTO_SEED_DEMO=true,CORS_ORIGINS=https://YOUR-NETLIFY-SITE.netlify.app" \
  --set-secrets "JWT_SECRET_KEY=roboreq-jwt-secret:latest,SECRET_KEY=roboreq-jwt-secret:latest,MYSQL_PASSWORD=roboreq-db-password:latest,GEMINI_API_KEY=roboreq-gemini-key:latest"
```

### Using Vertex AI Instead of `GEMINI_API_KEY`
If using GCP Buildathon credits via Vertex AI:
1. Ensure `aiplatform.googleapis.com` is enabled and the Cloud Run service account has `roles/aiplatform.user`.
2. Set `GOOGLE_GENAI_USE_VERTEXAI=true`, `GOOGLE_CLOUD_PROJECT=YOUR_GCP_PROJECT_ID`, and `GOOGLE_CLOUD_LOCATION=us-central1` in `--set-env-vars`.

---

## 6. Verify Production Deployment

1. Note the Cloud Run URL output (e.g. `https://roboreq-api-xxxxxx-uc.a.run.app`).
2. Test the health endpoint:
   ```bash
   curl https://roboreq-api-xxxxxx-uc.a.run.app/api/health
   ```
   Expected JSON:
   ```json
   {
     "status": "healthy",
     "database": "connected",
     "ai_configured": true,
     "gemini_model": "gemini-2.5-flash"
   }
   ```
3. Set `ROBOREQ_API_URL=https://roboreq-api-xxxxxx-uc.a.run.app/api` in Netlify and redeploy the frontend.

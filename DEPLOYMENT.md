# Deployment plan

This plan targets a free, public take-home demo. It does not provision resources or change the application.

## Recommended services

- **Render Static Site** for the existing Vite build (`frontend/`).
- **Render Free Web Service** for FastAPI (`app.main:app`).
- **Neon Free Postgres** for persistent application data, including handled-product acknowledgments.

This keeps the current Python, FastAPI, Pandas, SQLAlchemy, PostgreSQL and React stack. Render's free Postgres is not suitable for persistent acknowledgments because free databases expire after 30 days. Neon documents 1 GB storage and 100 compute-hours per free project; stay within its current limits. Render's free API service sleeps after 15 minutes idle and may take about a minute to wake. Render also reserves the right to suspend unusually high service-initiated external traffic, so monitor the API's Neon database traffic. Treat this as a demo setup, not production-grade availability or backup service.

## Service configuration

### FastAPI service

- Repository root: project directory containing `requirements.txt` and `app/`.
- Build command: `pip install -r requirements.txt`
- Start command: `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
- Set `DATABASE_URL` to the Neon PostgreSQL connection string, using the SQLAlchemy driver prefix `postgresql+psycopg://` and the provider's required SSL option. Keep this variable only in the backend service's secret environment settings.
- Set `CORS_ORIGINS` to the exact deployed Render static-site origin (no path or trailing slash). Keep the existing local origins only where local browser development is needed. Do not use `*`.
- Health check: `/health`.

### React static site

- Root directory: `frontend/`.
- Build command: `npm ci && npm run build`
- Publish directory: `dist`
- Set `VITE_API_URL` to the deployed FastAPI service's HTTPS origin. This is a public URL, not a secret. Vite reads it at build time, so rebuild after changing it.
- Once the static URL is assigned, put that exact origin into the backend's `CORS_ORIGINS` setting and redeploy the backend.

## Initial database setup

1. Create the Neon project and copy its connection string into a local environment variable or ignored `.env`; do not add it to source control.
2. From the project root, run the existing importer once against that database: `python -m app.ingest`.
3. The importer creates the tables and loads the seven supplied CSVs. It is repeatable, but production initialization should be a deliberate one-time run. Starting FastAPI creates missing tables idempotently; it does not reimport CSVs.
4. Confirm the import counts and `/health`, then deploy/enable the frontend and verify mark/undo across a browser refresh. The acknowledgments persist in Neon, not in the web service filesystem.

## Credentials and limits

- `.env` and `frontend/.env.local` are ignored by Git. Keep real database URLs out of `.env.example`, frontend variables, logs, and commits. Only `DATABASE_URL` is secret; `VITE_API_URL` is compiled into the public frontend.
- Keep Neon credentials in the backend service only. Restrict CORS to the deployed frontend origin; CORS does not provide user authentication.
- The current API has no login or access control. A public deployment allows visitors to read recommendations and mark or undo handled products. Limit this deployment to the take-home demo; company use needs an authentication decision.
- Free tiers can sleep, impose usage limits, or change. Confirm current provider limits before deployment. No paid services are included in this plan.

## Steps that can be completed locally

- Document the reviewed business assumptions and deployment configuration.
- Build the frontend and run the backend tests without cloud resources.
- Prepare the exact service commands and environment-variable names above.

## Steps requiring account access

- Connect the repository to Render and Neon, create the free services, and copy the generated URLs/secrets into provider settings.
- Run the one-time importer against the hosted Neon database, then verify public URLs and the handled/undo workflow.

No hosted services have been created as part of preparing this plan.

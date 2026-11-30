# Nammu | Kestrel Bay Seafood Purchasing

Nammu is a small inventory purchasing dashboard for Kestrel Bay Seafood. It helps Dana, VP of Purchasing, answer two weekly questions: **what could run out before a replacement order arrives, and what inventory is excessive or nearing expiration?**

The dashboard ranks products that need attention, explains the quantities and dates behind each recommendation, and lets a buyer acknowledge and reopen an item. The fixed business reference date for this assignment is November 16, 2026.

## Features

- Dashboard summaries for stockout risk, safety-stock warnings, projected excess, aging inventory, overdue POs, and handled alerts.
- Searchable, filterable product list, including a Handled filter and an Undo action.
- Product details that show sellable stock by location, recent demand, seasonality, customer commitments, remaining PO quantities, expected arrivals, expiration dates, and data warnings.
- Mark as Handled and Undo, persisted in the database across browser refreshes.
- CSV import that normalizes item codes, statuses, dates, and supported case/pound quantities; exact duplicate PO lines are skipped and item aliases map to canonical items.
- REST API for the dashboard, recommendations, product details, and handled status.

## Stack and architecture

- **Frontend:** React, Vite, JavaScript, plain CSS.
- **Backend:** Python, FastAPI, Pandas, SQLAlchemy.
- **Database:** PostgreSQL for hosted use; SQLite for local development and tests.
- **Flow:** CSVs are imported into relational tables; the API calculates purchasing views from those tables; the browser calls the API with `fetch`.

The project keeps the calculation functions small and explicit in `app/purchasing.py`. It does not run a scheduled ETL or forecasting service. The project structure is:

```text
app/             API, database models, import, normalization, purchasing calculations
frontend/        React + Vite single-page application
tests/           normalization, import, and purchasing tests
data/            local source CSVs (not tracked in this public submission)
```

## Local setup

Use Python 3.10+ and Node.js with npm. The original assessment CSVs are intentionally excluded from this repository because they contain customer/vendor information. Place the authorized seven CSV exports in `data/` to import the source dataset and run the CSV-backed integration test.

### Backend

From the project root, in PowerShell:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
python -m app.ingest
uvicorn app.main:app --reload --port 8001
```

The example configuration uses local SQLite. For PostgreSQL, set `DATABASE_URL` in the ignored `.env` file to a SQLAlchemy URL such as `postgresql+psycopg://...`. Set `CORS_ORIGINS` to the frontend's origin. Check the API at [http://127.0.0.1:8001/health](http://127.0.0.1:8001/health) and its interactive docs at [http://127.0.0.1:8001/docs](http://127.0.0.1:8001/docs).

### Frontend

In a second terminal:

```powershell
cd frontend
npm ci
Copy-Item .env.example .env.local
npm run dev
```

`frontend/.env.local` is ignored by Git. Set `VITE_API_URL` there if the API is not at `http://127.0.0.1:8001`. Open the Vite URL printed in the terminal (normally [http://localhost:5173](http://localhost:5173)).

### Tests and production build

From the project root:

```powershell
python -m pytest tests -q -p no:cacheprovider
cd frontend
npm run build
```

The completed local suite reported **13 passed**. The import integration test reads the local assessment CSVs, so those files must be present locally to reproduce the full result. Frontend production build and manual API/frontend checks were also completed during development.

## Purchasing calculations

The formulas are described in [PURCHASING_LOGIC.md](PURCHASING_LOGIC.md). In brief:

- **Sellable on-hand:** use the latest available inventory snapshot, combine NB, PVD, and HCS, exclude `QA-HOLD` and `DAMAGED`, and exclude expired stock from available supply.
- **Historical demand:** use invoiced shipped quantities in the trailing 365 calendar dates; net credits and exclude zero-price samples, internal transfers, and the one-off cruise customer.
- **Seasonality:** compare each item's calendar-month sales rate with its overall daily rate, smooth with 30 baseline days, and cap the factor between 0.5 and 2.0.
- **Stockout projection:** simulate dated balances from the fixed business date using seasonal daily demand, dated customer commitments, and dated non-overdue open PO residuals. A future PO's expected date is treated as tentative; overdue POs are flagged and excluded from projected supply.
- **Lead time and buffer:** use the upper end of known supplier lead-time ranges, with 14 safety days for Vietnam/Chile and 7 days for Canada/others.
- **Projected excess:** compare stock plus receipts expected inside the target horizon, less booked commitments and forecast demand through lead time + safety stock + a 7-day review period.
- **Aging:** flag positive sellable lots expiring on or before May 16, 2027 (six calendar months after the business date). Expired lots are listed separately and excluded from available stock.

### Assumptions to validate with Dana

- Booked customer commitments are treated as **additional** forecast demand. This is conservative and may overestimate demand if those bookings are already represented by the historical-rate forecast.
- Received and closed POs are excluded even when their received quantity is below ordered quantity, following Dana's stated requirement that partially received POs remain open. The source export contains exceptions, so remaining supply could be omitted if a PO status is inaccurate.
- Validate both assumptions with Dana before production use. They are retained as documented business rules pending that review.

Other limits: seasonality is based on one year of history; inbound PO dates can be stale; unsupported unit conversions are omitted with warnings; Harbor pallet cost cannot be calculated from the supplied fields.

## Data cleaning and privacy

- Normalize item codes and statuses; retain source aliases and raw quantity/unit values for traceability.
- Consolidate duplicate item master codes under canonical items and skip exact duplicate PO natural keys; reject conflicting duplicate PO lines.
- Parse source dates before applying the fixed business date and snapshot rules.
- Convert pounds and cases only when the item master contains validated pack conversion data; flag unsupported conversions rather than guessing.
- Exclude fresh, discontinued, and `ZZ`-prefixed products from purchasing recommendations.
- Keep only customer codes/types needed for joins and demand exclusions; do not import tax IDs, credit limits, customer contact/location fields, vendor contact details, or salesperson names. Preserve only a `TRANSFER` marker from source customer names so transfer sales remain excludable.
- The source CSVs contain customer/vendor information and are excluded by `.gitignore`, along with the kickoff transcript and preserved assignment README. Do not publish those original assessment materials without authorization.

## AI assistance and manual review

ChatGPT and Codex were used transparently to help analyze the kickoff requirements and source data, implement and review code, draft tests and documentation, and prepare this submission. The developer reviewed the calculations, ran the automated tests, and manually checked API and browser behavior.

Manual frontend testing exposed a usability defect: marking SHR-1620 as handled removed it from the default list, but there was no Handled filter to retrieve it and Undo the action. That issue was fixed by adding the Handled filter/status and reopen flow, while preserving risk calculations and persisted acknowledgments. Dashboard labels now distinguish alerts that need attention from acknowledged alerts.

## Out of scope and next steps

This MVP does not generate purchase orders, provide recommended buy quantities, forecast with machine learning, support route planning or sales quoting, calculate Harbor storage charges, or provide user authentication. The free hosting plan in [DEPLOYMENT.md](DEPLOYMENT.md) is for a demo and not a production availability commitment.

Potential next steps:

1. Validate the two purchasing assumptions with Dana and resolve source PO status/quantity discrepancies.
2. Add authentication and role-appropriate access before exposing the app to company users.
3. Add schema migrations, production backups/restore practice, and a controlled recurring data refresh.
4. Improve seasonal estimates with more history and add an explicit review of PO ETA confidence.
5. Evaluate paid hosting only if the app moves beyond a demo and requires dependable availability and support.

## Original assessment prompt

The supplied assignment README is preserved as `README.assignment.md` for reference, but is ignored by Git. The transcript and original CSV exports are also kept local and ignored; they are assessment/customer materials, not part of the public submission.

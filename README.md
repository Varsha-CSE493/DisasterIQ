# DisasterIQ

**See the Disaster. Understand the Impact. Coordinate the Response.**

DisasterIQ is an agentic decision-support platform for post-disaster assessment. It fuses UAV video, satellite
imagery and GIS layers into georeferenced detections, damage assessments, explainable risk ranking and human-approved
deployment proposals — with the provenance and uncertainty of every number visible in the interface and in every export.

The bundled scenario (`FL-KER-2026-DEMO`) is a **procedurally generated exercise dataset**: synthetic satellite
before/after pair, synthetic UAV flight with exact camera poses, and control points derived from that geometry.
It is clearly labelled as simulated everywhere it appears. Nothing in this repository represents a real emergency.

---

## Stack

| Layer | Technology |
| --- | --- |
| API | FastAPI, SQLAlchemy 2, Pydantic 2, PyJWT (PBKDF2 passwords) |
| Data | SQLite (PostGIS-compatible schema: lat/lon columns + GeoJSON JSON columns) |
| Vision | OpenCV / NumPy pipeline; optional Ultralytics YOLO adapter |
| Docs & exports | ReportLab PDF, GeoJSON, CSV |
| Frontend | React 18, TypeScript, Vite 5, Tailwind CSS, Leaflet, Recharts |

---

## Quick start

Requirements: Python 3.11+, [Bun](https://bun.sh) (or Node 20 + npm) for the frontend.

### 1. Backend

```bash
cd backend
python -m venv .venv
# Windows: .venv\Scripts\python.exe -m pip install -r requirements.txt
# macOS/Linux: .venv/bin/python -m pip install -r requirements.txt
.venv/Scripts/python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8010
```

On first start the API creates the database, seeds the demo scenario and generates the synthetic imagery and flight
(about 10–20 s). Interactive API docs: <http://127.0.0.1:8010/docs>.

> **Port note:** the frontend dev proxy targets `http://127.0.0.1:8010` (set in `frontend/vite.config.ts`). Change both
> the `--port` above and the proxy target if you prefer another port — port 8000 is already taken on some machines.

### 2. Frontend

```bash
cd frontend
bun install
bun run dev        # http://127.0.0.1:5173
```

### Demo accounts

| Role | Email | Password | Can |
| --- | --- | --- | --- |
| Disaster Analyst | `analyst@disasteriq.demo` | `Analyst!2024` | ingest, run analysis, review detections & damage |
| Response Coordinator | `coordinator@disasteriq.demo` | `Coordinator!2024` | everything above + approve/reject deployments |
| Administrator | `admin@disasteriq.demo` | `Admin!2024` | full access + system settings |
| Read-only Evaluator | `evaluator@disasteriq.demo` | `Evaluator!2024` | view and export only |

Approval is intentionally a different role from analysis: the analyst who produced the evidence cannot approve the
deployment that uses it.

---

## The 11-step guided demo

Every step works with **no external API keys**.

1. **Sign in** as the Disaster Analyst and open **Overview** — KPIs, damage distribution, priority ranking, activity log.
2. **Data Intelligence** — inspect the seeded sources (synthetic satellite pair, synthetic UAV flight), their hashes,
   provenance, warnings and the processing job history.
3. **Live UAV Analysis** — select the flight, set confidence/stride, run detection. Watch the job progress, then compare
   the source and annotated video and open a detection to see its coordinates, method and uncertainty.
4. **Damage Assessment** — run change detection on the pre/post satellite pair; inspect flood overlay, class distribution
   and per-feature evidence; override one classification as an analyst.
5. **Geospatial Intelligence** — filter detections by class/confidence/source, inspect road status and accessibility, then
   compute a route between two coordinates and note the warnings.
6. **AI Agent Command Center** — run the agents. Inspect the workflow, each step's tool calls and evidence references,
   the coordinator's validation checks and any conflicts.
7. **Emergency Response Planner** — expand a risk zone to see weighted factor contributions; read a deployment proposal's
   reason and limitations.
8. **Approve** a proposal (sign in as the Response Coordinator — the analyst's button is disabled) and give a decision note.
9. **What-if simulation** — add surge teams and close a road segment; compare baseline and simulated ETA/served coverage.
10. **Reports & Exports** — download GeoJSON, CSV and PDF reports and the annotated MP4; read the evaluator guide panel.
11. **Model Evaluation & Settings** — check mean/median/max georeferencing error against the 10 m target, latency,
    detector status, RBAC matrix and the audit trail.

---

## Architecture

```
backend/app/
  core/         settings, RBAC permissions, redacting logger, runtime clock
  database/     SQLAlchemy models + session (13 tables)
  georef/       camera model, ray-terrain intersection, Monte-Carlo uncertainty, accuracy evaluation
  vision/       frame extraction, YOLO adapter, IoU tracker, annotated MP4 writer
  damage/       flood segmentation, severity classification, mask → GeoJSON
  geospatial/   clustering, road graph, Dijkstra excluding flooded/blocked edges, accessibility
  planning/     explainable risk model, capability-aware resource allocator
  agents/       6 specialists + coordinator (validation, conflicts, evidence enforcement)
  api/routes/   auth, scenarios, ingestion, jobs, analysis, geospatial, agents, planning, reports, evaluation, system
  reports/      GeoJSON / CSV / PDF generators
  demo/         synthetic scene, imagery, UAV flight, seed data
  workers/      ThreadPoolExecutor background job runner
frontend/src/
  pages/        12 sections, one per navigation item
  components/   design system, app shell, Leaflet map, Recharts wrappers
  lib/          typed API client + shared types
```

**Processing is asynchronous.** Vision, georeferencing and damage jobs are queued to a worker pool, expose progress, and
persist their parameters and result metadata so the UI can report duration and provenance.

**Every pixel is projected, not assumed.** A detection does not inherit the drone's coordinate. Pixel → camera ray →
rotation into NED using yaw/pitch/roll → iterative intersection with the terrain surface → WGS84 conversion using the
local meridian and prime-vertical radii. Uncertainty is a deterministic Monte-Carlo propagation of GNSS, altitude,
attitude and terrain error, reported per object in metres.

**Agents cannot invent facts.** Specialists may only cite stored evidence (detection IDs, geolocation rows, damage
assessments, road segments, facilities). The coordinator validates ranges, IDs and references, flags conflicting
conclusions, downgrades low-confidence zones to `uncertain`, and persists risks and recommendations. An optional Gemini
adapter may only add a narrative that cites validated evidence IDs; deterministic rules always run first.

---

## Configuration

Copy `backend/.env.example` to `backend/.env` and change what you need. Everything is optional; the platform degrades
with an explicit message rather than failing:

| Variable | Purpose |
| --- | --- |
| `SECRET_KEY` | JWT signing key — **must** be changed for any shared deployment |
| `DATABASE_URL` | SQLAlchemy URL (default SQLite file under `backend/data`) |
| `STORAGE_DIR` | Media directory (local filesystem; GCS adapter when `GCS_BUCKET` is set) |
| `CORS_ORIGINS` | Comma-separated browser origins |
| `GEMINI_API_KEY` / `GEMINI_MODEL` | Optional LLM narrative for the coordinator |
| `GOOGLE_MAPS_API_KEY` | Optional traffic-aware ETA (otherwise great-circle distance on the road graph) |
| `GCS_BUCKET` | Optional Google Cloud Storage media backend |
| `YOLO_MODEL_PATH` | Weights path; real detection requires the optional vision stack |

### Real object detection (optional)

```bash
backend/.venv/Scripts/python.exe -m pip install -r backend/requirements-vision.txt
```

Without this stack, jobs annotate the sample footage from the dataset's `reference_annotations` and the UI labels every
such detection **reference label**. The platform never presents a reference label as model output.

---

## Tests

```bash
cd backend
.venv/Scripts/python.exe -m pytest tests -q      # 57 tests
cd ../frontend && bun run build                 # typecheck + production bundle
```

Coverage includes the georeferencing math (identity, rotation, uncertainty, accuracy gate), flood/severity logic, risk
model bounds, road graph routing that refuses flooded edges, agent validation, and API authorization/export behaviour.

---

## Deployment

`backend/Dockerfile`, `deploy/nginx.conf` and `docker-compose.yml` build a two-container stack (API + nginx serving the
built frontend and proxying `/api` and `/static`).

```bash
docker compose up --build
```

Before exposing it anywhere: set `SECRET_KEY`, set `ENVIRONMENT=production`, restrict `CORS_ORIGINS`, put TLS in front of
nginx, and replace SQLite with Postgres. Deployment has **not** been performed as part of this build.

---

## Honest limitations

- Damage classes are **unsupervised optical change screens**, not a trained structural-damage classifier; SAR and LiDAR
  are not used. “Suspected” classes require field verification.
- Detection precision/recall are **not reported**: no labelled test set exists, so the metric is left empty instead of
  estimated.
- The georeferencing accuracy figure (mean 2.32 m, median 2.19 m, max 3.40 m over 7 control points in the demo) is
  measured against control points produced by the same synthetic scene geometry perturbed by simulated survey error. It
  demonstrates the estimator and the evaluation gate; it is not a field survey validation.
- The demo dataset is synthetic and labelled as such throughout the UI and exports.
- No real emergency service is contacted; every deployment stays a proposal until an authorised human approves it.

# DisasterIQ — Evaluator Guide

This guide is for someone judging the build. It states what the system does, how the hard parts are computed, what is
verifiably measured, and what is deliberately not claimed.

## 1. What problem it solves

Post-disaster responders receive satellite and drone imagery faster than they can interpret it, and the coordination
bottleneck is not detection — it is turning pixels into *located, prioritised, defensible* decisions. DisasterIQ takes
raw multimodal input through one auditable pipeline and ends with human-approved deployment proposals.

## 2. Why it is technically interesting

1. **Ground projection instead of drone position.** A detected object is projected onto the terrain with a calibrated
   pinhole camera model, not assigned the aircraft's own coordinates.
2. **Per-object uncertainty.** Every coordinate carries a metre-level uncertainty derived from GNSS, altitude, gimbal
   attitude and terrain error, so reviewers can see which detections are trustworthy.
3. **Evidence-bound agents.** Specialist agents may cite only stored records; the coordinator validates references,
   detects conflicts and downgrades unsupported conclusions.
4. **Accessibility is computed, not assumed.** Routing runs Dijkstra over a road graph with flooded/blocked edges removed,
   and zones without a passable route are reported as unreachable rather than "nearby".
5. **Nothing is fabricated to look better.** Missing ground truth produces an explicit gap. Missing model weights produce
   a labelled fallback. Both are visible in the UI.

## 3. Pipeline

Ingest → validate (type, size, hash) → probe metadata → frame extraction → detection + tracking → annotated video →
georeferencing → flood/damage screening → spatial clustering → agent coordination → explainable risk ranking →
resource allocation with routing → human approval → export.

Each stage is a stored record or a job with parameters, progress and duration, so the evaluation page can report real
timings rather than estimates.

## 4. Georeferencing mathematics

- Pixel `(u, v)` → normalised camera ray using `fx, fy, cx, cy`.
- Ray rotated camera → body → NED using yaw, pitch, roll (Z-Y-X intrinsic order).
- Ray intersected with the terrain surface; the intersection is iterated with the ground elevation at the candidate
  point until the AGL height converges.
- NED offset converted to WGS84 with the local meridian radius `M` and prime-vertical radius `N` at the scenario
  latitude, so small distances do not suffer from a spherical approximation.
- Uncertainty: deterministic Monte-Carlo over GNSS, altitude, attitude and elevation error, with a closed-form bound for
  near-horizontal rays (which are flagged rather than silently trusted).

Implementation: `backend/app/georef/engine.py`, exercised by `backend/tests/test_georeference.py`.

## 5. Accuracy evaluation and the 10 m target

Estimated coordinates are compared with independent control points. Reported metrics: count, mean, median, max, RMSE,
share within 10 m, and an explicit pass/fail against `TARGET_MEAN_ERROR_M = 10`.

Demo result (7 control points): **mean 2.32 m, median 2.19 m, max 3.40 m — target met.**

Basis: the control points are the synthetic scene's own ground geometry perturbed by simulated survey error. This
validates the estimator, the uncertainty propagation and the evaluation gate — it is **not** a field survey.

## 6. What is genuinely agentic

- Six specialists with distinct mandates: Vision, Damage, Geospatial, Accessibility, Risk, Response Planning.
- A coordinator that dispatches tasks, enforces structured output, validates ranges/IDs/references, records tool
  invocations, resolves conflicts and persists risks and recommendations.
- Explainable scoring: weighted contributions (people exposure, damage severity, flood exposure, access deficit,
  facility isolation, infrastructure loss) multiplied by a confidence factor; below 0.45 a zone is labelled `uncertain`
  instead of being ranked as urgent.
- Deterministic fallback by design: no API key needed, and an LLM can only add narrative citing validated evidence IDs.

## 7. Honest limitations

| Area | Status |
| --- | --- |
| Structural damage classification | Unsupervised optical change screening; no trained damage model, no SAR/LiDAR |
| Detection precision/recall | Not reported — no labelled test set; left empty on purpose |
| Real YOLO inference | Requires `backend/requirements-vision.txt`; otherwise reference labels, clearly badged |
| Google Earth Engine / Maps / GCS / Firebase | Adapters present, disabled without credentials, with explicit UI state |
| Deployment | Docker/nginx configuration included; not deployed in this build |
| Data | Demo dataset is synthetic and labelled as simulated in UI and exports |

## 8. Recommended walkthrough

Follow the 11 steps in `README.md`. The fastest path to the distinctive parts:

1. Live UAV Analysis → open a detection → note coordinates, method, uncertainty.
2. Geospatial Intelligence → route calculator → observe that flooded/blocked segments change the answer.
3. Agent Command Center → expand a step → check that findings cite evidence IDs and that validation checks are listed.
4. Response Planner → expand a risk zone → inspect factor contributions, then approve as the Coordinator.
5. Model Evaluation → accuracy versus the 10 m target, plus latency and detector status.
6. Reports & Exports → Geoprocessing-ready GeoJSON, CSV and PDF, each stating provenance and uncertainty.

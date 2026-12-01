"""Model evaluation: georeferencing accuracy, detection quality, latency."""

from __future__ import annotations

from collections import Counter
from statistics import mean, median

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_scenario
from app.database.models import (
    AgentRun,
    AgentStep,
    Detection,
    GeoLocation,
    GroundTruthPoint,
    ProcessingJob,
    Scenario,
    User,
)
from app.database.session import get_db
from app.georef.engine import evaluate_georef_accuracy
from app.vision.engine import model_info

router = APIRouter(prefix="/evaluation", tags=["evaluation"])


@router.get("")
def evaluation(
    scenario: Scenario = Depends(get_scenario),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    # ---- georeferencing accuracy vs independent control points
    gt_points = db.scalars(
        select(GroundTruthPoint).where(GroundTruthPoint.scenario_id == scenario.id)
    ).all()
    pairs = []
    detail = []
    for gt in gt_points:
        if not gt.detection_id:
            continue
        geo = db.scalar(select(GeoLocation).where(GeoLocation.detection_id == gt.detection_id))
        if not geo:
            continue
        pairs.append(((geo.lat, geo.lon), (gt.lat, gt.lon)))
        detail.append({
            "label": gt.label,
            "ground_truth": {"lat": gt.lat, "lon": gt.lon, "accuracy_m": gt.accuracy_m},
            "estimate": {"lat": geo.lat, "lon": geo.lon, "uncertainty_m": geo.uncertainty_m},
            "method": gt.source,
        })
    accuracy = evaluate_georef_accuracy(pairs)
    accuracy["points"] = detail
    accuracy["validation_basis"] = (
        "Computed against independent control points in the scenario's ground-truth layer. "
        + ("These control points belong to a simulated exercise dataset." if scenario.is_demo else
           "Control points were supplied with the imported dataset.")
    )
    if gt_points:
        accuracy["control_point_sources"] = sorted({g.source for g in gt_points})

    # ---- detection quality
    detections = db.scalars(select(Detection).where(Detection.scenario_id == scenario.id)).all()
    confs = [d.confidence for d in detections]
    sources = Counter(d.detection_source for d in detections)
    classes = Counter(d.class_name for d in detections)
    geos = db.scalars(select(GeoLocation).join(Detection).where(Detection.scenario_id == scenario.id)).all()
    uncertainties = [g.uncertainty_m for g in geos]

    detection_metrics = {
        "total": len(detections),
        "by_class": dict(classes),
        "detection_sources": dict(sources),
        "confidence": {
            "mean": round(mean(confs), 3) if confs else None,
            "median": round(median(confs), 3) if confs else None,
            "min": round(min(confs), 3) if confs else None,
            "max": round(max(confs), 3) if confs else None,
            "buckets": _buckets(confs),
        },
        "georeferenced": len(geos),
        "georef_coverage": round(len(geos) / len(detections), 3) if detections else None,
        "uncertainty_m": {
            "mean": round(mean(uncertainties), 2) if uncertainties else None,
            "median": round(median(uncertainties), 2) if uncertainties else None,
            "max": round(max(uncertainties), 2) if uncertainties else None,
        },
        "precision_recall": {
            "available": False,
            "reason": (
                "No labelled detection test set is attached to this scenario. Precision and recall are "
                "only reported when annotated ground truth exists; they are not estimated here."
            ),
        },
        "model": model_info().to_dict(),
    }

    # ---- processing latency
    jobs = db.scalars(select(ProcessingJob).where(ProcessingJob.scenario_id == scenario.id)).all()
    latency = {}
    for kind in ("vision", "georef", "damage"):
        durations = [j.duration_ms for j in jobs if j.kind == kind and j.duration_ms]
        latency[kind] = {
            "runs": len(durations),
            "mean_ms": round(mean(durations), 1) if durations else None,
            "median_ms": round(median(durations), 1) if durations else None,
            "max_ms": round(max(durations), 1) if durations else None,
        }

    runs = db.scalars(select(AgentRun).where(AgentRun.scenario_id == scenario.id)).all()
    agent_durations = [r.duration_ms for r in runs if r.duration_ms]
    steps = db.scalars(
        select(AgentStep).join(AgentRun).where(AgentRun.scenario_id == scenario.id)
    ).all()
    per_agent: dict[str, list[float]] = {}
    for s in steps:
        if s.duration_ms:
            per_agent.setdefault(s.agent_name, []).append(s.duration_ms)

    return {
        "scenario": {"id": scenario.id, "name": scenario.name, "is_demo": scenario.is_demo},
        "georeferencing": accuracy,
        "detection": detection_metrics,
        "latency": {
            "processing": latency,
            "agents": {
                "runs": len(agent_durations),
                "mean_ms": round(mean(agent_durations), 1) if agent_durations else None,
                "per_agent_mean_ms": {
                    name: round(mean(values), 1) for name, values in per_agent.items()
                },
            },
        },
        "reliability": {
            "jobs_total": len(jobs),
            "jobs_failed": sum(1 for j in jobs if j.status == "failed"),
            "success_rate": round(
                1 - sum(1 for j in jobs if j.status == "failed") / len(jobs), 3
            ) if jobs else None,
        },
        "notes": (
            "Metrics are computed from stored records. Nothing is benchmarked or extrapolated: empty "
            "values mean the data needed to compute them does not exist for this scenario."
        ),
    }


def _buckets(values):
    edges = [(0.0, 0.2), (0.2, 0.4), (0.4, 0.6), (0.6, 0.8), (0.8, 1.01)]
    return [
        {"range": f"{lo:.1f}-{min(hi, 1.0):.1f}", "count": sum(1 for v in values if lo <= v < hi)}
        for lo, hi in edges
    ]

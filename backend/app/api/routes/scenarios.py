"""Scenario catalogue, dashboard overview and activity timeline."""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_scenario
from app.database.models import (
    AgentRun,
    AuditEvent,
    DamageAssessment,
    DeploymentRecommendation,
    Detection,
    EmergencyResource,
    Facility,
    MediaAsset,
    ProcessingJob,
    RiskAssessment,
    Scenario,
)
from app.database.session import get_db
from app.geospatial.analysis import build_clusters, estimate_population_exposed
from app.agents.base import load_context
from app.database.models import User

router = APIRouter(prefix="/scenarios", tags=["scenarios"])

SEVERITY_ORDER = ["critical", "high", "medium", "low", "uncertain", "monitor"]
DAMAGE_ORDER = [
    "severe_suspected_damage",
    "moderate_suspected_damage",
    "minor_suspected_damage",
    "uncertain_needs_verification",
    "no_visible_damage",
]


def scenario_out(s: Scenario) -> dict:
    return {
        "id": s.id,
        "code": s.code,
        "name": s.name,
        "disaster_type": s.disaster_type,
        "region": s.region,
        "status": s.status,
        "severity": s.severity,
        "description": s.description,
        "center_lat": s.center_lat,
        "center_lon": s.center_lon,
        "bbox": s.bbox,
        "area_km2": s.area_km2,
        "affected_population_estimate": s.affected_population_estimate,
        "is_demo": s.is_demo,
        "data_classification": s.data_classification,
        "started_at": s.started_at.isoformat() if s.started_at else None,
        "meta": s.meta or {},
    }


@router.get("")
def list_scenarios(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    scenarios = db.scalars(select(Scenario).order_by(Scenario.id)).all()
    out = []
    for s in scenarios:
        detections = db.scalar(select(func.count(Detection.id)).where(Detection.scenario_id == s.id)) or 0
        hazards = db.scalar(
            select(func.count(RiskAssessment.id)).where(
                RiskAssessment.scenario_id == s.id,
                RiskAssessment.priority.in_(["critical", "high"]),
            )
        ) or 0
        out.append({**scenario_out(s), "detections": detections, "urgent_zones": hazards})
    return out


@router.get("/{scenario_id}")
def get_one(
    scenario: Scenario = Depends(get_scenario),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    media_count = db.scalar(select(func.count(MediaAsset.id)).where(MediaAsset.scenario_id == scenario.id)) or 0
    return {
        **scenario_out(scenario),
        "counts": {
            "media": media_count,
            "facilities": db.scalar(select(func.count(Facility.id)).where(Facility.scenario_id == scenario.id)) or 0,
            "resources": db.scalar(
                select(func.count(EmergencyResource.id)).where(EmergencyResource.scenario_id == scenario.id)
            ) or 0,
        },
    }


@router.get("/{scenario_id}/overview")
def overview(
    scenario: Scenario = Depends(get_scenario),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    sid = scenario.id
    detections = db.scalars(select(Detection).where(Detection.scenario_id == sid)).all()
    damages = db.scalars(select(DamageAssessment).where(DamageAssessment.scenario_id == sid)).all()
    risks = db.scalars(select(RiskAssessment).where(RiskAssessment.scenario_id == sid)).all()
    jobs = db.scalars(
        select(ProcessingJob).where(ProcessingJob.scenario_id == sid).order_by(ProcessingJob.id.desc())
    ).all()
    resources = db.scalars(select(EmergencyResource).where(EmergencyResource.scenario_id == sid)).all()
    media = db.scalars(select(MediaAsset).where(MediaAsset.scenario_id == sid)).all()
    runs = db.scalars(
        select(AgentRun).where(AgentRun.scenario_id == sid).order_by(AgentRun.id.desc())
    ).all()

    from app.database.models import GeoLocation

    geos = db.scalars(
        select(GeoLocation).join(Detection).where(Detection.scenario_id == sid)
    ).all()

    people = sum(1 for d in detections if d.class_name == "person")
    vehicles = sum(
        1 for d in detections if d.class_name in ("car", "truck", "bus", "motorcycle", "bicycle", "boat")
    )
    buildings = [d for d in damages if d.feature_type == "building"]
    damaged_buildings = [
        d for d in buildings
        if d.severity_class in ("severe_suspected_damage", "moderate_suspected_damage", "minor_suspected_damage")
    ]
    buildings_total = db.scalar(
        select(func.count()).select_from(
            db.query(MediaAsset).filter(MediaAsset.scenario_id == sid).subquery()
        )
    )
    # building count comes from the vector layer, not the media table
    from app.database.models import MapFeature

    building_features = db.scalar(
        select(func.count(MapFeature.id)).where(
            MapFeature.scenario_id == sid, MapFeature.feature_type == "building"
        )
    ) or 0

    severity_dist = Counter(d.severity_class for d in damages)
    damage_dist = [
        {"key": k, "label": k.replace("_", " ").title(), "count": severity_dist.get(k, 0)}
        for k in DAMAGE_ORDER
        if severity_dist.get(k, 0) > 0
    ]
    priority_dist = [
        {"key": p, "label": p.title(), "count": sum(1 for r in risks if r.priority == p)}
        for p in SEVERITY_ORDER
        if any(r.priority == p for r in risks)
    ]

    trend = _detection_trend(detections)
    last_sync = max([m.created_at for m in media] + [j.finished_at for j in jobs if j.finished_at] + [scenario.updated_at],
                    default=None)
    latest_run = runs[0] if runs else None
    agent_status = latest_run.status if latest_run else "not_run"

    dataset_summary = None
    if detections:
        ctx = load_context(db, scenario)
        clusters = ctx.clusters
        dataset_summary = {
            "clusters": len(clusters),
            "population_exposure": estimate_population_exposed(scenario, clusters),
        }
    else:
        clusters = []

    recommendations = db.scalars(
        select(DeploymentRecommendation)
        .where(DeploymentRecommendation.scenario_id == sid)
        .order_by(DeploymentRecommendation.id.desc())
        .limit(5)
    ).all()

    activity = db.scalars(
        select(AuditEvent).order_by(AuditEvent.id.desc()).limit(12)
    ).all()

    alerts: List[dict] = []
    if not detections:
        alerts.append({"level": "info", "text": "No detections yet — run the vision pipeline on an ingested asset."})
    if detections and not geos:
        alerts.append({"level": "warning", "text": "Detections exist without coordinates. Add UAV GNSS and gimbal metadata, then re-run georeferencing."})
    if detections and any(d.detection_source == "reference_annotation" for d in detections):
        alerts.append({"level": "warning", "text": "Some detections are dataset reference annotations, not live model output."})
    if damages and all(d.source != "imagery_change_detection" for d in damages):
        alerts.append({"level": "info", "text": "Damage assessments are not linked to an imagery change-detection run."})
    if not runs:
        alerts.append({"level": "info", "text": "AI agents have not been executed for this scenario."})

    return {
        "scenario": scenario_out(scenario),
        "kpis": {
            "affected_area_km2": scenario.area_km2,
            "detection_area_km2": round(sum(c.get("detection_count", 0) for c in clusters) * 0.0, 3),
            "people_detected": people,
            "vehicles_detected": vehicles,
            "buildings_total": building_features,
            "buildings_assessed": len(buildings),
            "damaged_infrastructure": len(damaged_buildings),
            "high_priority_locations": sum(1 for r in risks if r.priority in ("critical", "high")),
            "resources_available": sum(1 for r in resources if r.status == "available"),
            "resources_total": len(resources),
            "detections_total": len(detections),
            "georeferenced_detections": len(geos),
            "georef_coverage": round(len(geos) / len(detections), 3) if detections else 0.0,
            "media_assets": len(media),
        },
        "dataset": dataset_summary,
        "processing": {
            "queued": sum(1 for j in jobs if j.status == "queued"),
            "running": sum(1 for j in jobs if j.status == "running"),
            "completed": sum(1 for j in jobs if j.status == "completed"),
            "failed": sum(1 for j in jobs if j.status == "failed"),
            "last_sync": last_sync.isoformat() if last_sync else None,
            "latest_job": _job_out(jobs[0]) if jobs else None,
        },
        "agents": {
            "status": agent_status,
            "latest_run": {
                "id": latest_run.id,
                "status": latest_run.status,
                "engine": latest_run.engine,
                "finished_at": latest_run.finished_at.isoformat() if latest_run.finished_at else None,
                "duration_ms": latest_run.duration_ms,
                "headline": (latest_run.summary or {}).get("headline", ""),
                "steps": len(latest_run.steps),
            } if latest_run else None,
            "runs_total": len(runs),
        },
        "charts": {
            "damage_distribution": damage_dist,
            "priority_distribution": priority_dist,
            "detection_trend": trend,
            "severity_distribution": [
                {"key": s, "label": s.title(), "count": 1 if s == scenario.severity else 0}
                for s in []
            ],
        },
        "recent_recommendations": [
            {
                "id": r.id,
                "team": r.team_name,
                "destination": r.destination_name,
                "priority": r.priority,
                "eta_min": r.eta_min,
                "status": r.status,
                "reason": r.reason,
            }
            for r in recommendations
        ],
        "activity": [
            {
                "id": a.id,
                "action": a.action,
                "actor": a.actor_email,
                "detail": a.detail,
                "at": a.created_at.isoformat() if a.created_at else None,
            }
            for a in activity
        ],
        "data_quality_alerts": alerts,
    }


def _detection_trend(detections) -> List[dict]:
    """Group detections by day; empty buckets are omitted rather than invented."""
    buckets: Dict[str, Dict[str, int]] = {}
    for d in detections:
        day = (d.created_at or datetime.now(timezone.utc)).strftime("%Y-%m-%d")
        bucket = buckets.setdefault(day, {"date": day, "person": 0, "vehicle": 0})
        if d.class_name == "person":
            bucket["person"] += 1
        elif d.class_name in ("car", "truck", "bus", "motorcycle", "bicycle", "boat"):
            bucket["vehicle"] += 1
    return [buckets[k] for k in sorted(buckets)]


def _job_out(job: ProcessingJob) -> dict:
    return {
        "id": job.id,
        "kind": job.kind,
        "status": job.status,
        "progress": job.progress,
        "message": job.message,
        "error": job.error,
        "duration_ms": job.duration_ms,
        "finished_at": job.finished_at.isoformat() if job.finished_at else None,
    }


@router.get("/{scenario_id}/timeline")
def timeline(
    scenario: Scenario = Depends(get_scenario),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    jobs = db.scalars(
        select(ProcessingJob).where(ProcessingJob.scenario_id == scenario.id).order_by(ProcessingJob.id.desc()).limit(40)
    ).all()
    audits = db.scalars(select(AuditEvent).order_by(AuditEvent.id.desc()).limit(40)).all()
    runs = db.scalars(
        select(AgentRun).where(AgentRun.scenario_id == scenario.id).order_by(AgentRun.id.desc()).limit(20)
    ).all()

    events: List[dict] = []
    for j in jobs:
        events.append({
            "type": "processing",
            "at": (j.finished_at or j.created_at).isoformat(),
            "title": f"{j.kind.title()} job #{j.id} {j.status}",
            "detail": j.message or "",
            "status": j.status,
        })
    for r in runs:
        events.append({
            "type": "agent_run",
            "at": (r.finished_at or r.created_at).isoformat(),
            "title": f"Agent run #{r.id} {r.status}",
            "detail": (r.summary or {}).get("headline", ""),
            "status": r.status,
        })
    for a in audits:
        events.append({
            "type": "audit",
            "at": a.created_at.isoformat(),
            "title": a.action.replace(".", " ").replace("_", " "),
            "detail": a.detail,
            "status": "info",
        })
    events.sort(key=lambda e: e["at"], reverse=True)
    return {"events": events[:60]}

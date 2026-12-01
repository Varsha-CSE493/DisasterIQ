"""System status, integrations, audit trail and settings."""

from __future__ import annotations

import os
import platform
import time
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Request
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, record_audit, require
from app.api.schemas import SettingUpdate
from app.core.config import settings
from app.core.security import PERMISSIONS, ROLE_LABELS, Role
from app.database.models import (
    AgentRun,
    AuditEvent,
    Detection,
    MediaAsset,
    ProcessingJob,
    Scenario,
    SystemSetting,
    User,
)
from app.database.session import get_db
from app.core.runtime import STARTED_AT
from app.integrations.google_services import integration_status
from app.vision.engine import model_info

router = APIRouter(prefix="/system", tags=["system"])

CAPABILITIES = {
    "implemented": [
        "Validated multimodal ingestion (video, imagery, GeoJSON, CSV) with SHA-256 dedupe and provenance",
        "Real object detection through Ultralytics YOLO when the model stack is installed",
        "Multi-object tracking with per-object dedupe across frames",
        "Annotated MP4 generation from the actual inference frames",
        "Pinhole georeferencing with yaw/pitch/roll, intrinsics, DEM iteration and Monte-Carlo uncertainty",
        "Unsupervised flood-extent and building severity screening from pre/post imagery",
        "Interactive GIS with detections, damage, roads, facilities, resources and deployment layers",
        "Dijkstra road-network accessibility that excludes flooded and blocked segments",
        "Six specialist agents plus a validating coordinator with conflict detection and evidence links",
        "Explainable weighted risk model with confidence-aware classifications",
        "Priority-ordered resource allocation with passable-route ETAs and shortage estimates",
        "GeoJSON, CSV and PDF exports; georeferencing accuracy evaluation against control points",
        "JWT authentication with four roles, audit trail, rate limiting and access-controlled media",
        "What-if simulation of teams, road closures and population assumptions",
    ],
    "requires_configuration": [
        "YOLO inference requires: pip install -r backend/requirements-vision.txt",
        "Gemini-authored narratives require GEMINI_API_KEY (deterministic agents run regardless)",
        "Google Routes require GOOGLE_MAPS_API_KEY (road-graph fallback runs regardless)",
        "Cloud Storage, Earth Engine and Firebase require their respective credentials",
        "PostgreSQL/PostGIS requires DATABASE_URL (SQLite is used locally)",
    ],
    "not_claimed": [
        "Structural damage classification from a trained damage model (SAR/LiDAR/field survey)",
        "Sub-10 m georeferencing accuracy as a guarantee — it is measured, not asserted",
        "Detection precision/recall without a labelled test set",
        "Automatic dispatch of real emergency services",
    ],
}


@router.get("/status")
def status_overview(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    db_ok = True
    try:
        db.execute(text("SELECT 1"))
    except Exception:
        db_ok = False
    counts = {}
    for model, key in ((Scenario, "scenarios"), (MediaAsset, "media"), (Detection, "detections"),
                       (ProcessingJob, "jobs"), (AgentRun, "agent_runs"), (User, "users")):
        try:
            counts[key] = db.scalar(select(func.count()).select_from(model)) or 0
        except Exception:
            counts[key] = None
    return {
        "service": {
            "name": settings.app_name,
            "version": settings.app_version,
            "environment": settings.environment,
            "uptime_s": round(time.time() - STARTED_AT, 1),
            "python": platform.python_version(),
            "database": "sqlite" if settings.database_url.startswith("sqlite") else "postgresql",
            "database_ok": db_ok,
            "storage": "local_filesystem" if not settings.gcs_bucket else "google_cloud_storage",
        },
        "counts": counts,
        "vision": model_info().to_dict(),
        "integrations": integration_status(),
        "roles": [{"role": r.value, "label": ROLE_LABELS[r], "permissions": sorted(PERMISSIONS[r])}
                  for r in Role],
        "capabilities": CAPABILITIES,
        "time": datetime.now(timezone.utc).isoformat(),
    }


@router.get("/audit")
def audit_trail(
    limit: int = 100,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    events = db.scalars(select(AuditEvent).order_by(AuditEvent.id.desc()).limit(min(limit, 500))).all()
    return {
        "items": [
            {
                "id": e.id,
                "action": e.action,
                "actor": e.actor_email,
                "entity_type": e.entity_type,
                "entity_id": e.entity_id,
                "detail": e.detail,
                "ip": e.ip_address,
                "at": e.created_at.isoformat() if e.created_at else None,
            }
            for e in events
        ]
    }


@router.get("/settings")
def get_settings(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    rows = db.scalars(select(SystemSetting).order_by(SystemSetting.key)).all()
    stored = {r.key: r.value for r in rows}
    return {
        "settings": [
            {"key": "vision.confidence_threshold", "value": stored.get("vision.confidence_threshold",
                                                                      settings.vision_conf_threshold),
             "description": "Default detector confidence threshold"},
            {"key": "vision.frame_stride", "value": stored.get("vision.frame_stride", settings.vision_frame_stride),
             "description": "Frames skipped between inference samples"},
            {"key": "geo.uncertainty_warn_m", "value": stored.get("geo.uncertainty_warn_m", 15),
             "description": "Positions above this uncertainty are flagged unreliable"},
            {"key": "risk.critical_threshold", "value": stored.get("risk.critical_threshold", 70),
             "description": "Score at or above which a zone is critical"},
            {"key": "uploads.max_mb", "value": settings.max_upload_mb, "description": "Maximum upload size"},
        ],
        "environment": {
            "gemini_configured": settings.llm_configured,
            "maps_configured": settings.maps_configured,
            "gcs_bucket": bool(settings.gcs_bucket),
            "gee_project": bool(settings.gee_project),
            "firebase_configured": bool(settings.firebase_project_id),
            "demo_mode": settings.seed_demo_data,
            "max_upload_mb": settings.max_upload_mb,
        },
        "editable": False if not PERMISSIONS.get(Role(user.role)) else "manage_settings" in PERMISSIONS[Role(user.role)],
    }


@router.put("/settings")
def update_setting(
    payload: SettingUpdate,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require("manage_settings")),
):
    allowed = {"vision.confidence_threshold", "vision.frame_stride", "geo.uncertainty_warn_m", "risk.critical_threshold"}
    if payload.key not in allowed:
        from fastapi import HTTPException, status

        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"'{payload.key}' is not an editable setting.")
    row = db.scalar(select(SystemSetting).where(SystemSetting.key == payload.key))
    if row:
        row.value = payload.value
    else:
        db.add(SystemSetting(key=payload.key, value=payload.value, description="Set via settings API"))
    db.commit()
    record_audit(db, user, "settings.update", "system_setting", payload.key, f"set to {payload.value}", request)
    return {"key": payload.key, "value": payload.value}


@router.get("/capabilities")
def capabilities(user: User = Depends(get_current_user)):
    return CAPABILITIES

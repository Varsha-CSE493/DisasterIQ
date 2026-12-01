"""Vision, georeferencing and damage endpoints."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, record_audit, require
from app.api.routes.jobs import job_out
from app.api.schemas import (
    DamageRunRequest,
    DetectionReviewRequest,
    GeorefRunRequest,
    ReviewRequest,
    VisionRunRequest,
)
from app.database.models import (
    DamageAssessment,
    Detection,
    GeoLocation,
    MediaAsset,
    ProcessingJob,
    User,
)
from app.database.session import get_db
from app.vision.engine import model_info
from app.workers.tasks import submit_damage, submit_georef, submit_vision

router = APIRouter(prefix="/analysis", tags=["analysis"])


@router.get("/vision/model")
def vision_model(user: User = Depends(get_current_user)):
    return model_info().to_dict()


@router.post("/vision/run", status_code=status.HTTP_202_ACCEPTED)
def run_vision(
    payload: VisionRunRequest,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require("run_analysis")),
):
    asset = db.get(MediaAsset, payload.media_id)
    if not asset:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Media asset not found.")
    if asset.kind not in ("uav_video", "uav_image", "satellite_imagery"):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Only imagery or video can be analysed this way.")
    if asset.status == "invalid":
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "This asset failed validation; re-upload it first.")

    running = db.scalar(
        select(ProcessingJob).where(
            ProcessingJob.media_id == asset.id,
            ProcessingJob.kind == "vision",
            ProcessingJob.status.in_(["queued", "running"]),
        )
    )
    if running:
        raise HTTPException(status.HTTP_409_CONFLICT, f"A vision job is already running for this asset (#{running.id}).")

    job = submit_vision(
        db, asset.scenario_id, asset.id,
        payload.model_dump(exclude={"media_id"}), user.id,
    )
    record_audit(db, user, "vision.run", "processing_job", job.id,
                 f"Vision run on {asset.original_name} conf={payload.confidence}", request)
    return {"job": job_out(job), "model": model_info().to_dict()}


@router.get("/detections")
def list_detections(
    scenario_id: int,
    media_id: Optional[int] = None,
    class_name: Optional[str] = None,
    min_confidence: float = 0.0,
    limit: int = 500,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    query = select(Detection).where(Detection.scenario_id == scenario_id)
    if media_id:
        query = query.where(Detection.media_id == media_id)
    if class_name:
        query = query.where(Detection.class_name == class_name)
    query = query.where(Detection.confidence >= min_confidence).order_by(Detection.id)
    detections = db.scalars(query.limit(min(limit, 2000))).all()
    geos = {
        g.detection_id: g
        for g in db.scalars(select(GeoLocation).join(Detection).where(Detection.scenario_id == scenario_id)).all()
    }
    items = []
    for d in detections:
        g = geos.get(d.id)
        items.append({
            "id": d.id,
            "media_id": d.media_id,
            "class_name": d.class_name,
            "confidence": d.confidence,
            "bbox": d.bbox,
            "frame_index": d.frame_index,
            "video_time_s": d.video_time_s,
            "track_id": d.track_id,
            "detection_source": d.detection_source,
            "model_name": d.model_name,
            "review_status": d.review_status,
            "geo": {
                "lat": g.lat, "lon": g.lon, "uncertainty_m": g.uncertainty_m,
                "method": g.method, "validation_status": g.validation_status,
                "altitude_agl_m": g.altitude_agl_m, "notes": g.notes,
            } if g else None,
        })
    summary = {}
    for item in items:
        summary[item["class_name"]] = summary.get(item["class_name"], 0) + 1
    return {"items": items, "counts": summary, "total": len(items)}


@router.patch("/detections/{detection_id}/review")
def review_detection(
    detection_id: int,
    payload: DetectionReviewRequest,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require("review")),
):
    det = db.get(Detection, detection_id)
    if not det:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Detection not found.")
    det.review_status = payload.status
    det.reviewed_by = user.id
    db.commit()
    record_audit(db, user, "detection.review", "detection", det.id,
                 f"{payload.status}: {payload.note}".strip(), request)
    return {"id": det.id, "review_status": det.review_status, "note": payload.note}


@router.post("/georef/run", status_code=status.HTTP_202_ACCEPTED)
def run_georef(
    payload: GeorefRunRequest,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require("run_analysis")),
):
    media_id = payload.media_id
    scenario_id = None
    if media_id:
        asset = db.get(MediaAsset, media_id)
        if not asset:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Media asset not found.")
        scenario_id = asset.scenario_id
    if scenario_id is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "media_id is required.")
    job = submit_georef(db, scenario_id, media_id, {}, user.id)
    record_audit(db, user, "georef.run", "processing_job", job.id, f"media {media_id}", request)
    return {"job": job_out(job)}


@router.get("/georef/points")
def georef_points(
    scenario_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    rows = db.execute(
        select(GeoLocation, Detection)
        .join(Detection, Detection.id == GeoLocation.detection_id)
        .where(Detection.scenario_id == scenario_id)
    ).all()
    items = []
    for geo, det in rows:
        items.append({
            "id": geo.id,
            "detection_id": det.id,
            "class_name": det.class_name,
            "confidence": det.confidence,
            "lat": geo.lat,
            "lon": geo.lon,
            "uncertainty_m": geo.uncertainty_m,
            "altitude_agl_m": geo.altitude_agl_m,
            "ground_elevation_m": geo.ground_elevation_m,
            "method": geo.method,
            "validation_status": geo.validation_status,
            "notes": geo.notes,
            "frame_index": det.frame_index,
        })
    uncertain = [i for i in items if i["uncertainty_m"] > 15]
    return {
        "items": items,
        "total": len(items),
        "flagged_unreliable": len(uncertain),
        "mean_uncertainty_m": round(sum(i["uncertainty_m"] for i in items) / len(items), 2) if items else None,
        "method_note": (
            "Coordinates come from pinhole camera-ray intersection with the terrain surface using "
            "UAV GNSS, altitude, gimbal attitude and calibrated intrinsics. Uncertainty is a "
            "Monte-Carlo propagation of GNSS, altitude, attitude and terrain error."
        ),
    }


@router.post("/damage/run", status_code=status.HTTP_202_ACCEPTED)
def run_damage(
    payload: DamageRunRequest,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require("run_analysis")),
):
    before = db.get(MediaAsset, payload.before_media_id)
    after = db.get(MediaAsset, payload.after_media_id)
    if not before or not after:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Before/after imagery not found.")
    if before.scenario_id != after.scenario_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Both images must belong to the same scenario.")
    if before.kind not in ("satellite_imagery", "uav_image") or after.kind not in ("satellite_imagery", "uav_image"):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Damage analysis needs two still images.")
    job = submit_damage(db, after.scenario_id, before.id, after.id, {}, user.id)
    record_audit(db, user, "damage.run", "processing_job", job.id,
                 f"before #{before.id} vs after #{after.id}", request)
    return {"job": job_out(job)}


@router.get("/damage/assessments")
def list_damage(
    scenario_id: int,
    feature_type: Optional[str] = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    query = select(DamageAssessment).where(DamageAssessment.scenario_id == scenario_id)
    if feature_type:
        query = query.where(DamageAssessment.feature_type == feature_type)
    rows = db.scalars(query.order_by(DamageAssessment.id)).all()
    return {
        "items": [
            {
                "id": d.id,
                "feature_type": d.feature_type,
                "feature_ref": d.feature_ref,
                "severity_class": d.severity_class,
                "severity_label": d.severity_class.replace("_", " ").title(),
                "confidence": d.confidence,
                "method": d.method,
                "evidence": d.evidence,
                "lat": d.lat,
                "lon": d.lon,
                "area_m2": d.area_m2,
                "uncertainty": d.uncertainty,
                "source": d.source,
                "human_label": d.human_label,
                "review_note": d.review_note,
                "reviewed_at": d.reviewed_at.isoformat() if d.reviewed_at else None,
                "job_id": d.job_id,
            }
            for d in rows
        ],
        "total": len(rows),
        "method_note": (
            "Unsupervised screening: water index (B-R)/(B+R) plus brightness/texture change between "
            "aligned pre- and post-disaster imagery. It is not a trained structural-damage classifier."
        ),
    }


@router.patch("/damage/assessments/{assessment_id}/review")
def review_damage(
    assessment_id: int,
    payload: ReviewRequest,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require("review")),
):
    row = db.get(DamageAssessment, assessment_id)
    if not row:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Assessment not found.")
    row.human_label = payload.severity_class
    row.review_note = payload.note
    row.reviewed_by = user.id
    from datetime import datetime, timezone

    row.reviewed_at = datetime.now(timezone.utc)
    db.commit()
    record_audit(db, user, "damage.review", "damage_assessment", row.id,
                 f"analyst set {payload.severity_class}: {payload.note}", request)
    return {"id": row.id, "human_label": row.human_label, "review_note": row.review_note}

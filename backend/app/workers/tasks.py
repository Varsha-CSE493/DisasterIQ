"""Background processing: keeps heavy inference off the request thread."""

from __future__ import annotations

import json
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import cv2

from app.core.config import settings
from app.core.logging import get_logger
from app.damage.analyzer import assess_region, detect_flood, flood_overlay, mask_to_geojson
from app.database.models import (
    DamageAssessment,
    Detection,
    GeoLocation,
    MapFeature,
    MediaAsset,
    ProcessingJob,
    Scenario,
)
from app.database.session import SessionLocal
from app.georef.engine import (
    CameraModel,
    FlightMetadata,
    GeoreferenceError,
    bbox_ground_anchor,
    pixel_to_ground,
)
from app.vision.pipeline import run_vision_pipeline

log = get_logger(__name__)

_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="disasteriq-worker")

# Serverless instances (Vercel) are frozen once the response is sent, so a job
# handed to a worker thread would never finish. In that mode jobs run inline
# inside the request and are already complete when the response is returned.
INLINE_JOBS = (os.getenv("DISASTERIQ_INLINE_JOBS") or ("1" if os.getenv("VERCEL") else "0")).lower() in {
    "1",
    "true",
    "yes",
}

ANCHOR_BY_CLASS = {"person": "bottom_center", "car": "bottom_center", "truck": "bottom_center",
                   "bus": "bottom_center", "motorcycle": "bottom_center", "bicycle": "bottom_center",
                   "boat": "center"}


def _job_dir(kind: str) -> Path:
    path = settings.storage_path / kind
    path.mkdir(parents=True, exist_ok=True)
    return path


def _get_job(job_id: int) -> Optional[ProcessingJob]:
    db = SessionLocal()
    try:
        return db.get(ProcessingJob, job_id)
    finally:
        db.close()


def _update(job_id: int, **fields) -> None:
    db = SessionLocal()
    try:
        job = db.get(ProcessingJob, job_id)
        if not job:
            return
        for key, value in fields.items():
            setattr(job, key, value)
        db.commit()
    finally:
        db.close()


def _finish(job_id: int, status: str, result: dict = None, error: str = None) -> None:
    db = SessionLocal()
    try:
        job = db.get(ProcessingJob, job_id)
        if not job:
            return
        job.status = status
        job.progress = 1.0 if status == "completed" else job.progress
        job.finished_at = datetime.now(timezone.utc)
        if job.started_at:
            job.duration_ms = (job.finished_at - job.started_at).total_seconds() * 1000.0
        if result is not None:
            job.result = result
        if error:
            job.error = error
        db.commit()
    finally:
        db.close()


def _safe_error(exc: Exception) -> str:
    """User-facing error text without stack traces or infrastructure detail."""
    if isinstance(exc, (ValueError, GeoreferenceError)):
        return str(exc)
    if isinstance(exc, FileNotFoundError):
        return "Stored media could not be found. Re-upload the file to retry."
    return f"Processing failed ({type(exc).__name__}). See server logs for the trace reference."


# --------------------------------------------------------------------- vision
def _run_vision(job_id: int) -> None:
    db = SessionLocal()
    try:
        job = db.get(ProcessingJob, job_id)
        if not job:
            return
        media = db.get(MediaAsset, job.media_id)
        if media is None:
            _finish(job_id, "failed", error="Media asset no longer exists.")
            return
        job.status = "running"
        job.started_at = datetime.now(timezone.utc)
        job.message = "Starting inference"
        db.commit()

        def progress(value: float, message: str) -> None:
            _update(job_id, progress=round(min(value, 0.99), 3), message=message)

        summary = run_vision_pipeline(
            media=media,
            params=job.params or {},
            annotated_dir=_job_dir("annotated"),
            frame_dir=_job_dir("frames"),
            progress=progress,
        )

        db = SessionLocal()
        try:
            job = db.get(ProcessingJob, job_id)
            media = db.get(MediaAsset, job.media_id)
            db.query(Detection).filter(Detection.job_id == job_id).delete()
            db.commit()

            created = 0
            for det in summary.get("detections", []):
                db.add(
                    Detection(
                        scenario_id=job.scenario_id,
                        job_id=job.id,
                        media_id=media.id if media else None,
                        class_name=det["class_name"],
                        confidence=det["confidence"],
                        bbox=det["bbox"],
                        frame_index=det.get("frame_index"),
                        video_time_s=det.get("video_time_s"),
                        track_id=det.get("track_id"),
                        detection_source=summary.get("detection_source", "model_inference"),
                        model_name=summary.get("model", ""),
                    )
                )
                created += 1
            db.commit()

            public = _public_summary(summary)
            job = db.get(ProcessingJob, job_id)
            job.status = "completed"
            job.progress = 1.0
            job.result = {**public, "detections_created": created}
            job.finished_at = datetime.now(timezone.utc)
            if job.started_at:
                job.duration_ms = (job.finished_at - job.started_at).total_seconds() * 1000.0
            job.message = f"{created} detections stored"
            db.commit()

            # Georeference immediately when the metadata supports it.
            if created:
                _georef_media(db, job.scenario_id, media.id if media else None)
        finally:
            db.close()
    except Exception as exc:
        log.exception("Vision job %s failed", job_id)
        _finish(job_id, "failed", error=_safe_error(exc))
    finally:
        db.close()


def _public_summary(summary: dict) -> dict:
    """Strip server filesystem paths from anything returned to clients."""
    public = dict(summary)
    public.pop("detections_raw", None)
    for key in ("annotated_video",):
        path = public.get(key)
        if path:
            public[key] = f"/static/annotated/{Path(path).name}"
            public["annotated_video_available"] = True
    thumbnails = public.get("thumbnails") or []
    public["thumbnails"] = [f"/static/frames/{Path(p).name}" for p in thumbnails]
    return public


# ----------------------------------------------------------------- georef
def _georef_media(db, scenario_id: int, media_id: Optional[int]) -> dict:
    query = db.query(Detection).filter(Detection.scenario_id == scenario_id)
    if media_id:
        query = query.filter(Detection.media_id == media_id)
    detections = query.all()
    media_cache: dict[int, MediaAsset] = {}
    created, skipped = 0, 0
    reasons: dict[str, int] = {}

    for det in detections:
        media = media_cache.get(det.media_id) if det.media_id else None
        if det.media_id and media is None:
            media = db.get(MediaAsset, det.media_id)
            if media:
                media_cache[det.media_id] = media
        if media is None:
            skipped += 1
            reasons["no_media"] = reasons.get("no_media", 0) + 1
            continue
        meta = _frame_meta(media.meta or {}, det.video_time_s)
        try:
            flight = FlightMetadata.from_media_meta(meta)
        except GeoreferenceError as exc:
            skipped += 1
            key = "missing_metadata"
            reasons[key] = reasons.get(key, 0) + 1
            continue

        width = int((media.meta or {}).get("width") or meta.get("width_px") or 1920)
        height = int((media.meta or {}).get("height") or meta.get("height_px") or 1080)
        camera = CameraModel.from_dict(media.meta or {}, width, height)
        anchor = ANCHOR_BY_CLASS.get(det.class_name, "center")
        u, v = bbox_ground_anchor(det.bbox, anchor)
        try:
            est = pixel_to_ground(camera, flight, u, v)
        except GeoreferenceError:
            skipped += 1
            reasons["ray_miss"] = reasons.get("ray_miss", 0) + 1
            continue

        if est.distance_m > max(800.0, flight.altitude_m * 6):
            skipped += 1
            reasons["out_of_range"] = reasons.get("out_of_range", 0) + 1
            continue

        existing = db.query(GeoLocation).filter(GeoLocation.detection_id == det.id).first()
        payload = dict(
            lat=est.lat,
            lon=est.lon,
            method=est.method,
            uncertainty_m=est.uncertainty_m,
            ground_elevation_m=est.ground_elevation_m,
            altitude_agl_m=est.altitude_agl_m,
            validation_status="estimated",
            notes="; ".join(est.warnings),
        )
        if existing:
            for k, v in payload.items():
                setattr(existing, k, v)
        else:
            db.add(GeoLocation(detection_id=det.id, **payload))
            created += 1
    db.commit()
    return {"created": created, "skipped": skipped, "reasons": reasons}


def _frame_meta(meta: dict, t: Optional[float]) -> dict:
    """Pick per-frame flight metadata when a video carries a trajectory."""
    frames = meta.get("frames") or []
    if frames and t is not None:
        closest = min(frames, key=lambda f: abs(float(f.get("time_s", 0)) - t))
        merged = {**meta, **closest}
        return merged
    return meta


# ------------------------------------------------------------------ damage
def _run_damage(job_id: int) -> None:
    db = SessionLocal()
    try:
        job = db.get(ProcessingJob, job_id)
        if not job:
            return
        params = job.params or {}
        before = db.get(MediaAsset, params.get("before_media_id"))
        after = db.get(MediaAsset, params.get("after_media_id"))
        if not before or not after:
            _finish(job_id, "failed", error="Both pre- and post-disaster imagery are required.")
            return
        job.status = "running"
        job.started_at = datetime.now(timezone.utc)
        job.progress = 0.1
        job.message = "Loading imagery"
        db.commit()

        before_img = cv2.imread(before.stored_path)
        after_img = cv2.imread(after.stored_path)
        if before_img is None or after_img is None:
            _finish(job_id, "failed", error="Imagery could not be decoded (unsupported or corrupted file).")
            return

        job.progress = 0.35
        job.message = "Computing water index and change mask"
        db.commit()

        thresholds = (after.meta or {}).get("analysis_thresholds", {})
        flood = detect_flood(before_img, after_img, **thresholds)

        overlay_dir = _job_dir("damage")
        overlay = flood_overlay(flood.mask, after_img)
        overlay_path = overlay_dir / f"flood_overlay_{job.id}.png"
        cv2.imwrite(str(overlay_path), overlay)
        mask_path = overlay_dir / f"flood_mask_{job.id}.png"
        cv2.imwrite(str(mask_path), flood.mask)

        bounds = (after.meta or {}).get("bbox_deg") or (before.meta or {}).get("bbox_deg")
        flood_geojson = None
        if bounds:
            flood_geojson = mask_to_geojson(
                flood.polygons_px, after_img.shape[:2], bounds
            )
            geo_path = overlay_dir / f"flood_extent_{job.id}.geojson"
            geo_path.write_text(json.dumps(flood_geojson), encoding="utf-8")

        job.progress = 0.65
        job.message = "Assessing features"
        db.commit()

        whole = assess_region(before_img, after_img, flood)
        db.query(DamageAssessment).filter(DamageAssessment.job_id == job_id).delete()
        db.commit()

        db.add(
            DamageAssessment(
                scenario_id=job.scenario_id, job_id=job.id, feature_type="area",
                feature_ref=f"scene-{after.id}", severity_class=whole["severity_class"],
                confidence=whole["confidence"], method=whole["method"], evidence=whole["evidence"],
                lat=(bounds[1] + bounds[3]) / 2 if bounds else None,
                lon=(bounds[0] + bounds[2]) / 2 if bounds else None,
                area_m2=flood.flood_fraction * (after.meta or {}).get("area_m2", 0.0),
                uncertainty=whole["uncertainty"],
                source="imagery_change_detection",
            )
        )

        buildings = db.query(MapFeature).filter(
            MapFeature.scenario_id == job.scenario_id,
            MapFeature.feature_type == "building",
        ).all()
        assessed = 1
        for b in buildings:
            poly_px = _building_polygon_px(b, bounds, after_img.shape[:2]) if bounds else None
            result = assess_region(before_img, after_img, flood, poly_px)
            db.add(
                DamageAssessment(
                    scenario_id=job.scenario_id, job_id=job.id, feature_type="building",
                    feature_ref=str(b.id), severity_class=result["severity_class"],
                    confidence=result["confidence"], method=result["method"],
                    evidence={**result["evidence"], "feature_name": b.name},
                    lat=b.lat, lon=b.lon,
                    area_m2=(b.properties or {}).get("footprint_m2", 0.0),
                    uncertainty=result["uncertainty"], source="imagery_change_detection",
                )
            )
            assessed += 1
        db.commit()

        job = db.get(ProcessingJob, job_id)
        job.status = "completed"
        job.progress = 1.0
        job.finished_at = datetime.now(timezone.utc)
        if job.started_at:
            job.duration_ms = (job.finished_at - job.started_at).total_seconds() * 1000.0
        job.message = f"{assessed} damage assessments stored"
        job.result = {
            "flood": flood.to_dict(),
            "scene_assessment": whole,
            "features_assessed": assessed,
            "overlay_url": f"/static/damage/{overlay_path.name}",
            "mask_url": f"/static/damage/{mask_path.name}",
            "flood_geojson_available": flood_geojson is not None,
            "georeferenced": bounds is not None,
        }
        db.commit()
    except Exception as exc:
        log.exception("Damage job %s failed", job_id)
        _finish(job_id, "failed", error=_safe_error(exc))
    finally:
        db.close()


def _building_polygon_px(feature: MapFeature, bounds: list[float], shape: tuple[int, int]):
    import numpy as np
    from shapely.geometry import shape as geom_shape

    geometry = feature.geometry or {}
    if not geometry:
        return None
    height, width = shape
    min_lon, min_lat, max_lon, max_lat = bounds
    try:
        poly = geom_shape(geometry)
    except Exception:
        return None
    coords = list(poly.exterior.coords) if poly.geom_type == "Polygon" else []
    if len(coords) < 3:
        return None
    px = []
    for lon, lat in coords:
        x = (lon - min_lon) / (max_lon - min_lon) * width
        y = (max_lat - lat) / (max_lat - min_lat) * height
        px.append([x, y])
    return np.array(px, dtype=np.int32)


# ------------------------------------------------------------------ georef job
def _run_georef(job_id: int) -> None:
    db = SessionLocal()
    try:
        job = db.get(ProcessingJob, job_id)
        if not job:
            return
        job.status = "running"
        job.started_at = datetime.now(timezone.utc)
        job.progress = 0.2
        job.message = "Projecting detections onto terrain"
        db.commit()
        stats = _georef_media(db, job.scenario_id, job.media_id)
        job = db.get(ProcessingJob, job_id)
        job.status = "completed"
        job.progress = 1.0
        job.finished_at = datetime.now(timezone.utc)
        if job.started_at:
            job.duration_ms = (job.finished_at - job.started_at).total_seconds() * 1000.0
        job.message = f"{stats['created']} coordinates estimated, {stats['skipped']} skipped"
        job.result = stats
        db.commit()
    except Exception as exc:
        log.exception("Georef job %s failed", job_id)
        _finish(job_id, "failed", error=_safe_error(exc))
    finally:
        db.close()


# ------------------------------------------------------------------ submission
def create_job(db, scenario_id: int, kind: str, media_id: Optional[int], params: dict, user_id: Optional[int]) -> ProcessingJob:
    job = ProcessingJob(
        scenario_id=scenario_id,
        media_id=media_id,
        kind=kind,
        status="queued",
        params=params,
        requested_by=user_id,
        message="Queued",
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return job


def _dispatch(runner, job: ProcessingJob) -> ProcessingJob:
    """Run inline on serverless hosts, otherwise hand off to the pool."""
    if INLINE_JOBS:
        runner(job.id)
        session = SessionLocal()
        try:
            finished = session.get(ProcessingJob, job.id)
            if finished is not None:
                session.expunge(finished)
            return finished or job
        finally:
            session.close()
    _executor.submit(runner, job.id)
    return job


def submit_vision(db, scenario_id: int, media_id: int, params: dict, user_id: Optional[int]) -> ProcessingJob:
    job = create_job(db, scenario_id, "vision", media_id, params, user_id)
    return _dispatch(_run_vision, job)


def submit_damage(db, scenario_id: int, before_media_id: int, after_media_id: int, params: dict, user_id: Optional[int]) -> ProcessingJob:
    job = create_job(db, scenario_id, "damage", after_media_id,
                     {**params, "before_media_id": before_media_id, "after_media_id": after_media_id}, user_id)
    return _dispatch(_run_damage, job)


def submit_georef(db, scenario_id: int, media_id: Optional[int], params: dict, user_id: Optional[int]) -> ProcessingJob:
    job = create_job(db, scenario_id, "georef", media_id, params, user_id)
    return _dispatch(_run_georef, job)


def run_georef_sync(db, scenario_id: int, media_id: Optional[int]) -> dict:
    return _georef_media(db, scenario_id, media_id)

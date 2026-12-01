"""Multimodal ingestion: validated uploads, provenance, dedupe, retry."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_scenario, record_audit, require
from app.core.config import settings
from app.core.logging import get_logger
from app.database.models import (
    DataSource,
    MapFeature,
    MediaAsset,
    ProcessingJob,
    Scenario,
    User,
)
from app.database.session import get_db
from app.integrations.google_services import storage as storage_adapter
from app.services.rate_limit import limiter
from app.vision.pipeline import probe_media

log = get_logger(__name__)
router = APIRouter(prefix="/ingestion", tags=["ingestion"])

ALLOWED_KINDS = {
    "uav_video": {"ext": {".mp4", ".mov", ".avi", ".mkv", ".webm"}, "mime": {"video/mp4", "video/quicktime", "video/x-msvideo", "video/webm", "video/x-matroska"}},
    "uav_image": {"ext": {".jpg", ".jpeg", ".png", ".tif", ".tiff"}, "mime": {"image/jpeg", "image/png", "image/tiff"}},
    "satellite_imagery": {"ext": {".tif", ".tiff", ".jpg", ".jpeg", ".png"}, "mime": {"image/jpeg", "image/png", "image/tiff"}},
    "geojson": {"ext": {".geojson", ".json"}, "mime": {"application/geo+json", "application/json", "text/plain"}},
    "csv": {"ext": {".csv"}, "mime": {"text/csv", "application/vnd.ms-excel", "text/plain"}},
}
SAFE_NAME = re.compile(r"[^A-Za-z0-9._-]+")


def _safe_filename(name: str) -> str:
    cleaned = SAFE_NAME.sub("_", Path(name).name)[:120]
    return cleaned or "upload.bin"


def _sniff_kind(path: Path) -> str:
    with path.open("rb") as fh:
        head = fh.read(32)
    if head[:3] == b"\xff\xd8\xff":
        return "image"
    if head[:8] == b"\x89PNG\r\n\x1a\n":
        return "image"
    if head[:4] in (b"II*\x00", b"MM\x00*"):
        return "geotiff"
    if head[4:8] == b"ftyp":
        return "video"
    if head[:4] == b"RIFF" and head[8:12] == b"AVI ":
        return "video"
    if head[:1] == b"\x1a" and head[1:2] == b"\x45":
        return "video"
    try:
        text = path.read_text(encoding="utf-8", errors="ignore")[:4000].lstrip()
        if text.startswith("{"):
            json.loads(path.read_text(encoding="utf-8", errors="ignore"))
            return "json"
        if "," in text.splitlines()[0]:
            return "csv"
    except Exception:
        pass
    return "unknown"


def _extract_media_meta(asset: MediaAsset, kind: str) -> tuple[dict, List[str]]:
    """Technical metadata + explicit warnings about what could not be read."""
    warnings: List[str] = []
    meta = dict(asset.meta or {})
    path = Path(asset.stored_path)
    if kind in ("video", "image", "geotiff"):
        probe = probe_media(str(path))
        if not probe.get("valid"):
            asset.status = "invalid"
            asset.error = probe.get("error", "Media could not be decoded")
            warnings.append(asset.error)
            return meta, warnings
        meta.update({k: v for k, v in probe.items() if k != "valid"})
    if asset.kind in ("uav_video", "uav_image"):
        required = ("gps_lat", "gps_lon", "altitude_m", "yaw_deg", "pitch_deg")
        missing = [r for r in required if meta.get(r) is None]
        if missing:
            warnings.append(
                "Missing UAV metadata: " + ", ".join(missing) +
                ". Detections from this asset cannot be georeferenced until it is supplied."
            )
        if meta.get("pitch_deg") is not None and float(meta["pitch_deg"]) > -5:
            warnings.append("Camera pitch is near horizontal; georeferencing accuracy will be poor.")
        if meta.get("gps_lat") is not None:
            scenario_center = None
            lat, lon = float(meta["gps_lat"]), float(meta["gps_lon"])
            if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                warnings.append("GNSS coordinates are outside valid ranges; treated as unusable.")
                meta.pop("gps_lat", None)
    return meta, warnings


@router.post("/upload", status_code=status.HTTP_201_CREATED)
async def upload_media(
    request: Request,
    file: UploadFile = File(...),
    scenario_id: int = Form(...),
    kind: str = Form(...),
    name: Optional[str] = Form(default=None),
    metadata: Optional[str] = Form(default=None),
    is_simulated: bool = Form(default=False),
    db: Session = Depends(get_db),
    user: User = Depends(require("ingest")),
):
    if kind not in ALLOWED_KINDS:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Unsupported data kind '{kind}'.")
    scenario = db.get(Scenario, scenario_id)
    if not scenario:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Scenario not found.")
    if not limiter.allow(f"upload:{user.id}", limit=30, window_s=60):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many uploads. Try again shortly.")

    filename = _safe_filename(file.filename or "upload")
    suffix = Path(filename).suffix.lower()
    spec = ALLOWED_KINDS[kind]
    problems: List[str] = []
    if suffix not in spec["ext"]:
        problems.append(f"extension '{suffix or 'none'}' is not accepted for {kind}")
    if file.content_type and file.content_type.split(";")[0] not in spec["mime"]:
        problems.append(f"declared content type '{file.content_type}' is not accepted for {kind}")
    if problems:
        raise HTTPException(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            "Upload rejected: " + "; ".join(problems) + ". Accepted: " + ", ".join(sorted(spec["ext"])),
        )

    dest_dir = settings.storage_path / "uploads" / str(scenario_id)
    dest_dir.mkdir(parents=True, exist_ok=True)
    tmp_path = dest_dir / f".partial_{filename}"
    max_bytes = settings.max_upload_mb * 1024 * 1024
    hasher = hashlib.sha256()
    written = 0

    try:
        with tmp_path.open("wb") as out:
            while chunk := await file.read(1024 * 1024):
                written += len(chunk)
                if written > max_bytes:
                    raise HTTPException(
                        status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                        f"File exceeds the {settings.max_upload_mb} MB limit.",
                    )
                hasher.update(chunk)
                out.write(chunk)
        if written == 0:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Uploaded file is empty.")
        digest = hasher.hexdigest()

        duplicate = db.scalar(
            select(MediaAsset).where(MediaAsset.scenario_id == scenario_id, MediaAsset.sha256 == digest)
        )
        if duplicate:
            tmp_path.unlink(missing_ok=True)
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                f"Identical file already ingested as '{duplicate.original_name}' (asset #{duplicate.id}).",
            )

        sniffed = _sniff_kind(tmp_path)
        expected = {
            "uav_video": {"video"}, "uav_image": {"image", "geotiff"},
            "satellite_imagery": {"image", "geotiff"}, "geojson": {"json"}, "csv": {"csv"},
        }[kind]
        if sniffed not in expected:
            tmp_path.unlink(missing_ok=True)
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                f"File content ({sniffed}) does not match the declared kind '{kind}'. "
                "The file may be corrupted or mislabelled.",
            )

        final_path = dest_dir / f"{digest[:12]}_{filename}"
        shutil.move(str(tmp_path), final_path)
    except HTTPException:
        tmp_path.unlink(missing_ok=True)
        raise
    except Exception as exc:
        tmp_path.unlink(missing_ok=True)
        log.exception("Upload failed")
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, f"Upload failed ({type(exc).__name__}).")

    parsed_meta: dict = {}
    if metadata:
        try:
            parsed_meta = json.loads(metadata)
            if not isinstance(parsed_meta, dict):
                raise ValueError
        except Exception:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "metadata must be a JSON object, e.g. {\"gps_lat\": 18.52, \"altitude_m\": 90, "
                "\"yaw_deg\": 45, \"pitch_deg\": -60}",
            )
    parsed_meta = {k: v for k, v in parsed_meta.items() if v not in (None, "")}

    source = DataSource(
        scenario_id=scenario_id,
        name=name or Path(filename).stem.replace("_", " "),
        kind=kind,
        provider="user_upload",
        captured_at=_parse_dt(parsed_meta.get("captured_at")),
        is_simulated=is_simulated,
        provenance=f"Uploaded by {user.email} at {datetime.now(timezone.utc).isoformat()}",
        meta={"uploader": user.email, "content_type": file.content_type},
    )
    db.add(source)
    db.flush()

    asset = MediaAsset(
        scenario_id=scenario_id,
        source_id=source.id,
        original_name=filename,
        stored_path=str(final_path),
        mime_type=file.content_type or "application/octet-stream",
        size_bytes=written,
        sha256=digest,
        kind=kind,
        status="ready",
        meta=parsed_meta,
    )
    db.add(asset)
    db.flush()

    meta, warnings = _extract_media_meta(asset, sniffed)
    asset.meta = meta
    if warnings and asset.status == "ready":
        asset.status = "ready_with_warnings"
    db.commit()

    remote = storage_adapter.upload(str(final_path), f"{scenario.code}/{final_path.name}")
    record_audit(db, user, "ingestion.upload", "media_asset", asset.id,
                 f"{kind} '{filename}' ({written / 1024:.0f} KB)", request)

    return {
        "asset": media_out(asset),
        "warnings": warnings,
        "duplicate": False,
        "remote_copy": remote,
    }


def _parse_dt(value) -> Optional[datetime]:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


def media_out(a: MediaAsset) -> dict:
    meta = a.meta or {}
    warnings = []
    if a.status == "invalid":
        warnings.append(a.error or "File could not be decoded.")
    if a.kind in ("uav_video", "uav_image"):
        missing = [k for k in ("gps_lat", "gps_lon", "altitude_m", "yaw_deg", "pitch_deg") if meta.get(k) is None]
        if missing:
            warnings.append("Missing metadata: " + ", ".join(missing))
    return {
        "id": a.id,
        "scenario_id": a.scenario_id,
        "source_id": a.source_id,
        "name": a.original_name,
        "kind": a.kind,
        "mime_type": a.mime_type,
        "size_bytes": a.size_bytes,
        "status": a.status,
        "error": a.error,
        "sha256": a.sha256,
        "created_at": a.created_at.isoformat() if a.created_at else None,
        "meta": meta,
        "warnings": warnings,
        "url": f"/static/uploads/{a.scenario_id}/{Path(a.stored_path).name}",
        "annotated_url": next(
            (f"/static/annotated/{Path(p).name}" for p in _annotated_for(a)), None
        ),
    }


def _annotated_for(a: MediaAsset) -> List[str]:
    pattern = f"annotated_{a.id}_*.mp4"
    return [str(p) for p in sorted((settings.storage_path / "annotated").glob(pattern))]


@router.get("/media")
def list_media(
    scenario_id: int,
    kind: Optional[str] = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    query = select(MediaAsset).where(MediaAsset.scenario_id == scenario_id).order_by(MediaAsset.id.desc())
    if kind:
        query = query.where(MediaAsset.kind == kind)
    assets = db.scalars(query).all()
    return {"items": [media_out(a) for a in assets], "total": len(assets)}


@router.get("/sources")
def list_sources(
    scenario_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    sources = db.scalars(
        select(DataSource).where(DataSource.scenario_id == scenario_id).order_by(DataSource.id.desc())
    ).all()
    out = []
    for s in sources:
        media = db.scalars(select(MediaAsset).where(MediaAsset.source_id == s.id)).all()
        out.append({
            "id": s.id,
            "name": s.name,
            "kind": s.kind,
            "provider": s.provider,
            "is_simulated": s.is_simulated,
            "provenance": s.provenance,
            "captured_at": s.captured_at.isoformat() if s.captured_at else None,
            "media_count": len(media),
            "media": [media_out(m) for m in media],
        })
    return {"items": out, "total": len(out)}


@router.post("/media/{media_id}/retry")
def retry_media(
    media_id: int,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require("ingest")),
):
    asset = db.get(MediaAsset, media_id)
    if not asset:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Media asset not found.")
    if not Path(asset.stored_path).exists():
        raise HTTPException(status.HTTP_410_GONE, "Stored file is missing. Re-upload it.")
    asset.status = "ready"
    asset.error = None
    meta, warnings = _extract_media_meta(asset, _sniff_kind(Path(asset.stored_path)))
    asset.meta = meta
    if warnings and asset.status == "ready":
        asset.status = "ready_with_warnings"
    db.commit()
    record_audit(db, user, "ingestion.retry", "media_asset", asset.id, f"Re-probed {asset.original_name}", request)
    return {"asset": media_out(asset), "warnings": warnings}


@router.post("/media/{media_id}/import-features")
def import_vector_features(
    media_id: int,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require("ingest")),
):
    """Parse an uploaded GeoJSON/CSV into building/area features for analysis."""
    asset = db.get(MediaAsset, media_id)
    if not asset:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Media asset not found.")
    if asset.kind not in ("geojson", "csv"):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Only GeoJSON or CSV assets can be imported as features.")
    path = Path(asset.stored_path)
    created = 0
    skipped = 0
    try:
        if asset.kind == "geojson":
            data = json.loads(path.read_text(encoding="utf-8"))
            features = data.get("features", []) if data.get("type") == "FeatureCollection" else [data]
            for feat in features:
                geometry = feat.get("geometry") or {}
                if geometry.get("type") not in ("Polygon", "MultiPolygon", "Point", "LineString"):
                    skipped += 1
                    continue
                props = feat.get("properties") or {}
                ftype = str(props.get("feature_type") or props.get("type") or "building")
                lat, lon = _geometry_centroid(geometry)
                db.add(MapFeature(
                    scenario_id=asset.scenario_id, feature_type=ftype,
                    name=str(props.get("name") or f"{ftype.title()} {created + 1}")[:150],
                    geometry=geometry, properties=props, lat=lat, lon=lon,
                ))
                created += 1
        else:
            text = path.read_text(encoding="utf-8-sig")
            reader = csv.DictReader(io.StringIO(text))
            for row in reader:
                try:
                    lat = float(row.get("lat") or row.get("latitude") or "")
                    lon = float(row.get("lon") or row.get("longitude") or "")
                except (TypeError, ValueError):
                    skipped += 1
                    continue
                ftype = (row.get("feature_type") or row.get("type") or "building").strip() or "building"
                db.add(MapFeature(
                    scenario_id=asset.scenario_id, feature_type=ftype,
                    name=(row.get("name") or f"{ftype.title()} {created + 1}")[:150],
                    geometry={"type": "Point", "coordinates": [lon, lat]},
                    properties={k: v for k, v in row.items() if v not in (None, "")},
                    lat=lat, lon=lon,
                ))
                created += 1
        db.commit()
    except Exception as exc:
        db.rollback()
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            f"Feature import failed: {type(exc).__name__} — check the geometry schema.")
    record_audit(db, user, "ingestion.import_features", "media_asset", asset.id,
                 f"{created} features imported, {skipped} skipped", request)
    return {"created": created, "skipped": skipped}


def _geometry_centroid(geometry: dict) -> tuple[Optional[float], Optional[float]]:
    coords = geometry.get("coordinates")
    if not coords:
        return None, None
    pts: List[tuple[float, float]] = []

    def collect(node):
        if isinstance(node, (int, float)):
            return
        if isinstance(node, list) and len(node) == 2 and all(isinstance(v, (int, float)) for v in node):
            pts.append((float(node[1]), float(node[0])))
        elif isinstance(node, list):
            for child in node:
                collect(child)

    collect(coords)
    if not pts:
        return None, None
    return sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)

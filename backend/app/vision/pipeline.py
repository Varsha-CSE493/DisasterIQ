"""End-to-end vision job: frames -> detections -> tracking -> annotated media."""

from __future__ import annotations

import time
import uuid
from pathlib import Path
from typing import Callable, List, Optional

import cv2
import numpy as np

from app.core.config import settings
from app.core.logging import get_logger
from app.database.models import Detection, MediaAsset, ProcessingJob
from app.vision.annotate import annotate_frame
from app.vision.engine import (
    DetectionResult,
    ModelUnavailable,
    detect,
    model_info,
    summarise,
)
from app.vision.tracker import IoUTracker

log = get_logger(__name__)
ProgressCb = Callable[[float, str], None]


def probe_media(path: str) -> dict:
    """Technical metadata for a video or image without decoding everything."""
    p = Path(path)
    if not p.exists():
        return {"valid": False, "error": "File missing on disk"}
    cap = cv2.VideoCapture(str(p))
    if not cap.isOpened():
        return {"valid": False, "error": "Unsupported or corrupted media (decoder could not open file)"}
    meta = {
        "valid": True,
        "width": int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)),
        "height": int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)),
        "fps": round(float(cap.get(cv2.CAP_PROP_FPS) or 0.0), 3),
        "frame_count": int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0),
        "fourcc": int(cap.get(cv2.CAP_PROP_FOURCC) or 0),
    }
    frames = meta["frame_count"]
    meta["is_video"] = frames > 1
    meta["duration_s"] = round(frames / meta["fps"], 2) if meta["fps"] else 0.0
    cap.release()
    return meta


def _extract_frames(path: str, stride: int, max_frames: int, progress: Optional[ProgressCb] = None):
    cap = cv2.VideoCapture(path)
    if not cap.isOpened():
        raise ValueError("Could not open media for frame extraction")
    fps = float(cap.get(cv2.CAP_PROP_FPS) or 25.0)
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    frames: List[np.ndarray] = []
    times: List[float] = []
    idx = 0
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        if idx % stride == 0:
            frames.append(frame)
            times.append(idx / fps if fps else 0.0)
            if len(frames) >= max_frames:
                break
            if progress and total and len(frames) % 10 == 0:
                progress(min(0.55, 0.55 * (idx / total)), f"Extracted {len(frames)} frames")
        idx += 1
    cap.release()
    return frames, times, fps


def _write_video(out_path: Path, frames: List[np.ndarray], annotated: List[np.ndarray], fps: float) -> bool:
    if not annotated:
        return False
    h, w = annotated[0].shape[:2]
    out_fps = max(1.0, min(fps or 8.0, 30.0))
    writer = cv2.VideoWriter(str(out_path), cv2.VideoWriter_fourcc(*"mp4v"), out_fps, (w, h))
    if not writer.isOpened():
        return False
    for frame in annotated:
        writer.write(frame)
    writer.release()
    return out_path.exists() and out_path.stat().st_size > 0


def _reference_annotations(media: MediaAsset) -> Optional[List[DetectionResult]]:
    """Pre-labelled annotations shipped with the demo dataset.

    These are *not* model output; they are marked as reference annotations and
    only used when the inference stack is unavailable, so the demo remains
    inspectable without misrepresenting a detector run.
    """
    meta = media.meta or {}
    refs = meta.get("reference_annotations")
    if not refs:
        return None
    results: List[DetectionResult] = []
    for item in refs:
        results.append(
            DetectionResult(
                class_name=item.get("class_name", "person"),
                confidence=float(item.get("confidence", 0.9)),
                bbox=[float(v) for v in item["bbox"]],
                track_id=item.get("track_id"),
                frame_index=int(item.get("frame_index", 0)),
                video_time_s=float(item.get("video_time_s", 0.0)),
            )
        )
    return results


def run_vision_pipeline(
    media: MediaAsset,
    params: dict,
    annotated_dir: Path,
    frame_dir: Path,
    progress: ProgressCb,
) -> dict:
    started = time.perf_counter()
    conf = float(params.get("confidence", settings.vision_conf_threshold))
    iou_thr = float(params.get("iou", settings.vision_iou_threshold))
    stride = max(1, int(params.get("frame_stride", settings.vision_frame_stride)))
    max_frames = max(1, min(int(params.get("max_frames", 90)), 600))

    probe = probe_media(media.stored_path)
    if not probe.get("valid"):
        raise ValueError(probe.get("error", "Invalid media"))

    annotated_dir.mkdir(parents=True, exist_ok=True)
    frame_dir.mkdir(parents=True, exist_ok=True)

    info = model_info()
    detections: List[DetectionResult] = []
    detection_source = "model_inference"
    notes: List[str] = []
    frames: List[np.ndarray] = []
    times: List[float] = []
    per_frame: List[List[DetectionResult]] = []
    tracks_summary: dict = {}

    if info.available:
        progress(0.05, "Extracting frames")
        frames, times, fps = _extract_frames(media.stored_path, stride, max_frames, progress)
        if not frames:
            raise ValueError("No decodable frames found in media")
        tracker = IoUTracker(max_age=max(6, stride * 3))
        progress(0.55, f"Running {info.model_name} on {len(frames)} frames")
        for i, frame in enumerate(frames):
            dets = detect(frame, conf, iou_thr)
            dets = tracker.update(dets, i)
            for d in dets:
                d.frame_index = i
                d.video_time_s = times[i] if i < len(times) else 0.0
            per_frame.append(dets)
            progress(0.55 + 0.30 * (i + 1) / len(frames), f"Inference {i + 1}/{len(frames)}")
        unique = tracker.unique_objects(min_hits=1 if len(frames) <= 2 else 2)
        tracks_summary = {
            "unique_objects": len(unique),
            "by_class": {},
            "note": "Unique tracks with >=2 hits (dedupe across frames).",
        }
        for t in unique:
            tracks_summary["by_class"][t.class_name] = tracks_summary["by_class"].get(t.class_name, 0) + 1
            best = DetectionResult(
                class_name=t.class_name,
                confidence=t.best_confidence,
                bbox=t.bbox,
                track_id=t.track_id,
                frame_index=t.last_frame,
            )
            detections.append(best)
        annotated = [
            annotate_frame(
                frames[i],
                per_frame[i],
                header=f"DisasterIQ | {media.original_name}",
                footer=f"frame {i + 1}/{len(frames)} | {times[i]:.1f}s | model {info.model_name}",
            )
            for i in range(len(frames))
        ]
    else:
        refs = _reference_annotations(media)
        if not refs or not settings.demo_allow_reference_annotations:
            raise ModelUnavailable(info.reason)
        detection_source = "reference_annotation"
        notes.append(
            "Detector unavailable: showing the dataset's reference annotations, not live inference. "
            + info.install_hint
        )
        detections = refs
        frames, times, fps = _extract_frames(media.stored_path, max(stride, 4), max_frames)
        if not frames:
            raise ValueError("No decodable frames found in media")
        per_frame = [[d for d in refs if d.frame_index == i] for i in range(len(frames))]
        annotated = [
            annotate_frame(
                frames[i],
                per_frame[i],
                header="DisasterIQ | REFERENCE ANNOTATIONS (no model run)",
                footer=f"frame {i + 1}/{len(frames)} | dataset reference labels",
            )
            for i in range(len(frames))
        ]

    progress(0.88, "Rendering annotated media")
    stamp = uuid.uuid4().hex[:8]
    annotated_path = annotated_dir / f"annotated_{media.id}_{stamp}.mp4"
    saved_video = _write_video(annotated_path, frames, annotated, probe.get("fps") or 8.0)

    thumbs: List[str] = []
    ranked = sorted(range(len(frames)), key=lambda i: -len(per_frame[i]))[:4]
    for n, i in enumerate(ranked):
        thumb_path = frame_dir / f"thumb_{media.id}_{stamp}_{n}.jpg"
        cv2.imwrite(str(thumb_path), annotated[i], [cv2.IMWRITE_JPEG_QUALITY, 82])
        thumbs.append(str(thumb_path))
    if not thumbs and annotated:
        thumb_path = frame_dir / f"thumb_{media.id}_{stamp}.jpg"
        cv2.imwrite(str(thumb_path), annotated[0], [cv2.IMWRITE_JPEG_QUALITY, 82])
        thumbs.append(str(thumb_path))

    duration_ms = (time.perf_counter() - started) * 1000.0
    summary = summarise(detections)
    summary.update(
        {
            "detection_source": detection_source,
            "model": info.model_name if info.available else "unavailable",
            "model_available": info.available,
            "frames_processed": len(frames),
            "frame_stride": stride,
            "unique_objects": tracks_summary.get("unique_objects", len(detections)),
            "unique_by_class": tracks_summary.get("by_class", summary["by_class"]),
            "duration_ms": round(duration_ms, 1),
            "fps": probe.get("fps"),
            "resolution": f"{probe.get('width')}x{probe.get('height')}",
            "annotated_video": str(annotated_path) if saved_video else None,
            "thumbnails": thumbs,
            "notes": notes,
            "confidence_threshold": conf,
            "iou_threshold": iou_thr,
        }
    )
    return summary


def persist_detections(job: ProcessingJob, media: MediaAsset, detections: List[dict], source: str, model_name: str):
    """Convert result dicts into ORM rows (caller owns the session)."""
    raise NotImplementedError  # handled in workers/tasks.py to keep this module ORM-free

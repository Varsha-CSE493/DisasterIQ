"""Lightweight multi-object tracker (class-aware IoU association).

Used to avoid counting the same vehicle in every frame of a UAV clip. It is a
greedy IoU tracker with max-age persistence, sufficient for short clips and
cheap enough to run inline with inference.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List

from app.vision.engine import DetectionResult


def iou(a: List[float], b: List[float]) -> float:
    ax1, ay1, ax2, ay2 = a
    bx1, by1, bx2, by2 = b
    ix1, iy1 = max(ax1, bx1), max(ay1, by1)
    ix2, iy2 = min(ax2, bx2), min(ay2, by2)
    iw, ih = max(0.0, ix2 - ix1), max(0.0, iy2 - iy1)
    inter = iw * ih
    if inter <= 0:
        return 0.0
    area_a = max(0.0, ax2 - ax1) * max(0.0, ay2 - ay1)
    area_b = max(0.0, bx2 - bx1) * max(0.0, by2 - by1)
    union = area_a + area_b - inter
    return inter / union if union > 0 else 0.0


@dataclass
class Track:
    track_id: int
    class_name: str
    bbox: List[float]
    confidence: float
    age: int = 0
    hits: int = 1
    first_frame: int = 0
    last_frame: int = 0
    best_confidence: float = 0.0
    history: List[List[float]] = field(default_factory=list)


class IoUTracker:
    def __init__(self, iou_threshold: float = 0.3, max_age: int = 12) -> None:
        self.iou_threshold = iou_threshold
        self.max_age = max_age
        self.tracks: Dict[int, Track] = {}
        self._next_id = 1

    def update(self, detections: List[DetectionResult], frame_index: int) -> List[DetectionResult]:
        for t in self.tracks.values():
            t.age += 1

        candidates = sorted(detections, key=lambda d: -d.confidence)
        used_tracks: set[int] = set()

        for det in candidates:
            best_id, best_iou = None, self.iou_threshold
            for tid, track in self.tracks.items():
                if tid in used_tracks or track.class_name != det.class_name:
                    continue
                score = iou(track.bbox, det.bbox)
                if score > best_iou:
                    best_id, best_iou = tid, score
            if best_id is not None:
                track = self.tracks[best_id]
                track.bbox = det.bbox
                track.confidence = det.confidence
                track.best_confidence = max(track.best_confidence, det.confidence)
                track.age = 0
                track.hits += 1
                track.last_frame = frame_index
                track.history.append(det.bbox)
                det.track_id = best_id
                used_tracks.add(best_id)
            else:
                tid = self._next_id
                self._next_id += 1
                self.tracks[tid] = Track(
                    track_id=tid,
                    class_name=det.class_name,
                    bbox=det.bbox,
                    confidence=det.confidence,
                    first_frame=frame_index,
                    last_frame=frame_index,
                    best_confidence=det.confidence,
                    history=[det.bbox],
                )
                det.track_id = tid
                used_tracks.add(tid)

        for tid in [t for t, tr in self.tracks.items() if tr.age > self.max_age]:
            del self.tracks[tid]
        return detections

    def unique_objects(self, min_hits: int = 2) -> List[Track]:
        """Tracks seen at least ``min_hits`` times, used as the deduplicated count."""
        return [t for t in self.tracks.values() if t.hits >= min_hits]

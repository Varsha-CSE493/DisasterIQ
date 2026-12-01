"""Annotation rendering for images and video frames."""

from __future__ import annotations

from typing import List, Optional, Sequence

import cv2
import numpy as np

from app.vision.engine import DetectionResult

PALETTE = {
    "person": (74, 94, 140),  # amber-ish in BGR
    "car": (96, 130, 90),
    "truck": (110, 148, 96),
    "bus": (120, 160, 100),
    "motorcycle": (120, 120, 90),
    "bicycle": (120, 120, 90),
    "boat": (40, 160, 210),
}
DEFAULT_COLOUR = (150, 120, 80)


def colour_for(class_name: str) -> tuple[int, int, int]:
    return PALETTE.get(class_name, DEFAULT_COLOUR)


def annotate_frame(
    frame: np.ndarray,
    detections: Sequence[DetectionResult],
    header: Optional[str] = None,
    footer: Optional[str] = None,
) -> np.ndarray:
    out = frame.copy()
    h, w = out.shape[:2]
    thickness = max(2, int(round(w / 640)))
    font_scale = max(0.4, w / 1600)

    for det in detections:
        x1, y1, x2, y2 = (int(round(v)) for v in det.bbox)
        colour = colour_for(det.class_name)
        cv2.rectangle(out, (x1, y1), (x2, y2), colour, thickness)
        label = f"{det.class_name} {det.confidence:.2f}"
        if det.track_id is not None:
            label += f" #{det.track_id}"
        (tw, th), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, font_scale, 1)
        cv2.rectangle(out, (x1, max(0, y1 - th - 6)), (x1 + tw + 6, y1), colour, -1)
        cv2.putText(
            out,
            label,
            (x1 + 3, max(th + 1, y1 - 4)),
            cv2.FONT_HERSHEY_SIMPLEX,
            font_scale,
            (255, 255, 255),
            1,
            cv2.LINE_AA,
        )
        cv2.circle(out, (int(det.centre[0]), int(det.centre[1])), 3, (255, 255, 255), -1)

    bar_h = max(28, int(h * 0.05))
    overlay = out.copy()
    cv2.rectangle(overlay, (0, 0), (w, bar_h), (32, 27, 15), -1)
    cv2.addWeighted(overlay, 0.72, out, 0.28, 0, out)
    if header:
        cv2.putText(
            out, header, (12, int(bar_h * 0.7)), cv2.FONT_HERSHEY_SIMPLEX,
            font_scale * 1.05, (240, 240, 240), 2, cv2.LINE_AA,
        )
    if footer:
        cv2.putText(
            out, footer, (12, h - 12), cv2.FONT_HERSHEY_SIMPLEX,
            font_scale, (240, 240, 240), 1, cv2.LINE_AA,
        )
    return out


def scene_thumbnail(frame: np.ndarray, max_width: int = 320) -> np.ndarray:
    scale = max_width / float(frame.shape[1]) if frame.shape[1] > max_width else 1.0
    if scale < 1.0:
        return cv2.resize(frame, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    return frame


def annotated_thumbnails(
    frames: List[np.ndarray], detections_per_frame: List[List[DetectionResult]], limit: int = 4
) -> List[np.ndarray]:
    """Pick evenly spaced annotated frames for the media gallery."""
    if not frames:
        return []
    picks = [int(i * (len(frames) - 1) / max(1, limit - 1)) for i in range(limit)] if len(frames) > limit else range(len(frames))
    out = []
    for idx in picks:
        idx = min(idx, len(frames) - 1)
        out.append(scene_thumbnail(annotate_frame(frames[idx], detections_per_frame[idx])))
    return out

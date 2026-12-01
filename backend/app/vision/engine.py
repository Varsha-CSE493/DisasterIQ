"""Object detection engine.

Real inference through Ultralytics YOLO when the package and weights are
present. When they are not, the engine reports ``available=False`` with an
explicit install step instead of inventing detections.
"""

from __future__ import annotations

import importlib.util
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np

from app.core.config import BACKEND_ROOT, settings
from app.core.logging import get_logger

log = get_logger(__name__)

# COCO indices that matter for disaster response, mapped to platform classes.
COCO_CLASS_MAP: Dict[int, str] = {
    0: "person",
    1: "bicycle",
    2: "car",
    3: "motorcycle",
    5: "bus",
    7: "truck",
    8: "boat",
    9: "traffic_light",
    11: "fire_hydrant",
}
# Vehicles collapse to a family so scoring rules can reason about them.
CLASS_FAMILY: Dict[str, str] = {
    "person": "person",
    "car": "vehicle",
    "truck": "vehicle",
    "bus": "vehicle",
    "motorcycle": "vehicle",
    "bicycle": "vehicle",
    "boat": "vehicle",
    "traffic_light": "infrastructure",
    "fire_hydrant": "infrastructure",
}


class ModelUnavailable(RuntimeError):
    """Raised when inference is requested without a usable model backend."""


@dataclass
class DetectionResult:
    class_name: str
    confidence: float
    bbox: List[float]  # x1, y1, x2, y2 in pixels
    track_id: Optional[int] = None
    frame_index: int = 0
    video_time_s: float = 0.0

    @property
    def family(self) -> str:
        return CLASS_FAMILY.get(self.class_name, "other")

    @property
    def centre(self) -> tuple[float, float]:
        x1, y1, x2, y2 = self.bbox
        return (x1 + x2) / 2.0, (y1 + y2) / 2.0

    def to_dict(self) -> dict:
        return {
            "class_name": self.class_name,
            "family": self.family,
            "confidence": round(float(self.confidence), 4),
            "bbox": [round(float(v), 2) for v in self.bbox],
            "track_id": self.track_id,
            "frame_index": self.frame_index,
            "video_time_s": round(self.video_time_s, 3),
        }


@dataclass
class ModelInfo:
    available: bool
    backend: str
    model_name: str
    reason: str = ""
    install_hint: str = ""
    classes: List[str] = field(default_factory=list)
    device: str = "cpu"
    propeller_classes: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "available": self.available,
            "backend": self.backend,
            "model_name": self.model_name,
            "reason": self.reason,
            "install_hint": self.install_hint,
            "classes": self.classes,
            "device": self.device,
            "detection_source": "model_inference" if self.available else "unavailable",
        }


def _weights_path() -> Optional[Path]:
    p = Path(settings.yolo_model_path)
    if p.is_absolute() and p.exists():
        return p
    for candidate in (BACKEND_ROOT / "models" / p.name, BACKEND_ROOT / p.name):
        if candidate.exists():
            return candidate
    return None


@lru_cache(maxsize=1)
def model_info() -> ModelInfo:
    has_ultralytics = importlib.util.find_spec("ultralytics") is not None
    if not has_ultralytics:
        return ModelInfo(
            available=False,
            backend="unavailable",
            model_name=settings.yolo_model_path,
            reason=(
                "Ultralytics/torch is not installed, so no learned detector is available. "
                "The platform will not fabricate detections."
            ),
            install_hint=(
                "Install the vision stack: "
                "backend/.venv/Scripts/python.exe -m pip install -r backend/requirements-vision.txt"
            ),
            classes=[],
        )
    weights = _weights_path()
    return ModelInfo(
        available=True,
        backend="ultralytics_yolo",
        model_name=weights.name if weights else settings.yolo_model_path,
        reason=(
            f"Weights resolved at {weights}" if weights else "Weights resolved by Ultralytics (downloads on first run)."
        ),
        classes=sorted(set(COCO_CLASS_MAP.values())),
        propeller_classes=["person", "vehicle"],
    )


@lru_cache(maxsize=2)
def _load_model(weights: str):
    from ultralytics import YOLO  # imported lazily: heavy dependency

    path = str(_weights_path() or weights)
    log.info("Loading YOLO model from %s", path)
    model = YOLO(path)
    return model


def detect(
    image: np.ndarray,
    confidence: Optional[float] = None,
    iou: Optional[float] = None,
    max_detections: int = 300,
) -> List[DetectionResult]:
    """Run detection on a BGR image. Raises ModelUnavailable without a backend."""
    info = model_info()
    if not info.available:
        raise ModelUnavailable(info.reason)

    conf = settings.vision_conf_threshold if confidence is None else float(confidence)
    iou_thr = settings.vision_iou_threshold if iou is None else float(iou)
    model = _load_model(settings.yolo_model_path)
    results = model.predict(
        source=image, conf=conf, iou=iou_thr, max_det=max_detections, verbose=False
    )

    detections: List[DetectionResult] = []
    for result in results:
        boxes = getattr(result, "boxes", None)
        if boxes is None:
            continue
        for box in boxes:
            cls_id = int(box.cls[0])
            label = COCO_CLASS_MAP.get(cls_id)
            if label is None:
                continue
            xyxy = [float(v) for v in box.xyxy[0].tolist()]
            detections.append(
                DetectionResult(
                    class_name=label,
                    confidence=float(box.conf[0]),
                    bbox=xyxy,
                )
            )
    return detections


def summarise(detections: List[DetectionResult]) -> Dict[str, Any]:
    by_class: Dict[str, int] = {}
    by_family: Dict[str, int] = {}
    confidences: List[float] = []
    for d in detections:
        by_class[d.class_name] = by_class.get(d.class_name, 0) + 1
        by_family[d.family] = by_family.get(d.family, 0) + 1
        confidences.append(d.confidence)
    return {
        "total": len(detections),
        "by_class": dict(sorted(by_class.items(), key=lambda kv: -kv[1])),
        "by_family": dict(sorted(by_family.items(), key=lambda kv: -kv[1])),
        "mean_confidence": round(sum(confidences) / len(confidences), 4) if confidences else 0.0,
    }

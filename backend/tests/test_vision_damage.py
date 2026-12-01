"""Vision pipeline components and damage screening."""

from __future__ import annotations

import numpy as np
import pytest

from app.damage.analyzer import assess_region, classify_severity, detect_flood, mask_to_geojson
from app.vision.annotate import annotate_frame
from app.vision.engine import CLASS_FAMILY, DetectionResult, ModelUnavailable, detect, model_info, summarise
from app.vision.tracker import IoUTracker, iou


def _det(cls="car", conf=0.8, bbox=(10, 10, 60, 40)):
    return DetectionResult(class_name=cls, confidence=conf, bbox=list(bbox))


def test_iou_basic():
    assert iou([0, 0, 10, 10], [0, 0, 10, 10]) == pytest.approx(1.0)
    assert iou([0, 0, 10, 10], [20, 20, 30, 30]) == 0.0


def test_tracker_dedupes_same_object_across_frames():
    tracker = IoUTracker(iou_threshold=0.3, max_age=5)
    ids = set()
    for i in range(6):
        dets = tracker.update([_det(bbox=(100 + i, 100, 160 + i, 140))], i)
        ids.add(dets[0].track_id)
    assert len(ids) == 1, "a slowly moving car must keep one track id"
    assert len(tracker.unique_objects(min_hits=2)) == 1


def test_tracker_separates_distinct_objects_and_classes():
    tracker = IoUTracker()
    dets = tracker.update([_det("car", bbox=(0, 0, 40, 30)), _det("person", bbox=(0, 0, 40, 30))], 0)
    assert dets[0].track_id != dets[1].track_id


def test_class_families_are_defined():
    assert CLASS_FAMILY["person"] == "person"
    assert CLASS_FAMILY["truck"] == "vehicle"


def test_summary_counts_and_confidence():
    s = summarise([_det("car", 0.9), _det("person", 0.6), _det("truck", 0.7)])
    assert s["total"] == 3
    assert s["by_family"] == {"vehicle": 2, "person": 1}
    assert s["mean_confidence"] == pytest.approx(0.7333, abs=1e-3)


def test_annotation_preserves_shape_and_draws():
    frame = np.zeros((240, 320, 3), dtype=np.uint8)
    out = annotate_frame(frame, [_det(bbox=(20, 20, 120, 100))], header="test", footer="footer")
    assert out.shape == frame.shape
    assert out.sum() > 0
    assert not frame.any(), "source frame must not be mutated"


def test_model_availability_is_reported_honestly():
    info = model_info()
    if info.available:
        assert info.backend == "ultralytics_yolo"
    else:
        assert "not installed" in info.reason.lower() or "Ultralytics" in info.reason
        assert info.install_hint
        with pytest.raises(ModelUnavailable):
            detect(np.zeros((64, 64, 3), dtype=np.uint8))


# ------------------------------------------------------------------ damage
def _pair():
    before = np.full((200, 240, 3), (70, 95, 66), dtype=np.uint8)
    after = before.copy()
    after[80:160, 90:200] = (52, 68, 44)  # dark, blue-ish standing water
    return before, after


def test_flood_detection_finds_water():
    before, after = _pair()
    result = detect_flood(before, after)
    assert result.flood_fraction > 0.05
    assert result.water_fraction > 0.1
    assert result.polygons_px, "expected at least one flood polygon"
    assert result.thresholds["water_threshold"] > 0


def test_identical_images_have_no_flood():
    before, _ = _pair()
    result = detect_flood(before, before.copy())
    assert result.flood_fraction < 0.01


def test_severity_increases_with_evidence():
    none_label, none_conf, _ = classify_severity(0.01, 0.0, 0.0)
    severe_label, severe_conf, evidence = classify_severity(0.35, 0.9, 0.4)
    assert none_label == "no_visible_damage"
    assert severe_label == "severe_suspected_damage"
    assert severe_conf > 0.5
    assert any("Water coverage" in e for e in evidence)


def test_region_assessment_is_traceable():
    before, after = _pair()
    flood = detect_flood(before, after)
    result = assess_region(before, after, flood)
    assert result["severity_class"] in {
        "no_visible_damage", "minor_suspected_damage", "moderate_suspected_damage",
        "severe_suspected_damage", "uncertain_needs_verification",
    }
    assert 0 <= result["confidence"] <= 1
    assert result["evidence"]["statements"]
    assert "unsupervised" in result["method"]
    assert "field verification" in result["uncertainty"].lower()


def test_flood_geojson_uses_image_bounds():
    before, after = _pair()
    flood = detect_flood(before, after)
    geojson = mask_to_geojson(flood.polygons_px, after.shape[:2], [76.40, 9.49, 76.42, 9.50])
    assert geojson["type"] == "FeatureCollection"
    assert geojson["features"]
    lon, lat = geojson["features"][0]["geometry"]["coordinates"][0][0]
    assert 76.40 <= lon <= 76.42 and 9.49 <= lat <= 9.50

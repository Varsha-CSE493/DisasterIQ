"""Flood extent and building-damage analysis from before/after imagery.

Method (deliberately transparent about its limits):
1. Water index  W = (B - R) / (B + R) computed per pixel on aligned pairs.
2. Change score C = max(0, brightness_before - brightness_after) / 255, which
   captures the darkening that standing water and debris cause.
3. Flood mask = (W_after > tau_w) & (C > tau_c), cleaned with morphological
   opening/closing and a minimum connected-component area.
4. Building severity = f(mean change score inside the footprint, flood
   coverage of the footprint), mapped to the five assessment classes.

This is an unsupervised, physically-motivated screen — not a trained damage
classifier — and every output carries that provenance.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np

DAMAGE_CLASSES = [
    "no_visible_damage",
    "minor_suspected_damage",
    "moderate_suspected_damage",
    "severe_suspected_damage",
    "uncertain_needs_verification",
]

CLASS_LABELS = {
    "no_visible_damage": "No visible damage",
    "minor_suspected_damage": "Minor suspected damage",
    "moderate_suspected_damage": "Moderate suspected damage",
    "severe_suspected_damage": "Severe suspected damage",
    "uncertain_needs_verification": "Uncertain — requires verification",
}


@dataclass
class FloodResult:
    flood_fraction: float
    water_fraction: float
    change_fraction: float
    mask: np.ndarray
    polygons_px: List[np.ndarray]
    thresholds: Dict[str, float]
    method: str = "water_index_plus_brightness_change"

    def to_dict(self) -> dict:
        return {
            "flood_fraction": round(self.flood_fraction, 4),
            "water_fraction": round(self.water_fraction, 4),
            "change_fraction": round(self.change_fraction, 4),
            "polygon_count": len(self.polygons_px),
            "thresholds": self.thresholds,
            "method": self.method,
        }


def _water_index(bgr: np.ndarray) -> np.ndarray:
    b, g, r = bgr[:, :, 0].astype(np.float32), bgr[:, :, 1].astype(np.float32), bgr[:, :, 2].astype(np.float32)
    denom = np.maximum(b + r, 1.0)
    return (b - r) / denom


def _align(before: np.ndarray, after: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    if before.shape[:2] != after.shape[:2]:
        after = cv2.resize(after, (before.shape[1], before.shape[0]), interpolation=cv2.INTER_AREA)
    return before, after


def detect_flood(
    before_bgr: np.ndarray,
    after_bgr: np.ndarray,
    water_threshold: float = 0.06,
    change_threshold: float = 0.055,
    min_area_px: int = 400,
) -> FloodResult:
    before, after = _align(before_bgr, after_bgr)
    w_after = _water_index(after)
    bright_before = before.mean(axis=2) / 255.0
    bright_after = after.mean(axis=2) / 255.0
    change = np.clip(bright_before - bright_after, 0.0, 1.0)

    water = w_after > water_threshold
    flood = (water & (change > change_threshold)).astype(np.uint8)
    kernel = np.ones((3, 3), np.uint8)
    flood = cv2.morphologyEx(flood, cv2.MORPH_OPEN, kernel, iterations=2)
    flood = cv2.morphologyEx(flood, cv2.MORPH_CLOSE, kernel, iterations=3)

    mask = np.zeros_like(flood)
    contours, _ = cv2.findContours(flood, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    kept: List[np.ndarray] = []
    for c in contours:
        if cv2.contourArea(c) < min_area_px:
            continue
        kept.append(c)
        cv2.drawContours(mask, [c], -1, 255, -1)

    total = after.shape[0] * after.shape[1]
    return FloodResult(
        flood_fraction=float(mask.sum() / 255.0) / total,
        water_fraction=float(water.mean()),
        change_fraction=float((change > change_threshold).mean()),
        mask=mask,
        polygons_px=kept,
        thresholds={
            "water_threshold": water_threshold,
            "change_threshold": change_threshold,
            "min_area_px": min_area_px,
        },
    )


def classify_severity(change_score: float, flood_coverage: float, texture_drop: float) -> Tuple[str, float, List[str]]:
    """Map measured evidence to a damage class with an explicit confidence."""
    evidence: List[str] = []
    score = 0.0
    if flood_coverage > 0.6:
        score += 2.0
        evidence.append(f"Water coverage inside footprint: {flood_coverage:.0%}")
    elif flood_coverage > 0.25:
        score += 1.0
        evidence.append(f"Partial water coverage: {flood_coverage:.0%}")
    else:
        evidence.append(f"Limited water coverage: {flood_coverage:.0%}")

    if change_score > 0.20:
        score += 2.0
        evidence.append(f"Strong brightness change pre/post: {change_score:.2f}")
    elif change_score > 0.10:
        score += 1.0
        evidence.append(f"Moderate brightness change pre/post: {change_score:.2f}")
    else:
        evidence.append(f"Low brightness change: {change_score:.2f}")

    if texture_drop > 0.25:
        score += 1.0
        evidence.append(f"Structural detail loss (edge density drop): {texture_drop:.2f}")

    if score >= 4.0:
        label, conf = "severe_suspected_damage", 0.72
    elif score >= 2.6:
        label, conf = "moderate_suspected_damage", 0.63
    elif score >= 1.2:
        label, conf = "minor_suspected_damage", 0.55
    elif score <= 0.2 and flood_coverage < 0.05:
        label, conf = "no_visible_damage", 0.6
    else:
        label, conf = "uncertain_needs_verification", 0.4

    # Confidence drops when the evidence is weak or mixed.
    conf = max(0.25, min(0.9, conf - abs(score - 2.5) * 0.02))
    return label, round(conf, 3), evidence


def _edge_density(gray: np.ndarray) -> float:
    edges = cv2.Canny(gray, 60, 140)
    return float(edges.mean() / 255.0)


def assess_region(
    before_bgr: np.ndarray,
    after_bgr: np.ndarray,
    flood: FloodResult,
    polygon_px: Optional[np.ndarray] = None,
) -> dict:
    """Damage assessment for one region (whole image or a masked footprint)."""
    before, after = _align(before_bgr, after_bgr)
    region = np.ones(after.shape[:2], dtype=np.uint8) * 255
    if polygon_px is not None and len(polygon_px) >= 3:
        region = np.zeros(after.shape[:2], dtype=np.uint8)
        cv2.fillPoly(region, [polygon_px.astype(np.int32)], 255)
    sel = region > 0

    g_before = cv2.cvtColor(before, cv2.COLOR_BGR2GRAY)
    g_after = cv2.cvtColor(after, cv2.COLOR_BGR2GRAY)
    change_score = float(np.clip(
        (g_before[sel].mean() - g_after[sel].mean()) / 255.0, 0.0, 1.0
    )) if sel.any() else 0.0
    flood_coverage = float((flood.mask[sel] > 0).mean()) if sel.any() else 0.0
    tex_before = _edge_density(g_before)
    tex_after = _edge_density(g_after)
    texture_drop = max(0.0, (tex_before - tex_after) / max(tex_before, 1e-6))

    label, confidence, evidence = classify_severity(change_score, flood_coverage, texture_drop)
    return {
        "severity_class": label,
        "severity_label": CLASS_LABELS[label],
        "confidence": confidence,
        "evidence": {
            "change_score": round(change_score, 3),
            "flood_coverage": round(flood_coverage, 3),
            "texture_drop": round(texture_drop, 3),
            "statements": evidence,
        },
        "method": "unsupervised_water_index_and_brightness_change",
        "uncertainty": (
            "Screening estimate from optical imagery only. No SAR, LiDAR or trained "
            "damage classifier was applied, so structural conclusions require field verification."
        ),
    }


def mask_to_geojson(
    polygons_px: List[np.ndarray],
    image_size: Tuple[int, int],
    bbox_deg: List[float],
    max_polygons: int = 40,
) -> dict:
    """Convert pixel-space flood contours to GeoJSON, assuming an axis-aligned extent."""
    height, width = image_size
    min_lon, min_lat, max_lon, max_lat = bbox_deg
    features = []
    ordered = sorted(polygons_px, key=cv2.contourArea, reverse=True)[:max_polygons]
    for idx, contour in enumerate(ordered):
        approx = cv2.approxPolyDP(contour, 0.005 * cv2.arcLength(contour, True), True)
        ring = []
        for pt in approx.reshape(-1, 2):
            px, py = float(pt[0]), float(pt[1])
            lon = min_lon + (px / width) * (max_lon - min_lon)
            lat = max_lat - (py / height) * (max_lat - min_lat)
            ring.append([round(lon, 6), round(lat, 6)])
        if len(ring) < 3:
            continue
        ring.append(ring[0])
        features.append(
            {
                "type": "Feature",
                "geometry": {"type": "Polygon", "coordinates": [ring]},
                "properties": {
                    "kind": "flood_extent",
                    "index": idx,
                    "area_px": float(cv2.contourArea(contour)),
                    "method": "water_index_plus_brightness_change",
                },
            }
        )
    return {"type": "FeatureCollection", "features": features}


def flood_overlay(mask: np.ndarray, after_bgr: np.ndarray, colour=(210, 160, 60)) -> np.ndarray:
    out = after_bgr.copy()
    overlay = np.zeros_like(out)
    overlay[mask > 0] = colour
    return cv2.addWeighted(out, 0.65, overlay, 0.45, 0)

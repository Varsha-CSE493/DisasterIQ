"""Procedural pre/post-disaster orthoimagery for the demo scenario.

Rendered deterministically from the scenario's own vector layers, so the flood
extent, building footprints and change-detection results stay consistent with
each other. Clearly labelled as simulated orthoimagery (no real satellite tasking).
"""

from __future__ import annotations

import math
import random
from pathlib import Path
from typing import List, Sequence, Tuple

import cv2
import numpy as np

W, H = 1280, 960


def _to_px(lon: float, lat: float, bbox: Sequence[float]) -> Tuple[int, int]:
    min_lon, min_lat, max_lon, max_lat = bbox
    x = (lon - min_lon) / (max_lon - min_lon) * W
    y = (max_lat - lat) / (max_lat - min_lat) * H
    return int(x), int(y)


def _water_mask(polygons: Sequence[Sequence[Tuple[float, float]]], bbox: Sequence[float]) -> np.ndarray:
    mask = np.zeros((H, W), dtype=np.uint8)
    for poly in polygons:
        pts = np.array([_to_px(lon, lat, bbox) for lon, lat in poly], dtype=np.int32)
        if len(pts) >= 3:
            cv2.fillPoly(mask, [pts], 255)
    return mask


def render_satellite_pair(
    before_path: Path,
    after_path: Path,
    bbox: Sequence[float],
    buildings: Sequence[dict],
    roads: Sequence[dict],
    water_polygons: Sequence[Sequence[Tuple[float, float]]],
    seed: int = 77,
) -> dict:
    rng = random.Random(seed)
    base = np.zeros((H, W, 3), dtype=np.uint8)
    base[:] = (72, 96, 68)

    # Paddy-field patchwork
    for i in range(0, H, 60):
        for j in range(0, W, 72):
            shade = (
                68 + rng.randint(-14, 20),
                96 + rng.randint(-16, 24),
                64 + rng.randint(-12, 16),
            )
            cv2.rectangle(base, (j, i), (j + 72, i + 60), shade, -1)
            if rng.random() < 0.35:
                cv2.line(base, (j, i + 30), (j + 72, i + 30), (58, 86, 60), 1)

    # Water bodies first, so later features (roads, buildings) sit on top of them.
    pre_water = _water_mask([p for p in water_polygons], bbox)
    pre_water = cv2.erode(pre_water, np.ones((11, 11), np.uint8))
    base[pre_water > 0] = (108, 100, 74)

    # Roads
    for road in roads:
        pts = np.array([_to_px(lon, lat, bbox) for lat, lon in road["coords"]], dtype=np.int32)
        if len(pts) >= 2:
            cv2.polylines(base, [pts], False, (148, 144, 136), 9, cv2.LINE_AA)

    # Building footprints with roofs + shadow
    for b in buildings:
        ring = b["ring"]
        pts = np.array([_to_px(lon, lat, bbox) for lat, lon in ring], dtype=np.int32)
        if len(pts) < 3:
            continue
        cv2.fillPoly(base, [pts + np.array([5, 6])], (52, 60, 54))
        cv2.fillPoly(base, [pts], (128 + rng.randint(-10, 24), 124 + rng.randint(-10, 22), 116 + rng.randint(-8, 20)))

    before = base.copy()
    before = cv2.GaussianBlur(before, (3, 3), 0.6)
    cv2.imwrite(str(before_path), before, [cv2.IMWRITE_JPEG_QUALITY, 92])

    # Post-disaster: wider, muddy inundation plus roof damage inside the flood zone
    after = base.copy()
    flood = _water_mask(water_polygons, bbox)
    flood = cv2.dilate(flood, np.ones((17, 17), np.uint8))
    # Standing floodwater reads much darker and bluer than the dry paddy base,
    # which is exactly what the water index + brightness-change screen detects.
    wash = np.zeros_like(after)
    wash[:] = (58, 74, 44)
    after = np.where(flood[..., None] > 0, (0.22 * after + 0.78 * wash).astype(np.uint8), after)

    muddy = np.zeros_like(after)
    muddy[:] = (52, 68, 44)
    after = np.where(pre_water[..., None] > 0, muddy, after)

    flooded_buildings = 0
    for b in buildings:
        ring = b["ring"]
        pts = np.array([_to_px(lon, lat, bbox) for lat, lon in ring], dtype=np.int32)
        if len(pts) < 3:
            continue
        centre = pts.mean(axis=0).astype(int)
        inside = flood[min(max(centre[1], 0), H - 1), min(max(centre[0], 0), W - 1)] > 0
        if inside:
            flooded_buildings += 1
            tone = rng.choice([(60, 64, 52), (52, 58, 50), (74, 70, 56)])
            cv2.fillPoly(after, [pts], tone)
            cv2.polylines(after, [pts], True, (60, 66, 62), 2)
            cv2.line(after, tuple(pts[0]), tuple(pts[2]), (70, 74, 68), 2)

    after = cv2.GaussianBlur(after, (3, 3), 0.8)
    noise = np.random.RandomState(seed).normal(0, 2.6, after.shape).astype(np.int16)
    after = np.clip(after.astype(np.int16) + noise, 0, 255).astype(np.uint8)
    cv2.imwrite(str(after_path), after, [cv2.IMWRITE_JPEG_QUALITY, 92])

    return {
        "width": W,
        "height": H,
        "flooded_buildings_drawn": flooded_buildings,
        "flood_fraction_rendered": float((flood > 0).mean()),
    }


def bbox_pixel_area_m2(bbox: Sequence[float]) -> float:
    min_lon, min_lat, max_lon, max_lat = bbox
    width_m = (max_lon - min_lon) * 111_320 * math.cos(math.radians((min_lat + max_lat) / 2))
    height_m = (max_lat - min_lat) * 110_574
    return width_m * height_m

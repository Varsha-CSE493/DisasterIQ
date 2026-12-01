"""Synthetic UAV scene generator for the demo scenario.

The footage is rendered by projecting a known ground-plane scene through the
same camera model the georeferencing engine inverts, so the dataset's reference
annotations and surveyed control points are geometrically consistent with the
camera metadata. It is explicitly simulated — never presented as a real flight.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Tuple

import cv2
import numpy as np

from app.georef.engine import CameraModel, FlightMetadata, ground_to_pixel
from app.geospatial.geo_utils import offset_meters_to_latlon

W, H = 960, 540
HFOV = 73.7
FPS = 12
FRAMES = 96
GROUND_ELEV = 3.2


@dataclass
class SceneObject:
    oid: str
    class_name: str
    east_m: float
    north_m: float
    length_m: float
    width_m: float
    colour: Tuple[int, int, int]
    track_id: int


@dataclass
class Scene:
    center_lat: float
    center_lon: float
    objects: List[SceneObject] = field(default_factory=list)
    buildings: List[dict] = field(default_factory=list)
    roads: List[dict] = field(default_factory=list)
    water_polygons: List[List[Tuple[float, float]]] = field(default_factory=list)


def build_scene(center_lat: float, center_lon: float) -> Scene:
    rng = random.Random(1042)
    scene = Scene(center_lat=center_lat, center_lon=center_lon)

    # Secondary channel running NW->SE, plus flooded fields.
    scene.water_polygons = [
        [(-160, 120), (160, -40), (160, 10), (-160, 190)],
        [(-120, -160), (-40, -150), (-30, -70), (-115, -80)],
        [(40, 150), (150, 140), (160, 70), (55, 80)],
    ]

    # Town grid of buildings.
    for i in range(5):
        for j in range(3):
            x = -130 + i * 62 + rng.uniform(-6, 6)
            y = -110 + j * 58 + rng.uniform(-5, 5)
            w, h = rng.uniform(14, 26), rng.uniform(11, 20)
            scene.buildings.append({
                "id": f"bld-{i}{j}",
                "east": x, "north": y, "w": w, "h": h,
                "flooded": (i + j) % 3 == 0,
                "roof": (int(120 + rng.uniform(-18, 25)), int(112 + rng.uniform(-15, 20)), int(104 + rng.uniform(-12, 18))),
            })

    scene.roads = [
        {"name": "Canal Bund Road", "points": [(-170, 20), (-60, 15), (40, 30), (170, 25)], "status": "flooded"},
        {"name": "Market Street", "points": [(-40, -170), (-38, -40), (-30, 60), (-20, 170)], "status": "open"},
        {"name": "Paddy Link", "points": [(-170, -80), (-60, -92), (40, -84), (170, -96)], "status": "blocked"},
        {"name": "Shelter Approach", "points": [(-20, 170), (30, 110), (90, 60)], "status": "open"},
    ]

    # Vehicles along the open roads.
    car_specs = [
        ("car", -35, -120), ("car", -34, -60), ("car", -32, 10), ("car", -28, 80),
        ("truck", 60, 28), ("car", 100, 26), ("bus", -100, 18), ("car", -140, 22),
        ("car", 20, 150), ("car", 40, 126), ("truck", -8, -150), ("car", -12, 130),
    ]
    for idx, (cls, e, n) in enumerate(car_specs):
        dims = {"car": (4.4, 1.9), "truck": (7.2, 2.4), "bus": (10.5, 2.6)}[cls]
        scene.objects.append(SceneObject(
            oid=f"{cls}-{idx}", class_name=cls,
            east_m=e + rng.uniform(-2, 2), north_m=n + rng.uniform(-2, 2),
            length_m=dims[0], width_m=dims[1],
            colour=(int(rng.uniform(60, 200)), int(rng.uniform(60, 200)), int(rng.uniform(60, 200))),
            track_id=100 + idx,
        ))

    # People clustered near the shelter and the rescue staging point.
    clusters = [(-15, 145), (35, 118), (85, 66), (-60, -20)]
    pid = 0
    for cx, cy in clusters:
        for _ in range(3):
            scene.objects.append(SceneObject(
                oid=f"person-{pid}", class_name="person",
                east_m=cx + rng.uniform(-7, 7), north_m=cy + rng.uniform(-7, 7),
                length_m=0.9, width_m=0.6,
                colour=(40, int(rng.uniform(120, 235)), int(rng.uniform(150, 245))),
                track_id=200 + pid,
            ))
            pid += 1

    # Boats on the channel.
    for i, (e, n) in enumerate([(-90, 130), (30, 55), (120, 5)]):
        scene.objects.append(SceneObject(
            oid=f"boat-{i}", class_name="boat", east_m=e, north_m=n,
            length_m=5.0, width_m=1.8, colour=(180, 200, 220), track_id=300 + i,
        ))
    return scene


def _camera(fx: float, fy: float) -> CameraModel:
    return CameraModel(fx=fx, fy=fy, cx=W / 2, cy=H / 2, width_px=W, height_px=H)


def _project(
    cam: CameraModel, flight: FlightMetadata, east: float, north: float, center: Tuple[float, float]
) -> Optional[Tuple[float, float]]:
    """Project a scene-fixed ground point (metres from the scene centre) into the frame.

    Ground features are anchored to the scene, not to the camera, so the flight
    translates over a stationary world — which is what a real flight does.
    """
    lat, lon = offset_meters_to_latlon(center[0], center[1], north, east)
    return ground_to_pixel(cam, flight, lat, lon)


def _draw_scene_base(
    flight: FlightMetadata, cam: CameraModel, scene: Scene, frame: np.ndarray, center: Tuple[float, float]
) -> None:
    frame[:] = (58, 74, 62)

    def proj(east: float, north: float):
        return _project(cam, flight, east, north, center)

    # Field patches (ground texture)
    rng = random.Random(7)
    for i in range(-4, 5):
        for j in range(-4, 5):
            e0, n0 = i * 60 + rng.uniform(-6, 6), j * 60 + rng.uniform(-6, 6)
            pts = [proj(e0, n0), proj(e0 + 58, n0), proj(e0 + 58, n0 + 58), proj(e0, n0 + 58)]
            if all(pts):
                shade = (58 + rng.randint(-10, 18), 74 + rng.randint(-8, 22), 62 + rng.randint(-8, 14))
                cv2.fillPoly(frame, [np.array(pts, dtype=np.int32)], shade)

    # Water bodies
    for poly in scene.water_polygons:
        pts = [proj(e, n) for e, n in poly]
        if all(pts):
            cv2.fillPoly(frame, [np.array(pts, dtype=np.int32)], (96, 82, 58))

    # Roads
    for road in scene.roads:
        pts = [proj(e, n) for e, n in road["points"]]
        pts = [p for p in pts if p]
        if len(pts) >= 2:
            cv2.polylines(frame, [np.array(pts, dtype=np.int32)], False, (150, 146, 138), 9, cv2.LINE_AA)

    # Buildings with simple offset shadow
    for b in scene.buildings:
        e, n, w, h = b["east"], b["north"], b["w"], b["h"]
        pts = [proj(e, n), proj(e + w, n), proj(e + w, n + h), proj(e, n + h)]
        if not all(pts):
            continue
        arr = np.array(pts, dtype=np.int32)
        shadow = (arr + np.array([4, 5])).astype(np.int32)
        cv2.fillPoly(frame, [shadow], (44, 52, 48))
        colour = (70, 78, 96) if b["flooded"] else b["roof"]
        cv2.fillPoly(frame, [arr], colour)


def _draw_objects(frame, flight, cam, scene, visible_ids, center) -> List[dict]:
    annotations = []
    for obj in scene.objects:
        centre = _project(cam, flight, obj.east_m, obj.north_m, center)
        if not centre:
            continue
        u, v = centre
        if not (10 < u < W - 10 and 10 < v < H - 10):
            continue
        # Ground sampling distance at the object, from its slant range.
        north, east = obj.north_m, obj.east_m
        dist = math.sqrt(east ** 2 + north ** 2 + (flight.altitude_m - flight.ground_elevation_m) ** 2)
        px_per_m = cam.fx / max(dist, 1.0)
        bw = max(6.0, obj.length_m * px_per_m)
        bh = max(4.0, obj.width_m * px_per_m)
        x1, y1 = u - bw / 2, v - bh / 2
        x2, y2 = u + bw / 2, v + bh / 2
        if obj.class_name == "person":
            cv2.ellipse(frame, (int(u), int(v)), (max(2, int(bw / 2)), max(3, int(bh / 2))), 0, 0, 360, obj.colour, -1)
        else:
            cv2.rectangle(frame, (int(x1), int(y1)), (int(x2), int(y2)), obj.colour, -1)
            cv2.rectangle(frame, (int(x1), int(y1)), (int(x2), int(y2)), (30, 30, 30), 1)
        annotations.append({
            "class_name": obj.class_name,
            "bbox": [round(x1, 1), round(y1, 1), round(x2, 1), round(y2, 1)],
            "track_id": obj.track_id,
            "confidence": round(0.78 + (obj.track_id % 17) / 100.0, 3),
            "object_id": obj.oid,
        })
        visible_ids.add(obj.oid)
    return annotations


def render_uav_footage(
    out_path: Path,
    center_lat: float,
    center_lon: float,
    simulate_metadata_noise: bool = True,
) -> dict:
    """Render the synthetic flight and return its metadata + reference annotations."""
    rng = random.Random(2024)
    scene = build_scene(center_lat, center_lon)
    cam = _camera(fx=(W / 2) / math.tan(math.radians(HFOV) / 2), fy=(W / 2) / math.tan(math.radians(HFOV) / 2))

    writer = cv2.VideoWriter(str(out_path), cv2.VideoWriter_fourcc(*"mp4v"), FPS, (W, H))
    frames_meta = []
    annotations_by_frame: dict[int, List[dict]] = {}
    all_visible: set[str] = set()

    for i in range(FRAMES):
        # Camera drifts north-east along the channel, gimbal slowly yaws.
        east_shift = -30 + i * 0.75
        north_shift = -25 + i * 0.30
        lat, lon = offset_meters_to_latlon(center_lat, center_lon, north_shift, east_shift)

        noise = lambda s: rng.gauss(0, s) if simulate_metadata_noise else 0.0
        flight = FlightMetadata(
            lat=lat + noise(0.000015),
            lon=lon + noise(0.000015),
            altitude_m=118.0 + noise(0.8),
            yaw_deg=38.0 + i * 0.12 + noise(0.3),
            pitch_deg=-64.0 + noise(0.25),
            roll_deg=1.2 + noise(0.2),
            ground_elevation_m=GROUND_ELEV,
        )
        frame = np.zeros((H, W, 3), dtype=np.uint8)
        centre_ll = (center_lat, center_lon)
        _draw_scene_base(flight, cam, scene, frame, centre_ll)
        anns = _draw_objects(frame, flight, cam, scene, all_visible, centre_ll)

        # Haze + sensor noise: the sim looks like footage, but stays clearly synthetic.
        frame = cv2.addWeighted(frame, 0.94, np.full_like(frame, (52, 58, 54)), 0.06, 0)
        noise_img = np.random.RandomState(1000 + i).normal(0, 5, frame.shape).astype(np.int16)
        frame = np.clip(frame.astype(np.int16) + noise_img, 0, 255).astype(np.uint8)
        writer.write(frame)

        annotations_by_frame[i] = [{**a, "frame_index": i, "video_time_s": round(i / FPS, 3)} for a in anns]
        frames_meta.append({
            "time_s": round(i / FPS, 3),
            "gps_lat": round(flight.lat, 7),
            "gps_lon": round(flight.lon, 7),
            "altitude_m": round(flight.altitude_m, 2),
            "yaw_deg": round(flight.yaw_deg, 2),
            "pitch_deg": round(flight.pitch_deg, 2),
            "roll_deg": round(flight.roll_deg, 2),
            "ground_elevation_m": GROUND_ELEV,
        })
    writer.release()

    # One reference annotation per object from the frame where it is most central.
    best: dict[str, dict] = {}
    for idx, anns in annotations_by_frame.items():
        for ann in anns:
            cx = (ann["bbox"][0] + ann["bbox"][2]) / 2
            cy = (ann["bbox"][1] + ann["bbox"][3]) / 2
            centre_dist = math.hypot(cx - W / 2, cy - H / 2)
            current = best.get(ann["object_id"])
            if current is None or centre_dist < current["_d"]:
                best[ann["object_id"]] = {**ann, "_d": centre_dist}
    reference = []
    for ann in best.values():
        ann = {k: v for k, v in ann.items() if k != "_d"}
        reference.append(ann)
    reference.sort(key=lambda a: a["track_id"])

    meta = {
        "width": W,
        "height": H,
        "fps": FPS,
        "frame_count": FRAMES,
        "duration_s": round(FRAMES / FPS, 2),
        "is_video": True,
        "hfov_deg": HFOV,
        "intrinsics": {"fx": round(cam.fx, 3), "fy": round(cam.fy, 3), "cx": cam.cx, "cy": cam.cy},
        "frames": frames_meta,
        "reference_annotations": reference,
        "simulated": True,
        "scene_spec": {
            "ground_elevation_m": GROUND_ELEV,
            "center": [center_lat, center_lon],
            "objects": [
                {
                    "object_id": o.oid, "class_name": o.class_name, "track_id": o.track_id,
                    "east_m": o.east_m, "north_m": o.north_m,
                }
                for o in scene.objects
            ],
            "buildings": scene.buildings,
            "roads": scene.roads,
        },
    }
    meta["gps_lat"] = frames_meta[0]["gps_lat"]
    meta["gps_lon"] = frames_meta[0]["gps_lon"]
    meta["altitude_m"] = frames_meta[0]["altitude_m"]
    meta["yaw_deg"] = frames_meta[0]["yaw_deg"]
    meta["pitch_deg"] = frames_meta[0]["pitch_deg"]
    meta["roll_deg"] = frames_meta[0]["roll_deg"]
    meta["ground_elevation_m"] = GROUND_ELEV
    return meta


def true_object_coordinates(meta: dict) -> List[dict]:
    """Ground coordinates of each simulated object (the scene's own truth)."""
    center_lat, center_lon = meta["scene_spec"]["center"]
    out = []
    for obj in meta["scene_spec"]["objects"]:
        lat, lon = offset_meters_to_latlon(center_lat, center_lon, obj["north_m"], obj["east_m"])
        out.append({**obj, "lat": lat, "lon": lon})
    return out

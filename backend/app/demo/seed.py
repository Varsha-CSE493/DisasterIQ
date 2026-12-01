"""Demo scenario seeding.

Everything created here is a *simulated exercise dataset* and is marked as such
in the database (``scenario.is_demo``, ``data_source.is_simulated``,
``detection.detection_source='reference_annotation'``). No record is presented
as a real emergency observation.
"""

from __future__ import annotations

import json
import math
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import List, Tuple

import cv2
from sqlalchemy import select

from app.core.config import settings
from app.core.logging import get_logger
from app.core.security import Role, hash_password
from app.damage.analyzer import assess_region, detect_flood, mask_to_geojson
from app.database.models import (
    DataSource,
    DamageAssessment,
    Detection,
    Facility,
    GroundTruthPoint,
    MapFeature,
    MediaAsset,
    RoadSegment,
    Scenario,
    User,
)
from app.database.session import SessionLocal
from app.demo.imagery import bbox_pixel_area_m2, render_satellite_pair
from app.demo.scene import render_uav_footage, true_object_coordinates
from app.geospatial.geo_utils import offset_meters_to_latlon
from app.workers.tasks import run_georef_sync

log = get_logger(__name__)

SCENARIO = {
    "code": "FL-KER-2026-DEMO",
    "name": "Kuttanad Flood Response Exercise",
    "region": "Alappuzha District, Kerala (simulated)",
    "center_lat": 9.5002,
    "center_lon": 76.4112,
    "bbox": [76.3968, 9.4880, 76.4256, 9.5124],  # minLon, minLat, maxLon, maxLat (~3.1 x 2.7 km)
    "area_km2": 8.4,
    "severity": "high",
    "population_density_km2": 950,
}

DEMO_USERS = [
    ("admin@disasteriq.demo", "Admin!2024", "Priya Menon", Role.ADMIN, "Kerala Emergency Operations Centre"),
    ("analyst@disasteriq.demo", "Analyst!2024", "Arun Nair", Role.ANALYST, "Geospatial Analysis Cell"),
    ("coordinator@disasteriq.demo", "Coordinator!2024", "Rhea Varma", Role.COORDINATOR, "District Response Coordination"),
    ("evaluator@disasteriq.demo", "Evaluator!2024", "Judge Access", Role.EVALUATOR, "Hackathon Evaluation"),
]


def seed_if_empty() -> bool:
    from app.database.models import Base
    from app.database.session import engine

    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        if db.scalar(select(User).limit(1)):
            return False
        _seed_users(db)
        _seed_scenario(db)
        log.info("Demo scenario seeded")
        return True
    finally:
        db.close()


def _seed_users(db) -> None:
    for email, password, name, role, org in DEMO_USERS:
        db.add(
            User(
                email=email,
                name=name,
                role=role.value,
                password_hash=hash_password(password),
                organisation=org,
            )
        )
    db.commit()


def _seed_scenario(db) -> None:
    bbox = SCENARIO["bbox"]
    center_lat, center_lon = SCENARIO["center_lat"], SCENARIO["center_lon"]

    scenario = Scenario(
        code=SCENARIO["code"],
        name=SCENARIO["name"],
        disaster_type="flood",
        region=SCENARIO["region"],
        status="active",
        severity=SCENARIO["severity"],
        description=(
            "Simulated flood exercise over a low-lying paddy district. Monsoon surge has inundated "
            "the canal bund and several wards. Dataset generated for demonstration and evaluation; "
            "it does not represent a real incident."
        ),
        center_lat=center_lat,
        center_lon=center_lon,
        bbox=bbox,
        area_km2=SCENARIO["area_km2"],
        affected_population_estimate=int(SCENARIO["area_km2"] * 0.32 * SCENARIO["population_density_km2"]),
        is_demo=True,
        data_classification="simulated_exercise",
        started_at=datetime.now(timezone.utc) - timedelta(hours=9),
        meta={
            "population_density_km2": SCENARIO["population_density_km2"],
            "exercise": True,
            "disclaimer": "All data in this scenario is generated for demonstration.",
            "disaster_parameters": {"rainfall_72h_mm": 268, "river_level_m": 4.7, "tide": "high"},
        },
    )
    db.add(scenario)
    db.commit()
    db.refresh(scenario)

    buildings = _buildings(bbox)
    roads = _roads(bbox)
    for road in roads:
        db.add(RoadSegment(
            scenario_id=scenario.id, name=road["name"], highway_class=road["highway"],
            coords=road["coords"], status=road["status"], depth_cm=road["depth_cm"],
            evidence=road["evidence"],
        ))
    for b in buildings:
        lats = [p[0] for p in b["ring"]]
        lons = [p[1] for p in b["ring"]]
        db.add(MapFeature(
            scenario_id=scenario.id, feature_type="building", name=b["name"],
            geometry={"type": "Polygon", "coordinates": [[[lon, lat] for lat, lon in b["ring"]]]},
            properties={"footprint_m2": b["footprint_m2"], "use": b["use"]},
            lat=sum(lats) / len(lats), lon=sum(lons) / len(lons),
        ))
    db.commit()

    facilities = _facilities()
    for f in facilities:
        db.add(Facility(scenario_id=scenario.id, **f))
    for r in _resources(center_lat, center_lon):
        from app.database.models import EmergencyResource

        db.add(EmergencyResource(scenario_id=scenario.id, **r))
    db.commit()

    # --- affected area polygon (from the exercise's flood model)
    flood_polys = _water_polygons(bbox)
    for idx, poly in enumerate(flood_polys):
        db.add(MapFeature(
            scenario_id=scenario.id, feature_type="affected_area",
            name=f"Inundation extent {idx + 1}",
            geometry={"type": "Polygon", "coordinates": [[[lon, lat] for lon, lat in poly + [poly[0]]]]},
            properties={"source": "simulated_flood_model", "area_m2": bbox_pixel_area_m2(bbox) * 0.22},
        ))
    db.commit()

    # --- satellite imagery (pre/post)
    imagery_dir = settings.storage_path / "uploads" / str(scenario.id)
    imagery_dir.mkdir(parents=True, exist_ok=True)
    before_path = imagery_dir / "satellite_pre_flood.jpg"
    after_path = imagery_dir / "satellite_post_flood.jpg"
    render_stats = render_satellite_pair(
        before_path, after_path, bbox, buildings, roads, flood_polys
    )
    imagery_meta = {
        "bbox_deg": bbox,
        "area_m2": bbox_pixel_area_m2(bbox),
        "width": render_stats["width"],
        "height": render_stats["height"],
        "simulated": True,
        "provider": "DisasterIQ synthetic orthoimagery renderer",
    }
    for path, name, kind, capture_label in (
        (before_path, "Sentinel-2 L2A composite — pre-flood (simulated)", "satellite_imagery", "pre"),
        (after_path, "Sentinel-2 L2A composite — post-flood (simulated)", "satellite_imagery", "post"),
    ):
        source = DataSource(
            scenario_id=scenario.id, name=name, kind="satellite_imagery", provider="synthetic_renderer",
            captured_at=datetime.now(timezone.utc) - timedelta(days=3 if capture_label == "pre" else 0),
            is_simulated=True,
            provenance=(
                "Generated by the DisasterIQ demo renderer from the exercise's vector layers. "
                "Not a real satellite acquisition."
            ),
            meta={"stage": capture_label},
        )
        db.add(source)
        db.flush()
        db.add(MediaAsset(
            scenario_id=scenario.id, source_id=source.id, original_name=path.name,
            stored_path=str(path), mime_type="image/jpeg", size_bytes=path.stat().st_size,
            sha256=_sha(path), kind="satellite_imagery", status="ready", meta=imagery_meta,
        ))
    db.commit()

    # --- UAV footage with flight metadata + reference annotations
    video_path = imagery_dir / "uav_flood_overflight.mp4"
    uav_meta = render_uav_footage(video_path, center_lat, center_lon)
    uav_source = DataSource(
        scenario_id=scenario.id, name="UAV overflight — Ward 4 canal bund (simulated)", kind="uav_video",
        provider="synthetic_flight_renderer",
        captured_at=datetime.now(timezone.utc) - timedelta(hours=3),
        is_simulated=True,
        provenance=(
            "Rendered flight over the exercise scene with known camera trajectory. GNSS and gimbal "
            "metadata carry simulated sensor noise. Not a real drone flight."
        ),
        meta={"simulated": True, "objects": len(uav_meta["reference_annotations"])},
    )
    db.add(uav_source)
    db.flush()
    uav_asset = MediaAsset(
        scenario_id=scenario.id, source_id=uav_source.id, original_name=video_path.name,
        stored_path=str(video_path), mime_type="video/mp4", size_bytes=video_path.stat().st_size,
        sha256=_sha(video_path), kind="uav_video", status="ready", meta=uav_meta,
    )
    db.add(uav_asset)
    db.commit()
    db.refresh(uav_asset)

    # --- vector data source (documented provenance for the GIS layers)
    vector_source = DataSource(
        scenario_id=scenario.id, name="Exercise GIS layers — buildings, roads, facilities",
        kind="geojson", provider="synthetic_vector_renderer", is_simulated=True,
        provenance="Derived from the exercise's synthetic scene specification.",
        meta={"buildings": len(buildings), "roads": len(roads), "facilities": len(facilities)},
    )
    db.add(vector_source)
    db.flush()
    vector_path = imagery_dir / "exercise_layers.geojson"
    vector_path.write_text(json.dumps({
        "type": "FeatureCollection",
        "metadata": {"simulated": True, "scenario": SCENARIO["code"]},
        "features": [
            {"type": "Feature",
             "geometry": {"type": "Polygon", "coordinates": [[[lon, lat] for lat, lon in b["ring"]]]},
             "properties": {"feature_type": "building", "name": b["name"], "footprint_m2": b["footprint_m2"]}}
            for b in buildings
        ] + [
            {"type": "Feature",
             "geometry": {"type": "LineString", "coordinates": [[lon, lat] for lat, lon in r["coords"]]},
             "properties": {"feature_type": "road", "name": r["name"], "status": r["status"]}}
            for r in roads
        ],
    }, indent=1), encoding="utf-8")
    db.add(MediaAsset(
        scenario_id=scenario.id, source_id=vector_source.id, original_name=vector_path.name,
        stored_path=str(vector_path), mime_type="application/geo+json",
        size_bytes=vector_path.stat().st_size, sha256=_sha(vector_path), kind="geojson",
        status="ready", meta={"simulated": True},
    ))
    db.commit()

    # --- detections from the simulated scene's reference annotations
    created = _seed_detections(db, scenario, uav_asset, uav_meta)
    geo_stats = run_georef_sync(db, scenario.id, uav_asset.id)

    # --- flood / damage screening on the satellite pair
    damage_stats = _seed_damage(db, scenario, before_path, after_path, bbox)

    # --- georeferencing validation control points (simulated survey)
    gt_count = _seed_ground_truth(db, scenario, uav_meta)

    # --- first coordinated agent pass so the dashboard is populated on first load
    from app.agents.coordinator import Coordinator

    run = Coordinator(db, scenario, None).run(
        "Initial exercise assessment for the simulated flood scenario."
    )

    log.info(
        "Seed: %s detections, %s georeferenced, %s damage rows, %s control points, agent run #%s %s",
        created, geo_stats.get("created"), damage_stats, gt_count, run.id, run.status,
    )


def _sha(path: Path) -> str:
    import hashlib

    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# ------------------------------------------------------------------ geometry
def _buildings(bbox) -> List[dict]:
    rng = random.Random(31)
    min_lon, min_lat, max_lon, max_lat = bbox
    out = []
    for i in range(5):
        for j in range(3):
            lon = min_lon + (i + 0.7) * (max_lon - min_lon) / 5.6 + rng.uniform(-0.0004, 0.0004)
            lat = min_lat + (j + 0.8) * (max_lat - min_lat) / 3.5 + rng.uniform(-0.0003, 0.0003)
            w_m, h_m = rng.uniform(16, 28), rng.uniform(12, 22)
            dlon = w_m / (111_320 * math.cos(math.radians(lat)))
            dlat = h_m / 110_574
            ring = [
                (lat - dlat / 2, lon - dlon / 2),
                (lat - dlat / 2, lon + dlon / 2),
                (lat + dlat / 2, lon + dlon / 2),
                (lat + dlat / 2, lon - dlon / 2),
            ]
            out.append({
                "name": f"Structure {chr(65 + i)}{j + 1}",
                "ring": ring,
                "footprint_m2": round(w_m * h_m, 1),
                "use": rng.choice(["residential", "residential", "school", "clinic", "warehouse"]),
            })
    return out


# Junction lattice used by the exercise road network (lat, lon).
JUNCTIONS = {
    "J1": (9.4900, 76.4000),
    "J2": (9.4905, 76.4110),
    "J3": (9.4910, 76.4225),
    "J4": (9.5005, 76.4015),
    "J5": (9.5010, 76.4112),
    "J6": (9.5008, 76.4230),
    "J7": (9.5105, 76.4020),
    "J8": (9.5110, 76.4120),
    "J9": (9.5098, 76.4225),
}


def _roads(bbox) -> List[dict]:
    """A connected junction-based network so routing works like real OSM data."""

    def seg(name, highway, junction_ids, status, depth, evidence):
        return {
            "name": name, "highway": highway,
            "coords": [list(JUNCTIONS[j]) for j in junction_ids],
            "status": status, "depth_cm": depth, "evidence": evidence,
        }

    return [
        seg("Ring Bund North", "trunk", ["J7", "J8", "J9"], "flooded", 42,
            "Bund overtopped; standing water across the carriageway in post-event imagery."),
        seg("Canal Bund Road", "primary", ["J4", "J5", "J6"], "flooded", 61,
            "Water-index change detected along the bund; depth from the exercise flood model."),
        seg("Paddy Link Road", "tertiary", ["J1", "J2", "J3"], "blocked", 94,
            "Submerged carriageway with debris; considered impassable for vehicles."),
        seg("Market Street West", "secondary", ["J1", "J4"], "open", 0,
            "Dry surface in post-event imagery."),
        seg("Market Street North", "secondary", ["J4", "J7"], "open", 0,
            "Dry, clear of debris."),
        seg("School Lane", "residential", ["J2", "J5"], "open", 0,
            "Dry surface; single-lane sections near the school."),
        seg("Centre Spine", "primary", ["J5", "J8"], "open", 0,
            "Clear route confirmed in post-event imagery."),
        seg("East Spine", "secondary", ["J6", "J9"], "open", 0,
            "Clear route; approach to the staging ground."),
        seg("Temple Cross Lane", "residential", ["J3", "J6"], "damaged", 14,
            "Culvert erosion at the crossing; passable with caution."),
        seg("Hospital Connector", "primary", ["J7", "J8", "J9"], "open", 0,
            "Route to the district hospital verified in post-event imagery."),
        seg("Canal East Bank", "tertiary", ["J6", "J9"], "blocked", 88,
            "Bank collapse; no safe crossing."),
        seg("Staging Ground Access", "service", ["J5", "J6"], "open", 0,
            "Wide, dry access to the staging ground."),
    ]


def _facilities() -> List[dict]:
    return [
        {"name": "Kuttanad District Hospital", "facility_type": "hospital",
         "lat": 9.5110, "lon": 76.4015, "capacity": 180, "occupancy": 142, "status": "limited",
         "contact": "+91-477-000-1101"},
        {"name": "Ward 4 Primary Health Centre", "facility_type": "hospital",
         "lat": 9.4952, "lon": 76.4198, "capacity": 40, "occupancy": 33, "status": "operational",
         "contact": "+91-477-000-1102"},
        {"name": "Mobile Medical Unit (staged)", "facility_type": "hospital",
         "lat": 9.5058, "lon": 76.4222, "capacity": 20, "occupancy": 6, "status": "operational",
         "contact": "+91-477-000-1103"},
        {"name": "Government Higher Secondary School Shelter", "facility_type": "shelter",
         "lat": 9.5075, "lon": 76.4152, "capacity": 320, "occupancy": 240, "status": "operational",
         "contact": "+91-477-000-2201"},
        {"name": "St. Mary's Parish Hall Shelter", "facility_type": "shelter",
         "lat": 9.4918, "lon": 76.4062, "capacity": 180, "occupancy": 96, "status": "operational",
         "contact": "+91-477-000-2202"},
        {"name": "Community Hall Shelter — Ward 6", "facility_type": "shelter",
         "lat": 9.5030, "lon": 76.3988, "capacity": 140, "occupancy": 140, "status": "limited",
         "contact": "+91-477-000-2203"},
        {"name": "Canal Bund Relief Camp", "facility_type": "shelter",
         "lat": 9.4886, "lon": 76.4230, "capacity": 220, "occupancy": 58, "status": "operational",
         "contact": "+91-477-000-2204"},
        {"name": "District Command Post", "facility_type": "command",
         "lat": 9.5002, "lon": 76.4112, "capacity": 40, "occupancy": 18, "status": "operational",
         "contact": "+91-477-000-3300"},
    ]


def _resources(center_lat: float, center_lon: float) -> List[dict]:
    return [
        {"name": "NDRF Team Alpha (boat rescue)", "resource_type": "rescue_boat",
         "capability": "boat rescue water medical", "capacity": 12, "units_available": 2,
         "status": "available", "lat": 9.5058, "lon": 76.4222, "eta_note": "Staged at Ward 4 ground"},
        {"name": "NDRF Team Bravo (boat rescue)", "resource_type": "rescue_boat",
         "capability": "boat rescue water", "capacity": 10, "units_available": 1,
         "status": "available", "lat": 9.4940, "lon": 76.4050, "eta_note": "En route from district HQ"},
        {"name": "Fire & Rescue Unit 3", "resource_type": "heavy_rescue",
         "capability": "heavy_rescue engineering cutting", "capacity": 8, "units_available": 1,
         "status": "available", "lat": 9.5110, "lon": 76.4015, "eta_note": "Available at district station"},
        {"name": "District Ambulance 11", "resource_type": "medical",
         "capability": "medical evacuation paramedic", "capacity": 4, "units_available": 1,
         "status": "available", "lat": 9.4952, "lon": 76.4198, "eta_note": "At PHC"},
        {"name": "District Ambulance 14", "resource_type": "medical",
         "capability": "medical evacuation paramedic", "capacity": 4, "units_available": 1,
         "status": "assigned", "lat": 9.5030, "lon": 76.3988, "eta_note": "Committed to Ward 6"},
        {"name": "Reconnaissance Drone Crew", "resource_type": "reconnaissance",
         "capability": "reconnaissance mapping uav", "capacity": 3, "units_available": 1,
         "status": "available", "lat": 9.5002, "lon": 76.4112, "eta_note": "At command post"},
        {"name": "Engineering Task Force", "resource_type": "engineering",
         "capability": "engineering clearing bridge", "capacity": 15, "units_available": 1,
         "status": "available", "lat": 9.5088, "lon": 76.4180, "eta_note": "Available"},
        {"name": "Relief Logistics Convoy", "resource_type": "logistics",
         "capability": "logistics water food shelter", "capacity": 25, "units_available": 3,
         "status": "available", "lat": 9.5128, "lon": 76.4088, "eta_note": "Loaded at depot"},
        {"name": "Helicopter Support (state request)", "resource_type": "air",
         "capability": "air evacuation medical", "capacity": 6, "units_available": 0,
         "status": "maintenance", "lat": 9.5200, "lon": 76.4300, "eta_note": "Not available this window"},
    ]


def _water_polygons(bbox) -> List[List[Tuple[float, float]]]:
    min_lon, min_lat, max_lon, max_lat = bbox
    w = max_lon - min_lon
    h = max_lat - min_lat
    return [
        [(min_lon + 0.02 * w, max_lat - 0.02 * h), (max_lon - 0.02 * w, max_lat - 0.40 * h),
         (max_lon - 0.03 * w, max_lat - 0.56 * h), (min_lon + 0.02 * w, max_lat - 0.18 * h)],
        [(min_lon + 0.24 * w, min_lat + 0.05 * h), (min_lon + 0.60 * w, min_lat + 0.07 * h),
         (min_lon + 0.62 * w, min_lat + 0.40 * h), (min_lon + 0.26 * w, min_lat + 0.36 * h)],
        [(min_lon + 0.42 * w, min_lat + 0.44 * h), (max_lon - 0.03 * w, min_lat + 0.46 * h),
         (max_lon - 0.02 * w, min_lat + 0.88 * h), (min_lon + 0.40 * w, min_lat + 0.86 * h)],
    ]


# ------------------------------------------------------------------ detections
def _seed_detections(db, scenario: Scenario, asset: MediaAsset, meta: dict) -> int:
    count = 0
    for ann in meta.get("reference_annotations", []):
        db.add(Detection(
            scenario_id=scenario.id,
            media_id=asset.id,
            class_name=ann["class_name"],
            confidence=ann["confidence"],
            bbox=ann["bbox"],
            frame_index=ann.get("frame_index"),
            video_time_s=ann.get("video_time_s"),
            track_id=ann.get("track_id"),
            detection_source="reference_annotation",
            model_name="dataset_reference_labels",
            review_status="unreviewed",
        ))
        count += 1
    db.commit()
    return count


def _seed_damage(db, scenario: Scenario, before_path: Path, after_path: Path, bbox) -> int:
    before = cv2.imread(str(before_path))
    after = cv2.imread(str(after_path))
    if before is None or after is None:
        return 0
    flood = detect_flood(before, after)
    whole = assess_region(before, after, flood)

    # scene-level assessment
    db.add(DamageAssessment(
        scenario_id=scenario.id, feature_type="area", feature_ref="scene-overview",
        severity_class=whole["severity_class"], confidence=whole["confidence"],
        method=whole["method"], evidence=whole["evidence"],
        lat=scenario.center_lat, lon=scenario.center_lon,
        area_m2=flood.flood_fraction * bbox_pixel_area_m2(bbox),
        uncertainty=whole["uncertainty"], source="imagery_change_detection",
    ))

    geojson = mask_to_geojson(flood.polygons_px, after.shape[:2], bbox, max_polygons=12)
    for idx, feature in enumerate(geojson["features"]):
        ring = feature["geometry"]["coordinates"][0]
        lats = [p[1] for p in ring]
        lons = [p[0] for p in ring]
        db.add(MapFeature(
            scenario_id=scenario.id, feature_type="flood_extent",
            name=f"Detected inundation {idx + 1}",
            geometry=feature["geometry"],
            properties={**feature["properties"], "method": "water_index_plus_brightness_change"},
            lat=sum(lats) / len(lats), lon=sum(lons) / len(lons),
        ))

    buildings = db.scalars(
        select(MapFeature).where(
            MapFeature.scenario_id == scenario.id, MapFeature.feature_type == "building"
        )
    ).all()
    height, width = after.shape[:2]
    min_lon, min_lat, max_lon, max_lat = bbox
    import numpy as np

    for b in buildings:
        coords = (b.geometry or {}).get("coordinates", [[]])[0]
        px = []
        for lon, lat in coords:
            x = (lon - min_lon) / (max_lon - min_lon) * width
            y = (max_lat - lat) / (max_lat - min_lat) * height
            px.append([x, y])
        poly = np.array(px, dtype=np.int32) if len(px) >= 3 else None
        result = assess_region(before, after, flood, poly)
        db.add(DamageAssessment(
            scenario_id=scenario.id, feature_type="building", feature_ref=str(b.id),
            severity_class=result["severity_class"], confidence=result["confidence"],
            method=result["method"], evidence={**result["evidence"], "feature_name": b.name},
            lat=b.lat, lon=b.lon, area_m2=(b.properties or {}).get("footprint_m2", 0.0),
            uncertainty=result["uncertainty"], source="imagery_change_detection",
        ))
    db.commit()
    return len(buildings) + 1


def _seed_ground_truth(db, scenario: Scenario, meta: dict) -> int:
    """Independent control points for the accuracy evaluation.

    Ground truth is the scene specification position perturbed by simulated
    survey error, so the reported georeferencing error is not tuned to the
    estimator's own output.
    """
    rng = random.Random(4242)
    truths = true_object_coordinates(meta)
    detections = {
        d.track_id: d
        for d in db.scalars(
            select(Detection).where(
                Detection.scenario_id == scenario.id,
                Detection.detection_source == "reference_annotation",
            )
        ).all()
    }
    count = 0
    for obj in truths:
        if obj["class_name"] not in ("car", "truck", "bus"):
            continue
        det = detections.get(obj["track_id"])
        if not det:
            continue
        if count >= 10:
            break
        survey_sigma_m = 1.8
        north_off = rng.gauss(0, survey_sigma_m)
        east_off = rng.gauss(0, survey_sigma_m)
        lat, lon = offset_meters_to_latlon(obj["lat"], obj["lon"], north_off, east_off)
        db.add(GroundTruthPoint(
            scenario_id=scenario.id, media_id=det.media_id, detection_id=det.id,
            label=f"{obj['class_name'].title()} {obj['track_id']} survey point",
            lat=lat, lon=lon, accuracy_m=round(abs(survey_sigma_m), 2),
            source="simulated_rtk_survey",
        ))
        count += 1
    db.commit()
    return count

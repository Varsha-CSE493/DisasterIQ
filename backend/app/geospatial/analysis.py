"""Cluster-level geospatial analysis shared by the map, agents and planner."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

from app.geospatial.geo_utils import haversine_m, point_in_polygon, polygon_area_m2
from app.geospatial.roads import Graph, accessibility_score, blocked_share
from app.planning.risk import SEVERITY_SCORES

SEVERITY_RANK = {
    "severe_suspected_damage": 4,
    "moderate_suspected_damage": 3,
    "minor_suspected_damage": 2,
    "uncertain_needs_verification": 1,
    "no_visible_damage": 0,
}


def cluster_points(points: Sequence[dict], radius_m: float = 220.0, min_size: int = 1) -> List[dict]:
    """Greedy distance clustering over detections (deterministic order)."""
    clusters: List[dict] = []
    for point in points:
        assigned = None
        for cluster in clusters:
            if haversine_m(cluster["lat"], cluster["lon"], point["lat"], point["lon"]) <= radius_m:
                assigned = cluster
                break
        if assigned is None:
            clusters.append(
                {
                    "lat": point["lat"],
                    "lon": point["lon"],
                    "members": [point],
                    "ids": [point.get("id")],
                }
            )
        else:
            assigned["members"].append(point)
            assigned["ids"].append(point.get("id"))
            n = len(assigned["members"])
            assigned["lat"] = sum(m["lat"] for m in assigned["members"]) / n
            assigned["lon"] = sum(m["lon"] for m in assigned["members"]) / n
    return [c for c in clusters if len(c["members"]) >= min_size]


def nearest_facility(
    facilities: Sequence[object], lat: float, lon: float, types: Optional[Tuple[str, ...]] = None
) -> Optional[dict]:
    best = None
    best_d = math.inf
    for f in facilities:
        if types and getattr(f, "facility_type", "") not in types:
            continue
        if getattr(f, "status", "operational") not in ("operational", "limited"):
            continue
        d = haversine_m(lat, lon, f.lat, f.lon)
        if d < best_d:
            best_d = d
            best = f
    if best is None:
        return None
    return {
        "id": best.id,
        "name": best.name,
        "type": best.facility_type,
        "distance_km": round(best_d / 1000.0, 2),
        "status": best.status,
        "capacity": best.capacity,
        "occupancy": best.occupancy,
    }


def road_name_near(roads: Sequence[object], lat: float, lon: float, radius_km: float = 1.2) -> Optional[str]:
    best, best_d = None, math.inf
    for road in roads:
        coords = getattr(road, "coords", None) or []
        for c in coords:
            d = haversine_m(lat, lon, c[0], c[1])
            if d < best_d:
                best_d, best = d, getattr(road, "name", None)
    if best and best_d <= radius_km * 1000:
        return best
    return None


def zone_label(index: int, road_name: Optional[str]) -> str:
    letter = chr(ord("A") + (index // 6))
    sector = f"Zone {letter}{index % 6 + 1}"
    return f"{sector} · {road_name}" if road_name else sector


@dataclass
class AnalysisContext:
    scenario: object
    detections: List[object] = field(default_factory=list)
    geos: List[object] = field(default_factory=list)
    damages: List[object] = field(default_factory=list)
    roads: List[object] = field(default_factory=list)
    facilities: List[object] = field(default_factory=list)
    resources: List[object] = field(default_factory=list)
    graph: Optional[Graph] = None
    origin: Tuple[float, float] = (0.0, 0.0)

    def detection_records(self) -> List[dict]:
        """Join detections with their georeferenced positions."""
        by_detection: Dict[int, object] = {g.detection_id: g for g in self.geos}
        records = []
        for det in self.detections:
            geo = by_detection.get(det.id)
            if geo is None:
                continue
            records.append(
                {
                    "id": det.id,
                    "lat": geo.lat,
                    "lon": geo.lon,
                    "class_name": det.class_name,
                    "confidence": det.confidence,
                    "uncertainty_m": geo.uncertainty_m,
                    "source": det.detection_source,
                    "frame": det.frame_index,
                    "validation": geo.validation_status,
                }
            )
        return records


def estimate_population_exposed(
    scenario: object, clusters: Sequence[dict], population_density_km2: Optional[float] = None
) -> dict:
    """Population exposure from scenario density metadata (never from imagery)."""
    density = population_density_km2
    if density is None:
        density = float((getattr(scenario, "meta", {}) or {}).get("population_density_km2", 0) or 0)
    if density <= 0:
        return {
            "available": False,
            "estimate": None,
            "method": "population_density_unavailable",
            "note": "No population dataset is attached to this scenario, so exposure is not estimated.",
        }
    area_km2 = sum(math.pi * (0.22 ** 2) for _ in clusters)
    estimate = int(round(density * area_km2))
    return {
        "available": True,
        "estimate": estimate,
        "method": "cluster_area_x_population_density",
        "density_per_km2": density,
        "area_km2": round(area_km2, 3),
        "note": "Planning estimate from scenario population density, not a headcount.",
    }


def build_clusters(ctx: AnalysisContext) -> List[dict]:
    records = ctx.detection_records()
    raw = cluster_points(records, radius_m=95.0, min_size=1)
    clusters: List[dict] = []

    for idx, cluster in enumerate(raw):
        members = cluster["members"]
        people = [m for m in members if m["class_name"] == "person"]
        vehicles = [m for m in members if m["class_name"] in ("car", "truck", "bus", "motorcycle", "boat")]

        nearby_damage = [
            d for d in ctx.damages
            if d.lat is not None and d.lon is not None
            and haversine_m(cluster["lat"], cluster["lon"], d.lat, d.lon) <= 400
        ]
        severity = "uncertain_needs_verification"
        if nearby_damage:
            severity = max(
                (d.severity_class for d in nearby_damage),
                key=lambda s: SEVERITY_RANK.get(s, 0),
            )
        severity_conf = (
            sum(d.confidence for d in nearby_damage if d.severity_class == severity)
            / max(1, len([d for d in nearby_damage if d.severity_class == severity]))
            if nearby_damage else 0.3
        )

        flood_vals = [
            (d.evidence or {}).get("flood_coverage", 0.0) for d in nearby_damage
        ]
        flood_coverage = max(flood_vals) if flood_vals else 0.0

        access = {"score": 1.0, "accessible": True, "distance_km": None, "warnings": []}
        if ctx.graph is not None and ctx.graph.nodes:
            access = accessibility_score(ctx.graph, ctx.origin, (cluster["lat"], cluster["lon"]))

        hospital = nearest_facility(ctx.facilities, cluster["lat"], cluster["lon"], ("hospital",))
        shelter = nearest_facility(ctx.facilities, cluster["lat"], cluster["lon"], ("shelter",))
        road = road_name_near(ctx.roads, cluster["lat"], cluster["lon"])
        blocked = blocked_share(ctx.roads, (cluster["lat"], cluster["lon"]))

        det_confidence = sum(m["confidence"] for m in members) / len(members)
        if any(m["source"] == "reference_annotation" for m in members):
            det_confidence *= 0.9
        confidence = round(
            min(0.95, max(0.25, 0.4 * det_confidence + 0.35 * severity_conf + 0.25 * (1.0 - min(1.0, (max((m["uncertainty_m"] for m in members), default=5.0)) / 20.0)))),
            3,
        )

        clusters.append(
            {
                "id": f"clu-{idx + 1}",
                "label": zone_label(idx, road),
                "lat": round(cluster["lat"], 6),
                "lon": round(cluster["lon"], 6),
                "detection_ids": [m["id"] for m in members],
                "detection_count": len(members),
                "people_detected": len(people),
                "vehicles_detected": len(vehicles),
                "mean_detection_confidence": round(det_confidence, 3),
                "damage_events": [d.id for d in nearby_damage],
                "severity_class": severity,
                "severity_confidence": round(severity_conf, 3),
                "flood_coverage": round(float(flood_coverage), 3),
                "accessibility": access.get("score", 0.0),
                "access_distance_km": access.get("distance_km"),
                "access_warnings": access.get("warnings", []),
                "blocked_road_share": round(blocked, 3),
                "nearest_hospital": hospital,
                "nearest_shelter": shelter,
                "confidence": confidence,
                "source_mix": sorted({m["source"] for m in members}),
            }
        )
    return clusters


def area_covered_km2(points: Sequence[Tuple[float, float]], buffer_m: float = 300.0) -> float:
    """Grid-cell based area estimate, avoiding a heavy polygon-union dependency."""
    if not points:
        return 0.0
    cell = buffer_m * 2
    lats = [p[0] for p in points]
    lons = [p[1] for p in points]
    lat0 = sum(lats) / len(lats)
    seen = set()
    for lat, lon in points:
        north = (lat - lat0) * 111_320.0
        east = (lon - sum(lons) / len(lons)) * 111_320.0 * math.cos(math.radians(lat0))
        seen.add((int(round(north / cell)), int(round(east / cell))))
    return round(len(seen) * (cell / 1000.0) ** 2, 3)


def polygon_summary(polygon: List[List[float]]) -> dict:
    return {
        "area_km2": round(polygon_area_m2(polygon) / 1_000_000.0, 3),
        "vertex_count": len(polygon),
    }


def point_in_affected_area(lat: float, lon: float, polygon: List[List[float]]) -> bool:
    return point_in_polygon(lat, lon, polygon)

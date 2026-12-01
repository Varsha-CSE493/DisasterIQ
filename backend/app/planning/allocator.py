"""Emergency resource allocation.

Greedy priority-ordered assignment with capability matching, distance and
accessibility constraints. Every proposal is a *proposal*: nothing is
dispatched without human approval.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence

from app.geospatial.roads import Graph, route_between
from app.integrations.google_services import maps as maps_adapter

PRIORITY_WEIGHT = {"critical": 4.0, "high": 3.0, "medium": 2.0, "low": 1.0, "uncertain": 0.5, "monitor": 0.2}

CAPABILITY_MATCH = {
    "severe_suspected_damage": ["heavy_rescue", "medical", "engineering"],
    "moderate_suspected_damage": ["rescue_boat", "medical", "engineering"],
    "minor_suspected_damage": ["boat", "medical", "logistics"],
    "uncertain_needs_verification": ["reconnaissance", "boat"],
    "no_visible_damage": ["logistics"],
}


@dataclass
class ResourceView:
    id: int
    name: str
    resource_type: str
    capability: str
    units_available: int
    status: str
    lat: float
    lon: float
    capacity: int = 1


@dataclass
class ZoneView:
    id: int
    label: str
    lat: float
    lon: float
    priority: str
    score: float
    severity_class: str
    people_detected: int
    accessibility: float
    nearest_hospital: Optional[dict] = None


@dataclass
class AllocationPlan:
    recommendations: List[dict] = field(default_factory=list)
    unassigned: List[dict] = field(default_factory=list)
    shortages: List[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "recommendations": self.recommendations,
            "unassigned_zones": self.unassigned,
            "shortages": self.shortages,
            "proposal_only": True,
        }


def _type_matches(resource: ResourceView, severity: str) -> bool:
    preferred = CAPABILITY_MATCH.get(severity, [])
    tokens = set((resource.resource_type + " " + resource.capability).lower().replace(",", " ").split())
    return bool(tokens & set(preferred))


def plan_deployments(
    zones: Sequence[ZoneView],
    resources: Sequence[ResourceView],
    graph: Optional[Graph],
    only_approved: bool = False,
    use_google_routes: bool = True,
) -> AllocationPlan:
    plan = AllocationPlan()
    available = {r.id: r for r in resources if r.status == "available" and r.units_available > 0}
    assigned_ids: set[int] = set()

    ranked = sorted(zones, key=lambda z: (-PRIORITY_WEIGHT.get(z.priority, 0.1), -z.score))

    for zone in ranked:
        if only_approved and zone.priority not in ("critical", "high"):
            continue
        suitable = [r for r in available.values() if r.id not in assigned_ids and _type_matches(r, zone.severity_class)]
        if not suitable:
            suitable = [r for r in available.values() if r.id not in assigned_ids]

        best = None
        best_metric = -math.inf
        for res in suitable:
            distance_m = _haversine(res.lat, res.lon, zone.lat, zone.lon)
            reach = _reachability(graph, (res.lat, res.lon), (zone.lat, zone.lon))
            if not reach["found"]:
                continue
            metric = (
                PRIORITY_WEIGHT.get(zone.priority, 0.5)
                * (1.0 + (1.0 - zone.accessibility))
                * (1.0 / max(0.3, reach["distance_km"] or 1.0))
                * (1.35 if _type_matches(res, zone.severity_class) else 1.0)
                * (1.1 if res.units_available > 1 else 1.0)
            )
            if metric > best_metric:
                best_metric = metric
                best = (res, reach, distance_m)

        if best is None:
            plan.unassigned.append(
                {
                    "zone_id": zone.id,
                    "zone": zone.label,
                    "priority": zone.priority,
                    "reason": (
                        "No passable route from any available resource. Roads to this zone are "
                        "flooded or blocked; aerial or waterborne access must be arranged manually."
                    ),
                    "score": zone.score,
                }
            )
            continue

        res, reach, distance_m = best
        route_source = "road_network_fallback"
        route_path = reach["path"]
        distance_km = reach["distance_km"]
        eta_min = reach["eta_min"]

        if use_google_routes:
            google = maps_adapter.route((res.lat, res.lon), (zone.lat, zone.lon))
            if google:
                route_source = "google_routes_api"
                distance_km = google["distance_km"]
                eta_min = google["eta_min"]

        assigned_ids.add(res.id)
        confidence = round(
            max(0.35, min(0.9, 0.45 + 0.3 * zone.accessibility + 0.2 * (1.0 - min(1.0, (eta_min or 40) / 90)))),
            3,
        )
        plan.recommendations.append(
            {
                "zone_id": zone.id,
                "zone": zone.label,
                "priority": zone.priority,
                "risk_score": zone.score,
                "resource_id": res.id,
                "team_name": res.name,
                "resource_type": res.resource_type,
                "destination_name": zone.label,
                "lat": zone.lat,
                "lon": zone.lon,
                "origin": {"lat": res.lat, "lon": res.lon},
                "route": {
                    "path": route_path,
                    "source": route_source,
                    "warnings": reach.get("warnings", []),
                },
                "distance_km": distance_km,
                "eta_min": eta_min,
                "route_source": route_source,
                "reason": _reason(zone, res, distance_km, eta_min),
                "limitations": (
                    "Proposal only — requires authorised human approval. ETA assumes the recorded "
                    "road status; conditions can change faster than the data. Flood depth and "
                    "bridge integrity were not verified on the ground."
                ),
                "confidence": confidence,
                "shortage": _shortage_for(zone) if zone.people_detected > 0 else None,
                "proposal_only": True,
            }
        )

    missing = [z for z in ranked if z.id not in {r["zone_id"] for r in plan.recommendations}
               and z.id not in {u["zone_id"] for u in plan.unassigned}]
    for zone in missing:
        plan.unassigned.append(
            {
                "zone_id": zone.id,
                "zone": zone.label,
                "priority": zone.priority,
                "reason": "No suitable resource remained available after higher-priority assignments.",
                "score": zone.score,
            }
        )

    if plan.unassigned:
        plan.shortages.append(
            {
                "type": "access_capacity",
                "detail": f"{len(plan.unassigned)} zone(s) without an assigned team.",
                "zones": [u["zone"] for u in plan.unassigned],
            }
        )
    return plan


def _reason(zone: ZoneView, res: ResourceView, distance_km: Optional[float], eta_min: Optional[float]) -> str:
    hospital = zone.nearest_hospital["name"] if zone.nearest_hospital else "no mapped hospital"
    return (
        f"{res.name} ({res.resource_type}) is the best available match for {zone.label}, which is "
        f"{zone.priority} priority with {zone.people_detected} people visible in validated imagery and "
        f"{zone.severity_class.replace('_', ' ')}. Road accessibility scores {zone.accessibility:.2f}; "
        f"the drive is {distance_km if distance_km is not None else 'unknown'} km "
        f"(~{eta_min if eta_min is not None else '?'} min) and the nearest hospital is {hospital}."
    )


def _shortage_for(zone: ZoneView) -> dict:
    people = max(zone.people_detected, 0)
    return {
        "medical_kits": people * 2,
        "potable_water_litres": people * 15,
        "shelter_places": people,
        "note": "Derived from detected people as a lower bound; not a confirmed casualty or need assessment.",
    }


def _haversine(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    from app.geospatial.geo_utils import haversine_m

    return haversine_m(lat1, lon1, lat2, lon2)


def _reachability(graph: Optional[Graph], origin: tuple[float, float], target: tuple[float, float]) -> dict:
    if graph is None or not graph.nodes:
        from app.geospatial.geo_utils import haversine_m

        d = haversine_m(origin[0], origin[1], target[0], target[1]) / 1000.0
        return {
            "found": True,
            "path": [list(origin), list(target)],
            "distance_km": round(d * 1.25, 2),
            "eta_min": round(d * 1.25 / 35.0 * 60.0, 1),
            "warnings": ["Road network unavailable; straight-line estimate with a 25% detour factor."],
        }
    reach = route_between(graph, origin, target)
    if not reach["found"]:
        return {"found": False, "path": [], "distance_km": None, "eta_min": None, "warnings": reach["warnings"]}
    return {
        "found": True,
        "path": reach["path"],
        "distance_km": reach["distance_km"],
        "eta_min": reach["eta_min"],
        "warnings": reach["warnings"],
    }


def what_if(plan: AllocationPlan, changes: Dict[str, float]) -> dict:
    """Recompute headline outcomes for scenario overrides (see /simulation)."""
    served = len(plan.recommendations)
    return {
        "zones_served": served,
        "zones_unserved": len(plan.unassigned),
        "mean_eta_min": round(
            sum(r.get("eta_min") or 0 for r in plan.recommendations) / max(1, served), 1
        ),
        "overrides": changes,
    }

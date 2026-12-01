"""Interactive GIS layers, spatial analysis and what-if simulation."""

from __future__ import annotations

from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_scenario, require
from app.api.schemas import WhatIfRequest
from app.database.models import (
    DamageAssessment,
    DeploymentRecommendation,
    Detection,
    EmergencyResource,
    Facility,
    GeoLocation,
    MapFeature,
    RoadSegment,
    RiskAssessment,
    Scenario,
    User,
)
from app.database.session import get_db
from app.geospatial.analysis import (
    area_covered_km2,
    build_clusters,
    estimate_population_exposed,
    nearest_facility,
)
from app.geospatial.roads import build_graph, route_between
from app.planning.allocator import ResourceView, ZoneView, plan_deployments
from app.agents.base import load_context

router = APIRouter(prefix="/geospatial", tags=["geospatial"])


def _point_feature(lat: float, lon: float, props: dict, uncertainty: float = 0) -> dict:
    return {
        "type": "Feature",
        "geometry": {"type": "Point", "coordinates": [lon, lat]},
        "properties": {**props, "uncertainty_m": uncertainty},
    }


@router.get("/map")
def map_layers(
    scenario: Scenario = Depends(get_scenario),
    classes: Optional[str] = None,
    min_confidence: float = 0.0,
    source: Optional[str] = None,
    priority: Optional[str] = None,
    include_reference: bool = True,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    sid = scenario.id
    wanted = set(classes.split(",")) if classes else None

    det_query = select(Detection, GeoLocation).join(GeoLocation, GeoLocation.detection_id == Detection.id).where(
        Detection.scenario_id == sid, Detection.confidence >= min_confidence
    )
    if source:
        det_query = det_query.where(Detection.detection_source == source)
    detection_features: List[dict] = []
    for det, geo in db.execute(det_query).all():
        if wanted and det.class_name not in wanted:
            continue
        if not include_reference and det.detection_source == "reference_annotation":
            continue
        detection_features.append(
            _point_feature(
                geo.lat, geo.lon,
                {
                    "id": det.id,
                    "layer": "detection",
                    "class_name": det.class_name,
                    "confidence": det.confidence,
                    "detection_source": det.detection_source,
                    "uncertainty_m": geo.uncertainty_m,
                    "review_status": det.review_status,
                    "media_id": det.media_id,
                },
                geo.uncertainty_m,
            )
        )

    building_features = []
    for f in db.scalars(
        select(MapFeature).where(MapFeature.scenario_id == sid, MapFeature.feature_type == "building")
    ).all():
        geometry = f.geometry or {}
        if geometry.get("type") == "Polygon":
            building_features.append({
                "type": "Feature",
                "geometry": geometry,
                "properties": {"id": f.id, "layer": "building", "name": f.name, **(f.properties or {})},
            })
        elif f.lat is not None:
            building_features.append(_point_feature(f.lat, f.lon, {"id": f.id, "layer": "building", "name": f.name}))

    damage_features = []
    for d in db.scalars(
        select(DamageAssessment).where(DamageAssessment.scenario_id == sid, DamageAssessment.lat.isnot(None))
    ).all():
        damage_features.append(
            _point_feature(d.lat, d.lon, {
                "id": d.id, "layer": "damage", "feature_type": d.feature_type,
                "severity_class": d.human_label or d.severity_class,
                "confidence": d.confidence,
                "method": d.method,
            })
        )

    road_features = []
    for r in db.scalars(select(RoadSegment).where(RoadSegment.scenario_id == sid)).all():
        road_features.append({
            "type": "Feature",
            "geometry": {"type": "LineString", "coordinates": [[c[1], c[0]] for c in (r.coords or [])]},
            "properties": {"id": r.id, "layer": "road", "name": r.name, "status": r.status,
                           "depth_cm": r.depth_cm, "highway": r.highway_class},
        })

    facility_features = []
    for f in db.scalars(select(Facility).where(Facility.scenario_id == sid)).all():
        facility_features.append(
            _point_feature(f.lat, f.lon, {
                "id": f.id, "layer": "facility", "name": f.name, "facility_type": f.facility_type,
                "capacity": f.capacity, "occupancy": f.occupancy, "status": f.status,
            })
        )

    resource_features = []
    if priority is None:
        for r in db.scalars(select(EmergencyResource).where(EmergencyResource.scenario_id == sid)).all():
            resource_features.append(
                _point_feature(r.lat, r.lon, {
                    "id": r.id, "layer": "resource", "name": r.name, "resource_type": r.resource_type,
                    "status": r.status, "units_available": r.units_available,
                })
            )

    risk_features = []
    for r in db.scalars(select(RiskAssessment).where(RiskAssessment.scenario_id == sid)).all():
        if priority and r.priority not in priority.split(","):
            continue
        risk_features.append({
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [r.lon, r.lat]},
            "properties": {
                "id": r.id, "layer": "risk", "label": r.location_name, "priority": r.priority,
                "score": r.score, "people": r.people_estimate, "explanation": r.explanation,
            },
        })

    deployment_features = []
    for rec in db.scalars(
        select(DeploymentRecommendation).where(DeploymentRecommendation.scenario_id == sid)
    ).all():
        path = (rec.route or {}).get("path") or []
        if len(path) >= 2:
            deployment_features.append({
                "type": "Feature",
                "geometry": {"type": "LineString", "coordinates": [[p[1], p[0]] for p in path]},
                "properties": {"id": rec.id, "layer": "deployment", "team": rec.team_name,
                               "status": rec.status, "priority": rec.priority,
                               "destination": rec.destination_name},
            })

    affected = []
    for f in db.scalars(
        select(MapFeature).where(MapFeature.scenario_id == sid, MapFeature.feature_type == "affected_area")
    ).all():
        if (f.geometry or {}).get("type") in ("Polygon", "MultiPolygon"):
            affected.append({
                "type": "Feature", "geometry": f.geometry,
                "properties": {"id": f.id, "layer": "affected_area", "name": f.name},
            })
    for f in db.scalars(
        select(MapFeature).where(MapFeature.scenario_id == sid, MapFeature.feature_type == "flood_extent")
    ).all():
        if (f.geometry or {}).get("type") in ("Polygon", "MultiPolygon"):
            affected.append({
                "type": "Feature", "geometry": f.geometry,
                "properties": {"id": f.id, "layer": "flood_extent", "name": f.name or "Detected flood extent"},
            })

    def fc(features: List[dict]) -> dict:
        return {"type": "FeatureCollection", "features": features}

    return {
        "scenario": {"id": scenario.id, "name": scenario.name, "center": [scenario.center_lat, scenario.center_lon],
                     "bbox": scenario.bbox, "is_demo": scenario.is_demo},
        "layers": {
            "detections": fc(detection_features),
            "buildings": fc(building_features),
            "damage": fc(damage_features),
            "roads": fc(road_features),
            "facilities": fc(facility_features),
            "resources": fc(resource_features),
            "risk_zones": fc(risk_features),
            "deployments": fc(deployment_features),
            "affected": fc(affected),
        },
        "counts": {
            "detections": len(detection_features),
            "buildings": len(building_features),
            "damage": len(damage_features),
            "roads": len(road_features),
            "facilities": len(facility_features),
            "resources": len(resource_features),
            "risk_zones": len(risk_features),
            "deployments": len(deployment_features),
            "affected": len(affected),
        },
        "legend": {
            "road_status": {"open": "#2F7D5B", "damaged": "#B4791C", "flooded": "#12948A", "blocked": "#B0473C"},
            "priority": {"critical": "#B0473C", "high": "#C9553F", "medium": "#D79A2B",
                         "low": "#12948A", "uncertain": "#6B7C8E", "monitor": "#8A99A8"},
        },
    }


@router.get("/analysis")
def spatial_analysis(
    scenario: Scenario = Depends(get_scenario),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Cluster-level analysis with facilities, access and exposure."""
    ctx = load_context(db, scenario)
    clusters = ctx.clusters
    records = ctx.analysis.detection_records()
    area = area_covered_km2([(r["lat"], r["lon"]) for r in records], buffer_m=300.0) if records else 0.0
    exposure = estimate_population_exposed(scenario, clusters)

    hospitals = [f for f in ctx.facilities if f.facility_type == "hospital"]
    shelters = [f for f in ctx.facilities if f.facility_type == "shelter"]
    shelter_capacity = sum(s.capacity for s in shelters)
    shelter_occupancy = sum(s.occupancy for s in shelters)

    return {
        "clusters": clusters,
        "detection_area_km2": area,
        "population_exposure": exposure,
        "facilities": {
            "hospitals": len(hospitals),
            "shelters": len(shelters),
            "shelter_capacity": shelter_capacity,
            "shelter_occupancy": shelter_occupancy,
            "shelter_headroom": max(0, shelter_capacity - shelter_occupancy),
        },
        "roads": {
            "total": len(ctx.roads),
            "open": sum(1 for r in ctx.roads if r.status == "open"),
            "flooded": sum(1 for r in ctx.roads if r.status == "flooded"),
            "blocked": sum(1 for r in ctx.roads if r.status == "blocked"),
            "damaged": sum(1 for r in ctx.roads if r.status == "damaged"),
        },
        "method_note": (
            "Clusters are 220 m greedy groupings of georeferenced detections. Accessibility is "
            "Dijkstra distance over passable road segments, compared with straight-line distance."
        ),
    }


@router.get("/route")
def compute_route(
    scenario: Scenario = Depends(get_scenario),
    from_lat: float = Query(...),
    from_lon: float = Query(...),
    to_lat: float = Query(...),
    to_lon: float = Query(...),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    roads = db.scalars(select(RoadSegment).where(RoadSegment.scenario_id == scenario.id)).all()
    graph = build_graph(roads)
    result = route_between(graph, (from_lat, from_lon), (to_lat, to_lon))
    result["routing_note"] = (
        "Passable road-network route (flooded and blocked segments excluded). "
        "Google Routes API is used instead when configured."
    )
    return result


@router.post("/simulate")
def simulate(
    payload: WhatIfRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require("plan")),
):
    """What-if: change teams, roads or population and see the allocation change."""
    scenario = db.get(Scenario, payload.scenario_id)
    if not scenario:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Scenario not found.")
    roads = list(db.scalars(select(RoadSegment).where(RoadSegment.scenario_id == scenario.id)).all())
    resources = list(db.scalars(select(EmergencyResource).where(EmergencyResource.scenario_id == scenario.id)).all())
    risks = list(db.scalars(select(RiskAssessment).where(RiskAssessment.scenario_id == scenario.id)).all())

    base_graph = build_graph(roads)
    base_zones = _zones(risks)
    base_resources = _resources(resources)
    base_plan = plan_deployments(base_zones, base_resources, base_graph, use_google_routes=False)

    for road in roads:
        if road.id in payload.close_road_segment_ids:
            road.status = "blocked"
        if road.id in payload.reopen_road_segment_ids:
            road.status = "open"
    sim_graph = build_graph(roads)

    sim_resources = [r for r in _resources(resources) if r.id not in payload.disable_resource_ids]
    extra = [
        ResourceView(
            id=-1000 - i, name=f"Surge Team {i + 1}", resource_type="rescue_boat",
            capability="boat medical logistics", units_available=1, status="available",
            lat=scenario.center_lat, lon=scenario.center_lon,
        )
        for i in range(payload.additional_teams)
    ]
    sim_zones = [
        ZoneView(**{**z.__dict__,
                    "people_detected": int(round(z.people_detected * payload.population_multiplier)),
                    "score": min(100.0, z.score * payload.population_multiplier ** 0.25)})
        for z in base_zones
    ]
    sim_plan = plan_deployments(sim_zones, sim_resources + extra, sim_graph, use_google_routes=False)

    return {
        "baseline": _plan_summary(base_plan),
        "simulated": _plan_summary(sim_plan),
        "delta": {
            "zones_served": len(sim_plan.recommendations) - len(base_plan.recommendations),
            "zones_unserved": len(sim_plan.unassigned) - len(base_plan.unassigned),
        },
        "overrides": payload.model_dump(),
        "note": (
            "Simulation only — no real records were modified. Road and resource changes exist "
            "for the duration of this calculation."
        ),
        "simulated_recommendations": [
            {"zone": r["zone"], "team": r["team_name"], "eta_min": r["eta_min"], "priority": r["priority"]}
            for r in sim_plan.recommendations
        ],
        "simulated_unassigned": sim_plan.unassigned,
    }


def _zones(risks) -> List[ZoneView]:
    return [
        ZoneView(id=r.id, label=r.location_name, lat=r.lat, lon=r.lon, priority=r.priority,
                 score=r.score, severity_class=(r.factors or {}).get("severity_class", "uncertain_needs_verification"),
                 people_detected=r.people_estimate, accessibility=1.0 - float((r.factors or {}).get("access_deficit", 0.0)))
        for r in risks
    ]


def _resources(resources) -> List[ResourceView]:
    return [
        ResourceView(id=r.id, name=r.name, resource_type=r.resource_type, capability=r.capability,
                     units_available=r.units_available, status=r.status, lat=r.lat, lon=r.lon, capacity=r.capacity)
        for r in resources
    ]


def _plan_summary(plan) -> dict:
    return {
        "zones_served": len(plan.recommendations),
        "zones_unserved": len(plan.unassigned),
        "mean_eta_min": round(sum((r.get("eta_min") or 0) for r in plan.recommendations) / max(1, len(plan.recommendations)), 1),
        "unassigned": [u["zone"] for u in plan.unassigned],
    }

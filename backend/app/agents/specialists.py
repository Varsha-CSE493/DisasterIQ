"""The six specialist agents.

Each one reasons only from persisted, validated evidence in the DB — never from
an LLM's imagination. Agents return structured outputs, evidence references and
a confidence, which the coordinator validates before use.
"""

from __future__ import annotations

from collections import Counter
from typing import List

from app.agents.base import Agent, AgentContext, AgentOutput, evidence_ref
from app.geospatial.analysis import area_covered_km2, estimate_population_exposed
from app.planning.allocator import ResourceView, ZoneView, plan_deployments
from app.planning.risk import RiskInputs, score_location


class VisionAgent(Agent):
    name = "Vision Intelligence Agent"
    role = "Interprets object detections and their evidentiary quality"

    def run(self, ctx: AgentContext) -> AgentOutput:
        class_counts = Counter(d.class_name for d in ctx.detections)
        sources = Counter(d.detection_source for d in ctx.detections)
        confidences = [d.confidence for d in ctx.detections]
        unique_tracks = len({d.track_id for d in ctx.detections if d.track_id is not None})
        mean_conf = sum(confidences) / len(confidences) if confidences else 0.0
        low_conf = sum(1 for c in confidences if c < 0.4)

        people = sum(1 for d in ctx.detections if d.class_name == "person")
        vehicles = sum(
            1 for d in ctx.detections
            if d.class_name in ("car", "truck", "bus", "motorcycle", "bicycle", "boat")
        )
        warnings: List[str] = []
        if sources.get("reference_annotation"):
            warnings.append(
                "Some detections come from the dataset's reference annotations because no "
                "detector backend was available; they are not live model output."
            )
        if ctx.georeferenced_count < len(ctx.detections):
            warnings.append(
                f"{len(ctx.detections) - ctx.georeferenced_count} detection(s) could not be "
                "georeferenced and are excluded from spatial reasoning."
            )
        if low_conf:
            warnings.append(f"{low_conf} detection(s) fall below 0.40 confidence.")

        summary = (
            f"{len(ctx.detections)} detections across {len(class_counts)} classes "
            f"({people} people, {vehicles} vehicles) with mean confidence {mean_conf:.2f}; "
            f"{ctx.georeferenced_count} carry validated coordinates."
        )
        confidence = round(min(0.95, 0.45 + 0.5 * mean_conf) * (0.85 if low_conf > len(confidences) * 0.3 else 1.0), 3)
        return AgentOutput(
            agent_name=self.name,
            role=self.role,
            summary=summary,
            output={
                "total_detections": len(ctx.detections),
                "by_class": dict(class_counts),
                "people": people,
                "vehicles": vehicles,
                "mean_confidence": round(mean_conf, 3),
                "unique_tracks": unique_tracks,
                "detection_sources": dict(sources),
                "georeferenced": ctx.georeferenced_count,
                "warnings": warnings,
            },
            evidence=[
                evidence_ref("detection", d.id, f"{d.class_name} ({d.confidence:.2f})",
                             f"frame {d.frame_index}, source {d.detection_source}")
                for d in ctx.detections[:25]
            ],
            tool_calls=[
                {"tool": "db.query_detections", "args": {"scenario_id": ctx.scenario.id},
                 "result": f"{len(ctx.detections)} rows"},
                {"tool": "vision.aggregate", "args": {}, "result": "counts by class and confidence"},
            ],
            confidence=confidence,
        )


class DamageAgent(Agent):
    name = "Damage Assessment Agent"
    role = "Aggregates damage indicators and their uncertainty"

    def run(self, ctx: AgentContext) -> AgentOutput:
        if not ctx.damages:
            return AgentOutput(
                agent_name=self.name,
                role=self.role,
                summary="No damage assessments exist yet; damage severity is unknown, not absent.",
                output={"assessments": 0, "severity_distribution": {}, "note": "run damage analysis"},
                confidence=0.2,
            )
        dist = Counter(d.severity_class for d in ctx.damages)
        flood_vals = [float((d.evidence or {}).get("flood_coverage", 0.0)) for d in ctx.damages]
        mean_flood = sum(flood_vals) / len(flood_vals)
        severe = dist.get("severe_suspected_damage", 0)
        moderate = dist.get("moderate_suspected_damage", 0)
        uncertain = dist.get("uncertain_needs_verification", 0)
        mean_conf = sum(d.confidence for d in ctx.damages) / len(ctx.damages)
        severity_index = min(
            1.0,
            (severe * 1.0 + moderate * 0.65 + dist.get("minor_suspected_damage", 0) * 0.35)
            / max(1, len(ctx.damages)),
        )
        summary = (
            f"{len(ctx.damages)} assessed features: {severe} severe, {moderate} moderate, "
            f"{uncertain} uncertain; mean flood coverage {mean_flood:.0%}."
        )
        return AgentOutput(
            agent_name=self.name,
            role=self.role,
            summary=summary,
            output={
                "assessments": len(ctx.damages),
                "severity_distribution": dict(dist),
                "severity_index": round(severity_index, 3),
                "mean_flood_coverage": round(mean_flood, 3),
                "mean_confidence": round(mean_conf, 3),
                "method": "unsupervised water index + brightness/texture change",
                "uncertainty_note": (
                    "Optical screening only; no SAR or trained damage classifier. Structural "
                    "conclusions need field verification."
                ),
            },
            evidence=[
                evidence_ref("damage_assessment", d.id,
                             f"{d.feature_type} {d.severity_class}",
                             f"confidence {d.confidence:.2f}, flood {(d.evidence or {}).get('flood_coverage', 0):.0%}")
                for d in ctx.damages[:25]
            ],
            tool_calls=[{"tool": "damage.aggregate", "args": {"scenario_id": ctx.scenario.id},
                         "result": f"{len(ctx.damages)} assessments"}],
            confidence=round(max(0.3, min(0.85, mean_conf)), 3),
        )


class GeospatialAgent(Agent):
    name = "Geospatial Intelligence Agent"
    role = "Analyses affected area, exposure and geographic clustering"

    def run(self, ctx: AgentContext) -> AgentOutput:
        records = ctx.analysis.detection_records()
        points = [(r["lat"], r["lon"]) for r in records]
        area = area_covered_km2(points, buffer_m=300.0) if points else 0.0
        exposure = estimate_population_exposed(ctx.scenario, ctx.clusters)
        affected_km2 = float(ctx.scenario.area_km2 or 0.0)
        summary = (
            f"{len(ctx.clusters)} geographic clusters over {area} km² of detected activity inside "
            f"a {affected_km2} km² affected scenario area; "
            + (
                f"estimated exposed population {exposure['estimate']:,} "
                f"({exposure['method'].replace('_', ' ')})"
                if exposure["available"]
                else "no population dataset attached, exposure not estimated"
            )
            + "."
        )
        return AgentOutput(
            agent_name=self.name,
            role=self.role,
            summary=summary,
            output={
                "clusters": len(ctx.clusters),
                "detection_area_km2": area,
                "affected_area_km2": affected_km2,
                "population_exposure": exposure,
                "cluster_centroids": [
                    {"id": c["id"], "label": c["label"], "lat": c["lat"], "lon": c["lon"]}
                    for c in ctx.clusters
                ],
                "coverage_method": "300 m grid cells over georeferenced detections",
            },
            evidence=[
                evidence_ref("cluster", c["id"], c["label"],
                             f"{c['detection_count']} detections, confidence {c['confidence']:.2f}")
                for c in ctx.clusters[:20]
            ],
            tool_calls=[
                {"tool": "geospatial.cluster", "args": {"radius_m": 220},
                 "result": f"{len(ctx.clusters)} clusters"},
                {"tool": "geospatial.area", "args": {"cell_m": 600}, "result": f"{area} km²"},
            ],
            confidence=0.82 if records else 0.3,
        )


class AccessibilityAgent(Agent):
    name = "Accessibility Agent"
    role = "Evaluates road reachability and proximity to critical facilities"

    def run(self, ctx: AgentContext) -> AgentOutput:
        if not ctx.clusters:
            return AgentOutput(
                agent_name=self.name, role=self.role,
                summary="No georeferenced clusters to evaluate for access.",
                output={"zones": [], "impassable_segments": 0}, confidence=0.25,
            )
        zones = []
        for c in ctx.clusters:
            zones.append(
                {
                    "zone": c["label"],
                    "cluster_id": c["id"],
                    "accessibility": c["accessibility"],
                    "accessible": c["accessibility"] > 0.05,
                    "blocked_road_share": c["blocked_road_share"],
                    "nearest_hospital": c["nearest_hospital"],
                    "nearest_shelter": c["nearest_shelter"],
                }
            )
        impassable = [r for r in ctx.roads if r.status in ("flooded", "blocked")]
        inaccessible = [z for z in zones if not z["accessible"]]
        summary = (
            f"{len(zones) - len(inaccessible)}/{len(zones)} zones reachable over the road network; "
            f"{len(impassable)} of {len(ctx.roads)} mapped segments are flooded or blocked."
        )
        return AgentOutput(
            agent_name=self.name,
            role=self.role,
            summary=summary,
            output={
                "zones": zones,
                "impassable_segments": len(impassable),
                "total_segments": len(ctx.roads),
                "inaccessible_zones": [z["zone"] for z in inaccessible],
                "method": "Dijkstra over passable road segments (flooded/blocked excluded)",
            },
            evidence=[
                evidence_ref("road_segment", r.id, f"{r.name} — {r.status}",
                             f"depth {r.depth_cm:.0f} cm")
                for r in impassable[:15]
            ] + [
                evidence_ref("facility", z["nearest_hospital"]["id"], z["nearest_hospital"]["name"],
                             f"{z['nearest_hospital']['distance_km']} km")
                for z in zones if z.get("nearest_hospital")
            ][:10],
            tool_calls=[
                {"tool": "roads.build_graph", "args": {}, "result": f"{len(ctx.roads)} segments"},
                {"tool": "roads.shortest_path", "args": {"mode": "dijkstra"},
                 "result": f"{len(inaccessible)} unreachable zones"},
            ],
            confidence=0.8 if ctx.roads else 0.35,
        )


class RiskAgent(Agent):
    name = "Risk Prioritization Agent"
    role = "Ranks zones with a transparent, weighted risk model"

    def run(self, ctx: AgentContext) -> AgentOutput:
        if not ctx.clusters:
            return AgentOutput(
                agent_name=self.name, role=self.role,
                summary="No clusters available for prioritisation.",
                output={"zones": []}, confidence=0.2,
            )
        zones = []
        for c in ctx.clusters:
            hospital_km = (c["nearest_hospital"] or {}).get("distance_km", 8.0)
            inp = RiskInputs(
                people_estimate=max(c["people_detected"], 0),
                severity_class=c["severity_class"],
                flood_coverage=c["flood_coverage"],
                accessibility=c["accessibility"],
                hospital_distance_km=hospital_km,
                blocked_road_share=c["blocked_road_share"],
                confidence=c["confidence"],
                label=c["label"],
                evidence_refs=[
                    evidence_ref("cluster", c["id"], c["label"],
                                 f"{c['detection_count']} detections, {c['people_detected']} people"),
                    *[evidence_ref("damage_assessment", d, f"damage assessment {d}")
                      for d in c["damage_events"][:5]],
                ],
            )
            result = score_location(inp)
            zones.append(
                {
                    "cluster_id": c["id"],
                    "label": c["label"],
                    "lat": c["lat"],
                    "lon": c["lon"],
                    "people_detected": c["people_detected"],
                    "vehicles_detected": c["vehicles_detected"],
                    "severity_class": c["severity_class"],
                    "accessibility": c["accessibility"],
                    **result,
                }
            )
        zones.sort(key=lambda z: -z["score"])
        counts = Counter(z["priority"] for z in zones)
        summary = (
            f"{len(zones)} zones scored on a documented weighted model: "
            + ", ".join(f"{v} {k}" for k, v in counts.most_common())
            + "."
        )
        return AgentOutput(
            agent_name=self.name,
            role=self.role,
            summary=summary,
            output={
                "zones": zones,
                "priority_counts": dict(counts),
                "weights": zones[0]["factors"]["weights"] if zones else {},
                "method": "weighted multi-factor score with confidence adjustment",
            },
            evidence=[
                evidence_ref("cluster", z["cluster_id"], z["label"],
                             f"score {z['score']} ({z['priority']})")
                for z in zones[:10]
            ],
            tool_calls=[{"tool": "risk.score", "args": {"model": "weighted_v1"},
                         "result": f"{len(zones)} zones scored"}],
            confidence=round(
                sum(c["confidence"] for c in ctx.clusters) / len(ctx.clusters), 3
            ),
        )


class ResponseAgent(Agent):
    name = "Emergency Response Planning Agent"
    role = "Proposes resource deployment and identifies shortages"

    def run(self, ctx: AgentContext, risk_zones: List[dict] | None = None) -> AgentOutput:
        zones = risk_zones or []
        if not zones:
            return AgentOutput(
                agent_name=self.name, role=self.role,
                summary="No prioritised zones; nothing to allocate.",
                output={"recommendations": []}, confidence=0.2,
            )
        zone_views = [
            ZoneView(
                id=idx + 1,
                label=z["label"],
                lat=z["lat"],
                lon=z["lon"],
                priority=z["priority"],
                score=z["score"],
                severity_class=z["severity_class"],
                people_detected=z["people_detected"],
                accessibility=z["accessibility"],
                nearest_hospital=None,
            )
            for idx, z in enumerate(zones)
        ]
        # map zone ids back to cluster ids for persistence
        zone_to_cluster = {idx + 1: z["cluster_id"] for idx, z in enumerate(zones)}
        resources = [
            ResourceView(
                id=r.id, name=r.name, resource_type=r.resource_type, capability=r.capability,
                units_available=r.units_available, status=r.status, lat=r.lat, lon=r.lon,
                capacity=r.capacity,
            )
            for r in ctx.resources
        ]
        plan = plan_deployments(zone_views, resources, ctx.analysis.graph)
        for rec in plan.recommendations:
            rec["cluster_id"] = zone_to_cluster.get(rec["zone_id"])
        summary = (
            f"{len(plan.recommendations)} deployment proposal(s) generated from "
            f"{len(resources)} resources; {len(plan.unassigned)} zone(s) could not be served."
        )
        return AgentOutput(
            agent_name=self.name,
            role=self.role,
            summary=summary,
            output={
                **plan.to_dict(),
                "resources_considered": len(resources),
                "available_resources": len([r for r in resources if r.status == "available"]),
            },
            evidence=[
                evidence_ref("resource", r["resource_id"], r["team_name"],
                             f"{r['resource_type']} → {r['zone']}")
                for r in plan.recommendations
            ] + [
                evidence_ref("risk_zone", z["cluster_id"], z["label"],
                             f"priority {z['priority']}") for z in zones[:8]
            ],
            tool_calls=[
                {"tool": "planning.allocate", "args": {"strategy": "priority_greedy"},
                 "result": f"{len(plan.recommendations)} proposals"},
                {"tool": "roads.route", "args": {"exclude": ["flooded", "blocked"]},
                 "result": "passable-route ETAs"},
            ],
            confidence=0.72 if resources else 0.4,
        )

"""Risk model, road routing and resource allocation behaviour."""

from __future__ import annotations

from app.geospatial.roads import Graph, accessibility_score, build_graph, route_between
from app.planning.allocator import ResourceView, ZoneView, plan_deployments
from app.planning.risk import RiskInputs, score_location


def _inputs(**over):
    base = dict(
        people_estimate=8, severity_class="moderate_suspected_damage", flood_coverage=0.5,
        accessibility=0.7, hospital_distance_km=2.0, blocked_road_share=0.2,
        confidence=0.8, label="Zone A1",
    )
    base.update(over)
    return RiskInputs(**base)


def test_higher_exposure_scores_higher():
    low = score_location(_inputs(people_estimate=0))
    high = score_location(_inputs(people_estimate=20))
    assert high["score"] > low["score"]


def test_severity_and_flood_increase_priority():
    mild = score_location(_inputs(severity_class="no_visible_damage", flood_coverage=0.0, accessibility=1.0))
    severe = score_location(_inputs(severity_class="severe_suspected_damage", flood_coverage=1.0, accessibility=0.1))
    assert severe["score"] > mild["score"]
    assert severe["priority"] in ("critical", "high")


def test_low_confidence_is_marked_uncertain_not_critical():
    result = score_location(_inputs(confidence=0.3, people_estimate=50))
    assert result["priority"] == "uncertain"
    assert "provisional" in result["uncertainty"].lower()


def test_score_is_bounded_and_explained():
    result = score_location(_inputs(people_estimate=999, severity_class="severe_suspected_damage",
                                    flood_coverage=1.0, accessibility=0.0,
                                    hospital_distance_km=40, blocked_road_share=1.0, confidence=1.0))
    assert 0 <= result["score"] <= 100
    assert result["explanation"].startswith("Zone A1")
    assert result["evidence_refs"] == []
    contributions = result["factors"]["contributions"]
    assert {c["factor"] for c in contributions} >= {"people_exposure", "flood_exposure"}
    assert all("reason" in c for c in contributions)


# ------------------------------------------------------------------ routing
def _graph():
    class Road:
        def __init__(self, name, coords, status, hw="secondary"):
            self.name, self.coords, self.status, self.highway_class = name, coords, status, hw

    return build_graph([
        Road("West", [[9.50, 76.40], [9.50, 76.41]], "open"),
        Road("Flooded link", [[9.50, 76.41], [9.50, 76.42]], "flooded"),
        Road("North detour", [[9.50, 76.40], [9.52, 76.40]], "open"),
        Road("East approach", [[9.52, 76.40], [9.52, 76.42]], "open"),
        Road("East drop", [[9.52, 76.42], [9.50, 76.42]], "open"),
    ])


def test_route_avoids_flooded_segments():
    result = route_between(_graph(), (9.50, 76.40), (9.50, 76.42))
    assert result["found"] is True
    lats = [p[0] for p in result["path"]]
    assert max(lats) > 9.51, "should detour north around the flooded link"


def test_unreachable_target_reports_reason():
    graph = _graph()
    for node, edges in list(graph.edges.items()):
        graph.edges[node] = [e for e in edges if e[2] != "blocked"]
    isolated = Graph()
    isolated.add_node(1, (9.60, 76.60))
    isolated.add_node(2, (9.61, 76.61))
    isolated.add_edge(1, 2, "blocked", "road")
    result = route_between(isolated, (9.60, 76.60), (9.61, 76.61))
    assert result["found"] is False
    assert result["path"] == []
    assert any("flooded or blocked" in w for w in result["warnings"])


def test_accessibility_is_degraded_on_detour():
    direct = accessibility_score(_graph(), (9.50, 76.40), (9.52, 76.40))
    detour = accessibility_score(_graph(), (9.50, 76.40), (9.50, 76.42))
    assert direct["score"] > detour["score"]


# ------------------------------------------------------------------ allocation
def _zones():
    return [
        ZoneView(id=1, label="Critical zone", lat=9.50, lon=76.40, priority="critical", score=88.0,
                 severity_class="severe_suspected_damage", people_detected=14, accessibility=0.4),
        ZoneView(id=2, label="Medium zone", lat=9.51, lon=76.41, priority="medium", score=42.0,
                 severity_class="minor_suspected_damage", people_detected=2, accessibility=0.9),
    ]


def _resources():
    return [
        ResourceView(id=1, name="Boat team", resource_type="rescue_boat",
                     capability="boat rescue medical", units_available=1, status="available",
                     lat=9.495, lon=76.395),
        ResourceView(id=2, name="Ambulance", resource_type="medical",
                     capability="medical evacuation", units_available=1, status="available",
                     lat=9.505, lon=76.405),
    ]


def test_critical_zone_is_served_first():
    plan = plan_deployments(_zones(), _resources(), _graph(), use_google_routes=False)
    assert plan.recommendations, "expected at least one deployment proposal"
    assert plan.recommendations[0]["priority"] == "critical"
    assert plan.recommendations[0]["proposal_only"] is True
    assert plan.recommendations[0]["route_source"] in ("road_network_fallback", "google_routes_api")
    assert "approval" in plan.recommendations[0]["limitations"].lower()


def test_no_resources_leaves_zones_unassigned_with_shortage():
    plan = plan_deployments(_zones(), [], _graph(), use_google_routes=False)
    assert plan.recommendations == []
    assert len(plan.unassigned) == 2
    assert plan.shortages


def test_busy_resources_are_not_assigned():
    busy = [ResourceView(id=9, name="Committed", resource_type="medical", capability="medical",
                         units_available=1, status="assigned", lat=9.5, lon=76.4)]
    plan = plan_deployments(_zones(), busy, _graph(), use_google_routes=False)
    assert plan.recommendations == []

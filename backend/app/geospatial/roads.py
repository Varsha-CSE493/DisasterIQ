"""Road-network graph, accessibility scoring and route computation.

Flooded or blocked segments are excluded from traversal, so "nearby" never
implies "reachable". When Google Routes is configured it is used for the final
leg, with this graph as the auditable fallback.
"""

from __future__ import annotations

import heapq
import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

from app.geospatial.geo_utils import haversine_m

Coord = Tuple[float, float]  # lat, lon
PASSABLE = {"open", "damaged"}  # damaged road = passable with caution
IMPASSABLE = {"flooded", "blocked"}
CLASS_SPEED_KMH = {
    "motorway": 80,
    "trunk": 70,
    "primary": 55,
    "secondary": 45,
    "tertiary": 35,
    "residential": 25,
    "service": 15,
    "track": 12,
}


@dataclass
class Graph:
    nodes: Dict[int, Coord] = field(default_factory=dict)
    edges: Dict[int, List[Tuple[int, float, str, str]]] = field(default_factory=dict)

    def add_node(self, key: int, coord: Coord) -> None:
        self.nodes[key] = coord
        self.edges.setdefault(key, [])

    def add_edge(self, a: int, b: int, status: str, highway: str) -> None:
        """Roads are bidirectional unless the caller says otherwise."""
        if a not in self.nodes or b not in self.nodes:
            return
        dist = haversine_m(*self.nodes[a], *self.nodes[b])
        self.edges[a].append((b, dist, status, highway))
        self.edges[b].append((a, dist, status, highway))

    def nearest(self, coord: Coord, passable_only: bool = False) -> Optional[int]:
        best, best_d = None, float("inf")
        for key, node in self.nodes.items():
            d = haversine_m(coord[0], coord[1], node[0], node[1])
            if d < best_d:
                if passable_only and not self._has_passable(key):
                    continue
                best, best_d = key, d
        return best

    def _has_passable(self, key: int) -> bool:
        return any(s in PASSABLE for _, _, s, _ in self.edges.get(key, []))

    def shortest_path(self, start: int, goal: int) -> Tuple[Optional[List[int]], float, List[str]]:
        """Dijkstra over passable edges. Returns (path, distance_m, warnings)."""
        warnings: List[str] = []
        if start not in self.nodes or goal not in self.nodes:
            return None, math.inf, ["Start or goal node outside the road network."]
        heap: List[Tuple[float, int]] = [(0.0, start)]
        dist = {start: 0.0}
        prev: Dict[int, int] = {}
        while heap:
            d, u = heapq.heappop(heap)
            if u == goal:
                break
            if d > dist.get(u, math.inf):
                continue
            for v, w, status, _ in self.edges.get(u, []):
                if status in IMPASSABLE:
                    continue
                nd = d + w
                if nd < dist.get(v, math.inf):
                    dist[v] = nd
                    prev[v] = u
                    heapq.heappush(heap, (nd, v))
        if goal not in dist:
            warnings.append(
                "No route on passable segments: intervening roads are flooded or blocked; "
                "aerial or boat access would be required."
            )
            return None, math.inf, warnings
        path = [goal]
        while path[-1] != start:
            path.append(prev[path[-1]])
        path.reverse()
        return list(reversed(path)), dist[goal], warnings


def build_graph(roads: Sequence[object], snap_m: float = 30.0) -> Graph:
    """Build a routable graph, stitching vertices that represent the same junction.

    Surveyed vector data rarely shares exact coordinates at intersections, so
vertices within ``snap_m`` are merged into one node. The snap radius is kept
    small (30 m) and documented so routing never joins distant roads silently.
    """
    graph = Graph()
    next_key = 1

    def node_for(coord: Coord) -> int:
        nonlocal next_key
        best, best_d = None, float("inf")
        for key, existing in graph.nodes.items():
            d = haversine_m(coord[0], coord[1], existing[0], existing[1])
            if d < best_d:
                best, best_d = key, d
        if best is not None and best_d <= snap_m:
            return best
        key = next_key
        next_key += 1
        graph.add_node(key, coord)
        return key

    for road in roads:
        coords: Optional[List[List[float]]] = getattr(road, "coords", None)
        if not coords:
            continue
        keys = [node_for((lat, lon)) for lat, lon in coords]
        for a, b in zip(keys, keys[1:]):
            if a != b:
                graph.add_edge(a, b, getattr(road, "status", "open"), getattr(road, "highway_class", "secondary"))
    return graph


def accessibility_score(graph: Graph, origin: Coord, target: Coord) -> dict:
    """How reachable is ``target`` from ``origin`` given the current network?"""
    start = graph.nearest(origin)
    goal = graph.nearest(target)
    path, distance, warnings = graph.shortest_path(start, goal) if start is not None and goal is not None else (None, math.inf, ["Road network unavailable"])
    straight = haversine_m(origin[0], origin[1], target[0], target[1])

    if path is None:
        return {
            "accessible": False,
            "score": 0.0,
            "distance_km": None,
            "straight_line_km": round(straight / 1000.0, 2),
            "eta_min": None,
            "path": [],
            "warnings": warnings,
        }

    if straight < 1.0:
        return {
            "accessible": True,
            "score": 1.0,
            "distance_km": round(distance / 1000.0, 2),
            "straight_line_km": 0.0,
            "path": [list(graph.nodes[n]) for n in path],
            "warnings": warnings,
        }
    detour_ratio = max(1.0, distance / straight)
    base_score = max(0.0, min(1.0, 1.0 / detour_ratio))
    # A route that exists but passes many flooded segments is degraded access,
    # not good access: penalise the share of impassable edges along the path.
    path_edges = [edge for node in path for edge in graph.edges.get(node, []) if edge[0] in set(path)]
    impassable = sum(1 for e in path_edges if e[2] in IMPASSABLE)
    total_edges = max(1, len(path) - 1)
    near_blocked = blocked_share_near(graph, path, radius_km=0.35)
    score = base_score * (1.0 - 0.35 * near_blocked)
    return {
        "accessible": True,
        "score": round(score, 3),
        "distance_km": round(distance / 1000.0, 2),
        "straight_line_km": round(straight / 1000.0, 2),
        "path": [list(graph.nodes[n]) for n in path],
        "warnings": warnings,
    }


def route_between(graph: Graph, origin: Coord, target: Coord) -> dict:
    start = graph.nearest(origin)
    goal = graph.nearest(target)
    if start is None or goal is None:
        return {"found": False, "path": [], "distance_km": None, "eta_min": None,
                "warnings": ["Road network unavailable for this scenario."]}
    path, distance, warnings = graph.shortest_path(start, goal)
    if path is None:
        return {"found": False, "path": [], "distance_km": None, "eta_min": None, "warnings": warnings}
    coords = [list(graph.nodes[n]) for n in path]
    avg_kmh = 35.0
    eta = (distance / 1000.0) / avg_kmh * 60.0
    return {
        "found": True,
        "path": coords,
        "distance_km": round(distance / 1000.0, 2),
        "eta_min": round(eta, 1),
        "warnings": warnings,
    }


def blocked_share_near(graph: Graph, path: Sequence[int], radius_km: float = 0.35) -> float:
    """Share of passable/impassable segments adjacent to the route corridor."""
    on_path = set(path)
    total, blocked = 0, 0
    for node in path:
        for (neighbour, _dist, status, _hw) in graph.edges.get(node, []):
            if neighbour in on_path:
                continue
            total += 1
            if status in IMPASSABLE:
                blocked += 1
    return blocked / total if total else 0.0


def blocked_share(roads: Sequence[object], near: Coord, radius_km: float = 2.0) -> float:
    """Share of road segments within ``radius_km`` that are impassable."""
    total, blocked = 0, 0
    for road in roads:
        coords = getattr(road, "coords", None) or []
        if not coords:
            continue
        midpoint = coords[len(coords) // 2]
        if haversine_m(near[0], near[1], midpoint[0], midpoint[1]) > radius_km * 1000:
            continue
        total += 1
        if getattr(road, "status", "open") in IMPASSABLE:
            blocked += 1
    return blocked / total if total else 0.0

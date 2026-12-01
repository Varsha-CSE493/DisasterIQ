"""Small, dependency-free geodesy helpers used across the platform.

Everything works in WGS84 degrees as the public interface and metres locally.
"""

from __future__ import annotations

import math
from typing import Iterable, Tuple

WGS84_A = 6378137.0
WGS84_F = 1 / 298.257223563
WGS84_E2 = WGS84_F * (2 - WGS84_F)


def meridional_radius(lat_deg: float) -> float:
    """Radius of curvature in the meridian (metres per radian of latitude)."""
    lat = math.radians(lat_deg)
    s = math.sin(lat)
    return WGS84_A * (1 - WGS84_E2) / (1 - WGS84_E2 * s * s) ** 1.5


def prime_vertical_radius(lat_deg: float) -> float:
    lat = math.radians(lat_deg)
    s = math.sin(lat)
    return WGS84_A / math.sqrt(1 - WGS84_E2 * s * s)


def offset_meters_to_latlon(lat0: float, lon0: float, north_m: float, east_m: float) -> Tuple[float, float]:
    """Local tangent-plane (NED north/east metres) -> WGS84 degrees."""
    lat = lat0 + math.degrees(north_m / meridional_radius(lat0))
    lon = lon0 + math.degrees(east_m / (prime_vertical_radius(lat0) * math.cos(math.radians(lat0))))
    return lat, lon


def latlon_to_offset_meters(lat0: float, lon0: float, lat: float, lon: float) -> Tuple[float, float]:
    """WGS84 degrees -> local tangent-plane north/east metres."""
    north = math.radians(lat - lat0) * meridional_radius(lat0)
    east = math.radians(lon - lon0) * prime_vertical_radius(lat0) * math.cos(math.radians(lat0))
    return north, east


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in metres."""
    r = 6371008.8
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(min(1.0, math.sqrt(a)))


def bearing_deg(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    y = math.sin(dl) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return (math.degrees(math.atan2(y, x)) + 360.0) % 360.0


def bbox_from_points(points: Iterable[Tuple[float, float]]) -> list[float]:
    """[[lat, lon], ...] -> [minLon, minLat, maxLon, maxLat]."""
    pts = list(points)
    if not pts:
        return [0.0, 0.0, 0.0, 0.0]
    lats = [p[0] for p in pts]
    lons = [p[1] for p in pts]
    return [min(lons), min(lats), max(lons), max(lats)]


def polygon_area_m2(points: list[list[float]]) -> float:
    """Planar approximation of a lat/lon polygon area, good enough at city scale."""
    if len(points) < 3:
        return 0.0
    lat0 = sum(p[0] for p in points) / len(points)
    lon0 = sum(p[1] for p in points) / len(points)
    xy = [latlon_to_offset_meters(lat0, lon0, p[0], p[1]) for p in points]
    area = 0.0
    for i in range(len(xy)):
        x1, y1 = xy[i]
        x2, y2 = xy[(i + 1) % len(xy)]
        area += x1 * y2 - x2 * y1
    return abs(area) / 2.0


def point_in_polygon(lat: float, lon: float, polygon: list[list[float]]) -> bool:
    """Ray casting on lat/lon, valid at the scales this application uses."""
    inside = False
    n = len(polygon)
    if n < 3:
        return False
    j = n - 1
    for i in range(n):
        yi, xi = polygon[i]
        yj, xj = polygon[j]
        if ((yi > lat) != (yj > lat)) and (
            lon < (xj - xi) * (lat - yi) / ((yj - yi) or 1e-12) + xi
        ):
            inside = not inside
        j = i
    return inside


def destination_point(lat: float, lon: float, bearing: float, distance_m: float) -> Tuple[float, float]:
    return offset_meters_to_latlon(
        lat, lon, distance_m * math.cos(math.radians(bearing)), distance_m * math.sin(math.radians(bearing))
    )

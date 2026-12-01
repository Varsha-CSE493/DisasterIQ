"""Camera-ray georeferencing engine.

Given UAV GNSS position, altitude, gimbal orientation (yaw/pitch/roll) and
calibrated intrinsics, each image pixel is converted into a NED ray that is
intersected with the terrain surface. This is a real photogrammetric
computation, not a copy of the drone's own coordinate.

Conventions
-----------
* Pixel coordinates: origin top-left, ``u`` right, ``v`` down.
* Camera frame: x right, y down, z forward (OpenCV convention).
* Navigation frame: NED (x North, y East, z Down), metres.
* ``yaw``    degrees clockwise from North (0 = facing North).
* ``pitch``  degrees, 0 = horizon, -90 = straight down (nadir).
* ``roll``   degrees, positive = right wing down.
* ``altitude`` metres above the WGS84 ellipsoid (MSL) for the camera.
* ``ground_elevation`` metres above the same datum at the target.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from typing import Callable, List, Optional, Sequence, Tuple

from app.geospatial.geo_utils import offset_meters_to_latlon, latlon_to_offset_meters

Matrix = List[List[float]]


def _matmul(a: Matrix, b: Matrix) -> Matrix:
    return [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)] for i in range(3)]


def _matvec(m: Matrix, v: Sequence[float]) -> Tuple[float, float, float]:
    return (
        m[0][0] * v[0] + m[0][1] * v[1] + m[0][2] * v[2],
        m[1][0] * v[0] + m[1][1] * v[1] + m[1][2] * v[2],
        m[2][0] * v[0] + m[2][1] * v[1] + m[2][2] * v[2],
    )


def rotation_body_to_ned(yaw_deg: float, pitch_deg: float, roll_deg: float) -> Matrix:
    """R = Rz(yaw) @ Ry(pitch) @ Rx(roll) in the NED frame."""
    y, p, r = (math.radians(a) for a in (yaw_deg, pitch_deg, roll_deg))
    cy, sy = math.cos(y), math.sin(y)
    cp, sp = math.cos(p), math.sin(p)
    cr, sr = math.cos(r), math.sin(r)
    rz = [[cy, -sy, 0.0], [sy, cy, 0.0], [0.0, 0.0, 1.0]]
    ry = [[cp, 0.0, sp], [0.0, 1.0, 0.0], [-sp, 0.0, cp]]
    rx = [[1.0, 0.0, 0.0], [0.0, cr, -sr], [0.0, sr, cr]]
    return _matmul(rz, _matmul(ry, rx))


# Maps camera axes (x right, y down, z forward) into body axes (x fwd, y right, z down).
CAM_TO_BODY: Matrix = [
    [0.0, 0.0, 1.0],
    [1.0, 0.0, 0.0],
    [0.0, 1.0, 0.0],
]


@dataclass
class CameraModel:
    fx: float
    fy: float
    cx: float
    cy: float
    width_px: int
    height_px: int

    @classmethod
    def from_fov(
        cls, width_px: int, height_px: int, hfov_deg: float, vfov_deg: Optional[float] = None
    ) -> "CameraModel":
        """Build intrinsics from field of view when no calibration file is supplied."""
        fx = (width_px / 2.0) / math.tan(math.radians(hfov_deg) / 2.0)
        if vfov_deg is None:
            # Square pixels: same focal length in both axes.
            fy = fx
        else:
            fy = (height_px / 2.0) / math.tan(math.radians(vfov_deg) / 2.0)
        return cls(fx=fx, fy=fy, cx=width_px / 2.0, cy=height_px / 2.0, width_px=width_px, height_px=height_px)

    @classmethod
    def from_dict(cls, data: dict, width_px: int, height_px: int) -> "CameraModel":
        intr = (data or {}).get("intrinsics") or data or {}
        if all(k in intr for k in ("fx", "fy", "cx", "cy")):
            return cls(
                fx=float(intr["fx"]),
                fy=float(intr["fy"]),
                cx=float(intr.get("cx", width_px / 2)),
                cy=float(intr.get("cy", height_px / 2)),
                width_px=width_px,
                height_px=height_px,
            )
        hfov = float(intr.get("hfov_deg", (data or {}).get("hfov_deg", 73.7)))
        return cls.from_fov(width_px, height_px, hfov, intr.get("vfov_deg"))

    def to_dict(self) -> dict:
        return {
            "fx": round(self.fx, 3),
            "fy": round(self.fy, 3),
            "cx": round(self.cx, 2),
            "cy": round(self.cy, 2),
            "width_px": self.width_px,
            "height_px": self.height_px,
            "hfov_deg": round(
                math.degrees(2 * math.atan((self.width_px / 2.0) / self.fx)), 2
            ),
        }


TerrainFn = Callable[[float, float], float]


def flat_terrain(elevation_m: float) -> TerrainFn:
    return lambda _lat, _lon: elevation_m


@dataclass
class GeoEstimate:
    lat: float
    lon: float
    uncertainty_m: float
    ground_elevation_m: float
    altitude_agl_m: float
    distance_m: float
    incidence_deg: float
    method: str
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "lat": round(self.lat, 7),
            "lon": round(self.lon, 7),
            "uncertainty_m": round(self.uncertainty_m, 2),
            "ground_elevation_m": round(self.ground_elevation_m, 2),
            "altitude_agl_m": round(self.altitude_agl_m, 2),
            "distance_m": round(self.distance_m, 1),
            "incidence_deg": round(self.incidence_deg, 2),
            "method": self.method,
            "warnings": self.warnings,
        }


class GeoreferenceError(ValueError):
    """Raised when a pixel cannot be georeferenced from the supplied metadata."""


@dataclass
class FlightMetadata:
    lat: float
    lon: float
    altitude_m: float
    yaw_deg: float
    pitch_deg: float
    roll_deg: float
    ground_elevation_m: float = 0.0
    gnss_sigma_m: float = 2.0
    altitude_sigma_m: float = 1.5
    angle_sigma_deg: float = 0.6
    terrain_sigma_m: float = 1.0

    @classmethod
    def from_media_meta(cls, meta: dict) -> "FlightMetadata":
        required = ("gps_lat", "gps_lon", "altitude_m")
        missing = [k for k in required if meta.get(k) is None]
        if missing:
            raise GeoreferenceError(
                "Missing UAV metadata: " + ", ".join(missing) + ". Georeferencing unavailable."
            )
        if meta.get("yaw_deg") is None or meta.get("pitch_deg") is None:
            raise GeoreferenceError(
                "Missing camera orientation (yaw/pitch). Georeferencing would be approximate only."
            )
        return cls(
            lat=float(meta["gps_lat"]),
            lon=float(meta["gps_lon"]),
            altitude_m=float(meta["altitude_m"]),
            yaw_deg=float(meta["yaw_deg"]),
            pitch_deg=float(meta["pitch_deg"]),
            roll_deg=float(meta.get("roll_deg") or 0.0),
            ground_elevation_m=float(meta.get("ground_elevation_m") or 0.0),
            gnss_sigma_m=float(meta.get("gnss_sigma_m") or 2.0),
            altitude_sigma_m=float(meta.get("altitude_sigma_m") or 1.5),
            angle_sigma_deg=float(meta.get("angle_sigma_deg") or 0.6),
            terrain_sigma_m=float(meta.get("terrain_sigma_m") or 1.0),
        )


def _project_core(
    camera: CameraModel,
    flight: FlightMetadata,
    u: float,
    v: float,
    terrain: Optional[TerrainFn],
    max_distance_m: float,
) -> dict:
    """Pure ray-terrain intersection, no uncertainty propagation."""
    if camera.fx <= 0 or camera.fy <= 0:
        raise GeoreferenceError("Invalid camera intrinsics: focal length must be positive.")

    d_cam = ((u - camera.cx) / camera.fx, (v - camera.cy) / camera.fy, 1.0)
    r_ned = rotation_body_to_ned(flight.yaw_deg, flight.pitch_deg, flight.roll_deg)
    d_body = _matvec(CAM_TO_BODY, d_cam)
    d_ned = _matvec(r_ned, d_body)
    norm = math.sqrt(sum(c * c for c in d_ned)) or 1.0
    d_ned = (d_ned[0] / norm, d_ned[1] / norm, d_ned[2] / norm)

    # d_ned[2] is the downward component; positive means the ray goes down.
    if d_ned[2] <= 0.02:
        raise GeoreferenceError(
            "Ray does not intersect the ground (pixel is at or above the horizon)."
        )

    ground = flight.ground_elevation_m
    lat, lon = flight.lat, flight.lon
    for _ in range(3):
        agl = flight.altitude_m - ground
        if agl <= 0.5:
            raise GeoreferenceError("Camera altitude is below the terrain surface.")
        t = agl / d_ned[2]
        if t > max_distance_m:
            raise GeoreferenceError(f"Ground intersection exceeds {max_distance_m:.0f} m range.")
        lat, lon = offset_meters_to_latlon(flight.lat, flight.lon, t * d_ned[0], t * d_ned[1])
        if terrain is None:
            break
        new_ground = terrain(lat, lon)
        if abs(new_ground - ground) < 0.05:
            break
        ground = new_ground

    agl = flight.altitude_m - ground
    t = agl / d_ned[2]
    distance = math.hypot(t * d_ned[0], t * d_ned[1])
    incidence = math.degrees(math.acos(max(-1.0, min(1.0, d_ned[2]))))
    return {
        "lat": lat, "lon": lon, "ground": ground, "agl": agl,
        "distance": distance, "incidence": incidence,
    }


def pixel_to_ground(
    camera: CameraModel,
    flight: FlightMetadata,
    u: float,
    v: float,
    terrain: Optional[TerrainFn] = None,
    max_distance_m: float = 4000.0,
) -> GeoEstimate:
    """Project one pixel onto the terrain surface (iterative for sloping ground)."""
    warnings: List[str] = []
    if flight.pitch_deg > -5:
        warnings.append("Camera near horizontal: positional error grows sharply with distance.")

    core = _project_core(camera, flight, u, v, terrain, max_distance_m)
    uncertainty = _uncertainty_estimate(camera, flight, u, v, terrain, core["lat"], core["lon"])
    return GeoEstimate(
        lat=core["lat"],
        lon=core["lon"],
        uncertainty_m=uncertainty,
        ground_elevation_m=core["ground"],
        altitude_agl_m=core["agl"],
        distance_m=core["distance"],
        incidence_deg=core["incidence"],
        method="pinhole_ray_terrain_intersection",
        warnings=warnings,
    )


def _uncertainty_estimate(
    camera: CameraModel,
    flight: FlightMetadata,
    u: float,
    v: float,
    terrain: Optional[TerrainFn],
    ref_lat: float,
    ref_lon: float,
    samples: int = 48,
) -> float:
    """Deterministic Monte-Carlo spread over the input error sources.

    Perturbs GNSS, altitude, attitude and terrain error, projects the same
    pixel each time and reports the RMS radial spread in metres.
    """
    rng = random.Random(20240517)
    spreads: List[float] = []
    for _ in range(samples):
        perturbed = FlightMetadata(
            lat=flight.lat + rng.gauss(0.0, flight.gnss_sigma_m) / 111_320.0,
            lon=flight.lon + rng.gauss(0.0, flight.gnss_sigma_m) / (111_320.0 * 0.999),
            altitude_m=flight.altitude_m + rng.gauss(0.0, flight.altitude_sigma_m),
            yaw_deg=flight.yaw_deg + rng.gauss(0.0, flight.angle_sigma_deg),
            pitch_deg=flight.pitch_deg + rng.gauss(0.0, flight.angle_sigma_deg),
            roll_deg=flight.roll_deg + rng.gauss(0.0, flight.angle_sigma_deg),
            ground_elevation_m=flight.ground_elevation_m + rng.gauss(0.0, flight.terrain_sigma_m),
            gnss_sigma_m=0.0,
            altitude_sigma_m=0.0,
            angle_sigma_deg=0.0,
            terrain_sigma_m=0.0,
        )
        try:
            est = _project_core(camera, perturbed, u, v, terrain, 4000.0)
        except GeoreferenceError:
            continue
        north, east = latlon_to_offset_meters(ref_lat, ref_lon, est["lat"], est["lon"])
        spreads.append(math.hypot(north, east))
    if not spreads:
        return 0.0
    rms = math.sqrt(sum(s * s for s in spreads) / len(spreads))
    return rms


def ground_to_pixel(
    camera: CameraModel, flight: FlightMetadata, lat: float, lon: float, terrain: Optional[TerrainFn] = None
) -> Optional[Tuple[float, float]]:
    """Inverse projection: ground coordinate -> pixel. Used for QA and demo generation."""
    north, east = latlon_to_offset_meters(flight.lat, flight.lon, lat, lon)
    ground = terrain(lat, lon) if terrain else flight.ground_elevation_m
    down = flight.altitude_m - ground
    d_ned = (north, east, down)
    r_ned = rotation_body_to_ned(flight.yaw_deg, flight.pitch_deg, flight.roll_deg)
    # transpose of R rotates NED -> body
    r_body = [[r_ned[j][i] for j in range(3)] for i in range(3)]
    d_body = _matvec(r_body, d_ned)
    # transpose of CAM_TO_BODY rotates body -> camera
    d_cam = _matvec([[CAM_TO_BODY[j][i] for j in range(3)] for i in range(3)], d_body)
    if abs(d_cam[2]) < 1e-6:
        return None
    u = camera.fx * (d_cam[0] / d_cam[2]) + camera.cx
    v = camera.fy * (d_cam[1] / d_cam[2]) + camera.cy
    if not (0 <= u < camera.width_px and 0 <= v < camera.height_px):
        return None
    return u, v


def footprint_extent_m(camera: CameraModel, flight: FlightMetadata) -> Tuple[float, float]:
    """Approximate ground footprint (width, height) in metres for a nadir frame."""
    agl = max(0.1, flight.altitude_m - flight.ground_elevation_m)
    width = agl * camera.width_px / camera.fx
    height = agl * camera.height_px / camera.fy
    return width, height


def bbox_ground_anchor(bbox: Sequence[float], anchor: str = "bottom_center") -> Tuple[float, float]:
    """Pixel used as the object's ground contact point.

    People and vehicles touch the ground at the bottom of their box; buildings
    and areas use the box centre.
    """
    x1, y1, x2, y2 = bbox
    if anchor == "center":
        return (x1 + x2) / 2.0, (y1 + y2) / 2.0
    return (x1 + x2) / 2.0, y2


def evaluate_georef_accuracy(
    pairs: Sequence[Tuple[Tuple[float, float], Tuple[float, float]]]
) -> dict:
    """Compare estimates with independent ground truth.

    ``pairs`` is a sequence of ((est_lat, est_lon), (truth_lat, truth_lon)).
    """
    from app.geospatial.geo_utils import haversine_m

    errors = [haversine_m(a[0], a[1], b[0], b[1]) for a, b in pairs]
    if not errors:
        return {
            "count": 0,
            "mean_error_m": None,
            "median_error_m": None,
            "max_error_m": None,
            "rmse_m": None,
            "within_10m_ratio": None,
            "target_achieved": False,
            "message": "No validated ground-truth pairs available yet.",
        }
    errors_sorted = sorted(errors)
    n = len(errors)
    mean = sum(errors) / n
    median = (
        errors_sorted[n // 2]
        if n % 2
        else (errors_sorted[n // 2 - 1] + errors_sorted[n // 2]) / 2.0
    )
    rmse = math.sqrt(sum(e * e for e in errors) / n)
    within = sum(1 for e in errors if e <= 10.0) / n
    return {
        "count": n,
        "mean_error_m": round(mean, 2),
        "median_error_m": round(median, 2),
        "max_error_m": round(max(errors), 2),
        "rmse_m": round(rmse, 2),
        "within_10m_ratio": round(within, 3),
        "target_achieved": mean <= 10.0,
        "target_mean_error_m": 10.0,
        "message": (
            f"Mean positional error {mean:.2f} m across {n} independently validated points "
            f"({'meets' if mean <= 10.0 else 'does not meet'} the 10 m target)."
        ),
        "distribution": _error_histogram(errors),
        "errors": [round(e, 3) for e in errors],
    }


def _error_histogram(errors: Sequence[float]) -> List[dict]:
    bins = [(0, 2), (2, 5), (5, 10), (10, 20), (20, 50), (50, float("inf"))]
    out = []
    for lo, hi in bins:
        count = sum(1 for e in errors if lo <= e < hi)
        label = f"{lo}-{hi}m" if hi != float("inf") else f"{lo}m+"
        out.append({"range": label, "count": count})
    return out

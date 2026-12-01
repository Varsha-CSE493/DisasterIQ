"""Georeferencing correctness: round-trip, conventions, uncertainty, evaluation."""

from __future__ import annotations

import math

import pytest

from app.georef.engine import (
    CameraModel,
    FlightMetadata,
    GeoreferenceError,
    evaluate_georef_accuracy,
    ground_to_pixel,
    pixel_to_ground,
)
from app.geospatial.geo_utils import haversine_m, offset_meters_to_latlon

CAM = CameraModel.from_fov(960, 540, 73.7)


def _flight(yaw=30.0, pitch=-70.0, roll=0.0, alt=120.0, ground=0.0):
    return FlightMetadata(
        lat=9.5002, lon=76.4112, altitude_m=alt, yaw_deg=yaw, pitch_deg=pitch,
        roll_deg=roll, ground_elevation_m=ground,
    )


@pytest.mark.parametrize("yaw,pitch,roll", [(0, -90, 0), (30, -70, 0), (145, -55, 8), (250, -80, -4)])
def test_projection_round_trip_is_exact(yaw, pitch, roll):
    flight = _flight(yaw, pitch, roll)
    for north, east in [(0, 0), (40, 15), (-25, 55)]:
        lat, lon = offset_meters_to_latlon(flight.lat, flight.lon, north, east)
        uv = ground_to_pixel(CAM, flight, lat, lon)
        if uv is None:
            continue
        est = pixel_to_ground(CAM, flight, uv[0], uv[1])
        assert haversine_m(lat, lon, est.lat, est.lon) < 0.05


def test_nadir_centre_maps_to_camera_position():
    flight = _flight(pitch=-90)
    est = pixel_to_ground(CAM, flight, CAM.cx, CAM.cy)
    assert haversine_m(flight.lat, flight.lon, est.lat, est.lon) < 0.5


def test_altitude_scales_ground_offset():
    """Doubling altitude doubles the ground distance for the same pixel."""
    low = pixel_to_ground(CAM, _flight(alt=100), CAM.cx + 120, CAM.cy)
    high = pixel_to_ground(CAM, _flight(alt=200), CAM.cx + 120, CAM.cy)
    assert 1.85 < high.distance_m / low.distance_m < 2.15


def test_ground_elevation_reduces_agl_and_offset():
    flat = pixel_to_ground(CAM, _flight(ground=0), CAM.cx + 100, CAM.cy)
    raised = pixel_to_ground(CAM, _flight(ground=30), CAM.cx + 100, CAM.cy)
    assert raised.altitude_agl_m < flat.altitude_agl_m
    assert raised.distance_m < flat.distance_m


def test_missing_metadata_is_reported_not_guessed():
    with pytest.raises(GeoreferenceError) as exc:
        FlightMetadata.from_media_meta({"gps_lat": 9.5})
    assert "gps_lon" in str(exc.value)

    with pytest.raises(GeoreferenceError) as exc:
        FlightMetadata.from_media_meta({"gps_lat": 9.5, "gps_lon": 76.4, "altitude_m": 100})
    assert "orientation" in str(exc.value).lower()


def test_horizon_ray_has_no_ground_intersection():
    with pytest.raises(GeoreferenceError):
        pixel_to_ground(CAM, _flight(pitch=2.0), CAM.cx, 10)


def test_uncertainty_grows_with_obliquity():
    nadir = pixel_to_ground(CAM, _flight(pitch=-89.5), CAM.cx + 40, CAM.cy + 40)
    oblique = pixel_to_ground(CAM, _flight(pitch=-35.0), CAM.cx + 40, CAM.cy - 100)
    assert oblique.uncertainty_m > nadir.uncertainty_m
    assert nadir.uncertainty_m > 0


def test_uncertainty_is_deterministic():
    a = pixel_to_ground(CAM, _flight(), CAM.cx + 90, CAM.cy + 60)
    b = pixel_to_ground(CAM, _flight(), CAM.cx + 90, CAM.cy + 60)
    assert a.uncertainty_m == b.uncertainty_m


def test_accuracy_evaluation_reports_target_honestly():
    truth = (9.5002, 76.4112)
    good = [((9.5002 + 0.00003, 76.4112 + 0.00003), truth) for _ in range(4)]
    result = evaluate_georef_accuracy(good)
    assert result["count"] == 4
    assert result["mean_error_m"] < 10.0
    assert result["target_achieved"] is True

    bad = [((lat + 0.0005, lon + 0.0005), (lat, lon)) for lat, lon in [truth] * 4]
    failed = evaluate_georef_accuracy(bad)
    assert failed["mean_error_m"] > 10.0
    assert failed["target_achieved"] is False


def test_accuracy_without_ground_truth_states_the_gap():
    result = evaluate_georef_accuracy([])
    assert result["count"] == 0
    assert result["mean_error_m"] is None
    assert result["target_achieved"] is False
    assert "no validated ground-truth" in result["message"].lower() or "No validated" in result["message"]

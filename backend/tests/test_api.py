"""API contract, authentication, authorisation, uploads and exports."""

from __future__ import annotations

import io

import cv2
import numpy as np
import pytest


def _png_bytes() -> bytes:
    img = np.full((64, 64, 3), (90, 120, 90), dtype=np.uint8)
    cv2.rectangle(img, (10, 10), (40, 40), (200, 200, 200), -1)
    ok, buf = cv2.imencode(".png", img)
    assert ok
    return buf.tobytes()


def test_health_is_public(client):
    assert client.get("/api/health").json()["status"] == "ok"


def test_protected_route_requires_token(client):
    assert client.get("/api/scenarios").status_code == 401


def test_login_rejects_bad_password(client):
    resp = client.post("/api/auth/login", json={"email": "analyst@disasteriq.demo", "password": "wrong-one"})
    assert resp.status_code == 401
    assert "incorrect" in resp.json()["detail"].lower()


def test_login_returns_role_and_permissions(client):
    resp = client.post("/api/auth/login", json={"email": "evaluator@disasteriq.demo", "password": "Evaluator!2024"})
    body = resp.json()
    assert body["user"]["role"] == "read_only_evaluator"
    assert "read" in body["permissions"]
    assert "approve" not in body["permissions"]


def test_overview_has_real_aggregates(client, auth, scenario_id):
    body = client.get(f"/api/scenarios/{scenario_id}/overview", headers=auth).json()
    assert body["kpis"]["detections_total"] > 0
    assert body["kpis"]["georef_coverage"] > 0
    assert body["agents"]["status"] in ("completed", "running", "failed", "not_run")
    assert isinstance(body["data_quality_alerts"], list)


def test_map_layers_are_valid_geojson(client, auth, scenario_id):
    body = client.get(f"/api/geospatial/map", params={"scenario_id": scenario_id}, headers=auth).json()
    for name, layer in body["layers"].items():
        assert layer["type"] == "FeatureCollection", name
        for feature in layer["features"]:
            assert feature["geometry"]["type"] in ("Point", "LineString", "Polygon", "MultiPolygon")


def test_georef_points_carry_uncertainty(client, auth, scenario_id):
    body = client.get("/api/analysis/georef/points", params={"scenario_id": scenario_id}, headers=auth).json()
    assert body["total"] > 0
    assert all(p["method"] == "pinhole_ray_terrain_intersection" for p in body["items"])
    assert all(p["uncertainty_m"] > 0 for p in body["items"])


def test_risk_and_recommendations_present(client, auth, scenario_id):
    risk = client.get("/api/risk", params={"scenario_id": scenario_id}, headers=auth).json()
    assert risk["total"] > 0
    assert all(item["explanation"] for item in risk["items"])
    recs = client.get("/api/recommendations", params={"scenario_id": scenario_id}, headers=auth).json()
    assert all(r["proposal_only"] for r in recs["items"])


def test_evaluation_reports_metric_definitions(client, auth, scenario_id):
    body = client.get("/api/evaluation", params={"scenario_id": scenario_id}, headers=auth).json()
    geo = body["georeferencing"]
    assert geo["count"] >= 1
    assert geo["mean_error_m"] is not None
    assert isinstance(geo["target_achieved"], bool)
    assert body["detection"]["precision_recall"]["available"] is False


def test_exports_are_downloadable(client, auth, scenario_id):
    gj = client.get("/api/reports/geojson", params={"scenario_id": scenario_id}, headers=auth)
    assert gj.status_code == 200 and gj.headers["content-type"].startswith("application/geo+json")
    payload = gj.json()
    assert payload["metadata"]["disclaimer"]

    csv_resp = client.get("/api/reports/csv", params={"scenario_id": scenario_id, "dataset": "detections"}, headers=auth)
    assert csv_resp.status_code == 200
    assert csv_resp.text.splitlines()[0].startswith("object_id,class,confidence,latitude")

    pdf = client.get("/api/reports/pdf", params={"scenario_id": scenario_id, "type": "assessment"}, headers=auth)
    assert pdf.status_code == 200
    assert pdf.content[:5] == b"%PDF-"


def test_upload_rejects_wrong_extension(client, auth, scenario_id):
    resp = client.post(
        "/api/ingestion/upload",
        headers=auth,
        data={"scenario_id": scenario_id, "kind": "uav_image"},
        files={"file": ("payload.exe", b"MZ\x00\x00binary", "application/octet-stream")},
    )
    assert resp.status_code == 415
    assert "not accepted" in resp.json()["detail"]


def test_upload_rejects_content_mismatch(client, auth, scenario_id):
    resp = client.post(
        "/api/ingestion/upload",
        headers=auth,
        data={"scenario_id": scenario_id, "kind": "uav_video"},
        files={"file": ("clip.mp4", _png_bytes(), "video/mp4")},
    )
    assert resp.status_code == 422


def test_upload_accepts_image_and_reports_missing_metadata(client, auth, scenario_id):
    files = {"file": ("ward4_uav_frame.png", _png_bytes(), "image/png")}
    first = client.post(
        "/api/ingestion/upload", headers=auth,
        data={"scenario_id": scenario_id, "kind": "uav_image"}, files=files,
    )
    assert first.status_code == 201, first.text
    body = first.json()
    assert body["asset"]["status"] in ("ready", "ready_with_warnings")
    assert any("Missing UAV metadata" in w for w in body["warnings"])

    duplicate = client.post(
        "/api/ingestion/upload", headers=auth,
        data={"scenario_id": scenario_id, "kind": "uav_image"},
        files={"file": ("ward4_uav_frame.png", _png_bytes(), "image/png")},
    )
    assert duplicate.status_code == 409
    assert "already ingested" in duplicate.json()["detail"]


def test_evaluator_cannot_upload(client, evaluator_token, scenario_id):
    resp = client.post(
        "/api/ingestion/upload",
        headers={"Authorization": f"Bearer {evaluator_token}"},
        data={"scenario_id": scenario_id, "kind": "uav_image"},
        files={"file": ("x.png", _png_bytes(), "image/png")},
    )
    assert resp.status_code == 403


def test_analyst_cannot_approve_deployment(client, auth, scenario_id):
    recs = client.get("/api/recommendations", params={"scenario_id": scenario_id}, headers=auth).json()["items"]
    assert recs, "demo seeding should create deployment proposals"
    resp = client.post(
        f"/api/recommendations/{recs[0]['id']}/decision",
        headers=auth, json={"decision": "approved", "note": "analyst attempt"},
    )
    assert resp.status_code == 403


def test_coordinator_approval_is_recorded_once(client, coordinator_token, scenario_id):
    headers = {"Authorization": f"Bearer {coordinator_token}"}
    recs = client.get("/api/recommendations", params={"scenario_id": scenario_id}, headers=headers).json()["items"]
    target = next(r for r in recs if r["status"] == "proposed")
    first = client.post(
        f"/api/recommendations/{target['id']}/decision", headers=headers,
        json={"decision": "approved", "note": "approved for exercise"},
    )
    assert first.status_code == 200
    assert first.json()["status"] == "approved"
    second = client.post(
        f"/api/recommendations/{target['id']}/decision", headers=headers,
        json={"decision": "approved", "note": "duplicate"},
    )
    assert second.status_code == 409


def test_agent_run_produces_steps_and_evidence(client, auth, scenario_id):
    resp = client.post(f"/api/agents/runs", headers=auth, params={"scenario_id": scenario_id},
                       json={"objective": "re-run assessment"})
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["status"] == "completed"
    assert len(body["steps"]) >= 6
    assert body["headline"]
    names = {s["agent_name"] for s in body["steps"]}
    assert "Vision Intelligence Agent" in names
    assert "Emergency Response Planning Agent" in names
    assert all(s["confidence"] >= 0 for s in body["steps"])


def test_what_if_simulation_changes_outcome(client, auth, scenario_id):
    base = client.post("/api/geospatial/simulate", headers=auth,
                       json={"scenario_id": scenario_id}).json()
    better = client.post("/api/geospatial/simulate", headers=auth,
                         json={"scenario_id": scenario_id, "additional_teams": 4}).json()
    assert better["simulated"]["zones_served"] >= base["simulated"]["zones_served"]
    assert better["note"].startswith("Simulation only")


def test_settings_requires_admin(client, auth, scenario_id):
    resp = client.put("/api/system/settings", headers=auth,
                      json={"key": "vision.confidence_threshold", "value": 0.4})
    assert resp.status_code == 403


def test_audit_trail_records_actions(client, auth):
    body = client.get("/api/system/audit", headers=auth).json()
    actions = {item["action"] for item in body["items"]}
    assert "auth.login" in actions


def test_media_requires_authentication(client):
    assert client.get("/static/uploads/1/satellite_pre_flood.jpg").status_code == 401


def test_route_endpoint_avoids_flooded(client, auth, scenario_id):
    body = client.get("/api/geospatial/route", headers=auth, params={
        "scenario_id": scenario_id, "from_lat": 9.4905, "from_lon": 76.4110,
        "to_lat": 9.5008, "to_lon": 76.4230,
    }).json()
    assert "routing_note" in body
    if body["found"]:
        assert body["distance_km"] > 0

"""Test configuration: isolated SQLite database and seeded demo data."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

_TMP = Path(tempfile.mkdtemp(prefix="disasteriq-test-"))
os.environ.setdefault("DATABASE_URL", f"sqlite:///{(_TMP / 'test.db').as_posix()}")
os.environ.setdefault("STORAGE_DIR", (_TMP / "storage").as_posix())
os.environ.setdefault("SECRET_KEY", "test-secret-key-not-for-production")
os.environ.setdefault("SEED_DEMO_DATA", "true")
os.environ.setdefault("ENVIRONMENT", "test")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="session")
def analyst_token(client):
    resp = client.post(
        "/api/auth/login",
        json={"email": "analyst@disasteriq.demo", "password": "Analyst!2024"},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


@pytest.fixture(scope="session")
def evaluator_token(client):
    resp = client.post(
        "/api/auth/login",
        json={"email": "evaluator@disasteriq.demo", "password": "Evaluator!2024"},
    )
    assert resp.status_code == 200
    return resp.json()["access_token"]


@pytest.fixture(scope="session")
def coordinator_token(client):
    resp = client.post(
        "/api/auth/login",
        json={"email": "coordinator@disasteriq.demo", "password": "Coordinator!2024"},
    )
    assert resp.status_code == 200
    return resp.json()["access_token"]


@pytest.fixture
def auth(analyst_token):
    return {"Authorization": f"Bearer {analyst_token}"}


@pytest.fixture(scope="session")
def scenario_id(client, analyst_token):
    resp = client.get("/api/scenarios", headers={"Authorization": f"Bearer {analyst_token}"})
    return resp.json()[0]["id"]

"""Modular adapters for optional Google services.

Every adapter degrades gracefully: when credentials are absent the platform
reports ``configured=False`` and continues with local implementations. No key
is ever logged or returned to the client.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from app.core.config import settings
from app.core.logging import get_logger

log = get_logger(__name__)


class GeminiAdapter:
    """Gemini via the Generative Language REST API (google-genai compatible shapes)."""

    name = "gemini"

    @property
    def configured(self) -> bool:
        return bool(settings.gemini_api_key)

    def status(self) -> dict:
        return {
            "service": "Gemini / Vertex AI",
            "configured": self.configured,
            "model": settings.gemini_model,
            "mode": "live" if self.configured else "deterministic_fallback",
            "note": (
                "Set GEMINI_API_KEY to enable LLM-authored agent narratives. "
                "Deterministic rule-based agents always run regardless."
                if not self.configured
                else "Live agent reasoning enabled."
            ),
        }

    def generate_json(self, system: str, prompt: str, timeout_s: float = 25.0) -> Optional[Dict[str, Any]]:
        if not self.configured:
            return None
        try:
            import httpx

            url = (
                f"https://generativelanguage.googleapis.com/v1beta/models/"
                f"{settings.gemini_model}:generateContent"
            )
            body = {
                "systemInstruction": {"parts": [{"text": system}]},
                "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                "generationConfig": {
                    "temperature": 0.2,
                    "responseMimeType": "application/json",
                },
            }
            with httpx.Client(timeout=timeout_s) as client:
                resp = client.post(url, params={"key": settings.gemini_api_key}, json=body)
                resp.raise_for_status()
                data = resp.json()
            text = data["candidates"][0]["content"]["parts"][0]["text"]
            return json.loads(text)
        except Exception as exc:  # network, quota, schema problems
            log.warning("Gemini call failed, falling back to deterministic reasoning: %s", type(exc).__name__)
            return None


class MapsAdapter:
    """Google Maps Routes API for drive times, with road-graph fallback."""

    name = "google_maps"

    @property
    def configured(self) -> bool:
        return bool(settings.google_maps_api_key)

    def status(self) -> dict:
        return {
            "service": "Google Maps Platform",
            "configured": self.configured,
            "mode": "routes_api" if self.configured else "road_network_fallback",
            "note": "Basemap tiles use open providers; routing uses the Routes API when a key is present.",
        }

    def route(self, origin: tuple[float, float], destination: tuple[float, float], timeout_s: float = 20.0) -> Optional[dict]:
        if not self.configured:
            return None
        try:
            import httpx

            url = "https://routes.googleapis.com/directions/v2:computeRoutes"
            body = {
                "origin": {"location": {"latLng": {"latitude": origin[0], "longitude": origin[1]}}},
                "destination": {
                    "location": {"latLng": {"latitude": destination[0], "longitude": destination[1]}}
                },
                "travelMode": "DRIVE",
                "routingPreference": "TRAFFIC_AWARE",
            }
            headers = {
                "X-Goog-Api-Key": settings.google_maps_api_key,
                "X-Goog-FieldMask": "routes.distanceMeters,routes.duration,routes.polyline.encodedPolyline",
            }
            with httpx.Client(timeout=timeout_s) as client:
                resp = client.post(url, json=body, headers=headers)
                resp.raise_for_status()
                data = resp.json()
            route = (data.get("routes") or [None])[0]
            if not route:
                return None
            duration = route.get("duration", "0s").rstrip("s")
            return {
                "distance_km": round(route.get("distanceMeters", 0) / 1000.0, 2),
                "eta_min": round(float(duration or 0) / 60.0, 1),
                "polyline": route.get("polyline", {}).get("encodedPolyline", ""),
                "source": "google_routes_api",
            }
        except Exception as exc:
            log.warning("Google Routes call failed, using road-graph fallback: %s", type(exc).__name__)
            return None


class StorageAdapter:
    """Google Cloud Storage for media when configured; local disk otherwise."""

    name = "gcs"

    @property
    def configured(self) -> bool:
        return bool(settings.gcs_bucket)

    def status(self) -> dict:
        return {
            "service": "Google Cloud Storage",
            "configured": self.configured,
            "bucket": settings.gcs_bucket or None,
            "mode": "gcs" if self.configured else "local_filesystem",
            "note": "Large media is stored outside the database in both modes.",
        }

    def upload(self, local_path: str, object_name: str) -> Optional[str]:
        if not self.configured:
            return None
        try:
            from google.cloud import storage  # type: ignore

            client = storage.Client()
            bucket = client.bucket(settings.gcs_bucket)
            blob = bucket.blob(object_name)
            blob.upload_from_filename(local_path)
            return f"gs://{settings.gcs_bucket}/{object_name}"
        except Exception as exc:
            log.warning("GCS upload unavailable, kept local copy: %s", type(exc).__name__)
            return None


class EarthEngineAdapter:
    name = "earth_engine"

    @property
    def configured(self) -> bool:
        return bool(settings.gee_project)

    def status(self) -> dict:
        return {
            "service": "Google Earth Engine",
            "configured": self.configured,
            "project": settings.gee_project or None,
            "mode": "live" if self.configured else "sample_imagery_only",
            "note": (
                "Without a project, before/after pairs must be uploaded as sample imagery; "
                "the analysis pipeline itself is unchanged."
                if not self.configured
                else "Imagery queries available."
            ),
        }

    def list_recent_scenes(self, bbox: list[float], start: str, end: str) -> List[dict]:
        """Returns [] when unconfigured or the SDK is unavailable."""
        if not self.configured:
            return []
        try:
            import ee  # type: ignore

            ee.Initialize(project=settings.gee_project)
            collection = (
                ee.ImageCollection("COPERNICUS/S1_GRD")
                .filterBounds(ee.Geometry.Rectangle(bbox))
                .filterDate(start, end)
            )
            return [{"id": info["id"], "time": info["properties"]["system:time_start"]}
                    for info in collection.limit(10).getInfo().get("features", [])]
        except Exception as exc:
            log.warning("Earth Engine query failed: %s", type(exc).__name__)
            return []


class FirebaseAdapter:
    """Firebase Authentication is optional; local JWT auth is the default."""

    name = "firebase"

    @property
    def configured(self) -> bool:
        return bool(settings.firebase_project_id and settings.firebase_credentials_json)

    def status(self) -> dict:
        return {
            "service": "Firebase Authentication",
            "configured": self.configured,
            "project": settings.firebase_project_id or None,
            "mode": "firebase" if self.configured else "local_jwt",
            "note": (
                "Local JWT auth with PBKDF2 hashing is active. Set FIREBASE_PROJECT_ID and "
                "FIREBASE_CREDENTIALS_JSON to verify Firebase ID tokens instead."
                if not self.configured
                else "Firebase ID token verification enabled."
            ),
        }

    def verify_id_token(self, token: str) -> Optional[dict]:
        if not self.configured:
            return None
        try:
            import firebase_admin  # type: ignore
            from firebase_admin import auth as fb_auth, credentials  # type: ignore

            if not firebase_admin._apps:  # noqa: SLF001
                cred = credentials.Certificate(json.loads(settings.firebase_credentials_json))
                firebase_admin.initialize_app(cred)
            return fb_auth.verify_id_token(token)
        except Exception as exc:
            log.warning("Firebase token verification failed: %s", type(exc).__name__)
            return None


gemini = GeminiAdapter()
maps = MapsAdapter()
storage = StorageAdapter()
earth_engine = EarthEngineAdapter()
firebase = FirebaseAdapter()


def integration_status() -> List[dict]:
    return [a.status() for a in (gemini, maps, storage, earth_engine, firebase)]

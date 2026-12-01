"""Pydantic request/response contracts."""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, EmailStr, Field, field_validator


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=6, max_length=200)


class UserOut(BaseModel):
    id: int
    email: str
    name: str
    role: str
    organisation: str
    role_label: str = ""


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_at: str
    user: UserOut
    permissions: List[str]


class VisionRunRequest(BaseModel):
    media_id: int
    confidence: float = Field(default=0.3, ge=0.01, le=0.99)
    iou: float = Field(default=0.5, ge=0.05, le=0.95)
    frame_stride: int = Field(default=3, ge=1, le=30)
    max_frames: int = Field(default=90, ge=1, le=600)


class DamageRunRequest(BaseModel):
    before_media_id: int
    after_media_id: int


class GeorefRunRequest(BaseModel):
    media_id: Optional[int] = None


class ReviewRequest(BaseModel):
    severity_class: Literal[
        "no_visible_damage",
        "minor_suspected_damage",
        "moderate_suspected_damage",
        "severe_suspected_damage",
        "uncertain_needs_verification",
    ]
    note: str = Field(default="", max_length=1000)


class DetectionReviewRequest(BaseModel):
    status: Literal["confirmed", "rejected", "unreviewed"] = "confirmed"
    note: str = Field(default="", max_length=1000)


class DecisionRequest(BaseModel):
    decision: Literal["approved", "rejected"]
    note: str = Field(default="", max_length=1000)


class AgentRunRequest(BaseModel):
    objective: str = Field(default="", max_length=500)


class WhatIfRequest(BaseModel):
    """Evaluator overrides for the what-if simulation."""

    scenario_id: int = Field(ge=1)
    additional_teams: int = Field(default=0, ge=0, le=20)
    close_road_segment_ids: List[int] = Field(default_factory=list)
    reopen_road_segment_ids: List[int] = Field(default_factory=list)
    population_multiplier: float = Field(default=1.0, ge=0.1, le=5.0)
    disable_resource_ids: List[int] = Field(default_factory=list)


class UploadMetadata(BaseModel):
    """Flight/capture metadata. Missing fields are reported, never invented."""

    name: Optional[str] = None
    captured_at: Optional[str] = None
    gps_lat: Optional[float] = Field(default=None, ge=-90, le=90)
    gps_lon: Optional[float] = Field(default=None, ge=-180, le=180)
    altitude_m: Optional[float] = Field(default=None, ge=0, le=12000)
    yaw_deg: Optional[float] = Field(default=None, ge=-360, le=360)
    pitch_deg: Optional[float] = Field(default=None, ge=-90, le=90)
    roll_deg: Optional[float] = Field(default=None, ge=-90, le=90)
    ground_elevation_m: Optional[float] = None
    hfov_deg: Optional[float] = Field(default=None, gt=1, lt=179)
    gnss_sigma_m: Optional[float] = Field(default=None, ge=0, le=100)
    bbox_deg: Optional[List[float]] = None

    @field_validator("bbox_deg")
    @classmethod
    def _bbox_shape(cls, value: Optional[List[float]]) -> Optional[List[float]]:
        if value is not None and len(value) != 4:
            raise ValueError("bbox_deg must be [minLon, minLat, maxLon, maxLat]")
        return value


class StaticDatasetRequest(BaseModel):
    scenario_id: int
    kind: Literal["geojson", "csv"]
    features: List[Dict[str, Any]] = Field(default_factory=list)


class SettingUpdate(BaseModel):
    key: str
    value: Any

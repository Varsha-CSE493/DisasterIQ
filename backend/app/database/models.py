"""Normalized persistence schema for DisasterIQ.

Designed so the same models run on SQLite (local demo) and PostgreSQL/PostGIS
(production): geometry is stored as GeoJSON-compatible JSON plus indexed
lat/lon columns, so spatial queries work identically on both engines.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class User(Base, TimestampMixin):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(120))
    role: Mapped[str] = mapped_column(String(40), index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    organisation: Mapped[str] = mapped_column(String(160), default="DisasterIQ Demo Authority")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    last_login_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))

    audit_events: Mapped[list["AuditEvent"]] = relationship(back_populates="actor")


class Scenario(Base, TimestampMixin):
    """A disaster event / exercise. ``is_demo`` marks simulated sample scenarios."""

    __tablename__ = "scenarios"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(180))
    disaster_type: Mapped[str] = mapped_column(String(40), index=True, default="flood")
    region: Mapped[str] = mapped_column(String(180), default="")
    status: Mapped[str] = mapped_column(String(30), default="active")
    severity: Mapped[str] = mapped_column(String(20), default="high")
    description: Mapped[str] = mapped_column(Text, default="")
    center_lat: Mapped[float] = mapped_column(Float)
    center_lon: Mapped[float] = mapped_column(Float)
    bbox: Mapped[Any] = mapped_column(JSON, default=list)  # [minLon, minLat, maxLon, maxLat]
    area_km2: Mapped[float] = mapped_column(Float, default=0.0)
    affected_population_estimate: Mapped[int] = mapped_column(Integer, default=0)
    meta: Mapped[Any] = mapped_column(JSON, default=dict)
    is_demo: Mapped[bool] = mapped_column(Boolean, default=True)
    data_classification: Mapped[str] = mapped_column(
        String(40), default="simulated_exercise"
    )
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    data_sources: Mapped[list["DataSource"]] = relationship(
        back_populates="scenario", cascade="all, delete-orphan"
    )
    facilities: Mapped[list["Facility"]] = relationship(
        back_populates="scenario", cascade="all, delete-orphan"
    )
    roads: Mapped[list["RoadSegment"]] = relationship(
        back_populates="scenario", cascade="all, delete-orphan"
    )
    resources: Mapped[list["EmergencyResource"]] = relationship(
        back_populates="scenario", cascade="all, delete-orphan"
    )


class DataSource(Base, TimestampMixin):
    __tablename__ = "data_sources"
    id: Mapped[int] = mapped_column(primary_key=True)
    scenario_id: Mapped[int] = mapped_column(ForeignKey("scenarios.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(40), index=True)  # uav_video, uav_image, satellite, vector
    provider: Mapped[str] = mapped_column(String(120), default="upload")
    captured_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    is_simulated: Mapped[bool] = mapped_column(Boolean, default=False)
    provenance: Mapped[str] = mapped_column(Text, default="")
    meta: Mapped[Any] = mapped_column(JSON, default=dict)
    scenario: Mapped[Scenario] = relationship(back_populates="data_sources")
    media: Mapped[list["MediaAsset"]] = relationship(
        back_populates="source", cascade="all, delete-orphan"
    )


class MediaAsset(Base, TimestampMixin):
    __tablename__ = "media_assets"
    id: Mapped[int] = mapped_column(primary_key=True)
    scenario_id: Mapped[int] = mapped_column(ForeignKey("scenarios.id", ondelete="CASCADE"))
    source_id: Mapped[int] = mapped_column(ForeignKey("data_sources.id", ondelete="CASCADE"))
    original_name: Mapped[str] = mapped_column(String(255))
    stored_path: Mapped[str] = mapped_column(String(500))
    mime_type: Mapped[str] = mapped_column(String(120))
    size_bytes: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    kind: Mapped[str] = mapped_column(String(30))  # video | image | geotiff | vector | csv
    status: Mapped[str] = mapped_column(String(30), default="ready", index=True)
    error: Mapped[Optional[str]] = mapped_column(Text)
    # Flight / capture metadata: gps, altitude, yaw/pitch/roll, intrinsics, timestamps
    meta: Mapped[Any] = mapped_column(JSON, default=dict)
    source: Mapped[DataSource] = relationship(back_populates="media")
    __table_args__ = (UniqueConstraint("scenario_id", "sha256", name="uq_media_dedup"),)


class ProcessingJob(Base, TimestampMixin):
    __tablename__ = "processing_jobs"
    id: Mapped[int] = mapped_column(primary_key=True)
    scenario_id: Mapped[int] = mapped_column(ForeignKey("scenarios.id", ondelete="CASCADE"))
    media_id: Mapped[Optional[int]] = mapped_column(ForeignKey("media_assets.id", ondelete="SET NULL"))
    kind: Mapped[str] = mapped_column(String(40), index=True)  # vision | damage | georef
    status: Mapped[str] = mapped_column(String(20), default="queued", index=True)
    progress: Mapped[float] = mapped_column(Float, default=0.0)
    message: Mapped[str] = mapped_column(String(300), default="")
    error: Mapped[Optional[str]] = mapped_column(Text)
    params: Mapped[Any] = mapped_column(JSON, default=dict)
    result: Mapped[Any] = mapped_column(JSON, default=dict)
    requested_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    duration_ms: Mapped[Optional[float]] = mapped_column(Float)
    __table_args__ = (Index("ix_jobs_scenario_status", "scenario_id", "status"),)


class Detection(Base, TimestampMixin):
    __tablename__ = "detections"
    id: Mapped[int] = mapped_column(primary_key=True)
    scenario_id: Mapped[int] = mapped_column(ForeignKey("scenarios.id", ondelete="CASCADE"), index=True)
    job_id: Mapped[Optional[int]] = mapped_column(ForeignKey("processing_jobs.id", ondelete="SET NULL"))
    media_id: Mapped[Optional[int]] = mapped_column(ForeignKey("media_assets.id", ondelete="SET NULL"))
    class_name: Mapped[str] = mapped_column(String(40), index=True)
    confidence: Mapped[float] = mapped_column(Float)
    bbox: Mapped[Any] = mapped_column(JSON)  # [x1,y1,x2,y2] pixels
    frame_index: Mapped[Optional[int]] = mapped_column(Integer)
    video_time_s: Mapped[Optional[float]] = mapped_column(Float)
    track_id: Mapped[Optional[int]] = mapped_column(Integer, index=True)
    detection_source: Mapped[str] = mapped_column(
        String(30), default="model_inference"
    )  # model_inference | reference_annotation
    model_name: Mapped[str] = mapped_column(String(80), default="")
    review_status: Mapped[str] = mapped_column(String(20), default="unreviewed")
    reviewed_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    geo: Mapped[Optional["GeoLocation"]] = relationship(
        back_populates="detection", cascade="all, delete-orphan", uselist=False
    )


class GeoLocation(Base, TimestampMixin):
    __tablename__ = "geo_locations"
    id: Mapped[int] = mapped_column(primary_key=True)
    detection_id: Mapped[int] = mapped_column(
        ForeignKey("detections.id", ondelete="CASCADE"), unique=True
    )
    lat: Mapped[float] = mapped_column(Float, index=True)
    lon: Mapped[float] = mapped_column(Float, index=True)
    method: Mapped[str] = mapped_column(String(80))
    uncertainty_m: Mapped[float] = mapped_column(Float, default=0.0)
    ground_elevation_m: Mapped[float] = mapped_column(Float, default=0.0)
    altitude_agl_m: Mapped[float] = mapped_column(Float, default=0.0)
    validation_status: Mapped[str] = mapped_column(String(30), default="unvalidated")
    notes: Mapped[str] = mapped_column(Text, default="")
    detection: Mapped[Detection] = relationship(back_populates="geo")


class GroundTruthPoint(Base, TimestampMixin):
    """Independent reference coordinates used only to evaluate georeferencing."""

    __tablename__ = "ground_truth_points"
    id: Mapped[int] = mapped_column(primary_key=True)
    scenario_id: Mapped[int] = mapped_column(ForeignKey("scenarios.id", ondelete="CASCADE"))
    media_id: Mapped[Optional[int]] = mapped_column(ForeignKey("media_assets.id", ondelete="SET NULL"))
    detection_id: Mapped[Optional[int]] = mapped_column(ForeignKey("detections.id", ondelete="SET NULL"))
    label: Mapped[str] = mapped_column(String(120))
    lat: Mapped[float] = mapped_column(Float)
    lon: Mapped[float] = mapped_column(Float)
    accuracy_m: Mapped[float] = mapped_column(Float, default=2.0)
    source: Mapped[str] = mapped_column(String(120), default="survey_rtk")


class DamageAssessment(Base, TimestampMixin):
    __tablename__ = "damage_assessments"
    id: Mapped[int] = mapped_column(primary_key=True)
    scenario_id: Mapped[int] = mapped_column(ForeignKey("scenarios.id", ondelete="CASCADE"), index=True)
    job_id: Mapped[Optional[int]] = mapped_column(ForeignKey("processing_jobs.id", ondelete="SET NULL"))
    feature_type: Mapped[str] = mapped_column(String(30), default="building")  # building | road | area
    feature_ref: Mapped[str] = mapped_column(String(120), default="")
    severity_class: Mapped[str] = mapped_column(String(40), index=True)
    confidence: Mapped[float] = mapped_column(Float, default=0.5)
    method: Mapped[str] = mapped_column(String(120))
    evidence: Mapped[Any] = mapped_column(JSON, default=dict)
    lat: Mapped[Optional[float]] = mapped_column(Float)
    lon: Mapped[Optional[float]] = mapped_column(Float)
    area_m2: Mapped[float] = mapped_column(Float, default=0.0)
    uncertainty: Mapped[str] = mapped_column(Text, default="")
    source: Mapped[str] = mapped_column(String(120), default="imagery_change_detection")
    human_label: Mapped[Optional[str]] = mapped_column(String(40))
    review_note: Mapped[Optional[str]] = mapped_column(Text)
    reviewed_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    reviewed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))


class AgentRun(Base, TimestampMixin):
    __tablename__ = "agent_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    scenario_id: Mapped[int] = mapped_column(ForeignKey("scenarios.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(20), default="queued", index=True)
    engine: Mapped[str] = mapped_column(String(40), default="deterministic")
    objective: Mapped[str] = mapped_column(Text, default="")
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    duration_ms: Mapped[Optional[float]] = mapped_column(Float)
    error: Mapped[Optional[str]] = mapped_column(Text)
    requested_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    summary: Mapped[Any] = mapped_column(JSON, default=dict)
    steps: Mapped[list["AgentStep"]] = relationship(
        back_populates="run", cascade="all, delete-orphan", order_by="AgentStep.id"
    )


class AgentStep(Base, TimestampMixin):
    __tablename__ = "agent_steps"
    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("agent_runs.id", ondelete="CASCADE"), index=True)
    agent_name: Mapped[str] = mapped_column(String(80))
    role: Mapped[str] = mapped_column(String(120), default="")
    status: Mapped[str] = mapped_column(String(20), default="pending")
    sequence: Mapped[int] = mapped_column(Integer, default=0)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    duration_ms: Mapped[Optional[float]] = mapped_column(Float)
    summary: Mapped[str] = mapped_column(Text, default="")
    output: Mapped[Any] = mapped_column(JSON, default=dict)
    evidence: Mapped[Any] = mapped_column(JSON, default=list)
    tool_calls: Mapped[Any] = mapped_column(JSON, default=list)
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    error: Mapped[Optional[str]] = mapped_column(Text)
    run: Mapped[AgentRun] = relationship(back_populates="steps")


class RiskAssessment(Base, TimestampMixin):
    __tablename__ = "risk_assessments"
    id: Mapped[int] = mapped_column(primary_key=True)
    scenario_id: Mapped[int] = mapped_column(ForeignKey("scenarios.id", ondelete="CASCADE"), index=True)
    run_id: Mapped[Optional[int]] = mapped_column(ForeignKey("agent_runs.id", ondelete="SET NULL"))
    location_name: Mapped[str] = mapped_column(String(160))
    cluster_ref: Mapped[str] = mapped_column(String(60), default="")
    lat: Mapped[float] = mapped_column(Float)
    lon: Mapped[float] = mapped_column(Float)
    score: Mapped[float] = mapped_column(Float, default=0.0)
    priority: Mapped[str] = mapped_column(String(20), index=True)
    factors: Mapped[Any] = mapped_column(JSON, default=dict)
    explanation: Mapped[str] = mapped_column(Text, default="")
    evidence_refs: Mapped[Any] = mapped_column(JSON, default=list)
    uncertainty: Mapped[str] = mapped_column(Text, default="")
    people_estimate: Mapped[int] = mapped_column(Integer, default=0)


class MapFeature(Base, TimestampMixin):
    """Generic vector features (buildings, affected areas, hazard zones)."""

    __tablename__ = "map_features"
    id: Mapped[int] = mapped_column(primary_key=True)
    scenario_id: Mapped[int] = mapped_column(ForeignKey("scenarios.id", ondelete="CASCADE"), index=True)
    feature_type: Mapped[str] = mapped_column(String(40), index=True)
    name: Mapped[str] = mapped_column(String(160), default="")
    geometry: Mapped[Any] = mapped_column(JSON)  # GeoJSON geometry
    properties: Mapped[Any] = mapped_column(JSON, default=dict)
    lat: Mapped[Optional[float]] = mapped_column(Float)
    lon: Mapped[Optional[float]] = mapped_column(Float)


class Facility(Base, TimestampMixin):
    __tablename__ = "facilities"
    id: Mapped[int] = mapped_column(primary_key=True)
    scenario_id: Mapped[int] = mapped_column(ForeignKey("scenarios.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(160))
    facility_type: Mapped[str] = mapped_column(String(30), index=True)  # hospital | shelter | command
    lat: Mapped[float] = mapped_column(Float)
    lon: Mapped[float] = mapped_column(Float)
    capacity: Mapped[int] = mapped_column(Integer, default=0)
    occupancy: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(30), default="operational")
    contact: Mapped[str] = mapped_column(String(120), default="")
    scenario: Mapped[Scenario] = relationship(back_populates="facilities")


class RoadSegment(Base, TimestampMixin):
    __tablename__ = "road_segments"
    id: Mapped[int] = mapped_column(primary_key=True)
    scenario_id: Mapped[int] = mapped_column(ForeignKey("scenarios.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(160))
    highway_class: Mapped[str] = mapped_column(String(40), default="secondary")
    coords: Mapped[Any] = mapped_column(JSON)  # [[lat, lon], ...]
    status: Mapped[str] = mapped_column(String(20), default="open", index=True)  # open|flooded|blocked|damaged
    depth_cm: Mapped[float] = mapped_column(Float, default=0.0)
    evidence: Mapped[str] = mapped_column(Text, default="")
    scenario: Mapped[Scenario] = relationship(back_populates="roads")


class EmergencyResource(Base, TimestampMixin):
    __tablename__ = "emergency_resources"
    id: Mapped[int] = mapped_column(primary_key=True)
    scenario_id: Mapped[int] = mapped_column(ForeignKey("scenarios.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(160))
    resource_type: Mapped[str] = mapped_column(String(40), index=True)
    capability: Mapped[str] = mapped_column(String(200), default="")
    capacity: Mapped[int] = mapped_column(Integer, default=1)
    units_available: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(30), default="available")  # available|assigned|maintenance
    lat: Mapped[float] = mapped_column(Float)
    lon: Mapped[float] = mapped_column(Float)
    eta_note: Mapped[str] = mapped_column(String(160), default="")
    scenario: Mapped[Scenario] = relationship(back_populates="resources")


class DeploymentRecommendation(Base, TimestampMixin):
    __tablename__ = "deployment_recommendations"
    id: Mapped[int] = mapped_column(primary_key=True)
    scenario_id: Mapped[int] = mapped_column(ForeignKey("scenarios.id", ondelete="CASCADE"), index=True)
    risk_id: Mapped[Optional[int]] = mapped_column(ForeignKey("risk_assessments.id", ondelete="SET NULL"))
    resource_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("emergency_resources.id", ondelete="SET NULL")
    )
    team_name: Mapped[str] = mapped_column(String(160), default="")
    resource_type: Mapped[str] = mapped_column(String(60), default="")
    destination_name: Mapped[str] = mapped_column(String(160), default="")
    lat: Mapped[float] = mapped_column(Float)
    lon: Mapped[float] = mapped_column(Float)
    route: Mapped[Any] = mapped_column(JSON, default=dict)
    distance_km: Mapped[float] = mapped_column(Float, default=0.0)
    eta_min: Mapped[float] = mapped_column(Float, default=0.0)
    route_source: Mapped[str] = mapped_column(String(60), default="road_network_fallback")
    reason: Mapped[str] = mapped_column(Text, default="")
    limitations: Mapped[str] = mapped_column(Text, default="")
    confidence: Mapped[float] = mapped_column(Float, default=0.5)
    priority: Mapped[str] = mapped_column(String(20), default="high")
    status: Mapped[str] = mapped_column(String(20), default="proposed", index=True)
    decided_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    decided_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    decision_note: Mapped[Optional[str]] = mapped_column(Text)


class ApprovalRecord(Base, TimestampMixin):
    __tablename__ = "approval_records"
    id: Mapped[int] = mapped_column(primary_key=True)
    entity_type: Mapped[str] = mapped_column(String(40))
    entity_id: Mapped[int] = mapped_column(Integer)
    decision: Mapped[str] = mapped_column(String(20))
    user_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    note: Mapped[str] = mapped_column(Text, default="")


class AuditEvent(Base, TimestampMixin):
    __tablename__ = "audit_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    actor_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    actor_email: Mapped[str] = mapped_column(String(255), default="system")
    action: Mapped[str] = mapped_column(String(80), index=True)
    entity_type: Mapped[str] = mapped_column(String(60), default="")
    entity_id: Mapped[Optional[str]] = mapped_column(String(60))
    detail: Mapped[str] = mapped_column(Text, default="")
    ip_address: Mapped[str] = mapped_column(String(60), default="")
    actor: Mapped[Optional[User]] = relationship(back_populates="audit_events")


class SystemSetting(Base, TimestampMixin):
    __tablename__ = "system_settings"
    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(80), unique=True)
    value: Mapped[Any] = mapped_column(JSON, default=dict)
    description: Mapped[str] = mapped_column(Text, default="")

"""Shared agent contracts and context assembly."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.models import (
    DamageAssessment,
    Detection,
    EmergencyResource,
    Facility,
    GeoLocation,
    RoadSegment,
    Scenario,
)
from app.geospatial.analysis import AnalysisContext, build_clusters
from app.geospatial.roads import build_graph


@dataclass
class AgentOutput:
    agent_name: str
    role: str
    summary: str
    output: Dict[str, Any] = field(default_factory=dict)
    evidence: List[Dict[str, Any]] = field(default_factory=list)
    tool_calls: List[Dict[str, Any]] = field(default_factory=list)
    confidence: float = 0.5
    status: str = "completed"
    duration_ms: Optional[float] = None
    error: Optional[str] = None

    def to_step_dict(self, sequence: int) -> dict:
        return {
            "agent_name": self.agent_name,
            "role": self.role,
            "summary": self.summary,
            "output": self.output,
            "evidence": self.evidence,
            "tool_calls": self.tool_calls,
            "confidence": self.confidence,
            "status": self.status,
            "duration_ms": self.duration_ms,
            "sequence": sequence,
            "error": self.error,
        }


def evidence_ref(kind: str, ref_id: Any, label: str, detail: Optional[str] = None) -> dict:
    item = {"kind": kind, "id": ref_id, "label": label}
    if detail:
        item["detail"] = detail
    return item


@dataclass
class AgentContext:
    scenario: Scenario
    db: Session
    analysis: AnalysisContext
    clusters: List[dict]
    detections: List[Detection]
    damages: List[DamageAssessment]
    facilities: List[Facility]
    roads: List[RoadSegment]
    resources: List[EmergencyResource]
    notes: List[str] = field(default_factory=list)

    @property
    def georeferenced_count(self) -> int:
        return len(self.analysis.geos)


class Agent:
    name: str = "Agent"
    role: str = ""

    def run(self, ctx: AgentContext) -> AgentOutput:  # pragma: no cover - interface
        raise NotImplementedError

    def timed(self, fn: Callable[[], AgentOutput]) -> AgentOutput:
        started = time.perf_counter()
        try:
            out = fn()
            out.duration_ms = round((time.perf_counter() - started) * 1000.0, 1)
            return out
        except Exception as exc:  # an individual agent failing must not kill the run
            return AgentOutput(
                agent_name=self.name,
                role=self.role,
                summary=f"{self.name} failed: {type(exc).__name__}",
                status="failed",
                error=str(exc),
                duration_ms=round((time.perf_counter() - started) * 1000.0, 1),
            )


def load_context(db: Session, scenario: Scenario) -> AgentContext:
    detections = list(
        db.scalars(select(Detection).where(Detection.scenario_id == scenario.id)).all()
    )
    geos = list(db.scalars(select(GeoLocation).join(Detection)).all())
    damages = list(
        db.scalars(
            select(DamageAssessment).where(DamageAssessment.scenario_id == scenario.id)
        ).all()
    )
    facilities = list(db.scalars(select(Facility).where(Facility.scenario_id == scenario.id)).all())
    roads = list(db.scalars(select(RoadSegment).where(RoadSegment.scenario_id == scenario.id)).all())
    resources = list(
        db.scalars(select(EmergencyResource).where(EmergencyResource.scenario_id == scenario.id)).all()
    )

    graph = build_graph(roads) if roads else None
    origin = (scenario.center_lat, scenario.center_lon)
    analysis = AnalysisContext(
        scenario=scenario,
        detections=detections,
        geos=geos,
        damages=damages,
        roads=roads,
        facilities=facilities,
        resources=resources,
        graph=graph,
        origin=origin,
    )
    return AgentContext(
        scenario=scenario,
        db=db,
        analysis=analysis,
        clusters=build_clusters(analysis) if detections else [],
        detections=detections,
        damages=damages,
        facilities=facilities,
        roads=roads,
        resources=resources,
    )

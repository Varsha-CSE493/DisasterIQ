"""Risk ranking, deployment proposals, approvals and resource inventory."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_scenario, record_audit, require
from app.api.schemas import DecisionRequest
from app.database.models import (
    ApprovalRecord,
    DeploymentRecommendation,
    EmergencyResource,
    Facility,
    RiskAssessment,
    Scenario,
    User,
)
from app.database.session import get_db

router = APIRouter(tags=["planning"])


@router.get("/risk")
def risk_ranking(
    scenario_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    rows = db.scalars(
        select(RiskAssessment)
        .where(RiskAssessment.scenario_id == scenario_id)
        .order_by(RiskAssessment.score.desc())
    ).all()
    return {
        "items": [
            {
                "id": r.id,
                "location_name": r.location_name,
                "cluster_ref": r.cluster_ref,
                "lat": r.lat,
                "lon": r.lon,
                "score": r.score,
                "priority": r.priority,
                "factors": r.factors,
                "explanation": r.explanation,
                "evidence_refs": r.evidence_refs,
                "uncertainty": r.uncertainty,
                "people_estimate": r.people_estimate,
                "run_id": r.run_id,
            }
            for r in rows
        ],
        "total": len(rows),
        "model_note": (
            "Score = 100 × Σ(weight × normalised factor) × confidence factor. Weights: people 0.30, "
            "severity 0.24, flood 0.20, access deficit 0.14, facility isolation 0.07, infrastructure 0.05."
        ),
    }


@router.get("/recommendations")
def list_recommendations(
    scenario_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    rows = db.scalars(
        select(DeploymentRecommendation)
        .where(DeploymentRecommendation.scenario_id == scenario_id)
        .order_by(DeploymentRecommendation.id)
    ).all()
    return {"items": [rec_out(r) for r in rows], "total": len(rows)}


def rec_out(r: DeploymentRecommendation) -> dict:
    return {
        "id": r.id,
        "risk_id": r.risk_id,
        "resource_id": r.resource_id,
        "team_name": r.team_name,
        "resource_type": r.resource_type,
        "destination_name": r.destination_name,
        "lat": r.lat,
        "lon": r.lon,
        "route": r.route,
        "distance_km": r.distance_km,
        "eta_min": r.eta_min,
        "route_source": r.route_source,
        "reason": r.reason,
        "limitations": r.limitations,
        "confidence": r.confidence,
        "priority": r.priority,
        "status": r.status,
        "decided_at": r.decided_at.isoformat() if r.decided_at else None,
        "decision_note": r.decision_note,
        "proposal_only": True,
    }


@router.post("/recommendations/{rec_id}/decision")
def decide(
    rec_id: int,
    payload: DecisionRequest,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require("approve")),
):
    rec = db.get(DeploymentRecommendation, rec_id)
    if not rec:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Recommendation not found.")
    if rec.status in ("approved", "rejected"):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"This proposal was already {rec.status}. Deployment decisions are final and audited.",
        )
    rec.status = payload.decision
    rec.decided_by = user.id
    rec.decided_at = datetime.now(timezone.utc)
    rec.decision_note = payload.note
    if rec.resource_id and payload.decision == "approved":
        resource = db.get(EmergencyResource, rec.resource_id)
        if resource:
            resource.status = "assigned"
            resource.units_available = max(0, resource.units_available - 1)
    db.add(
        ApprovalRecord(
            entity_type="deployment_recommendation",
            entity_id=rec.id,
            decision=payload.decision,
            user_id=user.id,
            note=payload.note,
        )
    )
    db.commit()
    record_audit(db, user, f"planning.{payload.decision}", "deployment_recommendation", rec.id,
                 f"{rec.team_name} → {rec.destination_name}: {payload.note}", request)
    return rec_out(rec)


@router.get("/resources")
def list_resources(
    scenario_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    resources = db.scalars(
        select(EmergencyResource).where(EmergencyResource.scenario_id == scenario_id).order_by(EmergencyResource.id)
    ).all()
    facilities = db.scalars(select(Facility).where(Facility.scenario_id == scenario_id)).all()
    return {
        "resources": [
            {
                "id": r.id, "name": r.name, "resource_type": r.resource_type, "capability": r.capability,
                "capacity": r.capacity, "units_available": r.units_available, "status": r.status,
                "lat": r.lat, "lon": r.lon, "eta_note": r.eta_note,
            }
            for r in resources
        ],
        "facilities": [
            {
                "id": f.id, "name": f.name, "facility_type": f.facility_type, "lat": f.lat, "lon": f.lon,
                "capacity": f.capacity, "occupancy": f.occupancy, "status": f.status, "contact": f.contact,
            }
            for f in facilities
        ],
        "summary": {
            "teams_total": len(resources),
            "teams_available": sum(1 for r in resources if r.status == "available"),
            "teams_assigned": sum(1 for r in resources if r.status == "assigned"),
            "shelter_capacity": sum(f.capacity for f in facilities if f.facility_type == "shelter"),
            "shelter_occupancy": sum(f.occupancy for f in facilities if f.facility_type == "shelter"),
        },
    }


class ResourceUpdate(BaseModel):
    status: Optional[str] = Field(default=None, pattern="^(available|assigned|maintenance)$")
    units_available: Optional[int] = Field(default=None, ge=0, le=999)


@router.patch("/resources/{resource_id}")
def update_resource(
    resource_id: int,
    payload: ResourceUpdate,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require("plan")),
):
    resource = db.get(EmergencyResource, resource_id)
    if not resource:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Resource not found.")
    if payload.status is not None:
        resource.status = payload.status
    if payload.units_available is not None:
        resource.units_available = payload.units_available
    db.commit()
    record_audit(db, user, "resources.update", "emergency_resource", resource.id,
                 f"status={resource.status} units={resource.units_available}", request)
    return {"id": resource.id, "status": resource.status, "units_available": resource.units_available}

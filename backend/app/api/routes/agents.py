"""Agent orchestration endpoints."""

from __future__ import annotations

from typing import List

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.coordinator import Coordinator
from app.api.deps import get_current_user, get_scenario, record_audit, require
from app.api.schemas import AgentRunRequest
from app.database.models import AgentRun, AgentStep, Scenario, User
from app.database.session import get_db
from app.integrations.google_services import gemini
from app.services.rate_limit import limiter

router = APIRouter(prefix="/agents", tags=["agents"])

AGENT_GRAPH = {
    "nodes": [
        {"id": "coordinator", "label": "Central Coordinator", "kind": "coordinator"},
        {"id": "vision", "label": "Vision Intelligence", "kind": "agent"},
        {"id": "damage", "label": "Damage Assessment", "kind": "agent"},
        {"id": "geospatial", "label": "Geospatial Intelligence", "kind": "agent"},
        {"id": "accessibility", "label": "Accessibility", "kind": "agent"},
        {"id": "risk", "label": "Risk Prioritization", "kind": "agent"},
        {"id": "response", "label": "Emergency Response Planning", "kind": "agent"},
        {"id": "approval", "label": "Human Approval", "kind": "human"},
    ],
    "edges": [
        {"from": "coordinator", "to": "vision"},
        {"from": "coordinator", "to": "damage"},
        {"from": "vision", "to": "geospatial"},
        {"from": "damage", "to": "geospatial"},
        {"from": "geospatial", "to": "accessibility"},
        {"from": "accessibility", "to": "risk"},
        {"from": "risk", "to": "response"},
        {"from": "response", "to": "coordinator"},
        {"from": "coordinator", "to": "approval"},
    ],
}


def run_out(run: AgentRun, include_steps: bool = False) -> dict:
    summary = run.summary or {}
    data = {
        "id": run.id,
        "scenario_id": run.scenario_id,
        "status": run.status,
        "engine": run.engine,
        "objective": run.objective,
        "started_at": run.started_at.isoformat() if run.started_at else None,
        "finished_at": run.finished_at.isoformat() if run.finished_at else None,
        "duration_ms": run.duration_ms,
        "error": run.error,
        "headline": summary.get("headline", ""),
        "key_findings": summary.get("key_findings", []),
        "recommended_actions": summary.get("recommended_actions", []),
        "verification_requests": summary.get("verification_requests", []),
        "limitations": summary.get("limitations", []),
        "validation": summary.get("validation", []),
        "conflicts": summary.get("conflicts", []),
        "priority_counts": summary.get("priority_counts", {}),
        "narrative_source": summary.get("narrative_source", run.engine),
        "steps_count": len(run.steps),
    }
    if include_steps:
        data["steps"] = [step_out(s) for s in run.steps]
    return data


def step_out(step: AgentStep) -> dict:
    return {
        "id": step.id,
        "agent_name": step.agent_name,
        "role": step.role,
        "status": step.status,
        "sequence": step.sequence,
        "summary": step.summary,
        "output": step.output,
        "evidence": step.evidence,
        "tool_calls": step.tool_calls,
        "confidence": step.confidence,
        "duration_ms": step.duration_ms,
        "error": step.error,
    }


@router.get("/status")
def agent_status(user: User = Depends(get_current_user)):
    return {
        "engine": "llm_assisted" if gemini.configured else "deterministic",
        "llm": gemini.status(),
        "agents": AGENT_GRAPH,
        "notes": (
            "Agents reason only over persisted detections, coordinates, road status and resources. "
            "Without an LLM key the deterministic rule engine runs the same pipeline and produces "
            "the same structured outputs with rule-authored explanations."
        ),
    }


@router.post("/runs", status_code=status.HTTP_201_CREATED)
def create_run(
    payload: AgentRunRequest,
    request: Request,
    scenario: Scenario = Depends(get_scenario),
    db: Session = Depends(get_db),
    user: User = Depends(require("run_agents")),
):
    if not limiter.allow(f"agents:{user.id}", limit=10, window_s=60):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Agent runs are limited to 10 per minute.")
    running = db.scalar(
        select(AgentRun).where(AgentRun.scenario_id == scenario.id, AgentRun.status == "running")
    )
    if running:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Agent run #{running.id} is still executing.")
    coordinator = Coordinator(db, scenario, user.id)
    run = coordinator.run(payload.objective)
    record_audit(db, user, "agents.run", "agent_run", run.id,
                 f"{len(run.steps)} agent steps, status {run.status}", request)
    db.refresh(run)
    return run_out(run, include_steps=True)


@router.get("/runs")
def list_runs(
    scenario_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    runs = db.scalars(
        select(AgentRun).where(AgentRun.scenario_id == scenario_id).order_by(AgentRun.id.desc()).limit(20)
    ).all()
    return {"items": [run_out(r) for r in runs]}


@router.get("/runs/{run_id}")
def get_run(run_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    run = db.get(AgentRun, run_id)
    if not run:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Agent run not found.")
    return run_out(run, include_steps=True)

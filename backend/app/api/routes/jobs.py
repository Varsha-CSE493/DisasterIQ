"""Processing job inspection."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.database.models import ProcessingJob, User
from app.database.session import get_db

router = APIRouter(prefix="/jobs", tags=["jobs"])


def job_out(j: ProcessingJob) -> dict:
    return {
        "id": j.id,
        "scenario_id": j.scenario_id,
        "media_id": j.media_id,
        "kind": j.kind,
        "status": j.status,
        "progress": j.progress,
        "message": j.message,
        "error": j.error,
        "params": j.params or {},
        "result": j.result or {},
        "duration_ms": j.duration_ms,
        "created_at": j.created_at.isoformat() if j.created_at else None,
        "started_at": j.started_at.isoformat() if j.started_at else None,
        "finished_at": j.finished_at.isoformat() if j.finished_at else None,
    }


@router.get("")
def list_jobs(
    scenario_id: int,
    kind: Optional[str] = None,
    limit: int = 25,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    query = (
        select(ProcessingJob)
        .where(ProcessingJob.scenario_id == scenario_id)
        .order_by(ProcessingJob.id.desc())
        .limit(min(limit, 100))
    )
    if kind:
        query = query.where(ProcessingJob.kind == kind)
    jobs = db.scalars(query).all()
    return {"items": [job_out(j) for j in jobs]}


@router.get("/{job_id}")
def get_job(job_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    job = db.get(ProcessingJob, job_id)
    if not job:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Job not found.")
    return job_out(job)

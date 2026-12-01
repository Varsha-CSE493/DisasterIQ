"""Exports: GeoJSON, CSV and PDF reports."""

from __future__ import annotations

import json
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_scenario, record_audit
from app.database.models import Scenario, User
from app.database.session import get_db
from app.services import reports

router = APIRouter(prefix="/reports", tags=["reports"])


def _stamp() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).strftime("%Y%m%d_%H%M")


@router.get("/geojson")
def export_geojson(
    scenario: Scenario = Depends(get_scenario),
    dataset: Literal["detections", "risk"] = "detections",
    request: Request = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    payload = (
        reports.detections_geojson(db, scenario) if dataset == "detections" else reports.risks_geojson(db, scenario)
    )
    record_audit(db, user, "reports.geojson", "scenario", scenario.id, f"{dataset} export", request)
    return Response(
        content=json.dumps(payload, indent=2),
        media_type="application/geo+json",
        headers={"Content-Disposition": f'attachment; filename="{scenario.code}_{dataset}_{_stamp()}.geojson"'},
    )


@router.get("/csv")
def export_csv(
    scenario: Scenario = Depends(get_scenario),
    dataset: Literal["detections", "damage", "risk", "recommendations"] = "detections",
    request: Request = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    generators = {
        "detections": reports.detections_csv,
        "damage": reports.damage_csv,
        "risk": reports.risks_csv,
        "recommendations": reports.recommendations_csv,
    }
    content = generators[dataset](db, scenario)
    record_audit(db, user, "reports.csv", "scenario", scenario.id, f"{dataset} export", request)
    return Response(
        content=content,
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{scenario.code}_{dataset}_{_stamp()}.csv"'},
    )


@router.get("/pdf")
def export_pdf(
    scenario: Scenario = Depends(get_scenario),
    report_type: Literal["assessment", "agents", "deployment"] = Query(default="assessment", alias="type"),
    request: Request = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    builders = {
        "assessment": reports.assessment_pdf,
        "agents": reports.agent_report_pdf,
        "deployment": reports.deployment_pdf,
    }
    try:
        content = builders[report_type](db, scenario)
    except Exception as exc:
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, f"Report generation failed ({exc.__class__.__name__}).")
    record_audit(db, user, "reports.pdf", "scenario", scenario.id, f"{report_type} report", request)
    return Response(
        content=content,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{scenario.code}_{report_type}_{_stamp()}.pdf"'},
    )

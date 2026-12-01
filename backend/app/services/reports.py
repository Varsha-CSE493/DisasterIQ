"""Report and export generation: GeoJSON, CSV and PDF."""

from __future__ import annotations

import csv
import io
from datetime import datetime, timezone
from typing import Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.models import (
    AgentRun,
    DamageAssessment,
    DeploymentRecommendation,
    Detection,
    GeoLocation,
    MediaAsset,
    RiskAssessment,
    Scenario,
)

DISCLAIMER = (
    "DisasterIQ decision-support output. Simulated exercise data unless a real source is named. "
    "Detections are imagery-derived lower bounds; damage classes are unsupervised screens; "
    "all deployments are proposals requiring authorised human approval."
)


def _rows(db: Session, scenario: Scenario):
    detections = db.execute(
        select(Detection, GeoLocation)
        .outerjoin(GeoLocation, GeoLocation.detection_id == Detection.id)
        .where(Detection.scenario_id == scenario.id)
    ).all()
    damages = db.scalars(
        select(DamageAssessment).where(DamageAssessment.scenario_id == scenario.id)
    ).all()
    risks = db.scalars(
        select(RiskAssessment).where(RiskAssessment.scenario_id == scenario.id).order_by(RiskAssessment.score.desc())
    ).all()
    recs = db.scalars(
        select(DeploymentRecommendation).where(DeploymentRecommendation.scenario_id == scenario.id)
    ).all()
    runs = db.scalars(
        select(AgentRun).where(AgentRun.scenario_id == scenario.id).order_by(AgentRun.id.desc())
    ).all()
    media = db.scalars(select(MediaAsset).where(MediaAsset.scenario_id == scenario.id)).all()
    return detections, damages, risks, recs, runs, media


def detections_geojson(db: Session, scenario: Scenario) -> dict:
    detections, _, _, _, _, _ = _rows(db, scenario)
    features = []
    for det, geo in detections:
        if geo is None:
            continue
        features.append({
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [round(geo.lon, 7), round(geo.lat, 7)]},
            "properties": {
                "object_id": det.id,
                "class": det.class_name,
                "confidence": round(det.confidence, 4),
                "timestamp_s": det.video_time_s,
                "source_frame": det.frame_index,
                "media_id": det.media_id,
                "bbox_px": det.bbox,
                "georef_method": geo.method,
                "positional_uncertainty_m": round(geo.uncertainty_m, 2),
                "validation_status": geo.validation_status,
                "detection_source": det.detection_source,
                "model": det.model_name,
                "review_status": det.review_status,
            },
        })
    return {
        "type": "FeatureCollection",
        "name": f"disasteriq_detections_{scenario.code}",
        "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:OGC:1.3:CRS84"}},
        "metadata": {
            "scenario": scenario.name,
            "scenario_code": scenario.code,
            "is_demo": scenario.is_demo,
            "data_classification": scenario.data_classification,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "generator": "DisasterIQ 1.0",
            "disclaimer": DISCLAIMER,
            "feature_count": len(features),
        },
        "features": features,
    }


def risks_geojson(db: Session, scenario: Scenario) -> dict:
    _, _, risks, _, _, _ = _rows(db, scenario)
    return {
        "type": "FeatureCollection",
        "name": f"disasteriq_risk_{scenario.code}",
        "metadata": {"generated_at": datetime.now(timezone.utc).isoformat(), "disclaimer": DISCLAIMER},
        "features": [
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [round(r.lon, 7), round(r.lat, 7)]},
                "properties": {
                    "risk_id": r.id,
                    "location": r.location_name,
                    "score": r.score,
                    "priority": r.priority,
                    "people_estimate": r.people_estimate,
                    "explanation": r.explanation,
                },
            }
            for r in risks
        ],
    }


def detections_csv(db: Session, scenario: Scenario) -> str:
    detections, _, _, _, _, _ = _rows(db, scenario)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        "object_id", "class", "confidence", "latitude", "longitude", "uncertainty_m",
        "timestamp_s", "source_frame", "media_id", "georef_method", "validation_status",
        "detection_source", "bbox_x1", "bbox_y1", "bbox_x2", "bbox_y2", "review_status",
    ])
    for det, geo in detections:
        writer.writerow([
            det.id, det.class_name, round(det.confidence, 4),
            round(geo.lat, 7) if geo else "", round(geo.lon, 7) if geo else "",
            round(geo.uncertainty_m, 2) if geo else "",
            det.video_time_s, det.frame_index, det.media_id,
            geo.method if geo else "unavailable",
            geo.validation_status if geo else "unavailable",
            det.detection_source,
            *[round(v, 1) for v in det.bbox],
            det.review_status,
        ])
    return buf.getvalue()


def damage_csv(db: Session, scenario: Scenario) -> str:
    _, damages, _, _, _, _ = _rows(db, scenario)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        "assessment_id", "feature_type", "feature_ref", "severity_class", "analyst_label",
        "confidence", "method", "lat", "lon", "area_m2", "flood_coverage",
        "change_score", "source", "review_note",
    ])
    for d in damages:
        ev = d.evidence or {}
        writer.writerow([
            d.id, d.feature_type, d.feature_ref, d.severity_class, d.human_label or "",
            d.confidence, d.method, d.lat, d.lon, d.area_m2,
            ev.get("flood_coverage", ""), ev.get("change_score", ""), d.source, d.review_note or "",
        ])
    return buf.getvalue()


def risks_csv(db: Session, scenario: Scenario) -> str:
    _, _, risks, _, _, _ = _rows(db, scenario)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["risk_id", "location", "score", "priority", "people_estimate", "latitude", "longitude", "explanation"])
    for r in risks:
        writer.writerow([r.id, r.location_name, r.score, r.priority, r.people_estimate, r.lat, r.lon, r.explanation])
    return buf.getvalue()


def recommendations_csv(db: Session, scenario: Scenario) -> str:
    _, _, _, recs, _, _ = _rows(db, scenario)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["recommendation_id", "team", "resource_type", "destination", "priority", "distance_km",
                     "eta_min", "route_source", "status", "confidence", "reason", "limitations"])
    for r in recs:
        writer.writerow([r.id, r.team_name, r.resource_type, r.destination_name, r.priority, r.distance_km,
                         r.eta_min, r.route_source, r.status, r.confidence, r.reason, r.limitations])
    return buf.getvalue()


def _pdf_scaffold(title: str, subtitle: str):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    styles = getSampleStyleSheet()
    heading = ParagraphStyle("DIQHeading", parent=styles["Heading1"], fontSize=16, leading=20,
                             textColor=colors.HexColor("#0F1B2A"), spaceAfter=6)
    sub = ParagraphStyle("DIQSub", parent=styles["Normal"], fontSize=9, leading=13,
                         textColor=colors.HexColor("#4A5B6E"))
    body = ParagraphStyle("DIQBody", parent=styles["Normal"], fontSize=9, leading=13,
                          textColor=colors.HexColor("#25364A"))
    small = ParagraphStyle("DIQSmall", parent=styles["Normal"], fontSize=7.5, leading=10,
                           textColor=colors.HexColor("#6B7C8E"))

    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, title=title, author="DisasterIQ",
                            leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm, bottomMargin=16 * mm)
    elements: List = [
        Paragraph(title, heading),
        Paragraph(subtitle, sub),
        Spacer(1, 8),
    ]
    return doc, elements, (Paragraph, Table, TableStyle, colors, Spacer, body, small, buffer)


def _table(data, headers, colours, Table, TableStyle, colors, small):
    from reportlab.platypus import Paragraph

    rows = [[Paragraph(f"<b>{h}</b>", small) for h in headers]] + [
        [Paragraph(str(c) if c is not None else "—", small) for c in row] for row in data
    ]
    table = Table(rows, repeatRows=1, hAlign="LEFT")
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F1EFE9")),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#E4E0D8")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]))
    return table


def assessment_pdf(db: Session, scenario: Scenario) -> bytes:
    detections, damages, risks, recs, runs, media = _rows(db, scenario)
    doc, elements, (Paragraph, Table, TableStyle, colors, Spacer, body, small, buffer) = _pdf_scaffold(
        "Disaster Assessment Report",
        f"{scenario.name} · {scenario.disaster_type.title()} · generated "
        f"{datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}",
    )
    info = [
        ["Scenario code", scenario.code],
        ["Region", scenario.region],
        ["Data classification", scenario.data_classification.replace("_", " ")],
        ["Affected area (km²)", scenario.area_km2],
        ["Scenario centre", f"{scenario.center_lat:.5f}, {scenario.center_lon:.5f}"],
        ["Detections (all)", len(detections)],
        ["Detections with coordinates", sum(1 for _, g in detections if g)],
        ["Damage assessments", len(damages)],
        ["Risk-ranked zones", len(risks)],
        ["Deployment proposals", len(recs)],
        ["Agent runs", len(runs)],
        ["Media assets", len(media)],
    ]
    elements.append(_table(info, ["Field", "Value"], colors, Table, TableStyle, colors, small))
    elements.append(Spacer(1, 10))

    elements.append(Paragraph("Data sources and provenance", body))
    elements.append(Spacer(1, 4))
    elements.append(_table(
        [[m.original_name, m.kind, m.mime_type, f"{m.size_bytes / 1024:.0f} KB",
          "simulated" if scenario.is_demo else "ingested", m.sha256[:12]]
         for m in media],
        ["Asset", "Kind", "MIME", "Size", "Nature", "SHA-256"],
        colors, Table, TableStyle, colors, small,
    ))
    elements.append(Spacer(1, 10))

    elements.append(Paragraph("Damage assessment", body))
    elements.append(Spacer(1, 4))
    elements.append(_table(
        [[d.feature_type, (d.human_label or d.severity_class).replace("_", " "), d.confidence,
          (d.evidence or {}).get("flood_coverage", "—"), d.method] for d in damages[:60]],
        ["Feature", "Class", "Confidence", "Flood coverage", "Method"],
        colors, Table, TableStyle, colors, small,
    ))
    elements.append(Spacer(1, 10))

    elements.append(Paragraph("Priority ranking", body))
    elements.append(Spacer(1, 4))
    elements.append(_table(
        [[r.location_name, r.priority, r.score, r.people_estimate, r.explanation[:220]]
         for r in risks[:25]],
        ["Location", "Priority", "Score", "People (LB)", "Explanation"],
        colors, Table, TableStyle, colors, small,
    ))
    elements.append(Spacer(1, 10))

    elements.append(Paragraph("Response proposals (require human approval)", body))
    elements.append(Spacer(1, 4))
    elements.append(_table(
        [[r.team_name, r.destination_name, r.priority, r.distance_km, r.eta_min, r.status]
         for r in recs[:25]],
        ["Team", "Destination", "Priority", "Distance (km)", "ETA (min)", "Status"],
        colors, Table, TableStyle, colors, small,
    ))
    elements.append(Spacer(1, 12))
    elements.append(Paragraph("Uncertainty and limitations", body))
    for line in [
        "Detected people are a lower bound from visible imagery, not a population or casualty count.",
        "Damage classes come from an unsupervised water-index and brightness-change screen; no trained "
        "structural-damage classifier or SAR analysis was applied. Field verification is required.",
        "Georeferenced positions carry a propagated uncertainty that grows with distance and oblique angles.",
        "Road status reflects the last ingested dataset and may be stale.",
        "Deployment proposals are decision support only and must be approved by an authorised coordinator.",
    ]:
        elements.append(Paragraph(f"• {line}", small))
    elements.append(Spacer(1, 8))
    elements.append(Paragraph(DISCLAIMER, small))
    doc.build(elements)
    return buffer.getvalue()


def agent_report_pdf(db: Session, scenario: Scenario) -> bytes:
    _, _, risks, recs, runs, _ = _rows(db, scenario)
    doc, elements, (Paragraph, Table, TableStyle, colors, Spacer, body, small, buffer) = _pdf_scaffold(
        "AI Agent Report",
        f"{scenario.name} · generated {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}",
    )
    if not runs:
        elements.append(Paragraph("No agent runs recorded for this scenario.", body))
    for run in runs[:3]:
        summary = run.summary or {}
        elements.append(Paragraph(
            f"Run #{run.id} — {run.status} · engine {run.engine} · "
            f"{(run.duration_ms or 0) / 1000:.2f}s", body))
        elements.append(Paragraph(summary.get("headline", "")[:800], small))
        elements.append(Spacer(1, 5))
        steps = [[s.agent_name, s.status, round(s.confidence, 2), (s.summary or "")[:200]] for s in run.steps]
        if steps:
            elements.append(_table(steps, ["Agent", "Status", "Confidence", "Summary"],
                                   colors, Table, TableStyle, colors, small))
        findings = summary.get("key_findings", [])
        if findings:
            elements.append(Spacer(1, 6))
            elements.append(Paragraph("Key findings with evidence", body))
            for f in findings[:8]:
                elements.append(Paragraph(
                    f"• {f.get('text', '')} <i>[{', '.join(f.get('evidence_ids', [])) or 'no refs'}]</i>", small))
        actions = summary.get("recommended_actions", [])
        if actions:
            elements.append(Spacer(1, 6))
            elements.append(Paragraph("Recommended actions", body))
            for a in actions[:8]:
                elements.append(Paragraph(
                    f"• ({a.get('priority', 'n/a')}) {a.get('text', '')} "
                    f"<i>[{', '.join(a.get('evidence_ids', [])) or 'no refs'}]</i>", small))
        conflicts = summary.get("conflicts", [])
        if conflicts:
            elements.append(Spacer(1, 6))
            elements.append(Paragraph("Conflicts and verification requests", body))
            for c in conflicts[:8]:
                elements.append(Paragraph(
                    f"• [{c.get('severity')}] {c.get('description')} → {c.get('resolution')}", small))
        elements.append(Spacer(1, 10))
    elements.append(Paragraph(DISCLAIMER, small))
    doc.build(elements)
    return buffer.getvalue()


def deployment_pdf(db: Session, scenario: Scenario) -> bytes:
    _, _, _, recs, _, _ = _rows(db, scenario)
    doc, elements, (Paragraph, Table, TableStyle, colors, Spacer, body, small, buffer) = _pdf_scaffold(
        "Resource Deployment Report",
        f"{scenario.name} · proposals only · "
        f"{datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}",
    )
    for r in recs:
        elements.append(Paragraph(
            f"<b>{r.team_name}</b> → {r.destination_name} · {r.priority.upper()} · {r.status}", body))
        elements.append(Paragraph(
            f"Route source: {r.route_source} · distance {r.distance_km} km · ETA {r.eta_min} min · "
            f"confidence {r.confidence:.2f}", small))
        elements.append(Paragraph(r.reason, small))
        elements.append(Paragraph(f"Limitations: {r.limitations}", small))
        elements.append(Spacer(1, 8))
    if not recs:
        elements.append(Paragraph("No deployment proposals have been generated.", body))
    elements.append(Paragraph(DISCLAIMER, small))
    doc.build(elements)
    return buffer.getvalue()

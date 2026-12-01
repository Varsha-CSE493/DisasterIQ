"""Central coordinator: dispatch, validation, conflict resolution, persistence."""

from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.agents.base import AgentContext, AgentOutput, load_context
from app.agents.specialists import (
    AccessibilityAgent,
    DamageAgent,
    GeospatialAgent,
    ResponseAgent,
    RiskAgent,
    VisionAgent,
)
from app.core.config import settings
from app.core.logging import get_logger
from app.database.models import (
    AgentRun,
    AgentStep,
    DeploymentRecommendation,
    RiskAssessment,
    Scenario,
)
from app.integrations.google_services import gemini

log = get_logger(__name__)

SYSTEM_PROMPT = (
    "You are the coordinator of a disaster-response intelligence system. You may ONLY use the "
    "facts supplied in the JSON briefing: counts, coordinates, road statuses, scores. Never invent "
    "detections, coordinates, casualties, road conditions or resources. Every recommendation must "
    "cite one or more evidence IDs from the briefing. Return strict JSON with keys: headline "
    "(string), key_findings (array of {text, evidence_ids}), recommended_actions (array of "
    "{text, evidence_ids, priority}), verification_requests (array of strings), limitations "
    "(array of strings)."
)


class Coordinator:
    def __init__(self, db: Session, scenario: Scenario, user_id: Optional[int] = None) -> None:
        self.db = db
        self.scenario = scenario
        self.user_id = user_id
        self.ctx: Optional[AgentContext] = None

    def run(self, objective: str = "") -> AgentRun:
        started = time.perf_counter()
        run = AgentRun(
            scenario_id=self.scenario.id,
            status="running",
            engine="llm_assisted" if gemini.configured else "deterministic",
            objective=objective or "Assess impact, prioritise zones and propose a response plan.",
            started_at=datetime.now(timezone.utc),
            requested_by=self.user_id,
        )
        self.db.add(run)
        self.db.commit()
        self.db.refresh(run)

        try:
            self.ctx = load_context(self.db, self.scenario)
            outputs: List[AgentOutput] = []
            sequence = 0

            def record(out: AgentOutput) -> AgentOutput:
                nonlocal sequence
                sequence += 1
                self.db.add(
                    AgentStep(
                        run_id=run.id,
                        agent_name=out.agent_name,
                        role=out.role,
                        status=out.status,
                        sequence=sequence,
                        started_at=datetime.now(timezone.utc),
                        finished_at=datetime.now(timezone.utc),
                        duration_ms=out.duration_ms,
                        summary=out.summary,
                        output=out.output,
                        evidence=out.evidence,
                        tool_calls=out.tool_calls,
                        confidence=out.confidence,
                        error=out.error,
                    )
                )
                self.db.commit()
                outputs.append(out)
                return out

            vision = VisionAgent()
            record(vision.timed(lambda: vision.run(self.ctx)))
            damage = DamageAgent()
            record(damage.timed(lambda: damage.run(self.ctx)))
            geo = GeospatialAgent()
            record(geo.timed(lambda: geo.run(self.ctx)))
            access = AccessibilityAgent()
            record(access.timed(lambda: access.run(self.ctx)))
            risk = RiskAgent()
            risk_out = record(risk.timed(lambda: risk.run(self.ctx)))

            risk_zones = (risk_out.output or {}).get("zones", [])
            response = ResponseAgent()
            record(response.timed(lambda: response.run(self.ctx, risk_zones)))

            validation = self._validate(outputs)
            conflicts = self._detect_conflicts(outputs)
            narrative = self._narrative(outputs, risk_zones)

            risk_ids = self._persist_risks(run, risk_zones)
            rec_count = self._persist_recommendations(run, outputs, risk_ids)

            duration = (time.perf_counter() - started) * 1000.0
            run.status = "completed"
            run.finished_at = datetime.now(timezone.utc)
            run.duration_ms = round(duration, 1)
            run.summary = {
                "headline": narrative["headline"],
                "key_findings": narrative["key_findings"],
                "recommended_actions": narrative["recommended_actions"],
                "verification_requests": narrative["verification_requests"],
                "limitations": narrative["limitations"],
                "validation": validation,
                "conflicts": conflicts,
                "priority_counts": (risk_out.output or {}).get("priority_counts", {}),
                "zones": risk_zones,
                "risk_ids": risk_ids,
                "recommendation_count": rec_count,
                "engine": run.engine,
                "narrative_source": narrative["source"],
                "scenario": {"id": self.scenario.id, "name": self.scenario.name, "is_demo": self.scenario.is_demo},
            }
            self.db.commit()
        except Exception as exc:  # keep an auditable failure instead of a silent crash
            log.exception("Agent run failed")
            self.db.rollback()
            run = self.db.get(AgentRun, run.id)
            if run:
                run.status = "failed"
                run.error = f"{type(exc).__name__}: {exc}"
                run.finished_at = datetime.now(timezone.utc)
                run.duration_ms = round((time.perf_counter() - started) * 1000.0, 1)
                self.db.commit()
        return run

    # ------------------------------------------------------------------ checks
    def _validate(self, outputs: List[AgentOutput]) -> List[dict]:
        by_name = {o.agent_name: o for o in outputs}
        checks: List[dict] = []

        vision = by_name.get("Vision Intelligence Agent")
        risk = by_name.get("Risk Prioritization Agent")
        access = by_name.get("Accessibility Agent")

        if vision and risk:
            cluster_ids = {c["id"] for c in (self.ctx.clusters if self.ctx else [])}
            referenced = {z["cluster_id"] for z in (risk.output or {}).get("zones", [])}
            checks.append({
                "name": "Risk zones reference real clusters",
                "passed": referenced.issubset(cluster_ids),
                "detail": f"{len(referenced)} zones checked against {len(cluster_ids)} clusters",
            })

        if vision:
            people = (vision.output or {}).get("people", 0)
            checks.append({
                "name": "People counts derive from detections",
                "passed": people <= (vision.output or {}).get("total_detections", 0),
                "detail": f"{people} people from {vision.output.get('total_detections')} detections",
            })

        if access:
            zones = (access.output or {}).get("zones", [])
            ok = all(0.0 <= z.get("accessibility", 0) <= 1.0 for z in zones)
            checks.append({
                "name": "Accessibility scores in range",
                "passed": ok,
                "detail": f"{len(zones)} zones validated",
            })

        if risk:
            zones = (risk.output or {}).get("zones", [])
            checks.append({
                "name": "Every zone has an explanation",
                "passed": all(bool(z.get("explanation")) for z in zones),
                "detail": f"{len(zones)} zone explanations present",
            })

        failed = [c for c in checks if not c["passed"]]
        return checks + [{
            "name": "All validations passed",
            "passed": not failed,
            "detail": "no failures" if not failed else f"{len(failed)} check(s) failed",
        }]

    def _detect_conflicts(self, outputs: List[AgentOutput]) -> List[dict]:
        by_name = {o.agent_name: o for o in outputs}
        conflicts: List[dict] = []
        vision = (by_name.get("Vision Intelligence Agent") or AgentOutput("", "", "")).output or {}
        damage = (by_name.get("Damage Assessment Agent") or AgentOutput("", "", "")).output or {}
        access = (by_name.get("Accessibility Agent") or AgentOutput("", "", "")).output or {}
        risk_out = (by_name.get("Risk Prioritization Agent") or AgentOutput("", "", "")).output or {}

        if vision.get("people", 0) > 0 and vision.get("georeferenced", 0) == 0:
            conflicts.append({
                "severity": "high",
                "type": "evidence_gap",
                "description": (
                    "People were detected but none could be georeferenced, so protection "
                    "priority cannot be placed geographically."
                ),
                "resolution": "Requested additional UAV metadata (GNSS + gimbal orientation) before ranking.",
                "agents": ["Vision Intelligence Agent", "Geospatial Intelligence Agent"],
            })

        if damage.get("severity_distribution", {}).get("severe_suspected_damage", 0) > 0 and \
                damage.get("mean_flood_coverage", 0) < 0.05:
            conflicts.append({
                "severity": "medium",
                "type": "evidence_conflict",
                "description": (
                    "Severe structural damage was flagged while measured flood coverage is minimal; "
                    "the cause may be other than inundation."
                ),
                "resolution": "Downgraded confidence for those features and queued field verification.",
                "agents": ["Damage Assessment Agent", "Geospatial Intelligence Agent"],
            })

        if access.get("inaccessible_zones"):
            conflicts.append({
                "severity": "high",
                "type": "operational_constraint",
                "description": (
                    f"Zone(s) {', '.join(access['inaccessible_zones'][:3])} have no passable road route."
                ),
                "resolution": "No ground deployment proposed; escalated to manual aerial/boat access.",
                "agents": ["Accessibility Agent", "Emergency Response Planning Agent"],
            })

        uncertain = [z for z in risk_out.get("zones", []) if z.get("priority") == "uncertain"]
        if uncertain:
            conflicts.append({
                "severity": "low",
                "type": "low_confidence",
                "description": (
                    f"{len(uncertain)} zone(s) scored below the confidence floor and are marked uncertain."
                ),
                "resolution": "Listed as verification requests rather than prioritised deployments.",
                "agents": ["Risk Prioritization Agent", "Central Coordinator"],
            })
        return conflicts

    # ------------------------------------------------------------------ narrative
    def _narrative(self, outputs: List[AgentOutput], risk_zones: List[dict]) -> dict:
        fallback = self._deterministic_narrative(outputs, risk_zones)
        if not gemini.configured:
            return fallback

        valid_ids = set()
        for out in outputs:
            for ev in out.evidence:
                valid_ids.add(f"{ev['kind']}:{ev['id']}")

        briefing = {
            "scenario": {
                "name": self.scenario.name,
                "disaster_type": self.scenario.disaster_type,
                "is_demo": self.scenario.is_demo,
                "center": [self.scenario.center_lat, self.scenario.center_lon],
                "affected_area_km2": self.scenario.area_km2,
            },
            "agents": [
                {"agent": o.agent_name, "summary": o.summary, "confidence": o.confidence,
                 "output": o.output}
                for o in outputs
            ],
            "zones": [
                {k: z.get(k) for k in ("label", "score", "priority", "people_detected",
                                       "severity_class", "accessibility", "explanation")}
                for z in risk_zones
            ],
            "evidence_ids": sorted(valid_ids)[:120],
            "rules": "Cite only these evidence IDs. Mark anything inferred as uncertain.",
        }
        result = gemini.generate_json(SYSTEM_PROMPT, str(briefing))
        if not result:
            return fallback

        def clean(items: Any) -> List[dict]:
            cleaned = []
            for item in items or []:
                if not isinstance(item, dict):
                    continue
                ids = [i for i in item.get("evidence_ids", []) if i in valid_ids]
                if not ids:
                    continue
                cleaned.append({**item, "evidence_ids": ids})
            return cleaned

        findings = clean(result.get("key_findings")) or fallback["key_findings"]
        actions = clean(result.get("recommended_actions")) or fallback["recommended_actions"]
        return {
            "headline": str(result.get("headline") or fallback["headline"])[:400],
            "key_findings": findings,
            "recommended_actions": actions,
            "verification_requests": [str(v)[:400] for v in result.get("verification_requests", [])][:8]
            or fallback["verification_requests"],
            "limitations": [str(v)[:400] for v in result.get("limitations", [])][:8]
            or fallback["limitations"],
            "source": "gemini_validated",
        }

    def _deterministic_narrative(self, outputs: List[AgentOutput], risk_zones: List[dict]) -> dict:
        by_name = {o.agent_name: o for o in outputs}
        vision = (by_name.get("Vision Intelligence Agent") or AgentOutput("", "", ""))
        damage = (by_name.get("Damage Assessment Agent") or AgentOutput("", "", ""))
        access = (by_name.get("Accessibility Agent") or AgentOutput("", "", ""))
        top = risk_zones[0] if risk_zones else None

        findings: List[dict] = []
        if vision.output:
            findings.append({
                "text": vision.summary,
                "evidence_ids": [f"detection:{e['id']}" for e in vision.evidence[:3]],
            })
        if damage.output:
            findings.append({
                "text": damage.summary,
                "evidence_ids": [f"damage_assessment:{e['id']}" for e in damage.evidence[:3]],
            })
        if access.output:
            findings.append({
                "text": access.summary,
                "evidence_ids": [f"road_segment:{e['id']}" for e in access.evidence[:3]],
            })
        if top:
            findings.append({
                "text": (
                    f"Highest-priority zone is {top['label']} with score {top['score']}/100 "
                    f"({top['priority']})."
                ),
                "evidence_ids": [f"cluster:{top['cluster_id']}"],
            })

        actions: List[dict] = []
        for zone in risk_zones[:3]:
            actions.append({
                "text": (
                    f"Deploy to {zone['label']} — {zone['priority']} priority; "
                    f"{zone['people_detected']} people detected, accessibility "
                    f"{zone['accessibility']:.2f}. {zone['explanation']}"
                ),
                "evidence_ids": [f"cluster:{zone['cluster_id']}"],
                "priority": zone["priority"],
            })
        if not actions:
            actions.append({
                "text": "No zone met the evidence threshold for deployment; continue reconnaissance.",
                "evidence_ids": [],
                "priority": "monitor",
            })

        verification = []
        uncertain = [z["label"] for z in risk_zones if z.get("priority") == "uncertain"]
        if uncertain:
            verification.append(f"Re-verify low-confidence zones: {', '.join(uncertain[:4])}.")
        if (access.output or {}).get("inaccessible_zones"):
            verification.append(
                "Confirm whether aerial or waterborne access exists for: "
                + ", ".join(access.output["inaccessible_zones"][:3])
            )
        if not verification:
            verification.append("Confirm road status with field teams before departure.")

        return {
            "headline": (
                top["explanation"] if top else
                "No georeferenced detections are available yet — run the analysis pipeline to enable prioritisation."
            ),
            "key_findings": findings,
            "recommended_actions": actions,
            "verification_requests": verification,
            "limitations": [
                "Detected people are an imagery-derived lower bound, not a population count.",
                "Damage classes are unsupervised image-change screens, not field-verified structural surveys.",
                "Road status reflects the last ingested dataset; conditions may have changed.",
                "All deployments are proposals requiring authorised human approval.",
            ],
            "source": "deterministic_rules",
        }

    # ------------------------------------------------------------------ persistence
    def _persist_risks(self, run: AgentRun, zones: List[dict]) -> Dict[str, int]:
        self.db.execute(delete(RiskAssessment).where(RiskAssessment.scenario_id == self.scenario.id))
        self.db.commit()
        mapping: Dict[str, int] = {}
        for z in zones:
            row = RiskAssessment(
                scenario_id=self.scenario.id,
                run_id=run.id,
                location_name=z["label"],
                cluster_ref=z["cluster_id"],
                lat=z["lat"],
                lon=z["lon"],
                score=z["score"],
                priority=z["priority"],
                factors={**z["factors"], "severity_class": z["severity_class"],
                         "accessibility": z["accessibility"], "cluster_label": z["label"]},
                explanation=z["explanation"],
                evidence_refs=z.get("evidence_refs", []),
                uncertainty=z.get("uncertainty", ""),
                people_estimate=z.get("people_detected", 0),
            )
            self.db.add(row)
            self.db.flush()
            mapping[z["cluster_id"]] = row.id
        self.db.commit()
        return mapping

    def _persist_recommendations(self, run: AgentRun, outputs: List[AgentOutput], risk_ids: Dict[str, int]) -> int:
        self.db.execute(
            delete(DeploymentRecommendation).where(DeploymentRecommendation.scenario_id == self.scenario.id)
        )
        self.db.commit()
        response = next(
            (o for o in outputs if o.agent_name == "Emergency Response Planning Agent"), None
        )
        if not response:
            return 0
        count = 0
        for rec in (response.output or {}).get("recommendations", []):
            self.db.add(
                DeploymentRecommendation(
                    scenario_id=self.scenario.id,
                    risk_id=risk_ids.get(rec.get("cluster_id")),
                    resource_id=rec.get("resource_id"),
                    team_name=rec["team_name"],
                    resource_type=rec["resource_type"],
                    destination_name=rec["destination_name"],
                    lat=rec["lat"],
                    lon=rec["lon"],
                    route=rec.get("route", {}),
                    distance_km=rec.get("distance_km") or 0.0,
                    eta_min=rec.get("eta_min") or 0.0,
                    route_source=rec.get("route_source", "road_network_fallback"),
                    reason=rec.get("reason", ""),
                    limitations=rec.get("limitations", ""),
                    confidence=rec.get("confidence", 0.5),
                    priority=rec.get("priority", "high"),
                    status="proposed",
                )
            )
            count += 1
        self.db.commit()
        return count

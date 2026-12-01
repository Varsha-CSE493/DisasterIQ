"""Explainable risk scoring engine.

Score (0-100) = 100 * Σ(w_i * f_i) * confidence_factor

    people exposure      0.30   min(people_estimate / 25, 1)
    damage severity      0.24   severe 1.0 | moderate .70 | minor .40 | none .08 | uncertain .35
    flood exposure       0.20   flood coverage of the cluster (0-1)
    access deficit       0.14   1 - accessibility (1 = fully reachable)
    facility isolation   0.07   distance to nearest usable hospital / 8 km, capped
    infrastructure loss  0.05   share of blocked roads in the cluster
    confidence factor      -    source confidence scaled 0.55-1.0 (never 0: absence of
                               evidence is not evidence of safety)

Priority bands: >=70 critical, >=50 high, >=30 medium, >=15 low, else monitor.
Evidence with confidence below 0.45 is re-labelled "uncertain" rather than scored
up, so weak inputs cannot present as certainty.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional

WEIGHTS = {
    "people_exposure": 0.30,
    "damage_severity": 0.24,
    "flood_exposure": 0.20,
    "access_deficit": 0.14,
    "facility_isolation": 0.07,
    "infrastructure_loss": 0.05,
}

SEVERITY_SCORES = {
    "severe_suspected_damage": 1.0,
    "moderate_suspected_damage": 0.70,
    "minor_suspected_damage": 0.40,
    "uncertain_needs_verification": 0.35,
    "no_visible_damage": 0.08,
}

PRIORITY_BANDS = [
    (70.0, "critical"),
    (50.0, "high"),
    (30.0, "medium"),
    (15.0, "low"),
    (0.0, "monitor"),
]


@dataclass
class RiskInputs:
    people_estimate: int
    severity_class: str
    flood_coverage: float
    accessibility: float  # 0 = unreachable, 1 = fully reachable
    hospital_distance_km: float
    blocked_road_share: float
    confidence: float
    fresh_hours: Optional[float] = None
    label: str = ""
    evidence_refs: List[dict] = field(default_factory=list)


def score_location(inp: RiskInputs) -> dict:
    # 20 visible people in one cluster is treated as saturated exposure for
    # prioritisation purposes; detection counts are lower bounds, not censuses.
    people_factor = min(inp.people_estimate / 20.0, 1.0)
    severity_factor = SEVERITY_SCORES.get(inp.severity_class, 0.35)
    flood_factor = max(0.0, min(1.0, inp.flood_coverage))
    access_deficit = max(0.0, min(1.0, 1.0 - inp.accessibility))
    isolation = min(inp.hospital_distance_km / 8.0, 1.0)
    infra = max(0.0, min(1.0, inp.blocked_road_share))

    factors = {
        "people_exposure": people_factor,
        "damage_severity": severity_factor,
        "flood_exposure": flood_factor,
        "access_deficit": access_deficit,
        "facility_isolation": isolation,
        "infrastructure_loss": infra,
    }
    raw = sum(WEIGHTS[k] * v for k, v in factors.items())
    conf = max(0.2, min(1.0, inp.confidence))
    confidence_factor = 0.55 + 0.45 * conf

    freshness_penalty = 1.0
    if inp.fresh_hours is not None and inp.fresh_hours > 24:
        freshness_penalty = max(0.7, 1.0 - (inp.fresh_hours - 24) / 240.0)

    score = round(min(100.0, 100.0 * raw * confidence_factor * freshness_penalty), 1)
    priority = next(band for threshold, band in PRIORITY_BANDS if score >= threshold)
    if conf < 0.45:
        priority = "uncertain"

    contributions = [
        {
            "factor": key,
            "weight": WEIGHTS[key],
            "normalised_value": round(value, 3),
            "weighted_points": round(WEIGHTS[key] * value * 100 * confidence_factor * freshness_penalty, 2),
            "reason": _FACTOR_TEXT[key](value),
        }
        for key, value in sorted(factors.items(), key=lambda kv: -WEIGHTS[kv[0]] * kv[1])
    ]

    return {
        "score": score,
        "priority": priority,
        "factors": {
            "contributions": contributions,
            "weights": WEIGHTS,
            "confidence_factor": round(confidence_factor, 3),
            "freshness_penalty": round(freshness_penalty, 3),
            "raw_weighted_score": round(raw * 100, 2),
        },
        "explanation": explain(inp, priority, score, factors),
        "evidence_refs": inp.evidence_refs,
        "uncertainty": (
            f"Confidence {conf:.2f}. "
            + ("Weak or mixed evidence: treat classification as provisional." if conf < 0.45 else "")
            + " People counts are imagery-derived lower bounds, not confirmed population figures."
        ),
    }


_FACTOR_TEXT = {
    "people_exposure": lambda v: (
        "high estimated affected population" if v > 0.6
        else "moderate estimated affected population" if v > 0.25
        else "low estimated affected population"
    ),
    "damage_severity": lambda v: (
        "severe suspected structural damage" if v > 0.85
        else "moderate suspected structural damage" if v > 0.6
        else "minor suspected structural damage" if v > 0.3
        else "little visible structural damage"
    ),
    "flood_exposure": lambda v: (
        "extensive flood exposure" if v > 0.6
        else "partial flood exposure" if v > 0.25
        else "limited flood exposure"
    ),
    "access_deficit": lambda v: (
        "road access is severely constrained" if v > 0.7
        else "road access is partly constrained" if v > 0.35
        else "road access is largely intact"
    ),
    "facility_isolation": lambda v: (
        "the nearest hospital is far from this location" if v > 0.6
        else "the nearest hospital is moderately distant" if v > 0.25
        else "a hospital is relatively close"
    ),
    "infrastructure_loss": lambda v: (
        "multiple road segments in this area are blocked" if v > 0.5
        else "some road segments are affected" if v > 0.15
        else "no significant road blockage recorded"
    ),
}


def explain(inp: RiskInputs, priority: str, score: float, factors: Dict[str, float]) -> str:
    ordered = sorted(factors.items(), key=lambda kv: -WEIGHTS[kv[0]] * kv[1])[:3]
    reasons = [_FACTOR_TEXT[k](v) for k, v in ordered if WEIGHTS[k] * v > 0.02]
    if not reasons:
        reasons = ["no strong risk indicators in the validated evidence"]
    label = inp.label or "this location"
    lead = {
        "critical": "critically prioritised",
        "high": "high priority",
        "medium": "medium priority",
        "low": "low priority",
        "monitor": "monitored",
        "uncertain": "flagged as uncertain",
    }[priority]
    return (
        f"{label} is {lead} (score {score}/100) because " + ", ".join(reasons) + ". "
        f"Accessibility scored {inp.accessibility:.2f} on the road-network check and the "
        f"nearest hospital is {inp.hospital_distance_km:.1f} km away."
    )

#!/usr/bin/env python3
"""Classify a preregistered pilot from independently verified numeric summaries.

This helper does not verify data, run training, establish baseline quality itself,
or certify novelty/publication. Its result is only a decision aid.
"""
import argparse
import json
import math
from pathlib import Path


def _bool(value, name):
    if type(value) is not bool:
        raise ValueError(f"{name} must be boolean")
    return value


def _number(value, name):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError(f"{name} must be finite numeric")
    return float(value)


def _name(value, name):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be nonempty text")
    return value


def classify(record):
    """Evaluate ordered gates; no dev outcome is needed after a blocked prerequisite."""
    if not isinstance(record, dict):
        raise ValueError("record must be an object")
    execution = record.get("execution")
    if execution not in ("failed", "incomplete", "complete"):
        raise ValueError("invalid execution")
    base = {"publication_ready": False}
    if execution != "complete":
        return {**base, "status": "execution_" + execution}
    if not _bool(record.get("protocol_frozen"), "protocol_frozen"):
        return {**base, "status": "protocol_not_frozen"}
    if not _bool(record.get("evidence_verified"), "evidence_verified"):
        return {**base, "status": "evidence_unverified"}

    gates = record.get("competence")
    if not isinstance(gates, list):
        raise ValueError("competence must be a list")
    if not gates:
        _name(record.get("competence_not_applicable_reason"), "competence_not_applicable_reason")
    failed = []
    for i, gate in enumerate(gates):
        if not isinstance(gate, dict):
            raise ValueError("competence gate must be an object")
        name = _name(gate.get("metric"), f"competence[{i}].metric")
        observed = _number(gate.get("observed"), f"{name}.observed")
        floor = _number(gate.get("minimum"), f"{name}.minimum")
        degenerate = _bool(gate.get("degenerate"), f"{name}.degenerate")
        if observed < floor or degenerate:
            failed.append(name)
    if failed:
        return {**base, "status": "noninformative_baseline", "failed_competence": failed}

    primary = record.get("primary")
    if primary is None:
        return {**base, "status": "awaiting_primary"}
    if not isinstance(primary, dict):
        raise ValueError("primary must be an object")
    _name(primary.get("metric"), "primary.metric")
    gain = _number(primary.get("gain"), "primary.gain")
    minimum = _number(primary.get("minimum_gain"), "primary.minimum_gain")
    lower = _number(primary.get("ci_lower"), "primary.ci_lower")
    upper = _number(primary.get("ci_upper"), "primary.ci_upper")
    if minimum <= 0 or lower > upper:
        raise ValueError("positive minimum gain and ordered interval required")
    guards = primary.get("guardrails")
    if not isinstance(guards, dict):
        raise ValueError("primary.guardrails must be an object")
    failed_guards = []
    for key, value in guards.items():
        _name(key, "guardrail name")
        if not _bool(value, key):
            failed_guards.append(key)
    failures = []
    if gain < minimum:
        failures.append("minimum_effect")
    if lower <= 0:
        failures.append("interval_includes_no_gain")
    failures.extend("guardrail:" + x for x in failed_guards)
    if failures:
        return {**base, "status": "scientific_rejection", "failed_primary": failures,
                "exploratory_followup_requires_new_protocol": True}
    return {**base, "status": "eligible_for_independent_confirmation",
            "exploratory_followup_requires_new_protocol": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("record", type=Path, help="JSON summary of locked, verified gates")
    args = parser.parse_args()
    print(json.dumps(classify(json.loads(args.record.read_text(encoding="utf-8"))), indent=2))


if __name__ == "__main__":
    main()

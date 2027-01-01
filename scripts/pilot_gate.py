#!/usr/bin/env python3
"""Classify a preregistered pilot from independently verified numeric summaries.

This helper does not verify data, run training, establish baseline quality itself,
or certify novelty/publication. Its result is only a decision aid.
"""
import argparse
import json
import math
from pathlib import Path
from native_generation_probe import assess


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



def classify_balanced_cohort(cohort):
    """Metadata-only gate for an equal-size group design; not source verification."""
    if not isinstance(cohort, dict):
        raise ValueError("cohort must be an object")
    for flag in ("protocol_frozen", "metadata_only", "outcomes_unseen", "evidence_verified"):
        if not _bool(cohort.get(flag), "cohort." + flag):
            return {"status": "cohort_preflight_unverified", "failed_prerequisite": flag}

    def integer(value, name, floor=0):
        if type(value) is not int or value < floor:
            raise ValueError(f"{name} must be an integer >= {floor}")
        return value

    if cohort.get("balance") != "equal":
        raise ValueError("this gate supports only an explicitly predeclared equal design")
    counts = cohort.get("eligible_counts")
    if not isinstance(counts, dict) or not counts:
        raise ValueError("cohort.eligible_counts must be a nonempty object")
    for name, count in counts.items():
        _name(name, "cohort group")
        integer(count, f"cohort.eligible_counts.{name}")
    min_per = integer(cohort.get("minimum_per_group"), "minimum_per_group", 1)
    max_per = integer(cohort.get("maximum_per_group"), "maximum_per_group", 1)
    if min_per > max_per:
        raise ValueError("minimum_per_group cannot exceed maximum_per_group")
    min_groups = integer(cohort.get("minimum_groups"), "minimum_groups", 1)
    min_total = integer(cohort.get("minimum_total"), "minimum_total", 1)
    min_units = integer(cohort.get("minimum_independent_units"), "minimum_independent_units", 1)
    capped = {name: min(count, max_per) for name, count in counts.items()}
    qualified = {name: count for name, count in capped.items() if count >= min_per}
    per_group = min(qualified.values()) if qualified else 0
    balanced_total = per_group * len(qualified)
    details = {"qualified_groups": sorted(qualified), "capped_counts": capped,
               "balanced_per_group": per_group, "balanced_total": balanced_total}
    failed = []
    if len(qualified) < min_groups:
        failed.append("minimum_groups")
    if balanced_total < min_total:
        failed.append("minimum_total")
    if failed:
        return {**details, "status": "data_ineligible", "failed_cohort": failed}
    # Distinct subjects/recordings/sites must be counted after the actual fixed
    # metadata selection; raw group counts cannot establish independence.
    units = cohort.get("selected_independent_units")
    if units is None:
        return {**details, "status": "cohort_preflight_incomplete",
                "missing": "selected_independent_units"}
    units = integer(units, "selected_independent_units")
    if units > balanced_total:
        raise ValueError("selected_independent_units cannot exceed balanced_total")
    details["selected_independent_units"] = units
    if units < min_units:
        return {**details, "status": "data_ineligible",
                "failed_cohort": ["minimum_independent_units"]}
    return {**details, "status": "cohort_eligible"}


def classify(record):
    """Evaluate ordered gates; no dev outcome is needed after a blocked prerequisite."""
    if not isinstance(record, dict):
        raise ValueError("record must be an object")
    execution = record.get("execution")
    if execution not in ("failed", "incomplete", "complete"):
        raise ValueError("invalid execution")
    base = {"publication_ready": False}
    # A verified metadata-only exclusion precedes training eligibility; distinguish
    # data ineligibility from a failed training run or a negative scientific result.
    if "cohort" in record:
        cohort = classify_balanced_cohort(record["cohort"])
        if cohort["status"] != "cohort_eligible":
            return {**base, "status": cohort["status"], "cohort": cohort}
    if execution != "complete":
        return {**base, "status": "execution_" + execution}
    if not _bool(record.get("protocol_frozen"), "protocol_frozen"):
        return {**base, "status": "protocol_not_frozen"}
    if not _bool(record.get("evidence_verified"), "evidence_verified"):
        return {**base, "status": "evidence_unverified"}

    # The flag is mandatory for new matched native-generation protocols; legacy
    # records without the flag retain their original behavior.
    required = _bool(record.get("native_generation_full_training", False),
                     "native_generation_full_training")
    if required or "native_generation_probe" in record:
        probe = assess(record.get("native_generation_probe"))
        if probe["status"] != "native_probe_allows_full_training":
            return {**base, "status": probe["status"], "native_generation_probe": probe}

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

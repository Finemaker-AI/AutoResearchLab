"""Validate independently verified train-internal native-generation smoke summaries.

Receipt hashes bind evidence; this helper does not execute models, verify external
files, or certify independently declared timing/source evidence.
"""
import hashlib
import json
import math
import re


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                     ensure_ascii=True, allow_nan=False).encode()).hexdigest()


def _sha(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def _fraction(value):
    return type(value) in (int, float) and math.isfinite(value) and 0 <= value <= 1


def _ids(value):
    return (isinstance(value, list) and bool(value) and
            all(isinstance(x, str) and x.strip() for x in value) and
            len(value) == len(set(value)))


def assess(probe):
    """Return a pre-full-training decision only; never a scientific pass."""
    def blocked(reason):
        return {"status": "native_probe_unverified", "reason": reason}

    if not isinstance(probe, dict) or probe.get("evidence_verified") is not True:
        return blocked("missing independently verified evidence")
    plan = probe.get("protocol")
    if not isinstance(plan, dict):
        return blocked("missing frozen protocol")
    try:
        protocol_hash = digest(plan)
    except (TypeError, ValueError):
        return blocked("invalid frozen protocol")
    if probe.get("protocol_sha256") != protocol_hash:
        return blocked("protocol hash mismatch")
    if plan.get("source") != "train_internal":
        return blocked("probe must originate in training data")
    if any(not _sha(plan.get(key)) for key in
           ("prompt_sha256", "decoder_sha256", "scorer_sha256")):
        return blocked("missing prompt, decoder or scorer identity")
    for key in ("probe_ids", "probe_groups", "gradient_ids", "gradient_groups"):
        if not _ids(plan.get(key)):
            return blocked("missing or duplicate identity: " + key)
    if (set(plan["probe_ids"]) & set(plan["gradient_ids"]) or
            set(plan["probe_groups"]) & set(plan["gradient_groups"])):
        return blocked("gradient/probe overlap")
    steps = plan.get("updates")
    minimum_units = plan.get("minimum_independent_units")
    if (type(steps) is not int or steps <= 0 or type(minimum_units) is not int or
            minimum_units < 1 or not minimum_units <= len(plan["probe_groups"]) <= len(plan["probe_ids"])):
        return blocked("invalid fixed pilot or independent-unit count")
    if not _ids(plan.get("arms")):
        return blocked("missing required comparator arms")
    limits = plan.get("formats")
    if not isinstance(limits, dict) or not limits:
        return blocked("missing native output contract")
    for fmt, limit in limits.items():
        if (not isinstance(fmt, str) or not fmt.strip() or not isinstance(limit, dict)
                or any(not _fraction(limit.get(key)) for key in
                       ("minimum", "maximum_drop", "minimum_valid"))):
            return blocked("invalid frozen format thresholds")
    if (probe.get("official_cal_before_pass") is not False or
            probe.get("official_dev_before_pass") is not False):
        return blocked("official calibration or holdout opened early or unknown")
    timing = [probe.get(key) for key in
              ("frozen_at", "base_at", "first_update_at", "post_at")]
    if any(type(x) is not int or x < 0 for x in timing) or not timing[0] < timing[1] < timing[2] < timing[3]:
        return blocked("missing or invalid frozen/base/update/post sequence")
    full_at = probe.get("full_training_started_at")
    if full_at is not None and (type(full_at) is not int or full_at <= timing[3]):
        return blocked("full training started before smoke passed")

    def read(rows, required, phase):
        if not isinstance(rows, list):
            return None
        values = {}
        for row in rows:
            if not isinstance(row, dict):
                return None
            arm, fmt = row.get("arm"), row.get("format")
            if not isinstance(arm, str) or not isinstance(fmt, str):
                return None
            key = (arm, fmt)
            if (key not in required or key in values
                    or row.get("protocol_sha256") != protocol_hash
                    or row.get("probe_ids_sha256") != digest(plan["probe_ids"])
                    or row.get("phase") != phase
                    or type(row.get("updates")) is not int
                    or row["updates"] != (0 if phase == "base" else steps)
                    or row.get("generation_mode") != "free_autoregressive"
                    or type(row.get("row_count")) is not int
                    or row["row_count"] != len(plan["probe_ids"])
                    or not _sha(row.get("prediction_sha256"))
                    or not _sha(row.get("checkpoint_sha256"))
                    or not _fraction(row.get("accuracy"))
                    or not _fraction(row.get("valid_fraction"))
                    or type(row.get("degenerate")) is not bool):
                return None
            values[key] = row
        return values if set(values) == required else None

    base = read(probe.get("base"), {("base", f) for f in limits}, "base")
    post = read(probe.get("post"), {(a, f) for a in plan["arms"] for f in limits}, "post")
    if base is None or post is None:
        return blocked("missing, changed, non-native or incomplete prediction receipts")
    failures = []
    for (arm, fmt), row in post.items():
        baseline, limit = base[("base", fmt)], limits[fmt]
        for label, value in (("base", baseline), (arm, row)):
            if value["accuracy"] < limit["minimum"] or value["valid_fraction"] < limit["minimum_valid"] or value["degenerate"]:
                failures.append(f"{label}:{fmt}:competence")
        if baseline["accuracy"] - row["accuracy"] > limit["maximum_drop"] + 1e-12:
            failures.append(f"{arm}:{fmt}:retention")
    if failures:
        return {"status": "native_probe_noninformative", "failed": sorted(set(failures))}
    return {"status": "native_probe_allows_full_training"}

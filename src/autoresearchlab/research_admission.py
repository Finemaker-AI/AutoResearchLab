"""Explicit research-job admission; this is not a GPU dispatcher.

Unversioned Queue specs remain a legacy contract. New research launchers must use
ResearchQueue (including the claim side). A valid probe is one prerequisite only.
"""
from .native_generation_probe import assess, digest

FULL = "native_generation_full_training"
KINDS = {FULL, "native_generation_probe", "metadata_preflight",
         "non_native_training", "calibration", "evaluation", "other_research"}
PROBE_KEYS = ("native_generation_probe", "native_generation_probe_sha256",
              "native_generation_protocol_sha256", "native_generation_arm")


def validate_research_admission(spec, *, required=False):
    """Reject missing or inconsistent schema/receipt before issuing a lease."""
    if not isinstance(spec, dict):
        raise ValueError("research spec must be a JSON object")
    marked = ("research_job_schema" in spec or FULL in spec
              or spec.get("workload") in (FULL, "native_generation_probe")
              or any(key in spec for key in PROBE_KEYS))
    if not required and not marked:
        return  # unmarked legacy contract only
    if type(spec.get("research_job_schema")) is not int or spec["research_job_schema"] != 1:
        raise ValueError("research_job_schema must be 1")
    workload = spec.get("workload")
    if not isinstance(workload, str) or workload not in KINDS:
        raise ValueError("explicit recognized research workload required")
    flag = spec.get(FULL)
    if type(flag) is not bool or flag != (workload == FULL):
        raise ValueError("explicit native_generation_full_training flag must match workload")
    if not flag:
        if any(key in spec for key in PROBE_KEYS):
            raise ValueError("native full-training receipt belongs only to full workload")
        return
    probe = spec.get("native_generation_probe")
    result = assess(probe)
    if result["status"] != "native_probe_allows_full_training":
        raise ValueError("native generation admission blocked: " + result["status"])
    if spec.get("native_generation_probe_sha256") != digest(probe):
        raise ValueError("native generation probe receipt digest mismatch")
    if spec.get("native_generation_protocol_sha256") != probe["protocol_sha256"]:
        raise ValueError("native generation frozen protocol binding mismatch")
    if spec.get("native_generation_arm") not in probe["protocol"]["arms"]:
        raise ValueError("native generation arm missing or not predeclared")

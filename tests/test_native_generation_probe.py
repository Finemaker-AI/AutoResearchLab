import sys
from pathlib import Path
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from native_generation_probe import assess, digest
from pilot_gate import classify


def fixture():
    plan = {"source": "train_internal", "updates": 8, "minimum_independent_units": 2,
            "probe_ids": ["a", "b"], "probe_groups": ["A", "B"],
            "gradient_ids": ["c"], "gradient_groups": ["C"],
            "prompt_sha256": "a"*64, "decoder_sha256": "b"*64, "scorer_sha256": "c"*64,
            "arms": ["control", "method"],
            "formats": {"short_answer": {"minimum": .65, "maximum_drop": .05,
                                         "minimum_valid": .95}}}
    h = digest(plan)
    def row(arm, phase):
        return {"arm": arm, "format": "short_answer", "phase": phase,
                "updates": 0 if phase == "base" else 8, "protocol_sha256": h,
                "probe_ids_sha256": digest(plan["probe_ids"]), "row_count": 2,
                "generation_mode": "free_autoregressive", "prediction_sha256": "d"*64,
                "checkpoint_sha256": "e"*64, "accuracy": .8, "valid_fraction": 1.,
                "degenerate": False}
    return {"protocol": plan, "protocol_sha256": h, "evidence_verified": True,
            "frozen_at": 1, "base_at": 2, "first_update_at": 3, "post_at": 4,
            "official_cal_before_pass": False, "official_dev_before_pass": False,
            "base": [row("base", "base")],
            "post": [row(a, "post") for a in plan["arms"]]}


def record(probe):
    return {"execution": "complete", "protocol_frozen": True, "evidence_verified": True,
            "native_generation_full_training": True, "native_generation_probe": probe,
            "competence": [], "competence_not_applicable_reason": "toy",
            "primary": {"metric": "gain", "gain": 0., "minimum_gain": .1,
                        "ci_lower": -.1, "ci_upper": .1, "guardrails": {}}}


def test_pass_is_not_scientific_pass():
    p = fixture()
    assert assess(p)["status"] == "native_probe_allows_full_training"
    assert classify(record(p))["status"] == "scientific_rejection"
    r = record(p)
    del r["primary"]
    assert classify(r)["status"] == "awaiting_primary"


def test_required_missing_probe_blocks():
    r = record(None)
    assert classify(r)["status"] == "native_probe_unverified"
    del r["native_generation_probe"]
    assert classify(r)["status"] == "native_probe_unverified"


@pytest.mark.parametrize("mutation", [
    lambda p: p.update(official_cal_before_pass=True),
    lambda p: p.update(official_dev_before_pass=True),
    lambda p: p.update(full_training_started_at=4),
    lambda p: p.update(frozen_at=3),
    lambda p: p["protocol"]["formats"]["short_answer"].update(minimum=.1),
    lambda p: p["protocol"]["probe_ids"].append("x"),
    lambda p: p["post"].pop(),
    lambda p: p["post"][0].update(generation_mode="teacher_forcing"),
    lambda p: p["post"][0].update(generation_mode="candidate_ranking"),
    lambda p: p["post"][0].update(prediction_sha256=""),
    lambda p: p["post"][0].update(updates=7),
    lambda p: p["post"][0].update(row_count=1),
    lambda p: p["post"][0].update(probe_ids_sha256="f"*64),
    lambda p: p["post"][0].update(protocol_sha256="f"*64),
])
def test_missing_early_changed_or_non_native_evidence_blocks(mutation):
    p = fixture()
    mutation(p)
    assert assess(p)["status"] == "native_probe_unverified"


def test_overlap_blocks_even_with_consistent_new_hash():
    p = fixture()
    p["protocol"]["gradient_groups"] = ["A"]
    p["protocol_sha256"] = digest(p["protocol"])
    assert assess(p)["reason"] == "gradient/probe overlap"


@pytest.mark.parametrize("change", [{"accuracy": .03}, {"accuracy": .74},
                                    {"valid_fraction": .9}, {"degenerate": True}])
def test_native_collapse_or_retention_failure_blocks_even_with_high_mc(change):
    p = fixture()
    p["post"][0].update(change, extra_mc_accuracy=.99)
    assert classify(record(p))["status"] == "native_probe_noninformative"

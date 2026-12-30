import sys
from pathlib import Path
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from pilot_gate import classify


def valid():
    return {
        "execution": "complete", "protocol_frozen": True, "evidence_verified": True,
        "competence": [{"metric": "baseline_accuracy", "observed": 0.7,
                        "minimum": 0.5, "degenerate": False}],
        "primary": {"metric": "relative_gain", "gain": 0.08, "minimum_gain": 0.05,
                    "ci_lower": 0.01, "ci_upper": 0.14,
                    "guardrails": {"same_budget": True, "no_accuracy_loss": True}},
    }


@pytest.mark.parametrize("state", ["failed", "incomplete"])
def test_execution_failure_not_scientific_result(state):
    assert classify({"execution": state})["status"] == "execution_" + state


def test_completed_queue_has_no_automatic_scientific_success():
    rec = valid()
    rec["evidence_verified"] = False
    assert classify(rec)["status"] == "evidence_unverified"
    rec["evidence_verified"] = True
    rec["protocol_frozen"] = False
    assert classify(rec)["status"] == "protocol_not_frozen"


@pytest.mark.parametrize("observed,degenerate", [(0.2, False), (0.8, True)])
def test_incompetent_baseline_does_not_read_primary(observed, degenerate):
    rec = valid()
    rec["competence"][0].update(observed=observed, degenerate=degenerate)
    del rec["primary"]
    result = classify(rec)
    assert result["status"] == "noninformative_baseline"
    assert not result["publication_ready"]


def test_primary_required_after_competence():
    rec = valid()
    del rec["primary"]
    assert classify(rec)["status"] == "awaiting_primary"


@pytest.mark.parametrize("changes", [
    {"gain": 0.03, "ci_lower": 0.01},
    {"ci_lower": 0.0},
    {"guardrails": {"same_budget": False}},
])
def test_primary_failure_never_rescued_by_exploratory_result(changes):
    rec = valid()
    rec["primary"].update(changes)
    rec["exploratory"] = {"secondary": 0.99}
    result = classify(rec)
    assert result["status"] == "scientific_rejection"
    assert result["exploratory_followup_requires_new_protocol"]
    assert not result["publication_ready"]


def test_pilot_pass_only_eligible_for_confirmation():
    result = classify(valid())
    assert result["status"] == "eligible_for_independent_confirmation"
    assert not result["publication_ready"]


def test_competence_not_applicable_must_be_explicit():
    rec = valid()
    rec["competence"] = []
    with pytest.raises(ValueError):
        classify(rec)
    rec["competence_not_applicable_reason"] = "deterministic exact counter"
    assert classify(rec)["status"] == "eligible_for_independent_confirmation"


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), True, "0.2"])
def test_nonfinite_or_wrong_type_rejected(bad):
    rec = valid()
    rec["primary"]["gain"] = bad
    with pytest.raises(ValueError):
        classify(rec)


def test_wrong_guard_type_rejected():
    rec = valid()
    rec["primary"]["guardrails"]["same_budget"] = "false"
    with pytest.raises(ValueError):
        classify(rec)


def test_reversed_interval_rejected():
    rec = valid()
    rec["primary"].update(ci_lower=0.20, ci_upper=0.10)
    with pytest.raises(ValueError):
        classify(rec)

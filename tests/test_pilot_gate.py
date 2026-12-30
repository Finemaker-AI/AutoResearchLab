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


def cohort():
    return {
        "protocol_frozen": True, "metadata_only": True, "outcomes_unseen": True,
        "evidence_verified": True, "balance": "equal",
        "eligible_counts": {"a": 40, "b": 30, "c": 23, "d": 4},
        "minimum_per_group": 15, "maximum_per_group": 30,
        "minimum_groups": 3, "minimum_total": 70, "minimum_independent_units": 40,
    }


def test_balanced_cohort_counts_after_equalization_not_raw_total():
    rec = {"execution": "incomplete", "cohort": cohort()}
    result = classify(rec)
    assert result["status"] == "data_ineligible"
    assert result["cohort"]["balanced_total"] == 69
    assert result["cohort"]["qualified_groups"] == ["a", "b", "c"]
    assert result["cohort"]["failed_cohort"] == ["minimum_total"]
    assert not result["publication_ready"]


def test_independence_needs_actual_selected_unit_count():
    rec = valid()
    rec["cohort"] = cohort()
    rec["cohort"]["minimum_total"] = 60
    assert classify(rec)["status"] == "cohort_preflight_incomplete"
    rec["cohort"]["selected_independent_units"] = 39
    assert classify(rec)["status"] == "data_ineligible"
    rec["cohort"]["selected_independent_units"] = 40
    assert classify(rec)["status"] == "eligible_for_independent_confirmation"


@pytest.mark.parametrize("flag", ["protocol_frozen", "metadata_only", "outcomes_unseen", "evidence_verified"])
def test_cohort_not_reinterpreted_after_outcomes_or_unverified(flag):
    rec = {"execution": "incomplete", "cohort": cohort()}
    rec["cohort"][flag] = False
    assert classify(rec)["status"] == "cohort_preflight_unverified"


@pytest.mark.parametrize("bad", [-1, 0.5, True, "30"])
def test_group_count_validates_integer(bad):
    rec = {"execution": "incomplete", "cohort": cohort()}
    rec["cohort"]["eligible_counts"]["a"] = bad
    with pytest.raises(ValueError):
        classify(rec)


def test_missing_group_floors_block_before_primary():
    rec = valid()
    rec["cohort"] = cohort()
    rec["cohort"]["minimum_groups"] = 4
    assert "minimum_groups" in classify(rec)["cohort"]["failed_cohort"]


def test_impossible_independent_units_rejected():
    rec = valid()
    rec["cohort"] = cohort()
    rec["cohort"].update(minimum_total=60, selected_independent_units=70)
    with pytest.raises(ValueError):
        classify(rec)


def test_eligible_cohort_does_not_override_execution_failure():
    rec = {"execution": "failed", "cohort": cohort()}
    rec["cohort"].update(minimum_total=60, selected_independent_units=45)
    assert classify(rec)["status"] == "execution_failed"

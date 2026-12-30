"""Offline admission tests. UTC instants make DST expectations independent of the host zone."""
from datetime import datetime
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from autoresearchlab.gpu_policy import PolicyDenied, parse_policy, plan_slot


def utc(text):
    return int(datetime.fromisoformat(text + "+00:00").timestamp())


def config(**changes):
    return {
        "simulation_authorized": True,
        "timezone": "UTC",
        "window": {"start": "22:00", "end": "04:00"},
        "partitions": {"sim": {"RTX3090": 24, "A6000": 48}},
        "max_gpus_per_job": 4, "max_concurrent_gpus": 6,
        "max_runtime_seconds": 86400, "save_lead_seconds": 30,
        "budget_gpu_seconds": 8 * 86400,
        **changes,
    }


def slot(at="2024-12-31T22:00:00", *, policy=None, request=None, grant=None, left=10**6, active=0):
    now = utc(at)
    spec = {"allowed_models": ["RTX3090", "A6000"], "min_vram_gb": 24,
            "min_gpus": 1, "max_gpus": 4, "max_runtime_seconds": 86400, **(request or {})}
    allocation = {"model": "RTX3090", "partition": "sim", "count": 2,
                  "expires_at": now + 86400, **(grant or {})}
    return plan_slot(parse_policy(config(**(policy or {}))), spec, allocation, now, left, active)


def test_window_includes_start_and_crosses_year_boundary():
    expected_end = utc("2025-01-01T04:00:00")
    for at in ("2024-12-31T22:00:00", "2025-01-01T00:00:00"):
        result = slot(at)
        assert result == {"start_at": utc(at), "save_at": expected_end - 30, "release_at": expected_end,
                          "count": 2, "partition": "sim", "model": "RTX3090"}
    for at in ("2024-12-31T21:59:59", "2025-01-01T04:00:00"):
        with pytest.raises(PolicyDenied):
            slot(at)


def test_same_day_window_uses_named_zone():
    local = {"timezone": "Asia/Shanghai", "window": {"start": "09:00", "end": "10:00"}}
    assert slot("2025-01-11T01:00:00", policy=local)["release_at"] == utc("2025-01-11T02:00:00")
    with pytest.raises(PolicyDenied):
        slot("2025-01-11T02:00:00", policy=local)


@pytest.mark.parametrize(("at", "end", "hours"), [
    ("2024-03-10T03:00:00", "2024-03-10T08:00:00", 5),  # spring forward inside interval
    ("2024-11-03T02:00:00", "2024-11-03T09:00:00", 7),  # fall back inside interval
])
def test_overnight_budget_uses_actual_elapsed_seconds_across_dst(at, end, hours):
    result = slot(at, policy={"timezone": "America/New_York"})
    assert result["release_at"] == utc(end)
    assert result["release_at"] - result["start_at"] == hours * 3600


@pytest.mark.parametrize(("window", "at"), [
    ({"start": "22:00", "end": "02:30"}, "2024-03-10T04:00:00"),  # missing overnight end
    ({"start": "02:30", "end": "08:00"}, "2024-03-10T08:00:00"),  # missing start
    ({"start": "01:30", "end": "03:00"}, "2024-11-03T05:45:00"),  # before later start
    ({"start": "00:00", "end": "01:30"}, "2024-11-03T06:15:00"),  # after earlier end
])
def test_nonexistent_or_ambiguous_local_boundary_never_expands_hours(window, at):
    with pytest.raises(PolicyDenied):
        slot(at, policy={"window": window, "timezone": "America/New_York"})


def test_repeated_start_uses_second_occurrence():
    policy = {"window": {"start": "01:30", "end": "03:00"}, "timezone": "America/New_York"}
    assert slot("2024-11-03T06:30:00", policy=policy)["release_at"] == utc("2024-11-03T08:00:00")


def test_one_whole_work_unit_fits_before_checkpoint():
    spec = {"min_work_seconds": 5, "workload_sha256": "ab"*32}
    # Thirty seconds to save, five to compute, two GPUs. A 69 GPU-second
    # budget leaves only four whole seconds for work.
    with pytest.raises(PolicyDenied):
        slot(request=spec, left=69)
    admitted = slot(request=spec, left=70)
    assert admitted["save_at"] - admitted["start_at"] == 5


@pytest.mark.parametrize("options", [
    {"policy": {"simulation_authorized": False}},
    {"grant": {"partition": "other"}},
    {"grant": {"model": "unknown"}},
    {"request": {"allowed_models": ["A6000"]}},
    {"request": {"min_vram_gb": 48}},
    {"request": {"min_gpus": 3}},
    {"request": {"max_gpus": 1}},
    {"grant": {"count": 5}, "request": {"max_gpus": 8}},
    {"active": 5},
    {"left": 61},  # floor(61/2) seconds only covers the save lead
    {"policy": {"budget_gpu_seconds": 0}},
    {"request": {"max_runtime_seconds": 30}},
    {"grant": {"expires_at": utc("2024-12-31T21:59:59")}},
    {"grant": {"expires_at": utc("2024-12-31T22:00:30")}},
    {"at": "2025-01-01T03:59:30"},
])
def test_denies_disallowed_or_unusable_full_grant(options):
    with pytest.raises(PolicyDenied):
        slot(**options)


@pytest.mark.parametrize(("options", "seconds"), [
    ({"left": 63}, 31),  # only reserve 2*31=62 GPU seconds
    ({"policy": {"budget_gpu_seconds": 3600}}, 1800),
    ({"request": {"max_runtime_seconds": 121}}, 121),
    ({"policy": {"max_runtime_seconds": 283}}, 283),
    ({"grant": {"expires_at": utc("2024-12-31T22:05:00")}}, 300),
    ({"grant": {"model": "A6000"}, "request": {"min_vram_gb": 48}, "active": 4}, 6 * 3600),
])
def test_whole_gpu_count_and_limiting_seconds(options, seconds):
    result = slot(**options)
    assert result["count"] == 2
    assert result["release_at"] - result["start_at"] == seconds
    assert result["save_at"] == result["release_at"] - 30


@pytest.mark.parametrize("options", [
    {"request": {"workload_sha256": "A"*64}},
    {"request": {"workload_sha256": 0}},
    {"request": {"min_work_seconds": 0}},
    {"request": {"min_work_seconds": True}},
    {"request": {"min_work_seconds": 1.5}},
    {"grant": {"vram_gb": 4096}},
    {"grant": {"count": True}},
    {"request": {"allowed_models": ["A6000", "A6000"]}},
    {"policy": {"simulation_authorized": "yes"}},
    {"policy": {"timezone": "Unknown/Timezone"}},
    {"policy": {"window": {"start": "24:00", "end": "04:00"}}},
    {"policy": {"window": {"start": "00:00", "end": "00:00"}}},
    {"policy": {"extra": "unapproved"}},
    {"policy": {"partitions": {"sim": {"RTX3090": 24.0}}}},
])
def test_malformed_policy_request_or_grant(options):
    with pytest.raises(ValueError) as error:
        slot(**options)
    assert not isinstance(error.value, PolicyDenied)


def test_workload_digest_and_parsed_inventory_snapshot():
    assert slot(request={"workload_sha256": "a0"*32})["count"] == 2
    raw = config()
    policy = parse_policy(raw)
    raw["partitions"]["sim"]["RTX3090"] = 4096
    assert policy.partitions["sim"]["RTX3090"] == 24
    with pytest.raises(TypeError):
        policy.partitions["sim"]["RTX3090"] = 4096

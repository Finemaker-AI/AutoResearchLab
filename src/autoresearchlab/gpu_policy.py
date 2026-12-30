"""Pure admission policy for simulated allocations. Times are Unix seconds."""
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
import re
from types import MappingProxyType
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


class PolicyDenied(ValueError):
    """The simulated grant cannot start under the given policy and ledger snapshot."""


@dataclass(frozen=True)
class Policy:
    simulation_authorized: bool
    timezone: ZoneInfo
    window_start: time
    window_end: time
    partitions: Mapping[str, Mapping[str, int]]
    max_gpus_per_job: int
    max_concurrent_gpus: int
    max_runtime_seconds: int
    save_lead_seconds: int
    budget_gpu_seconds: int


def _keys(obj, expected, name):
    if type(obj) is not dict or obj.keys() != set(expected.split()):
        raise ValueError(f"{name} must contain exactly: {expected}")


def _integer(value, name, minimum=0):
    if type(value) is not int or not minimum <= value < 2**63:
        raise ValueError(f"{name} must be an integer in [{minimum}, 2^63)")
    return value


def _name(value, name):
    if type(value) is not str or not 1 <= len(value) <= 128 or value.strip() != value or not value.isprintable():
        raise ValueError(f"invalid {name}")
    return value


def _wall_time(value):
    if type(value) is not str or not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", value):
        raise ValueError("window times must have the form HH:MM (00:00 to 23:59)")
    return time.fromisoformat(value)


def parse_policy(data: dict) -> Policy:
    _keys(data, "simulation_authorized timezone window partitions max_gpus_per_job max_concurrent_gpus "
                "max_runtime_seconds save_lead_seconds budget_gpu_seconds", "policy")
    if type(data["simulation_authorized"]) is not bool:
        raise ValueError("simulation_authorized must be a boolean")
    try:
        zone = ZoneInfo(_name(data["timezone"], "IANA timezone"))
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError("unknown IANA timezone; check the name and installed time zone data") from exc
    _keys(data["window"], "start end", "window")
    start = _wall_time(data["window"]["start"])
    end = _wall_time(data["window"]["end"])
    if start == end:
        raise ValueError("window start and end must differ")
    models_by_partition = {}
    raw = data["partitions"]
    if type(raw) is not dict or not raw:
        raise ValueError("partitions must be a nonempty mapping")
    for partition, models in raw.items():
        _name(partition, "partition")
        if type(models) is not dict or not models:
            raise ValueError("each partition needs an allowed model and VRAM mapping")
        models_by_partition[partition] = MappingProxyType({
            _name(model, "model"): _integer(vram, "VRAM in GB", 1) for model, vram in models.items()
        })
    per_job = _integer(data["max_gpus_per_job"], "max_gpus_per_job", 1)
    concurrent = _integer(data["max_concurrent_gpus"], "max_concurrent_gpus", 1)
    max_runtime = _integer(data["max_runtime_seconds"], "max_runtime_seconds", 1)
    lead = _integer(data["save_lead_seconds"], "save_lead_seconds", 1)
    if per_job > concurrent or lead >= max_runtime:
        raise ValueError("inconsistent GPU count or runtime/checkpoint limits")
    return Policy(data["simulation_authorized"], zone, start, end, MappingProxyType(models_by_partition),
                  per_job, concurrent, max_runtime, lead, _integer(data["budget_gpu_seconds"], "budget_gpu_seconds"))


def _boundary(day: date, wall_time: time, zone: ZoneInfo, *, start: bool) -> int | None:
    """Skip gaps; ambiguous starts use the later instant and ends the earlier one."""
    wall = datetime.combine(day, wall_time)
    possible = []
    for fold in (0, 1):
        instant = int(wall.replace(tzinfo=zone, fold=fold).timestamp())
        if datetime.fromtimestamp(instant, zone).replace(tzinfo=None) == wall:
            possible.append(instant)
    if not possible:
        return None
    return max(possible) if start else min(possible)


def _window_end(policy, now):
    try:
        today = datetime.fromtimestamp(now, policy.timezone).date()
        overnight = policy.window_end < policy.window_start
        for day in (today, today - timedelta(days=1)):
            start = _boundary(day, policy.window_start, policy.timezone, start=True)
            end = _boundary(day + timedelta(days=overnight), policy.window_end, policy.timezone, start=False)
            if start is not None and end is not None and start <= now < end:
                return end
    except (OSError, OverflowError, ValueError) as exc:
        raise ValueError("timestamp outside supported timezone calendar") from exc
    raise PolicyDenied("outside an authorized time window")


def validate_request(request: dict) -> None:
    """Check the job definition independently of any allocation or time window."""
    request_fields = "allowed_models min_vram_gb min_gpus max_gpus max_runtime_seconds"
    if isinstance(request, dict) and "min_work_seconds" in request:
        request_fields += " min_work_seconds"
    if isinstance(request, dict) and "workload_sha256" in request:
        digest = request["workload_sha256"]
        if type(digest) is not str or re.fullmatch(r"[a-f0-9]{64}", digest) is None:
            raise ValueError("workload_sha256 must contain 64 lowercase hexadecimal characters")
        request_fields += " workload_sha256"
    _keys(request, request_fields, "request")
    models = request["allowed_models"]
    if type(models) is not list or not models:
        raise ValueError("allowed_models must be a nonempty list")
    if len({_name(m, "model") for m in models}) != len(models):
        raise ValueError("allowed_models contains duplicate entries")
    _integer(request["min_vram_gb"], "min_vram_gb")
    min_gpus = _integer(request["min_gpus"], "min_gpus", 1)
    max_gpus = _integer(request["max_gpus"], "max_gpus", 1)
    _integer(request["max_runtime_seconds"], "request.max_runtime_seconds", 1)
    _integer(request.get("min_work_seconds", 1), "min_work_seconds", 1)
    if min_gpus > max_gpus:
        raise ValueError("min_gpus must not exceed max_gpus")


def plan_slot(policy: Policy, request: dict, grant: dict, now: int,
              remaining_gpu_seconds: int, active_gpus: int) -> dict:
    """Admit the complete simulated grant now. The returned interval is [start_at, release_at)."""
    validate_request(request)
    _keys(grant, "model count partition expires_at", "grant")
    model = _name(grant["model"], "grant.model")
    partition = _name(grant["partition"], "grant.partition")
    count = _integer(grant["count"], "grant.count", 1)
    expires = _integer(grant["expires_at"], "expires_at", -(2**63))
    _integer(now, "now", -(2**63))
    _integer(active_gpus, "active_gpus")
    _integer(remaining_gpu_seconds, "remaining_gpu_seconds")
    if not policy.simulation_authorized:
        raise PolicyDenied("simulated allocation is disabled")
    inventory = policy.partitions.get(partition, {})
    if model not in request["allowed_models"] or model not in inventory:
        raise PolicyDenied("partition or GPU model is not permitted")
    if inventory[model] < request["min_vram_gb"]:
        raise PolicyDenied("granted model has insufficient VRAM")
    if not request["min_gpus"] <= count <= min(request["max_gpus"], policy.max_gpus_per_job):
        raise PolicyDenied("actual grant count is outside request or per-job limits")
    if active_gpus + count > policy.max_concurrent_gpus:
        raise PolicyDenied("concurrent GPU limit would be exceeded")
    window_end = _window_end(policy, now)
    gpu_seconds = min(remaining_gpu_seconds, policy.budget_gpu_seconds)
    runtime = min(request["max_runtime_seconds"], policy.max_runtime_seconds, gpu_seconds // count)
    release_at = min(window_end, expires, now + runtime)
    save_at = release_at - policy.save_lead_seconds
    if save_at - now < request.get("min_work_seconds", 1):
        raise PolicyDenied("insufficient authorized time or GPU budget for work and checkpoint")
    return {"model": model, "partition": partition, "count": count,
            "start_at": now, "save_at": save_at, "release_at": release_at}

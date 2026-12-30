"""Replay synthetic GPU grants and inspect a local ledger. No cluster transport."""
import argparse
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from autoresearchlab.gpu_ledger import GpuLedger
from autoresearchlab.gpu_policy import parse_policy
from autoresearchlab.slurm_preview import render_preview


def read_object(path):
    def unique(pairs):
        obj = {}
        for key, value in pairs:
            if key in obj:
                raise ValueError(f"duplicate field: {key}")
            obj[key] = value
        return obj

    obj = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique)
    if type(obj) is not dict:
        raise ValueError("expected a JSON object")
    return obj


def epoch(value):
    # Reject sub-second components before parsing: fromisoformat can truncate them.
    pattern = r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])"
    if type(value) is not str or not re.fullmatch(pattern, value):
        raise ValueError("expected YYYY-MM-DDTHH:MM:SS with Z or a numeric ±HH:MM offset")
    return int(datetime.fromisoformat(value).timestamp())


def workload(job):
    if job.keys() != {"job_id", "total_steps", "step_seconds", "save_seconds", "request"}:
        raise ValueError("invalid offline job fields")
    if not isinstance(job["request"], dict) or {"workload_sha256", "min_work_seconds"} & job["request"].keys():
        raise ValueError("invalid request; minimum work time and workload digest are derived")
    for name in ("total_steps", "step_seconds", "save_seconds"):
        if type(job[name]) is not int or not 1 <= job[name] <= 2**31 - 1:
            raise ValueError(f"{name} must be a positive integer up to 2^31-1")
    protocol = {"schema": "synthetic-progress-v1", "job": job}
    encoded = json.dumps(protocol, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    return {**job["request"], "min_work_seconds": job["step_seconds"], "workload_sha256": hashlib.sha256(encoded).hexdigest()}


def allocation(offer):
    required = {"allocation_id", "at", "expires", "grant"}
    if not required <= offer.keys() <= required | {"preempt_at"}:
        raise ValueError("invalid grant event fields")
    if type(offer["grant"]) is not dict or offer["grant"].keys() != {"model", "partition", "count"}:
        raise ValueError("expected an explicit model, partition and granted card count")
    start = epoch(offer["at"])
    expires = epoch(offer["expires"])
    preempt = epoch(offer["preempt_at"]) if "preempt_at" in offer else None
    if preempt is not None and not start <= preempt <= expires:
        raise ValueError("preemption time lies outside the grant")
    return start, {**offer["grant"], "expires_at": expires}, preempt


def close_simulated_slot(ledger, job, slot, preempt_at, fingerprint):
    # This workload models a progress counter only. It performs no training.
    previous = slot["checkpoint"]
    resumed = 0
    if previous is not None:
        if (previous.keys() != {"step", "workload_sha256"} or previous["workload_sha256"] != fingerprint
                or type(previous["step"]) is not int or not 0 <= previous["step"] < job["total_steps"]):
            raise ValueError("stored checkpoint does not match the active simulation")
        resumed = previous["step"]

    start = slot["start_at"]
    finish_work_at = start + (job["total_steps"] - resumed) * job["step_seconds"]
    save_at = min(finish_work_at, slot["save_at"])
    release = save_at + job["save_seconds"]
    if release > slot["release_at"]:
        raise ValueError("insufficient checkpoint time in the planned allocation")
    end = min(release, preempt_at) if preempt_at is not None else release
    steps_computed = (min(end, save_at) - start) // job["step_seconds"]
    step = resumed + steps_computed
    interrupted = end < release
    if interrupted:
        reason, checkpoint = "preempted", None
    else:
        reason = "completed" if step == job["total_steps"] else "window"
        checkpoint = {"workload_sha256": fingerprint, "step": step}
    receipt = ledger.close(job["job_id"], slot["allocation_id"], end, reason, checkpoint)
    if receipt["ended_at"] != end:
        raise ValueError("this allocation already has a different recorded end time")
    return {"mode": "offline_simulation", "job_id": job["job_id"], "allocation_id": slot["allocation_id"],
            "model": slot["model"], "count": slot["count"], "start_at": start, "resumed_step": resumed,
            "computed_through_step": step, "save_started_at": save_at if end >= save_at else None,
            "latest_save_start": slot["save_at"], "release_deadline": slot["release_at"],
            "settlement": receipt}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--policy", required=True, type=Path, help="Offline authorization and budget JSON")
    parser.add_argument("--db", required=True, type=Path, help="Dedicated local simulation ledger")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, help_text in [("apply", "Replay one synthetic grant and settle its actual simulated usage"),
                            ("preview", "Render Slurm fields for a hypothetical grant without admitting it")]:
        command = commands.add_parser(name, help=help_text)
        command.add_argument("job", type=Path)
        command.add_argument("offer", type=Path)
    queued = commands.add_parser("enqueue", help="Record a waiting job without reserving GPUs")
    queued.add_argument("job", type=Path)
    commands.add_parser("status", help="Inspect simulated allocations, charges and checkpoints")
    args = parser.parse_args()
    data = read_object(args.policy)
    policy = parse_policy(data)
    if args.command == "status":
        if not args.db.is_file():
            parser.error("simulation ledger does not exist")
        view = {"mode": "offline_simulation", **GpuLedger(args.db, data).status()}
    else:
        job = read_object(args.job)
        request = workload(job)
        if job["save_seconds"] > policy.save_lead_seconds:
            raise ValueError("save_seconds exceeds the configured checkpoint lead time")
        if args.command == "enqueue":
            GpuLedger(args.db, data).enqueue(job["job_id"], request)
            print(json.dumps({"mode": "offline_simulation", "event": "accepted", "job_id": job["job_id"]}))
            return
        offer = read_object(args.offer)
        start, grant, preempt = allocation(offer)
        if args.command == "preview":
            # The same admission checks apply even to a preview of a fresh ledger.
            with tempfile.TemporaryDirectory() as tmp:
                source = args.db
                if not source.exists() or (source.is_file() and source.stat().st_size == 0):
                    source = Path(tmp) / "preview.sqlite"
                slot = GpuLedger(source, data).preview(job["job_id"], offer["allocation_id"], request, grant, start)
            slot["min_work_seconds"] = job["step_seconds"]
            print(render_preview(slot, job["job_id"]))
            return
        ledger = GpuLedger(args.db, data)
        slot = ledger.start(job["job_id"], offer["allocation_id"], request, grant, start)
        view = close_simulated_slot(ledger, job, slot, preempt, request["workload_sha256"])
    print(json.dumps(view, indent=2, ensure_ascii=False, allow_nan=False))


if __name__ == "__main__":
    try:
        main()
    except (OSError, KeyError, ValueError, sqlite3.Error, OverflowError) as exc:
        sys.exit(str(exc))

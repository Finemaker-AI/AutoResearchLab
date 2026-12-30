"""Exercise the persistent CPU queue using real CLI processes and real time."""
import argparse
from contextlib import ExitStack
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from autoresearchlab.job_queue import LostLease, Queue

CLI = ROOT / "scripts" / "local_jobs.py"
STEPS = 45


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def timestamp():
    return datetime.now(timezone.utc).isoformat()


def cli(db, *args, expect_success=True):
    proc = subprocess.run([sys.executable, str(CLI), "--db", str(db), *args],
                          capture_output=True, text=True, timeout=20)
    require((proc.returncode == 0) == expect_success,
            f"unexpected CLI exit status {proc.returncode} for {args[0]}")
    return proc


def enqueue(db, job, attempts=3, seed=11, expect_success=True):
    return cli(db, "enqueue", job, "--seed", str(seed), "--steps", str(STEPS),
               "--max-seconds", "30", "--max-attempts", str(attempts),
               expect_success=expect_success)


def start_worker(cleanup, db, owner, *, delay=0.0, wait=0):
    proc = subprocess.Popen(
        [sys.executable, str(CLI), "--db", str(db), "work", "--owner", owner,
         "--lease-seconds", "1", "--wait-seconds", str(wait), "--step-delay", str(delay)],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
    )

    def stop():
        if proc.poll() is None:
            proc.kill()
        proc.wait(timeout=8)
        proc.stdout.close()

    cleanup.callback(stop)
    return proc


def wait_for(read, condition, label, timeout=10):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = read()
        if condition(value):
            return value
        time.sleep(0.02)
    raise TimeoutError(f"timed out waiting for {label}")


def events(row, kind):
    return [event for event in row["events"] if event["kind"] == kind]


def wait_for_partial(queue, job):
    return wait_for(lambda: queue.status(job),
                    lambda row: row["status"] == "running" and
                                2 <= (row["checkpoint"] or {}).get("step", 0) < STEPS - 4,
                    "committed intermediate checkpoint")


def digest(obj):
    encoded = json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(encoded.encode()).hexdigest()


def verify_fencing(queue, lease, checkpoint, result):
    rejected = []
    for func, payload in [(queue.save_checkpoint, checkpoint), (queue.finish, result)]:
        try:
            func(lease, payload)
        except LostLease:
            rejected.append(func.__name__)
        else:
            raise AssertionError("expired attempt was allowed to publish")
    return rejected


def verify(work, report):
    db = work / "jobs.sqlite"
    enqueue(db, "control")
    with ExitStack() as cleanup:
        leader = start_worker(cleanup, db, "continuous")
        require(leader.wait(timeout=20) == 0, "continuous worker failed")
        queue = Queue(db)
        baseline = queue.status("control")
        require(baseline["status"] == "succeeded" and bool(baseline["result"]),
                "uninterrupted baseline did not complete")
        report["continuous_result"] = baseline["result"]

        enqueue(db, "competition")
        enqueue(db, "competition")
        conflict = enqueue(db, "competition", seed=23, expect_success=False)
        workers = {name: start_worker(cleanup, db, name, delay=0.05, wait=5)
                   for name in ("worker-a", "worker-b")}
        partial = wait_for_partial(queue, "competition")
        owner = partial["owner"]
        victim = workers[owner]
        survivor_name, survivor = next((name, p) for name, p in workers.items() if name != owner)
        require(victim.poll() is None and survivor.poll() is None,
                "both competing processes must be alive at signal injection")
        signal_sent_utc = timestamp()
        victim.kill()
        killed = victim.wait(timeout=8)
        require(killed == -signal.SIGKILL if os.name == "posix" else killed != 0,
                "worker did not exit via a forced kill")
        require(survivor.wait(timeout=20) == 0, "surviving worker failed")
        final = json.loads(cli(db, "status", "competition").stdout)
        require(final["status"] == "succeeded", "competition did not succeed")
        claims = events(final, "claimed")
        require([e["owner"] for e in claims] == [owner, survivor_name],
                "unexpected lease ownership sequence")
        require([a["status"] for a in final["attempts"]] == ["expired", "succeeded"],
                "did not observe one expired and one successful attempt")
        require(len(events(final, "succeeded")) == 1 and len(events(final, "expired")) == 1,
                "unexpected expiration/success count")
        first_steps, second_steps = [
            [e["detail"]["step"] for e in events(final, "checkpoint") if e["attempt"] == claim["attempt"]]
            for claim in claims
        ]
        resumed = claims[1]["detail"]["resume_step"]
        survivor_records = [json.loads(line) for line in survivor.stdout]
        require([r["event"] for r in survivor_records] == ["started", "succeeded"]
                and survivor_records[0]["resumed_step"] == resumed,
                "worker start record disagrees with the database checkpoint")
        require(first_steps and second_steps and partial["checkpoint"]["step"] <= resumed < STEPS,
                "missing intermediate training state")
        require(first_steps[-1] == resumed and second_steps[0] == resumed + 1,
                "survivor did not continue from the last committed step")
        require(first_steps + second_steps == list(range(1, STEPS + 1)),
                "training checkpoint sequence contains a gap or replay")
        require(final["result"] == baseline["result"], "resumed model differs from the control")
        report["worker_crash"] = {
            "signal_sent_utc": signal_sent_utc, "attempts": final["attempts"],
            "signal": "SIGKILL" if os.name == "posix" else "TerminateProcess",
            "victim": owner, "survivor": survivor_name, "victim_exit": killed,
            "survivor_exit": survivor.returncode, "attempt_states": ["expired", "succeeded"],
            "checkpoint_before_signal": partial["checkpoint"]["step"],
            "first_attempt_steps": first_steps, "second_attempt_steps": second_steps,
            "claimed_resume_step": resumed, "surviving_worker_started": survivor_records[0],
            "success_events": len(events(final, "succeeded")),
            "resumed_result": final["result"], "exact_dict_match_to_control": True,
            "result_sha256": digest(final["result"]),
        }
        enqueue(db, "competition")
        require(start_worker(cleanup, db, "late-worker").wait(timeout=10) == 0,
                "idle worker should exit successfully")
        after = queue.status("competition")
        require(after["attempts"] == final["attempts"] and after["result"] == final["result"]
                and len(events(after, "succeeded")) == 1, "terminal job was re-executed")
        report["idempotency"] = {"same_spec_duplicate": "accepted", "different_spec_exit": conflict.returncode,
                                 "attempts_after_terminal_reentry": len(after["attempts"]),
                                 "terminal_result_unchanged": True}

        # Reuse the same owner string to exercise attempt fencing independently
        # of owner matching. Both payloads were obtained from the real workers.
        enqueue(db, "fencing", attempts=2)
        old = queue.claim("reused-name", 1)
        require(old is not None and old.job_id == "fencing", "could not claim fencing job")
        # Until the first pair of writes, no worker or status poll reaps this row.
        expiry = queue.status("fencing")["attempts"][-1]["expires_at"]
        time.sleep(max(0, expiry - time.time()) + 0.05)
        expired_writes = verify_fencing(queue, old, partial["checkpoint"], final["result"])
        new = queue.claim("reused-name", 2)
        require(new is not None and new.job_id == old.job_id and new.attempt != old.attempt,
                "could not reclaim with a new attempt")
        replaced_writes = verify_fencing(queue, old, partial["checkpoint"], final["result"])
        live = queue.status("fencing")
        require(live["checkpoint"] is None and live["result"] is None and live["status"] == "running",
                "stale writes affected the current lease")
        queue.fail(new, "acceptance-budget-probe")
        exhausted = queue.status("fencing")
        require(exhausted["status"] == "failed" and queue.claim("late-retry", 1) is None
                and len(exhausted["attempts"]) == 2, "attempt limit failed to stop subsequent work")
        report["stale_lease_and_budget"] = {"same_owner_reacquired": True,
                                             "rejected_before_reap": expired_writes,
                                             "rejected_after_reclaim": replaced_writes,
                                             "attempt_states": [a["status"] for a in exhausted["attempts"]],
                                             "terminal_status": exhausted["status"], "third_claim": None}

        if os.name == "posix":
            enqueue(db, "termination")
            terminand = start_worker(cleanup, db, "term", delay=0.05)
            observed = wait_for_partial(queue, "termination")
            terminand.terminate()
            exit_code = terminand.wait(timeout=8)
            released = queue.status("termination")
            require(exit_code == 0 and released["status"] == "queued"
                    and released["attempts"][-1]["status"] == "released"
                    and not events(released, "expired"), "SIGTERM did not release the lease cooperatively")
            saved = released["checkpoint"]["step"]
            require(observed["checkpoint"]["step"] <= saved < STEPS, "invalid release checkpoint")
            resume = start_worker(cleanup, db, "after-term")
            require(resume.wait(timeout=20) == 0, "worker failed to resume after SIGTERM")
            done = queue.status("termination")
            require(done["status"] == "succeeded" and done["result"] == baseline["result"]
                    and events(done, "claimed")[-1]["detail"]["resume_step"] == saved,
                    "SIGTERM recovery changed the result or lost the checkpoint")
            report["sigterm"] = {"exit_code": exit_code, "status_after_exit": released["status"],
                                 "released_step": saved, "resumed_from_step": saved,
                                 "attempt_states": [a["status"] for a in done["attempts"]],
                                 "exact_dict_match_to_control": True}
        else:
            report["sigterm"] = {"status": "skipped", "reason": "POSIX SIGTERM required"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="new or empty evidence directory")
    out = parser.parse_args().out
    out.mkdir(parents=True, exist_ok=True)
    if any(out.iterdir()):
        parser.error("choose a new or empty directory")
    report = {"started_utc": timestamp(), "status": "failed", "job_spec": {
        "seed": 11, "steps": STEPS, "max_seconds": 30}}
    try:
        with tempfile.TemporaryDirectory(prefix="arl-local-queue-") as tmp:
            verify(Path(tmp), report)
        report["status"] = "passed"
    except Exception as exc:
        report["error"] = f"{type(exc).__name__}: {exc}"
        raise
    finally:
        report["finished_utc"] = timestamp()
        (out / "verification.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()

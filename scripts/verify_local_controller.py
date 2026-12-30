"""Exercise pause, cooperative stop and crash recovery with real local controllers."""
import argparse
from contextlib import closing, contextmanager
import json
import os
from pathlib import Path
import platform
import signal
import sqlite3
import subprocess
import sys
import tempfile

from verify_queue import (CLI, STEPS, Queue, cli, digest, enqueue, events, require,
                          timestamp, wait_for, wait_for_partial)


@contextmanager
def serve(db, owner, report, delay=0.05):
    args = [sys.executable, str(CLI), "--db", str(db), "serve", "--owner", owner,
            "--lease-seconds", "1", "--poll-seconds", "0.1", "--step-delay", str(delay)]
    proc = subprocess.Popen(args, stdout=subprocess.DEVNULL)
    try:
        yield proc
    finally:
        # Only our own child is subject to forced cleanup, including on assertion failure.
        if proc.poll() is None:
            proc.kill()
        report["controller_exits"][owner] = proc.wait(timeout=8)


def overview(db):
    return json.loads(cli(db, "overview").stdout)


def wait_ready(db, proc, owner, state):
    def read():
        require(proc.poll() is None, f"{owner} exited before registration ({proc.returncode})")
        return overview(db)["controllers"] if db.is_file() else []

    wait_for(read, lambda rows: [(r["owner"], r["state"]) for r in rows] == [(owner, state)],
             f"{owner} to become {state}")


def stop(db, proc):
    require(proc.poll() is None, "controller exited before stop was requested")
    cli(db, "stop")
    require(proc.wait(timeout=8) == 0, "cooperative stop returned a failure")
    require(not overview(db)["controllers"], "stopped controller still registered")


def completed(db, proc, job):
    # Both status and overview can reap expired leases. Use a read-only observer
    # until the replacement controller has done the entire recovery on its own.
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, timeout=2)) as observer:
        def read():
            require(proc.poll() is None, f"controller exited before {job} finished")
            return observer.execute("SELECT status FROM jobs WHERE job_id=?", (job,)).fetchone()[0]

        state = wait_for(read, lambda s: s in ("succeeded", "failed"), f"{job} completion", timeout=15)
        require(state == "succeeded", f"{job} failed")
    row = json.loads(cli(db, "status", job).stdout)
    require(len(events(row, "succeeded")) == 1 and row["result"]["step"] == STEPS,
            f"{job} must publish exactly one complete result")
    return row


def recovery(row, control, observed_step, first_status, owners):
    attempts = row["attempts"]
    require([a["owner"] for a in attempts] == owners
            and [a["status"] for a in attempts] == [first_status, "succeeded"],
            "unexpected attempt sequence")
    require(len(events(row, first_status)) == len(events(row, "requeued")) == 1,
            "expected a single interruption and requeue")
    first, second = [[event["detail"]["step"] for event in events(row, "checkpoint")
                      if event["attempt"] == a["attempt"]] for a in attempts]
    resumed = events(row, "claimed")[-1]["detail"]["resume_step"]
    require(first and second and first + second == list(range(1, STEPS + 1))
            and observed_step <= resumed == first[-1] == second[0] - 1,
            "lost, repeated or skipped a committed step")
    require(row["result"] == control, "recovered result differs from continuous training")
    return {"attempts": attempts, "observed_before_interrupt": observed_step,
            "saved_step": first[-1], "claimed_resume_step": resumed, "next_step": second[0],
            "committed_steps": len(first + second), "success_events": len(events(row, "succeeded")),
            "exact_dict_match_to_control": True, "result_sha256": digest(row["result"])}


def verify(db, report):
    with serve(db, "initial", report) as proc:
        wait_ready(db, proc, "initial", "idle")
        queue = Queue(db)
        enqueue(db, "control")
        wait_for_partial(queue, "control")
        cli(db, "pause")
        paused = overview(db)
        require(paused["paused"] and paused["counts"]["running"] == 1,
                "pause did not leave the active job running")
        enqueue(db, "cooperative")
        baseline = completed(db, proc, "control")
        require([a["owner"] for a in baseline["attempts"]] == ["initial"],
                "pause interrupted the control")
        control = baseline["result"]
        report["continuous_result"] = control
        report["continuous_result_sha256"] = digest(control)
        stop(db, proc)

    with serve(db, "restarted", report) as proc:
        wait_ready(db, proc, "restarted", "paused")
        idle = json.loads(cli(db, "work", "--owner", "one-shot").stdout)
        held = overview(db)
        require(held["paused"] and held["counts"]["queued"] == 1 and idle["event"] == "idle"
                and not queue.status("cooperative")["attempts"], "pause did not survive restart")
        report["pause"] = {"at_pause": paused["counts"], "after_restart": held["counts"],
                           "one_shot_event": idle["event"], "held_across_restart": True}
        cli(db, "resume")
        observed = wait_for_partial(queue, "cooperative")["checkpoint"]["step"]
        stop(db, proc)
        released = queue.status("cooperative")
        require(released["status"] == "queued" and released["attempts"][-1]["status"] == "released"
                and released["result"] is None, "stop did not release and requeue unfinished work")

    with serve(db, "continuing", report) as proc:
        done = completed(db, proc, "cooperative")
        info = recovery(done, control, observed, "released", ["restarted", "continuing"])
        require(info["saved_step"] == released["checkpoint"]["step"], "wrong release checkpoint")
        report["cooperative_stop"] = {**info, "status_after_stop": released["status"]}
        enqueue(db, "crash")
        partial = wait_for_partial(queue, "crash")
        require(partial["owner"] == "continuing" and proc.poll() is None, "wrong crash target")
        proc.kill()
        code = proc.wait(timeout=8)
        require(code == -signal.SIGKILL if os.name == "posix" else code != 0,
                "expected a forced controller exit")

    with serve(db, "replacement", report, delay=0) as proc:
        recovered = completed(db, proc, "crash")
        info = recovery(recovered, control, partial["checkpoint"]["step"], "expired",
                        ["continuing", "replacement"])
        require(info["attempts"][1]["started_at"] >= info["attempts"][0]["expires_at"],
                "replacement claimed an unexpired lease")
        report["crash"] = {**info, "forced_exit": code, "observer": "read_only_sqlite"}
        enqueue(db, "follow-up")
        later = completed(db, proc, "follow-up")
        require([a["owner"] for a in later["attempts"]] == ["replacement"] and later["result"] == control,
                "the same controller did not accept a second job")
        stop(db, proc)

    final = overview(db)
    require(not final["paused"] and final["counts"] == dict(queued=0, running=0, succeeded=4, failed=0),
            "unexpected final queue state")
    report["final_counts"] = final["counts"]
    report["control_events"] = [{k: e[k] for k in ("kind", "owner", "at")} for e in final["recent_events"]]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="new or empty evidence directory")
    out = parser.parse_args().out
    out.mkdir(parents=True, exist_ok=True)
    if any(out.iterdir()):
        parser.error("choose a new or empty directory")
    report = {"status": "failed", "started_utc": timestamp(), "platform": platform.system(),
              "python": platform.python_version(), "controller_exits": {},
              "job_spec": {"seed": 11, "steps": STEPS, "max_seconds": 30, "max_attempts": 3}}
    try:
        with tempfile.TemporaryDirectory(prefix="arl-local-controller-") as tmp:
            verify(Path(tmp).resolve() / "jobs.sqlite", report)
        report["status"] = "passed"
    except Exception as exc:
        report["error"] = f"{type(exc).__name__}: {exc}"
        raise
    finally:
        report["finished_utc"] = timestamp()
        (out / "verification.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report["final_counts"], indent=2))


if __name__ == "__main__":
    main()

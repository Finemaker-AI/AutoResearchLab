"""Submit, run or inspect a reviewed CPU job in a local SQLite queue."""
import argparse
import json
import math
from pathlib import Path
import signal
import sqlite3
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from autoresearchlab import cpu_fixture
from autoresearchlab.job_queue import ControllerStopped, LostLease, Queue


def emit(**record):
    print(json.dumps(record, allow_nan=False), flush=True)


class StopRequest:
    """Single-threaded signal flag. A signal handler must never wait for a lock."""

    def __init__(self):
        self.requested = False

    def request(self, signum=None, frame=None):
        self.requested = True

    def wait(self, seconds):
        until = time.monotonic() + seconds
        while not self.requested:
            remaining = until - time.monotonic()
            if remaining <= 0:
                break
            time.sleep(min(remaining, 0.1))


def work(queue, args):
    stopping = StopRequest()
    signal.signal(signal.SIGTERM, stopping.request)
    signal.signal(signal.SIGINT, stopping.request)
    serving = args.action == "serve"
    session = None
    if serving:
        session = queue.start_controller(args.owner, args.lease_seconds)
        interval = min(args.poll_seconds, args.lease_seconds / 3)
    else:
        wait_until = time.monotonic() + args.wait_seconds
    try:
        if serving:
            emit(event="listening", owner=args.owner, controller_id=session)
        while not stopping.requested:
            lease = queue.claim(args.owner, args.lease_seconds, controller_id=session)
            if lease is not None:
                result = run_attempt(queue, args, lease, stopping)
                if not serving:
                    return result
                # A job failure is already recorded with a bounded retry budget.
                # It must not strand later jobs in this queue.
                continue
            if not serving:
                remaining = wait_until - time.monotonic()
                if remaining <= 0:
                    emit(event="idle", owner=args.owner)
                    return 0
                interval = min(remaining, 0.05)
            stopping.wait(interval)
    except ControllerStopped:
        pass
    finally:
        if session is not None:
            queue.end_controller(session)
    emit(event="stopped", owner=args.owner)
    return 0


def run_attempt(queue, args, lease, stopping):
    # Both commands run the same reviewed workload and commit at the same
    # boundaries. A stop never publishes a partial result as successful.
    spec = lease.spec
    started = lease.claimed_monotonic
    renew_interval = args.lease_seconds / 3
    if lease.controller_id is not None:
        renew_interval = min(renew_interval, 0.5)
    renew_at = started + renew_interval
    try:
        cpu_fixture.validate_spec(spec)
        deadline = started + spec["max_seconds"]
        state = lease.checkpoint
        if state is None:
            state = cpu_fixture.initial_state(spec)
        cpu_fixture.validate_state(spec, state)
        emit(event="started", job_id=lease.job_id, attempt=lease.attempt, owner=args.owner,
             resumed_step=state["step"])

        def maintain_lease():
            nonlocal renew_at
            now = time.monotonic()
            if now >= deadline:
                raise TimeoutError("attempt_runtime_exceeded")
            if now >= renew_at:
                if queue.heartbeat(lease, args.lease_seconds, monotonic_deadline=deadline):
                    stopping.request()
                renew_at = now + renew_interval

        final_checkpoint = None
        while state["step"] < spec["steps"] and not stopping.requested:
            maintain_lease()
            if stopping.requested:
                break
            next_state = cpu_fixture.advance(spec, state)
            maintain_lease()
            state = next_state
            if state["step"] == spec["steps"]:
                final_checkpoint = state
                break
            if queue.save_checkpoint(lease, state, monotonic_deadline=deadline):
                stopping.request()
            # Optional pacing permits reproducible process-level fault injection.
            next_step_at = time.monotonic() + args.step_delay
            while not stopping.requested and time.monotonic() < next_step_at:
                maintain_lease()
                wake_at = min(next_step_at, renew_at, deadline)
                stopping.wait(wake_at - time.monotonic())
        if state["step"] < spec["steps"]:
            queue.release(lease, "worker_stop_requested")
            emit(event="released", job_id=lease.job_id, attempt=lease.attempt, step=state["step"])
        else:
            result = cpu_fixture.result(spec, state)
            maintain_lease()
            queue.finish(lease, result, checkpoint=final_checkpoint, monotonic_deadline=deadline)
            emit(event="succeeded", job_id=lease.job_id, attempt=lease.attempt, step=state["step"])
        return 0
    except LostLease:
        raise
    except (ValueError, TypeError, KeyError, ArithmeticError, RuntimeError, TimeoutError) as exc:
        # A failed attempt is retained even if the remaining budget allows another.
        queue.fail(lease, str(exc))
        emit(event="failed_attempt", job_id=lease.job_id, attempt=lease.attempt, reason=str(exc))
        return 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True, type=Path, help="Dedicated local queue database")
    sub = parser.add_subparsers(dest="action", required=True)
    submit = sub.add_parser("enqueue", help="Submit a versioned synthetic CPU training job")
    submit.add_argument("job_id")
    submit.add_argument("--seed", type=int, default=11)
    submit.add_argument("--steps", type=int, default=25)
    submit.add_argument("--max-seconds", type=int, default=30, help="Wall-time budget per attempt")
    submit.add_argument("--max-attempts", type=int, default=3)
    worker = sub.add_parser("work", help="Claim and execute at most one job")
    server = sub.add_parser("serve", help="Continuously process this local CPU queue in the foreground")
    for command in (worker, server):
        command.add_argument("--owner", required=True, help="Diagnostic worker label")
        command.add_argument("--lease-seconds", type=float, default=5)
        command.add_argument("--step-delay", type=float, default=0, help="Optional pacing between checkpoints")
    worker.add_argument("--wait-seconds", type=float, default=0, help="Maximum wait for a claim")
    server.add_argument("--poll-seconds", type=float, default=1, help="Idle poll interval, capped at 1/3 lease")
    sub.add_parser("pause", help="Block new claims across restarts, allowing active attempts to finish")
    sub.add_parser("resume", help="Allow new claims again")
    sub.add_parser("stop", help="Request cooperative stop for all current serve sessions on this queue")
    sub.add_parser("overview", help="Inspect queue counts, live controllers and recent control events")
    inspect = sub.add_parser("status", help="Read the job, attempts, checkpoints, result and audit trail")
    inspect.add_argument("job_id")
    args = parser.parse_args()
    if args.action in ("work", "serve"):
        timing = ("poll_seconds", 0.05, 60) if args.action == "serve" else ("wait_seconds", 0, 86400)
        for field, minimum, maximum in (timing, ("step_delay", 0, 60), ("lease_seconds", 0.1, 3600)):
            value = getattr(args, field)
            if not math.isfinite(value) or not minimum <= value <= maximum:
                parser.error(f"{field} must be between {minimum} and {maximum}")
    if args.action == "enqueue":
        spec = cpu_fixture.make_spec(args.seed, args.steps, args.max_seconds)
        args.db.parent.mkdir(parents=True, exist_ok=True)
    elif args.action != "serve" and not args.db.is_file():
        parser.error("queue database does not exist")
    queue = Queue(args.db)
    if args.action in ("work", "serve"):
        return work(queue, args)
    if args.action == "enqueue":
        queue.enqueue(args.job_id, spec, args.max_attempts)
        emit(event="accepted", job_id=args.job_id)
    elif args.action == "status":
        emit(**queue.status(args.job_id))
    elif args.action == "overview":
        emit(**queue.overview())
    else:
        emit(action=args.action, changed=queue.control(args.action))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except LostLease:
        print("lease expired or replaced; attempt fenced", file=sys.stderr)
        sys.exit(3)
    except (ValueError, KeyError, OSError, sqlite3.Error) as error:
        print(error, file=sys.stderr)
        sys.exit(2)

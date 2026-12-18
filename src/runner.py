"""A single local writer and a bounded pool of concurrent inference requests."""

import asyncio
import fcntl
import hashlib
import json
import math
import random
import sqlite3
import time
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

_COMPLETED = {"ok", "filtered", "truncated"}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    snapshot_json TEXT NOT NULL,
    plan_hash TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS trials (
    trial_id INTEGER PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES runs(run_id),
    model TEXT NOT NULL,
    provider TEXT NOT NULL,
    question_id TEXT NOT NULL,
    ordering TEXT NOT NULL,
    rollout INTEGER NOT NULL,
    prompt TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    UNIQUE(run_id, model, question_id, ordering, rollout)
);
CREATE TABLE IF NOT EXISTS attempts (
    attempt_id INTEGER PRIMARY KEY,
    trial_id INTEGER NOT NULL REFERENCES trials(trial_id),
    started_at TEXT NOT NULL,
    finished_at TEXT,
    latency_ms INTEGER,
    status TEXT NOT NULL,
    response TEXT,
    cost_usd REAL,
    retry_after REAL,
    error TEXT,
    metadata_json TEXT,
    raw_json TEXT
);
CREATE INDEX IF NOT EXISTS attempts_by_trial ON attempts(trial_id);
"""


@dataclass(frozen=True)
class Trial:
    model: str
    provider: str
    question_id: str
    ordering: str
    rollout: int
    prompt: str


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


@contextmanager
def _database(path: Path):
    path = path.resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    # A SQLite transaction cannot stay open during network waits. Keep a
    # separate advisory lock for the lifetime of this writer, released on exit.
    with path.with_name(path.name + ".lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError(f"Another runner is writing {path}") from None
        with closing(sqlite3.connect(path)) as db:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(_SCHEMA)
            yield db


def _prepare(db, run_id, trials, snapshot, resume):
    config = json.dumps(snapshot, sort_keys=True, ensure_ascii=False, allow_nan=False)
    digest = hashlib.sha256()
    for trial in trials:
        digest.update(json.dumps(vars(trial), sort_keys=True).encode())
    plan_hash = digest.hexdigest()
    saved = db.execute(
        "SELECT snapshot_json, plan_hash FROM runs WHERE run_id=?", (run_id,)
    ).fetchone()
    if resume:
        if not saved:
            raise ValueError(f"No run to resume for {run_id!r}")
        if saved != (config, plan_hash):
            raise ValueError("Snapshot or ordered trial plan differs from the saved run")
        return
    if saved:
        raise ValueError(f"Run {run_id!r} already exists. Use --resume or a new run ID.")
    with db:
        db.execute("INSERT INTO runs VALUES (?,?,?,?)", (run_id, _now(), config, plan_hash))
        try:
            db.executemany(
                """INSERT INTO trials
                   (run_id, model, provider, question_id, ordering, rollout, prompt)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    (run_id, t.model, t.provider, t.question_id, t.ordering, t.rollout, t.prompt)
                    for t in trials
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise ValueError("Invalid or duplicate trial in plan") from exc


def _mark_interrupted(db, run_id):
    # Covers both unclean process death on the previous run and cancellation now.
    with db:
        db.execute(
            """UPDATE attempts SET status='interrupted', finished_at=?
               WHERE status='in_flight'
               AND trial_id IN (SELECT trial_id FROM trials WHERE run_id=?)""",
            (_now(), run_id),
        )


async def _attempt(db, trial_id, trial, client, final_try):
    # Persist dispatch before awaiting the API. A crash can leave a request with
    # unknown billing, but can never partially commit its result and completion.
    with db:
        attempt_id = db.execute(
            "INSERT INTO attempts(trial_id, started_at, status) VALUES (?,?,'in_flight')",
            (trial_id, _now()),
        ).lastrowid
    started = time.monotonic()
    result = await client.complete(model=trial.model, provider=trial.provider, prompt=trial.prompt)
    latency = round((time.monotonic() - started) * 1000)
    if result.status in _COMPLETED:
        state = "completed"
    elif result.status == "retryable" and not final_try:
        state = "pending"
    else:
        state = "failed"
    with db:
        db.execute(
            """UPDATE attempts SET finished_at=?, latency_ms=?, status=?, response=?,
               cost_usd=?, retry_after=?, error=?, metadata_json=?, raw_json=?
               WHERE attempt_id=?""",
            (
                _now(),
                latency,
                result.status,
                result.response,
                result.cost_usd,
                result.retry_after,
                result.error,
                json.dumps(result.metadata, ensure_ascii=False),
                json.dumps(result.raw, ensure_ascii=False),
                attempt_id,
            ),
        )
        db.execute("UPDATE trials SET status=? WHERE trial_id=?", (state, trial_id))
    return result, state


async def run_experiment(
    *,
    db_path: Path,
    run_id: str,
    trials: list[Trial],
    snapshot: dict,
    client,
    concurrency: int,
    max_retries: int,
    budget_usd: float,
    model_rpm: int | None = None,
    resume: bool = False,
    progress=None,
    study_budget_usd: float | None = None,
) -> dict:
    """Execute in planned order, stopping new dispatches at the run's spend limit.

    Spend includes all known charges on resume. Already-dispatched requests
    may still incur charges after the stop signal. Explicit resume reopens
    unfinished trials with a fresh retry allowance.
    """
    if not run_id.strip() or not trials:
        raise ValueError("A run ID and at least one trial are required")
    if model_rpm is not None and (type(model_rpm) is not int or model_rpm < 1):
        raise ValueError("model_rpm must be a positive integer")
    if concurrency < 1 or max_retries < 0:
        raise ValueError("Concurrency must be positive and retries nonnegative")
    if not math.isfinite(budget_usd) or budget_usd <= 0:
        raise ValueError("Budget must be finite and positive")
    if study_budget_usd is not None and (
        not math.isfinite(study_budget_usd) or study_budget_usd <= 0
    ):
        raise ValueError("Study budget must be finite and positive")
    budget = Decimal(str(budget_usd))
    study_limit = Decimal(str(study_budget_usd)) if study_budget_usd is not None else None
    with _database(Path(db_path)) as db:
        _prepare(db, run_id, trials, snapshot, resume)
        _mark_interrupted(db, run_id)
        rows = db.execute(
            "SELECT trial_id, status FROM trials WHERE run_id=? ORDER BY trial_id", (run_id,)
        ).fetchall()
        pending = iter(zip(rows, trials, strict=True))
        completed = sum(state == "completed" for _, state in rows)
        failed = sum(state == "failed" for _, state in rows)
        attempts = 0
        spent = Decimal(0)
        previous_runs = Decimal(0)
        for other_run, cost in db.execute(
            "SELECT run_id, cost_usd FROM attempts JOIN trials USING(trial_id)"
        ):
            charge = Decimal(str(cost or 0))
            if other_run == run_id:
                attempts += 1
                spent += charge
            else:
                previous_runs += charge
        stopped = asyncio.Event()
        stop_reason = None

        def summary():
            return {
                "total": len(rows),
                "completed": completed,
                "failed": failed,
                "pending": len(rows) - completed - failed,
                "attempts": attempts,
                "spent_usd": float(spent),
                "study_spent_usd": float(previous_runs + spent),
                "stop_reason": stop_reason,
            }

        def stop(reason):
            nonlocal stop_reason
            if not stopped.is_set():
                stop_reason = reason
                stopped.set()

        def check_budget():
            if completed < len(rows):
                if spent >= budget:
                    stop("budget_reached")
                if study_limit is not None and previous_runs + spent >= study_limit:
                    stop("study_budget_reached")

        # Pace dispatches, including retries. Only record a request once its slot
        # is ready. Budget stops wake every queue before any more calls can start.
        locks = {}
        next_start = {}
        clock = asyncio.get_running_loop().time

        async def slot(model):
            if model_rpm is None:
                return not stopped.is_set()
            async with locks.setdefault(model, asyncio.Lock()):
                while not stopped.is_set():
                    delay = next_start.get(model, 0) - clock()
                    if delay <= 0:
                        next_start[model] = clock() + 60 / model_rpm
                        return True
                    try:
                        await asyncio.wait_for(stopped.wait(), timeout=delay)
                    except asyncio.TimeoutError:
                        pass
                return False

        async def worker():
            nonlocal attempts, spent, completed, failed
            for (trial_id, state), trial in pending:
                if stopped.is_set():
                    return
                if state == "completed":
                    continue
                for turn in range(max_retries + 1):
                    if not await slot(trial.model):
                        return
                    previous = state
                    result, state = await _attempt(db, trial_id, trial, client, turn == max_retries)
                    if model_rpm and result.metadata.get("http_status") == 429:
                        next_start[trial.model] = max(
                            next_start[trial.model], clock() + (result.retry_after or 15)
                        )
                    attempts += 1
                    completed += state == "completed"
                    failed += (state == "failed") - (previous == "failed")
                    if result.cost_usd is not None:
                        spent += Decimal(str(result.cost_usd))
                    elif state == "completed":
                        stop("missing_cost")
                    if state == "failed":
                        stop("retries_exhausted" if result.status == "retryable" else result.status)
                    check_budget()
                    if progress:
                        progress(summary())
                    if state != "pending" or stopped.is_set():
                        break
                    delay = result.retry_after
                    if delay is None:
                        delay = random.uniform(0.5, 1.0) * 2 ** min(turn, 6)
                    try:
                        await asyncio.wait_for(stopped.wait(), timeout=delay)
                    except asyncio.TimeoutError:
                        pass

        check_budget()
        workers = [asyncio.create_task(worker()) for _ in range(min(concurrency, len(rows)))]
        try:
            await asyncio.gather(*workers)
        finally:
            for task in workers:
                task.cancel()
            await asyncio.gather(*workers, return_exceptions=True)
            _mark_interrupted(db, run_id)
        return summary()

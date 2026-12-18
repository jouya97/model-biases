"""All inference is scripted locally."""

import asyncio
import json
import sqlite3
from contextlib import closing

import pytest

from src.client import Attempt
from src.runner import Trial, run_experiment


class Scripted:
    def __init__(self, *results):
        self.results = iter(results)
        self.calls = []

    async def complete(self, **kwargs):
        self.calls.append(kwargs)
        return next(self.results)


def ok():
    return Attempt("ok", response="Octopus", cost_usd=0.1)


@pytest.fixture
def args(tmp_path):
    return {
        "db_path": tmp_path / "data" / "test.db",
        "run_id": "pilot",
        "trials": [Trial("m", "p", "Q05", "open", i, f"request {i}") for i in range(4)],
        "snapshot": {"run": "pilot", "config": {"version": 1}},
        "concurrency": 1,
        "max_retries": 1,
        "budget_usd": 10,
    }


def run(args, client, **overrides):
    return asyncio.run(run_experiment(client=client, **(args | overrides)))


def query(args, sql):
    with closing(sqlite3.connect(args["db_path"])) as db:
        return db.execute(sql).fetchall()


def test_refusals_and_incomplete_answers_are_observations(args):
    client = Scripted(
        Attempt("ok", "I refuse.", 0.1),
        Attempt("filtered", None, 0),
        Attempt("truncated", "Oc", 0.2),
        Attempt("ok", "🐙", 0.1, metadata={"author": "m"}, raw={"id": "abc"}),
    )
    reports = []
    result = run(args, client, progress=reports.append)
    assert result["stop_reason"] is None
    assert result["completed"] == result["attempts"] == 4
    assert result["failed"] == result["pending"] == 0
    assert result["spent_usd"] == result["study_spent_usd"] == 0.4
    assert [s["completed"] for s in reports] == [1, 2, 3, 4]
    assert client.calls[0] == {"model": "m", "provider": "p", "prompt": "request 0"}
    assert json.loads(query(args, "SELECT snapshot_json FROM runs")[0][0]) == args["snapshot"]
    rows = query(
        args,
        """SELECT response, metadata_json, raw_json FROM attempts
                        WHERE started_at <= finished_at AND latency_ms >= 0 ORDER BY attempt_id""",
    )
    assert [row[0] for row in rows] == ["I refuse.", None, "Oc", "🐙"]
    assert json.loads(rows[-1][1]) == {"author": "m"}
    assert json.loads(rows[-1][2]) == {"id": "abc"}
    assert run(args, Scripted(), resume=True) == result


def test_retries_account_for_charges_and_stop_after_cap(args):
    retry = Attempt("retryable", error="timeout", retry_after=0, cost_usd=0.01)
    result = run(args, Scripted(retry, ok(), retry, retry))
    assert result["stop_reason"] == "retries_exhausted"
    assert result["attempts"] == 4
    assert result["spent_usd"] == 0.13
    assert result["failed"] == result["completed"] == 1
    assert query(args, "SELECT status FROM attempts ORDER BY attempt_id") == [
        ("retryable",),
        ("ok",),
        ("retryable",),
        ("retryable",),
    ]
    client = Scripted(ok(), ok(), ok())
    result = run(args, client, resume=True)
    assert result["failed"] == 0
    assert result["completed"] == 4
    assert result["attempts"] == 7
    assert result["spent_usd"] == 0.43
    assert [c["prompt"] for c in client.calls] == ["request 1", "request 2", "request 3"]


@pytest.mark.parametrize("status", ["fatal", "cache_hit"])
def test_non_retryable_infrastructure_failures_pause_dispatch(args, status):
    result = run(args, Scripted(Attempt(status)))
    assert result["stop_reason"] == status
    assert result["failed"] == 1
    assert result["completed"] == 0


def test_unpriced_answer_pauses_without_discarding_observation(args):
    result = run(args, Scripted(Attempt("ok", "Octopus")))
    assert result["stop_reason"] == "missing_cost"
    assert result["completed"] == 1
    assert result["attempts"] == 1


def test_resume_checks_inputs_before_network(args):
    with pytest.raises(ValueError, match="No run"):
        run(args, Scripted(), resume=True)
    with pytest.raises(ValueError, match="duplicate"):
        run(args, Scripted(), trials=args["trials"] * 2)
    run(args, Scripted(Attempt("fatal")))
    with pytest.raises(ValueError, match="already exists"):
        run(args, Scripted())
    for changes in ({"snapshot": {}}, {"trials": args["trials"][::-1]}):
        with pytest.raises(ValueError, match="differs"):
            run(args, Scripted(), resume=True, **changes)


def test_budget_resumes_and_cross_run_limits_include_all_known_costs(args):
    result = run(args, Scripted(ok(), ok(), ok()), budget_usd=0.3)
    assert result["stop_reason"] == "budget_reached"
    assert run(args, Scripted(), resume=True, budget_usd=0.3) == result
    retry = Attempt("retryable", cost_usd=0.1, retry_after=0)
    result = run(args, Scripted(retry), run_id="main", study_budget_usd=0.4)
    assert result["stop_reason"] == "study_budget_reached"
    assert result["completed"] == 0
    assert result["spent_usd"] == 0.1
    assert result["study_spent_usd"] == 0.4
    result = run(args, Scripted(), resume=True, study_budget_usd=0.4)
    assert result["stop_reason"] == "study_budget_reached"
    result = run(args, Scripted(ok()), resume=True, study_budget_usd=0.5)
    assert result["completed"] == 4
    assert result["study_spent_usd"] == 0.5


def test_in_flight_calls_drain_but_no_new_requests_start(args):
    class Concurrent:
        async def complete(self, **kwargs):
            await asyncio.sleep(0)
            return ok()

    result = run(args, Concurrent(), concurrency=2, budget_usd=0.1)
    assert result["stop_reason"] == "budget_reached"
    assert result["completed"] == 2
    assert result["study_spent_usd"] == 0.2


def test_stop_during_backoff_prevents_retry(args):
    class Concurrent:
        async def complete(self, *, prompt, **kwargs):
            if prompt == "request 0":
                return Attempt("retryable", retry_after=600)
            return Attempt("fatal")

    coroutine = run_experiment(**(args | {"concurrency": 2}), client=Concurrent())
    result = asyncio.run(asyncio.wait_for(coroutine, timeout=2))
    assert result["stop_reason"] == "fatal"
    assert result["attempts"] == 2


def test_single_writer_and_cancelled_run_recovery(args):
    async def interrupt():
        waiting = asyncio.Event()

        class Slow:
            async def complete(self, *, prompt, **kwargs):
                if prompt == "request 0":
                    return ok()
                waiting.set()
                await asyncio.Future()

        task = asyncio.create_task(run_experiment(client=Slow(), **args))
        await asyncio.wait_for(waiting.wait(), timeout=2)
        with pytest.raises(RuntimeError, match="Another runner"):
            await run_experiment(client=Slow(), resume=True, **args)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(interrupt())
    assert query(args, "SELECT status FROM attempts ORDER BY attempt_id") == [
        ("ok",),
        ("interrupted",),
    ]
    result = run(args, Scripted(ok(), ok(), ok()), resume=True)
    assert result["completed"] == 4
    assert result["attempts"] == 5


def test_model_slots_are_separate_and_budget_stop_wakes_waiters(args):
    class Timed:
        def __init__(self):
            self.calls = []

        async def complete(self, *, model, **kwargs):
            self.calls.append(model)
            await asyncio.sleep(0)
            return ok()

    client = Timed()
    trials = [Trial(m, "p", "Q05", "open", i, "test") for i, m in enumerate("aabb")]
    coroutine = run_experiment(
        **(
            args
            | {
                "trials": trials,
                "model_rpm": 1,
                "concurrency": 4,
                "client": client,
                "budget_usd": 0.1,
            }
        )
    )
    result = asyncio.run(asyncio.wait_for(coroutine, timeout=2))
    assert client.calls == ["a", "b"]
    assert result["stop_reason"] == "budget_reached"
    assert result["attempts"] == 2


def test_retry_also_takes_a_model_slot(args):
    import time

    client = Scripted(Attempt("retryable", retry_after=0), ok())
    before = time.monotonic()
    result = run(args, client, trials=args["trials"][:1], model_rpm=1200)
    assert result["completed"] == 1
    assert time.monotonic() - before >= 0.05

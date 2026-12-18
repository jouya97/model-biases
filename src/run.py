"""Command-line entry point. Without --execute, no paid calls are possible."""

import argparse
import asyncio
import json
import os
import sqlite3
import sys
import time
from pathlib import Path

import httpx
import yaml
from dotenv import dotenv_values
from rich.console import Console

from .client import OpenRouterClient, build_payload
from .plan import ROOT, plan, source_hash
from .runner import run_experiment

console = Console(markup=False, highlight=False)
DB = ROOT / "data" / "experiment.db"


def get_key(path=ROOT / ".env"):
    names = ("OPEN_ROUTER_API_KEY", "OPENROUTER_API_KEY")
    for source in (os.environ, dotenv_values(path, interpolate=False)):
        for name in names:
            key = (source.get(name) or "").strip()
            if key:
                if not key.isascii() or any(c.isspace() for c in key):
                    raise ValueError("Malformed OpenRouter API key")
                return key
    raise ValueError("Set OPEN_ROUTER_API_KEY or OPENROUTER_API_KEY in .env or the environment")


async def check_routes(key, models, transport=None):
    """Only the fixed key endpoint receives authentication. No inference."""
    async with httpx.AsyncClient(
        base_url="https://openrouter.ai/api/v1/", timeout=20, transport=transport
    ) as http:
        r = await http.get("key", headers={"Authorization": f"Bearer {key}"})
        r.raise_for_status()
        account = r.json()["data"]
        if account.get("limit_remaining") is not None and account["limit_remaining"] <= 0:
            raise ValueError("API key has no remaining spending allowance")
        console.print("API key authenticated. Checking public provider listings.")

        async def check(m):
            r = await http.get(f"models/{m['id']}/endpoints")
            r.raise_for_status()
            routes = r.json()["data"]["endpoints"]
            match = next((e for e in routes if e["tag"] == m["provider"]), None)
            state = "missing" if match is None else match.get("status")
            return state == 0, f"{m['id']}  {m['provider']}  " + (
                "listed" if state == 0 else f"check route ({state})"
            )

        results = await asyncio.gather(*(check(m) for m in models))
        for _, message in results:
            console.print(message)
        if not all(ok for ok, _ in results):
            raise ValueError("Some providers are unavailable. No alternate route was used.")


def parse(argv):
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    phase = p.add_mutually_exclusive_group()
    for name in ("smoke", "pilot", "main"):
        phase.add_argument("--" + name, dest="phase", action="store_const", const=name)
    action = p.add_mutually_exclusive_group()
    action.add_argument("--dry-run", action="store_true", help="Offline preview (default)")
    action.add_argument("--check", action="store_true", help="GET only. Check key and routes")
    action.add_argument(
        "--execute", action="store_true", help="Dispatch billable inference requests"
    )
    p.add_argument("--model", action="append", help="Short name, e.g. kimi (repeatable)")
    p.add_argument("--question", type=str.upper, action="append", help="ID, e.g. Q05 (repeatable)")
    p.add_argument("--run-id", help="Name in SQLite. Defaults to phase plus any filters")
    p.add_argument("--resume", action="store_true", help="Continue the same phase and filters")
    p.add_argument("--budget", type=float, help="Lower the spending threshold in USD for this run")
    p.add_argument("--concurrency", type=int)
    p.add_argument("--db", type=Path, default=DB)
    args = p.parse_args(argv)
    if args.execute and not args.phase:
        p.error("Select --smoke, --pilot or --main explicitly for a paid run")
    if args.resume and not args.execute:
        p.error("Use --resume with --execute")
    if args.concurrency is not None and args.concurrency < 1:
        p.error("--concurrency must be positive")
    args.phase = args.phase or "main"
    args.run_id = args.run_id or "-".join(
        [args.phase, *sorted(set(args.model or [])), *sorted(set(args.question or []))]
    )
    if not args.run_id.strip():
        p.error("Empty run ID")
    return args


class Progress:
    def __init__(self):
        self.start = self.last = time.monotonic()
        self.first_completed = None

    def __call__(self, summary, force=False):
        if self.first_completed is None:
            self.first_completed = summary["completed"]
        now = time.monotonic()
        if not force and now - self.last < 5:
            return
        self.last = now
        speed = (summary["completed"] - self.first_completed) / max(now - self.start, 0.001)
        console.print(
            f"{summary['completed']:,}/{summary['total']:,} completed, "
            f"{summary['failed']} failed, {summary['attempts']:,} attempts, "
            f"${summary['spent_usd']:.5f} run, ${summary['study_spent_usd']:.5f} study, "
            f"{speed:.1f} trials/s"
        )


async def run(args):
    trials, snapshot, settings = plan(args.phase, args.model, args.question)
    cap = settings["phases"][args.phase]["budget_usd"]
    if args.budget is not None and not 0 < args.budget <= cap:
        raise ValueError(f"Choose a run threshold above zero and at most ${cap}")
    budget = args.budget or cap
    limit = settings["study_budget_usd"]
    models = snapshot["models"]
    variants = sum(len(q["prompts"]) for q in snapshot["questions"])
    console.print(
        f"{args.run_id} | {len(models)} models × {variants} prompts × "
        f"{snapshot['rollouts']} rollouts = {len(trials):,} trials\n"
        f"Provider defaults for reasoning and sampling. "
        f"Dispatch thresholds: ${budget:g} run, ${limit:g} database."
    )
    if args.check:
        await check_routes(get_key(), models)
        return 0
    if not args.execute:
        trial = trials[0]
        console.print(
            f"Offline preview of {trial.question_id} ({trial.ordering}). No requests sent."
        )
        print(
            json.dumps(
                build_payload(model=trial.model, provider=trial.provider, prompt=trial.prompt),
                indent=2,
                ensure_ascii=False,
            )
        )
        return 0

    snapshot["source_sha256"] = source_hash()
    snapshot["timeout_seconds"] = settings["timeout_seconds"]
    snapshot["max_retries"] = settings["max_retries"]
    model_rpm = settings["phases"][args.phase].get("model_rpm")
    if model_rpm is not None:
        snapshot["model_rpm"] = model_rpm
        console.print(f"Spreading requests at up to {model_rpm} per minute per model.")
    progress = Progress()
    async with OpenRouterClient(get_key(), timeout=settings["timeout_seconds"]) as client:
        summary = await run_experiment(
            db_path=args.db,
            run_id=args.run_id,
            trials=trials,
            snapshot=snapshot,
            client=client,
            model_rpm=model_rpm,
            concurrency=args.concurrency
            or settings["phases"][args.phase].get("concurrency", settings["concurrency"]),
            max_retries=settings["max_retries"],
            budget_usd=budget,
            study_budget_usd=limit,
            resume=args.resume,
            progress=progress,
        )
    progress(summary, force=True)
    if summary["stop_reason"]:
        console.print(f"Stopped ({summary['stop_reason']}). Review {args.db} before resuming.")
        return 1
    return 0 if summary["completed"] == len(trials) else 1


def main(argv=None):
    try:
        return asyncio.run(run(parse(argv)))
    except KeyboardInterrupt:
        console.print("Interrupted. Resume with the same arguments and --resume.")
        return 130
    except (
        ValueError,
        RuntimeError,
        OSError,
        KeyError,
        sqlite3.Error,
        yaml.YAMLError,
        httpx.HTTPError,
    ) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

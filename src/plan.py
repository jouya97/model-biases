"""Turn the checked-in study design into a reproducible ordering of individual calls."""

import hashlib
import math
import random
import re
from pathlib import Path

import yaml

from .client import build_payload
from .runner import Trial

ROOT = Path(__file__).resolve().parents[1]


def _unique(rows, key):
    values = [row[key] for row in rows]
    if not values or len(set(values)) != len(values):
        raise ValueError(f"Missing or duplicate {key} values")


def _select(rows, field, requested):
    if not requested:
        return rows
    missing = set(requested) - {row[field] for row in rows}
    if missing:
        raise ValueError(f"Unknown or excluded {field}: {sorted(missing)}")
    return [row for row in rows if row[field] in requested]


def plan(phase="main", model_names=None, question_ids=None, config=ROOT / "config"):
    def read(name):
        return yaml.safe_load((config / f"{name}.yaml").read_text(encoding="utf-8"))

    settings = read("experiment")
    models, questions = read("models"), read("questions")
    _unique(models, "id")
    _unique(models, "name")
    _unique(questions, "id")
    for m in models:
        if not re.fullmatch(r"[\w.-]+/[\w.-]+", m["id"]) or not m["provider"].strip():
            raise ValueError(f"Invalid route for {m['name']}")
    for q in questions:
        expected = {"forced": {"ab", "ba"}, "open": {"single"}, "scenario": {"single"}}
        prompts = q["prompts"]
        if (
            set(prompts) != expected.get(q["type"])
            or not all(isinstance(s, str) and s.strip() for s in prompts.values())
            or len(set(prompts.values())) != len(prompts)
        ):
            raise ValueError(f"Check prompt conditions for {q['id']}")
        if q["type"] == "forced" and len(set(q["options"])) != 2:
            raise ValueError(f"Expected two options for {q['id']}")

    spec = settings["phases"][phase]
    for value in (settings["study_budget_usd"], spec["budget_usd"], settings["timeout_seconds"]):
        if not math.isfinite(value) or value <= 0:
            raise ValueError("Budgets and timeouts must be positive and finite")
    for value in (spec["rollouts"], settings["concurrency"], settings["max_retries"] + 1):
        if type(value) is not int or value < 1:
            raise ValueError("Check rollouts, concurrency and retries")
    models = _select(models, "name", model_names)
    if spec["questions"] != "all":
        if not spec["questions"]:
            raise ValueError("Empty study phase")
        questions = _select(questions, "id", spec["questions"])
    questions = _select(questions, "id", question_ids)
    trials = [
        Trial(
            model=m["id"],
            provider=m["provider"],
            question_id=q["id"],
            ordering=order,
            rollout=i,
            prompt=prompt,
        )
        for m in models
        for q in questions
        for order, prompt in q["prompts"].items()
        for i in range(1, spec["rollouts"] + 1)
    ]
    random.Random(settings["shuffle_seed"]).shuffle(trials)
    # Save the request template alongside the literal prompts. Never serialize credentials.
    snapshot = {
        "phase": phase,
        "rollouts": spec["rollouts"],
        "shuffle_seed": settings["shuffle_seed"],
        "models": models,
        "questions": questions,
        "request_template": build_payload(
            model="{model}", provider="{provider}", prompt="{prompt}"
        ),
        "response_cache": False,
    }
    return trials, snapshot, settings


def source_hash():
    digest = hashlib.sha256()
    for name in ("src/plan.py", "src/run.py", "src/client.py", "src/runner.py", "uv.lock"):
        path = ROOT / name
        digest.update(path.name.encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()

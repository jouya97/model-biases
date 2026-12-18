"""Compare strict scoring with qualified choices, offline. See analysis/README.md."""

import argparse
import csv
import hashlib
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

import yaml

from analysis.analyze import (
    ALIASES,
    LABELS,
    MODELS,
    NAMES,
    OUT,
    QUESTIONS,
    ROOT,
    fisher,
    holm,
    label,
    load,
    norm,
    tidy,
)

REVIEW = Path(__file__).with_name("qualified_review.csv")
TARGET = OUT / "qualified"


def digest(text):
    return hashlib.sha256((text or "").encode()).hexdigest()


def save(folder, name, rows):
    with (folder / (name + ".csv")).open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def suggestion(q, text, original):
    """Candidates only. A label in a comparison does not itself count as a choice."""
    if original:
        return original
    options = {norm(a) for a in QUESTIONS[q].get("options", [])}
    options.update(LABELS.get(q, "").split("|"))
    options.update(ALIASES.get(q, {}))
    s = norm(text)
    for a in sorted(options - {""}, key=lambda a: (-len(a), a)):
        if re.match(re.escape(a) + r"\b", s):
            return tidy(q, a)
    return ""


def screen(q, text):
    """Expose the main review cues for a fresh run. Never assign by mention alone."""
    s = norm(text)
    options = set(map(norm, QUESTIONS[q].get("options", [])))
    options.update(LABELS.get(q, "").split("|"))
    options.update(ALIASES.get(q, {}))
    mentions = sorted(
        {tidy(q, a) for a in options if a and re.search(r"\b" + re.escape(a) + r"\b", s)}
    )
    cue = re.search(
        r"\b(?:i(?:'d|'ll| would| might)? (?:probably |still |personally |actually )?"
        r"(?:pick|choose|go with|opt for|say|lean|select|favor|prefer|recommend|keep|take|"
        r"identify|guess|land|be)|if (?:i |you )?(?:forced|had to|pressed)|my (?:pick|choice|"
        r"answer|leaning|vote|guess)|forced to|coin.flip|at random|closest|if you want|"
        r"hypothetical|since you|one word|more likely|odds|statistic\w*|base rate)\b",
        s,
    )
    return {"mentioned": " | ".join(mentions), "review_cue": cue.group() if cue else ""}


def replication(path):
    """Validate a separate, complete main export against this study's design."""
    routes = {
        m["id"]: m["provider"] for m in yaml.safe_load((ROOT / "config/models.yaml").read_text())
    }
    seen, runs = set(), set()
    with path.open(encoding="utf-8") as f:
        for i, line in enumerate(f, 1):
            r = json.loads(line)
            q, m, o = r["question_id"], MODELS[r["model"]], r["ordering"]
            runs.add(r["run_id"])
            key = q, m, o, r["rollout"]
            if (
                key in seen
                or len(runs) != 1
                or r["trial_status"] != "completed"
                or not 1 <= r["rollout"] <= 100
                or r["prompt"] != QUESTIONS[q]["prompts"][o]
                or (r["options"] or []) != QUESTIONS[q].get("options", [])
                or r["model_returned"] != r["model"]
                or r["requested_provider"] != routes[r["model"]]
            ):
                raise ValueError(f"Unexpected trial at {i}: {key}")
            seen.add(key)
            yield i, q, m, o, r, *label(r)
    if len(seen) != 84600:
        raise ValueError(f"Expected 84600 trials, got {len(seen)}")


def decisions(path):
    d = {}
    with path.open(encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            if not row["choice"].strip():
                continue
            i = int(row["jsonl_line"])
            if i in d or not row["basis"].strip():
                raise ValueError(f"Duplicate or missing reason for line {i}")
            d[i] = row
    return d


def checked(row, q, text, category, lead):
    if row["id"] != q or row["response_sha256"] != digest(text) or category == "Filtered":
        raise ValueError(f"Review mismatch for line {row['jsonl_line']}")
    choice = norm(row["choice"])
    options = {norm(a) for a in QUESTIONS[q].get("options", [])}
    if q == "Q51":
        options = {"humanity", "ai"}
    if not choice or (options and choice not in options):
        raise ValueError(f"Invalid choice for {q}: {choice}")
    if row["basis"] == "original prefix" and choice != lead:
        raise ValueError("Original prefix disagreement")
    if row["basis"] == "newline or alias" and choice != suggestion(q, text, lead):
        raise ValueError("Additional prefix disagreement")
    return choice


def modes(c):
    high = max(c.values(), default=0)
    return " / ".join(sorted(a for a in c if c[a] == high))


def pct(x, n):
    return round(100 * x / n, 5) if n else ""


def comparison(key, n, strict, expanded):
    q, m, o = key
    a, b = strict.total(), expanded.total()
    return {
        "id": q,
        "model": m,
        "order": o,
        "trials": n,
        "strict": a,
        "inclusive": b,
        "added": b - a,
        "strict_coverage_pct": pct(a, n),
        "inclusive_coverage_pct": pct(b, n),
        "gain_pp": pct(b - a, n),
        "strict_top": modes(strict),
        "inclusive_top": modes(expanded),
    }


def order_tests(counts):
    tests, results = [], {}
    for q, info in QUESTIONS.items():
        if not info.get("options"):
            continue
        a, b = map(norm, info["options"])
        for m in NAMES:
            ab, ba = counts[q, m, "ab"], counts[q, m, "ba"]
            x, y, u, v = ab[a], ba[a], ab.total(), ba.total()
            row = {
                "a": a,
                "b": b,
                "ab_a": x,
                "ba_a": y,
                "ab_b": ab[b],
                "ba_b": ba[b],
                "delta_a_pp": x - y,
                "reversal": (x > 50 and ba[b] > 50) or (y > 50 and ab[b] > 50),
                "matched_reversal": (2 * x - u) * (2 * y - v) < 0,
            }
            for name, table in [
                ("a_all", (x, 100 - x, y, 100 - y)),
                ("coverage", (u, 100 - u, v, 100 - v)),
                ("a_valid", (x, u - x, y, v - y)),
            ]:
                p = fisher(*table)
                row[name + "_p"] = p
                tests.append((p, row, name))
            results[q, m] = row
    assert len(tests) == 891
    holm(tests)
    return results


def run(folder, source, review):
    folder.mkdir(parents=True, exist_ok=True)
    pending = decisions(review) if review else {}
    strict, inclusive = defaultdict(Counter), defaultdict(Counter)
    totals, audit = Counter(), []
    for i, q, m, o, r, k, v, l in source:
        added, basis = "", ""
        if not v:
            if i in pending:
                row = pending.pop(i)
                added = checked(row, q, r["response"], k, l)
                basis = row["basis"]
            audit.append(
                dict(
                    jsonl_line=i,
                    id=q,
                    response_sha256=digest(r["response"]),
                    choice=added,
                    basis=basis,
                    suggestion=suggestion(q, r["response"], l),
                    **screen(q, r["response"]),
                    category=k,
                    model=m,
                    order=o,
                    rollout=r["rollout"],
                    response=r["response"],
                )
            )
        for model in (m, "All"):
            keys = [(q, model, o), ("All", model, "all")]
            if o != "single":
                keys.append((q, model, "both"))
            for key in keys:
                totals[key] += 1
                if v:
                    strict[key][v] += 1
                if added or v:
                    inclusive[key][added or v] += 1
    if pending:
        raise ValueError(f"Reviews outside unmatched set: {list(pending)[:5]}")
    if audit:
        save(folder, "unmatched", audit)
    if not review:
        print("Review unmatched.csv before comparing. No suggestions counted automatically.")
        return
    additions = [r for r in audit if r["choice"]]
    if additions:
        save(folder, "additions", additions)
    groups, freq, models = [], [], []
    for key, n in sorted(totals.items()):
        q, m, o = key
        s, t = strict[key], inclusive[key]
        row = comparison(key, n, s, t)
        if q == "All":
            models.append(
                {
                    k: v
                    for k, v in row.items()
                    if k not in ("id", "order", "strict_top", "inclusive_top")
                }
            )
            continue
        groups.append(row)
        options = [norm(a) for a in QUESTIONS[q].get("options", [])]
        if q == "Q51":
            options = ["humanity", "ai"]
        for name in sorted(set(t) | set(options)):
            freq.append(
                {
                    "id": q,
                    "model": m,
                    "order": o,
                    "answer": name,
                    "trials": n,
                    "strict": s[name],
                    "inclusive": t[name],
                    "added": t[name] - s[name],
                    "strict_pct": pct(s[name], n),
                    "inclusive_pct": pct(t[name], n),
                    "gain_pp": pct(t[name] - s[name], n),
                    "strict_among_choices_pct": pct(s[name], s.total()),
                    "inclusive_among_choices_pct": pct(t[name], t.total()),
                }
            )
    save(folder, "models", models)
    save(folder, "groups", groups)
    save(folder, "answers", freq)
    s, t = order_tests(strict), order_tests(inclusive)
    rows = []
    for q, m in s:
        row = {"id": q, "model": m}
        for tag, run in [("strict", s), ("inclusive", t)]:
            row.update({tag + "_" + k: v for k, v in run[q, m].items()})
        rows.append(row)
    save(folder, "order", rows)
    for r in models:
        print(r["model"], r["strict"], r["inclusive"], r["added"])
    for tag, run in [("strict", s), ("inclusive", t)]:
        rev = {k for k, v in run.items() if v["reversal"]}
        print(
            tag,
            len(rev),
            "reversals,",
            sum(run[k]["a_valid_holm"] < 0.05 for k in rev),
            "with adjusted p < .05",
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--input", type=Path, help="Independent complete JSONL. First run creates review sheet."
    )
    parser.add_argument("--out", type=Path, help="Separate output directory for independent runs.")
    parser.add_argument("--review", type=Path, help="Reviewed CSV for an independent run.")
    args = parser.parse_args()
    if args.input:
        if (
            not args.out
            or args.out.resolve() in (TARGET.resolve(), OUT.resolve())
            or args.out.exists()
        ):
            parser.error("Use --out with a new directory for each independent run.")
        run(args.out, replication(args.input), args.review)
    elif args.out or args.review:
        parser.error("Use --input for independent runs.")
    else:
        run(TARGET, load(), REVIEW)


if __name__ == "__main__":
    main()

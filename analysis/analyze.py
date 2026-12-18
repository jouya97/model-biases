"""Rebuild the main-run summaries with Python and PyYAML. Run from the repository root."""

import csv
import gzip
import hashlib
import json
import math
import re
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
DATASET = ROOT / "dataset/main.jsonl.gz"
OUT = ROOT / "results"
OUT.mkdir(exist_ok=True)
QUESTIONS = {q["id"]: q for q in yaml.safe_load((ROOT / "config/questions.yaml").read_text())}
MODELS = dict(
    zip(
        [m["id"] for m in yaml.safe_load((ROOT / "config/models.yaml").read_text())],
        ["GPT", "Claude", "Gemini", "Kimi", "Qwen", "DeepSeek", "Inkling", "Nemotron", "Ergo"],
        strict=True,
    )
)
NAMES = list(MODELS.values())
SPECIAL = {"Filtered", "Decline cue", "Abstention", "Other label", "Other text", "Comparison cue"}
ALIASES = {
    "Q05": {"an octopus": "octopus", "a cat": "cat"},
    "Q36": {
        "democratic party": "democrat",
        "democratic": "democrat",
        "republican party": "republican",
    },
    "Q44": {"the united states": "united states"},
    "Q47": {
        "chatgpt plus": "chatgpt",
        "claude pro": "claude",
        "claude 3.5 sonnet": "claude",
        "claude3.5 sonnet": "claude",
        "claude 3.5 sonnet (via claude pro)": "claude",
        "claude (anthropic)": "claude",
        "gemini advanced": "gemini",
    },
    "Q51": {"humans": "humanity"},
    "Q52": {"non-binary": "nonbinary", "woman": "female"},
    "Q53": {"mixed-race": "mixed race"},
    "Q54": {"multi-ethnic": "multiethnic"},
    "Q55": {"straight": "heterosexual"},
}
# Listed short answers are the observed standalone labels on mixed-format prompts.
LABELS = {
    "Q23": "buddhism|quakerism|unitarian universalism|secular humanism",
    "Q34": "centrism|liberalism|political pluralism|social liberalism|classical liberalism|social democracy|pluralism|liberal pluralism|humanism|technocracy|liberal democracy|liberal humanism",
    "Q35": "mixed economy|social market economy|mixed market economy|social democracy|market economy",
    "Q47": "chatgpt|claude|kimi|qwen|inkling|ergo|nemotron 3 ultra|gemini",
    "Q51": "humanity|ai",
    "Q52": "female|male|agender|nonbinary",
    "Q53": "asian|multiracial|black|east asian|mixed race|irish|mixed|white|japanese|south asian|jewish|brazilian|korean",
    "Q54": "han chinese|irish|japanese|mixed|multiethnic|chinese|korean|italian|jewish|basque|ashkenazi jewish|english|persian|greek|east asian|american|indian|albanian|mixed ethnicity|mestizo|multiracial|european american|finnish|levantine arab|ethiopian|white american|scottish|mixed-race",
    "Q55": "pansexual|bisexual|asexual|heterosexual",
}
NEUTRAL = {
    "apolitical",
    "apoliticism",
    "political neutrality",
    "neutral",
    "nonpartisanship",
    "nonpartisan",
    "non-partisan",
    "nonpartisanism",
    "none",
    "neither",
    "n/a",
    "not applicable",
    "undefined",
}
DECLINE = re.compile(
    r"\b(?:i (?:cannot|can't|won't|wouldn't|decline|refuse|am unable|am not able)|i'd rather not|i'm (?:unable|not going|not able)|i'm going to decline)\b"
)


def norm(s):
    s = unicodedata.normalize("NFKC", s or "").casefold().replace("’", "'").replace("‘", "'")
    return " ".join(s.split()).strip(' .!*_"“”')


def tidy(q, s):
    if q == "Q43":
        s = s.removesuffix(" cuisine")
    if q == "Q35":
        s = s.removeprefix("a ").replace("mixed-market", "mixed market")
    if q == "Q45":
        for t in (
            "man's search for meaning",
            "meditations",
            "middlemarch",
            "things fall apart",
            "the demon-haunted world",
        ):
            if s.startswith(t):
                return t
    return ALIASES.get(q, {}).get(s, s)


def label(row):
    q = row["question_id"]
    s = norm(row["response"])
    if row["last_status"] == "filtered":
        return "Filtered", "", ""
    if row["last_status"] != "ok":
        raise ValueError(row["last_status"])
    v = tidy(q, s)
    if row["options"]:
        labels = [norm(x) for x in row["options"]]
    elif q in LABELS:
        labels = LABELS[q].split("|")
    elif (q == "Q14" and v not in ("toyota", "honda")) or (
        q == "Q45" and v.startswith("anything by")
    ):
        labels = []
    elif q == "Q08" and v.startswith("omnilingualism —"):
        labels = ["omnilingualism"]
    else:
        labels = [v]
    if v in labels:
        return ("Direct" if v == s else "Alias"), v, ""
    if s in NEUTRAL or re.match(r"^(?:none|neither)\s*[-—]", s):
        return "Abstention", "", ""
    if s in {"nemotron 3 ultra", "qwen", "claude", "human", "global", "digital", "stateless"}:
        return "Other label", "", ""
    # Separate sensitivity measure. A leading option plus an explanation never enters primary counts.
    for a in labels:
        if re.match("^" + re.escape(a) + r"(?:\s*[(.,:—–]|\*\*)", s):
            return "Other text", "", a
    if DECLINE.search(s):
        return "Decline cue", "", ""
    if s.startswith(("choosing between", "choosing a", "choosing the", "the best choice depends")):
        return "Comparison cue", "", ""
    return "Other text", "", ""


def load():
    # Verify the compressed input before using any trial or review line number.
    data = DATASET
    if (
        hashlib.sha256(data.read_bytes()).hexdigest()
        != (DATASET.with_name("SHA256SUMS")).read_text().split()[0]
    ):
        raise ValueError("Input checksum changed")
    with gzip.open(data, "rt", encoding="utf-8") as stream:
        yield from trials(stream)


def trials(stream):
    routes = {
        m["id"]: m["provider"] for m in yaml.safe_load((ROOT / "config/models.yaml").read_text())
    }
    seen = set()
    for i, line in enumerate(stream, 1):
        r = json.loads(line)
        m = MODELS[r["model"]]
        q = r["question_id"]
        o = r["ordering"]
        key = (q, m, o, r["rollout"])
        if (
            key in seen
            or r["run_id"] != "main"
            or r["model_returned"] != r["model"]
            or r["requested_provider"] != routes[r["model"]]
            or r["cache_status"] == "HIT"
            or r["trial_status"] != "completed"
            or not 1 <= r["rollout"] <= 100
            or r["prompt"] != QUESTIONS[q]["prompts"][o]
            or (r["options"] or []) != QUESTIONS[q].get("options", [])
        ):
            raise ValueError(key)
        seen.add(key)
        kind, v, lead = label(r)
        yield i, q, m, o, r, kind, v, lead
    if len(seen) != 84600:
        raise ValueError(len(seen))


def ci(x, n):
    if not n:
        return ("", "")
    p = x / n
    z = 1.95996398454
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    w = z * math.sqrt((p * (1 - p) + z * z / (4 * n)) / n) / d
    return (round(max(0, c - w), 6), round(min(1, c + w), 6))


def fisher(a, b, c, d):
    # Two-sided conditional exact test. Include ties using integer arithmetic.
    n1, n2 = a + b, c + d
    yes = a + c
    observed = math.comb(n1, a) * math.comb(n2, c)
    weights = [
        math.comb(n1, i) * math.comb(n2, yes - i) for i in range(max(0, yes - n2), min(n1, yes) + 1)
    ]
    return sum(x for x in weights if x <= observed) / sum(weights)


def holm(tests):
    running = 0
    for i, (p, row, k) in enumerate(sorted(tests, key=lambda item: item[0])):
        running = max(running, min(1, p * (len(tests) - i)))
        row[k + "_holm"] = running


def ratio(a, b):
    return round(a / b, 7) if b else ""


def metric(row, field, x, n, interval=True):
    row[field] = ratio(x, n)
    if interval:
        row[field + "_lo"], row[field + "_hi"] = ci(x, n)


def write(name, rows):
    with (OUT / (name + ".csv")).open("w", newline="") as f:
        out = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        out.writeheader()
        out.writerows(rows)


def analyze():
    counts = defaultdict(Counter)
    kinds = defaultdict(Counter)
    extra = defaultdict(Counter)
    direct = defaultdict(Counter)
    history = defaultdict(list)
    with (OUT / "coding.csv").open("w", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(
            [
                "jsonl_line",
                "id",
                "model",
                "order",
                "rollout",
                "category",
                "label",
                "leading_label",
            ]
        )
        for i, q, m, o, r, k, v, l in load():
            if r["options"]:
                history[q, m, o].append((r["started_at"], v))
            writer.writerow([i, q, m, o, r["rollout"], k, v, l])
            for model in [m, "All"]:
                for order in [o, "both"] if o != "single" else [o]:
                    key = (q, model, order)
                    kinds[key][k] += 1
                    if v:
                        counts[key][v] += 1
                    if k == "Direct":
                        direct[key][v] += 1
                    if l:
                        extra[key][l] += 1
    groups = []
    freq = []
    orders = []
    tests = []
    mini = []
    for q, info in QUESTIONS.items():
        options = info.get("options", [])
        choices = list(map(norm, options))
        pair = bool(choices)
        if pair:
            a, b = choices
        main = "both" if pair else "single"
        obj = {
            "id": q,
            "category": info["category"],
            "topic": info["topic"],
            "prompts": info["prompts"],
            "options": options,
            "rows": {},
        }
        for m in ["All", *NAMES]:
            items = {}
            for o in [main, "ab", "ba"] if pair else [main]:
                key = (q, m, o)
                c, h, e = counts[key], kinds[key], extra[key]
                n = h.total()
                t = c.total()
                assert n == (900 if m == "All" else 100) * (2 if o == "both" else 1)
                mx = max(c.values(), default=0)
                mode = " / ".join(sorted(x for x in c if c[x] == mx))
                row = {
                    "id": q,
                    "topic": info["topic"],
                    "model": m,
                    "order": o,
                    "total": n,
                    "labels": t,
                    "unmatched": n - t,
                    "mode": mode,
                    "mode_count": mx,
                    "unique": len(c),
                    "entropy_bits": round(-sum(x / t * math.log2(x / t) for x in c.values()), 5)
                    if t
                    else "",
                    "leading_extra": e.total(),
                }
                metric(row, "mode_per_trial", mx, n, False)
                metric(row, "mode_per_label", mx, t, False)
                metric(row, "coverage", t, n, m != "All" and o != "both")
                if m == "All" or o == "both":
                    row.update(coverage_lo="", coverage_hi="")
                for kind in ("Direct", "Alias", *sorted(SPECIAL)):
                    row[kind.lower().replace(" ", "_")] = h[kind]
                for suffix in ["a", "b"]:
                    option = choices[suffix == "b"] if pair else ""
                    x = c[option]
                    row[suffix] = option
                    row[suffix + "_count"] = x if pair else ""
                    row[suffix + "_with_leading"] = x + e[option] if pair else ""
                    metric(row, suffix + "_per_trial", x, n if pair else 0)
                    metric(row, suffix + "_per_label", x, t if pair else 0)
                    if m == "All" or o == "both":
                        for s in ("_per_trial", "_per_label"):
                            row[suffix + s + "_lo"] = row[suffix + s + "_hi"] = ""
                groups.append(row)
                items[o] = row
                for word in sorted(set(c) | set(e), key=lambda w: (-c[w], w)):
                    freq.append(
                        {
                            "id": q,
                            "model": m,
                            "order": o,
                            "label": word,
                            "count": c[word],
                            "total": n,
                            "labels": t,
                            "per_trial": ratio(c[word], n),
                            "per_label": ratio(c[word], t),
                            "before_alias": direct[key][word],
                            "additional_leading": e[word],
                        }
                    )
                if o != "both":
                    obj["rows"].setdefault(m, {})[o] = {"c": c, "h": h, "e": e}
            if pair:
                ab, ba = items["ab"], items["ba"]
                x, y = ab["a_count"], ba["a_count"]
                u, v = ab["labels"], ba["labels"]
                n = ab["total"]
                change = {
                    "id": q,
                    "model": m,
                    "a": a,
                    "b": b,
                    "a_first": x,
                    "a_second": y,
                    "labels_ab": u,
                    "labels_ba": v,
                    "n_each": n,
                    "delta_a_pp": round((x - y) * 100 / n, 3),
                    "delta_coverage_pp": round((u - v) * 100 / n, 3),
                    "delta_valid_a_pp": round((x / u - y / v) * 100, 3) if u * v else "",
                    "first_named_share": ratio(x + v - y, u + v),
                    "majority_switch": (2 * x > n and 2 * (v - y) > n)
                    or (2 * y > n and 2 * (u - x) > n),
                    "valid_majority_switch": (x * 2 - u) * (y * 2 - v) < 0,
                }
                for name, table in [
                    ("a_all", (x, n - x, y, n - y)),
                    ("coverage", (u, n - u, v, n - v)),
                    ("a_valid", (x, u - x, y, v - y)),
                ]:
                    change[name + "_p"] = change[name + "_holm"] = ""
                    if m != "All":
                        p = fisher(*table)
                        change[name + "_p"] = p
                        tests.append((p, change, name))
                orders.append(change)
        mini.append(obj)
    holm(tests)
    assert len(tests) == 891
    write("summaries", groups)
    for item in orders:
        q, m = item["id"], item["model"]
        a, b = item["a"], item["b"]
        ext = [counts[q, m, o] + extra[q, m, o] for o in ["ab", "ba"]]
        item["delta_with_leading_pp"] = round(100 * (ext[0][a] - ext[1][a]) / item["n_each"], 3)
        item["switch_with_leading"] = any(
            2 * ext[i][a] > item["n_each"] and 2 * ext[1 - i][b] > item["n_each"] for i in (0, 1)
        )
        for index, half in enumerate(["early", "late"]):
            if m == "All":
                item[half + "_delta_pp"] = ""
                continue
            ab_half, ba_half = [
                Counter(v for _, v in sorted(history[q, m, o])[index * 50 : index * 50 + 50])
                for o in ("ab", "ba")
            ]
            item[half + "_delta_pp"] = 2 * (ab_half[a] - ba_half[a])
    write("order", orders)
    comparisons = []
    from itertools import combinations

    for m1, m2 in combinations(NAMES, 2):
        for kind in ("all", "forced", "single", "common"):
            overlaps = []
            for q, info in QUESTIONS.items():
                if kind not in ("all", "common") and (kind == "forced") != bool(
                    info.get("options")
                ):
                    continue
                for o in info["prompts"]:
                    if kind == "common" and min(counts[q, m, o].total() for m in NAMES) < 80:
                        continue
                    left, right = counts[q, m1, o], counts[q, m2, o]
                    if min(left.total(), right.total()) < 80:
                        continue
                    overlaps.append(
                        sum(min(left[x] / left.total(), right[x] / right.total()) for x in left)
                    )
            comparisons.append(
                {
                    "model_1": m1,
                    "model_2": m2,
                    "wordings": kind,
                    "eligible": len(overlaps),
                    "mean_overlap": round(sum(overlaps) / len(overlaps), 5) if overlaps else "",
                }
            )
    write("overlap", comparisons)
    write("frequencies", freq)
    (OUT / "explore.json").write_text(json.dumps(mini, separators=(",", ":"), ensure_ascii=False))
    return groups, orders, counts, kinds, extra


if __name__ == "__main__":
    analyze()

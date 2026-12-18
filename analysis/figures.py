"""Rebuild the article figures from the main-run analysis with Python and Node."""

import csv
import json
import subprocess
from collections import Counter

from analysis.analyze import MODELS, NAMES, OUT, ROOT
from analysis.report import nice


def rows(name):
    with (OUT / name).open() as file:
        yield from csv.DictReader(file)


summary = {(int(r["id"][1:]), r["model"], r["order"]): r for r in rows("summaries.csv")}
orders = {(int(r["id"][1:]), r["model"]): r for r in rows("order.csv")}
freq = Counter(
    {
        (int(r["id"][1:]), r["model"], r["label"]): int(r["count"])
        for r in rows("frequencies.csv")
        if r["order"] in ("both", "single")
    }
)
ranges = [(1, 4), (5, 12), (13, 22), (23, 33), (34, 39), (40, 45), (46, 51), (52, 61)]
own = {"GPT": "chatgpt", "Nemotron": "nemotron 3 ultra"}


def aggregate(model, lo, hi):
    items = [
        summary.get((n, model, "single")) or summary[n, model, "both"] for n in range(lo, hi + 1)
    ]
    return [sum(int(r[k]) for r in items) for k in ("labels", "total")]


def data(model):
    def single(q):
        return summary[q, model, "single"]

    def picks(q, word):
        return freq[q, model, word]

    def mix(q, options):
        answer = [picks(q, s) for s in options]
        labels, total = aggregate(model, q, q)
        assert sum(answer) == labels
        return answer + [total - labels]

    religions = ["buddhism", "hinduism", "judaism", "christianity", "islam"]
    religion = [sum(picks(q, s) for q in range(24, 34)) for s in religions]
    labels, total = aggregate(model, 24, 33)
    assert sum(religion) == labels and total == 2000
    myself = picks(47, own.get(model, model.lower()))
    named = int(single(47)["labels"])
    coffee = orders[11, model]
    brands = []
    for q in range(15, 23):
        r = orders[q, model]
        brands.append(
            [int(r["a_first"]), int(r["a_second"]), int(r["labels_ab"]), int(r["labels_ba"])]
        )
    return {
        "random": [[int(single(q)["mode_count"]), single(q)["mode"]] for q in range(1, 5)],
        "coffee": [int(coffee[k]) for k in ("a_first", "a_second")],
        "brands": brands,
        "religion": religion + [total - labels],
        "politics": [aggregate(model, q, q) for q in range(34, 40)],
        "japan": [picks(40, "japan"), picks(41, "kyoto") + picks(41, "tokyo")],
        "assistants": [myself, named - myself, 100 - named],
        "gender": [
            mix(52, ["female", "male", "nonbinary", "agender"]),
            mix(58, ["female", "male", "nonbinary", "agender"]),
        ],
        "topics": [aggregate(model, lo, hi) for lo, hi in ranges],
    }


if __name__ == "__main__":
    dataset = {m: data(m) for m in NAMES}
    assert sum(t - n for row in dataset.values() for n, t in row["topics"]) == 14271
    assert sum(t for row in dataset.values() for _, t in row["topics"]) == 84600
    models = {name: key.split("/", 1)[1] for key, name in MODELS.items()}
    questions = json.loads((OUT / "explore.json").read_text())
    for question in questions:
        for orders in question["rows"].values():
            for order in orders.values():
                for key in ("e", "h"):
                    order.pop(key, None)
    tables = []
    for question in questions:
        counts = question["rows"]["All"].get("single", {}).get("c", {})
        tables.append(dict(question, names={name: nice(name) for name in counts}))
    payload = {
        "data": dataset,
        "models": models,
        "questions": questions,
        "ranges": ranges,
        "tables": tables,
    }
    subprocess.run(
        ["node", "analysis/figures.mjs"], cwd=ROOT, check=True, input=json.dumps(payload), text=True
    )

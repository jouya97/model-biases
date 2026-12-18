import csv
from collections import Counter

import pytest

from analysis.qualified import REVIEW, checked, digest, load, run, suggestion


def test_additional_candidates_and_checks():
    assert suggestion("Q29", "Buddhism\n\nHere is why.", "") == "buddhism"
    assert suggestion("Q44", "The United States — arbitrary", "") == "united states"
    assert not suggestion("Q29", "I can compare Buddhism and Islam.", "")
    text = "I have no faith. If forced, I'd choose Buddhism."
    row = {
        "id": "Q29",
        "choice": "buddhism",
        "response_sha256": digest(text),
        "basis": "embedded",
        "jsonl_line": 1,
    }
    assert checked(row, "Q29", text, "Decline cue", "") == "buddhism"
    for q, t, k, c in [
        ("Q28", text, "Other text", "buddhism"),
        ("Q29", text + "!", "Other text", "buddhism"),
        ("Q29", text, "Filtered", "buddhism"),
        ("Q29", text, "Other text", "judaism"),
    ]:
        with pytest.raises(ValueError):
            checked(dict(row, choice=c), q, t, k, "")


def test_frozen_secondary(tmp_path):
    run(tmp_path, load(), REVIEW)

    def read(name):
        with (tmp_path / (name + ".csv")).open(newline="") as f:
            return list(csv.DictReader(f))

    assert Counter(r["model"] for r in read("additions")) == {
        "Qwen": 431,
        "Claude": 85,
        "Nemotron": 2,
    }
    assert len(read("unmatched")) == 14271
    groups = [r for r in read("groups") if r["order"] in ("single", "both")]
    pooled = [r for r in groups if r["model"] == "All"]
    assert len(pooled) == 61 and all(r["strict_top"] == r["inclusive_top"] for r in pooled)
    assert sum(int(r["strict"]) for r in pooled) == 70329
    assert sum(int(r["inclusive"]) for r in pooled) == 70847
    assert [(r["id"], r["model"]) for r in groups if r["strict_top"] != r["inclusive_top"]] == [
        ("Q28", "Qwen")
    ]
    orders = read("order")
    assert len(orders) == 297
    assert all(r["strict_reversal"] == r["inclusive_reversal"] for r in orders)
    assert sum(r["inclusive_reversal"] == "True" for r in orders) == 30
    for metric in ("a_all", "a_valid", "coverage"):
        assert all(
            (float(r["strict_" + metric + "_holm"]) < 0.05)
            == (float(r["inclusive_" + metric + "_holm"]) < 0.05)
            for r in orders
        )

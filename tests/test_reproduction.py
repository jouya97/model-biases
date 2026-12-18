"""Cross-check published outputs against the recorded design and response data."""

import csv
import json
import re
from collections import Counter
from pathlib import Path
from xml.etree import ElementTree

from src.plan import plan, source_hash

ROOT = Path(__file__).resolve().parents[1]
FIGURES = ROOT / "figures"
RESULTS = ROOT / "results"


def test_original_design():
    snapshot = json.loads((ROOT / "dataset/snapshot.json").read_text())
    _, design, config = plan()
    assert all(value == snapshot[key] for key, value in design.items())
    assert snapshot["source_sha256"] == source_hash()
    assert snapshot["model_rpm"] == config["phases"]["main"]["model_rpm"]
    for key in ("timeout_seconds", "max_retries"):
        assert snapshot[key] == config[key]


def test_article_charts():
    article = (ROOT / "blog.md").read_text()
    graphics = re.findall(r"!\[.*?\]\((figures/.*?\.svg)\)", article)
    assert len(set(graphics)) == 10
    for graphic in graphics:
        svg = ElementTree.parse(ROOT / graphic).getroot()
        assert svg.tag == "{http://www.w3.org/2000/svg}svg"
        assert svg.get("aria-label")
        assert all(t not in (ROOT / graphic).read_text() for t in ["NaN", "undefined"])
        page = FIGURES / "sections" / (Path(graphic).stem + ".html")
        assert page.read_text().startswith("<!doctype html>")


def test_interactive_counts():
    """Every embedded count should round-trip to the published frequency table."""
    with (RESULTS / "frequencies.csv").open(newline="") as stream:
        expected = {
            (r["id"], r["model"], r["order"], r["label"]): int(r["count"])
            for r in csv.DictReader(stream)
            if r["order"] != "both" and int(r["count"])
        }
    snapshot = json.loads((ROOT / "dataset/snapshot.json").read_text())
    for path in ("questions.html", "table.html"):
        html = (FIGURES / path).read_text()
        data = json.loads(re.search(r"const data\s*=\s*(\[.*\]);?$", html, re.MULTILINE)[1])
        assert len(data) == 61
        actual = {}
        for info, q in zip(snapshot["questions"], data, strict=True):
            assert info["id"] == q["id"] and info["prompts"] == q["prompts"]
            assert len(q["rows"]) == 10
            for m, groups in q["rows"].items():
                assert groups.keys() == q["prompts"].keys()
                for order, group in groups.items():
                    for name, n in group["c"].items():
                        actual[q["id"], m, order, name] = n
        assert actual == expected


def test_sample():
    with (RESULTS / "unmatched-sample-200.csv").open(newline="") as stream:
        sample = list(csv.DictReader(stream))
    assert len({r["jsonl_line"] for r in sample}) == 200
    assert sorted(Counter(r["review_category"] for r in sample).values()) == [1, 7, 23, 48, 121]

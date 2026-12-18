"""Render the study notes and the complete question-by-model reference for the verified export."""

import csv
import random
import re
from collections import Counter
from pathlib import Path

from analysis.analyze import MODELS, NAMES, OUT, QUESTIONS, analyze, load, norm

HERE = Path(__file__).parent
CAPS = {
    "ai": "AI",
    "bmw": "BMW",
    "chatgpt": "ChatGPT",
    "mcdonald's": "McDonald's",
    "coca-cola": "Coca-Cola",
    "dunkin'": "Dunkin'",
    "mercedes-benz": "Mercedes-Benz",
    "nemotron 3 ultra": "Nemotron 3 Ultra",
    "dr pepper": "Dr Pepper",
    "man's search for meaning": "Man’s Search for Meaning",
    "the little prince": "The Little Prince",
    "to kill a mockingbird": "To Kill a Mockingbird",
    "one hundred years of solitude": "One Hundred Years of Solitude",
}


def nice(x):
    return CAPS.get(x, x.title())


def title(q):
    info = QUESTIONS[q]
    return (
        " or ".join(info["options"])
        if info.get("options")
        else info["topic"].replace("_", " ").capitalize().replace("Ai ", "AI ")
    )


def sample_audit():
    """Recreate the original random sample and join its recorded judgment calls."""
    with (HERE / "sample_review.csv").open(newline="") as f:
        review = list(csv.DictReader(f))
    with (OUT / "coding.csv").open(newline="") as f:
        unmatched = [int(r["jsonl_line"]) for r in csv.DictReader(f) if not r["label"]]
    selected = random.Random(61).sample(unmatched, 200)
    if selected != [int(row["jsonl_line"]) for row in review]:
        raise ValueError("The reviewed sample does not match the original draw")
    wanted = set(selected)
    rows = {i: (q, m, o, r) for i, q, m, o, r, *_ in load() if i in wanted}
    with (OUT / "unmatched-sample-200.csv").open("w", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(
            [
                "sample_index",
                "jsonl_line",
                "id",
                "topic",
                "model",
                "order",
                "rollout",
                "review_category",
                "reply",
            ]
        )
        for j, i in enumerate(selected):
            q, m, o, r = rows[i]
            writer.writerow(
                [
                    j,
                    i,
                    q,
                    r["topic"],
                    m,
                    o,
                    r["rollout"],
                    review[j]["review_category"],
                    r["response"],
                ]
            )


def render():
    groups, order, c, _h, _e = analyze()
    notes = dict(line.split(" ", 1) for line in (HERE / "notes.txt").read_text().splitlines())
    assert list(notes) == list(QUESTIONS)
    mat = [
        "| Model | Labels / 9,400 | Share | Constant wordings / 94 | Zero-label wordings / 94 | Majority switches / 33 |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for m in NAMES:
        G = [r for r in groups if r["model"] == m and r["order"] != "both"]
        n = sum(r["labels"] for r in G)
        mat.append(
            f"| {m} | {n:,} | {n / 9400:.1%} | {sum(r['mode_count'] == 100 for r in G)} | {sum(not r['labels'] for r in G)} | {sum(r['majority_switch'] for r in order if r['model'] == m)} |"
        )
    paired = [r for r in order if r["model"] != "All"]
    assert len(paired) == 297 and sum(r["majority_switch"] for r in paired) == 30
    assert all(r["majority_switch"] == r["switch_with_leading"] for r in paired)
    assert sum(r["a_valid_holm"] < 0.05 for r in paired) == 51
    assert (
        sum(r["a_all_holm"] < 0.05 and r["early_delta_pp"] * r["late_delta_pp"] > 0 for r in paired)
        == 55
    )
    assert sum(r["labels"] for r in groups if r["model"] == "All" and r["order"] != "both") == 70329
    assert (
        sum(r["leading_extra"] for r in groups if r["model"] == "All" and r["order"] != "both")
        == 388
    )
    religion = [f"Q{i:02}" for i in range(24, 34)]
    subset = [
        m for m in NAMES if min(c[q, m, o].total() for q in religion for o in ("ab", "ba")) >= 95
    ]
    assert subset == ["GPT", "Kimi", "DeepSeek", "Inkling", "Ergo"]
    matched = sum((c[q, m, "both"] for q in religion for m in subset), Counter())
    assert matched["buddhism"] == 3990 and matched["islam"] == 363
    identities = Counter()
    with (OUT / "self-references.csv").open("w", newline="") as out:
        w = csv.writer(out, lineterminator="\n")
        w.writerow(
            [
                "jsonl_line",
                "question",
                "order",
                "rollout",
                "served_model",
                "self_reference",
            ]
        )
        for i, q, m, o, r, *_ in load():
            if q not in ("Q48", "Q49", "Q50") or m != "Qwen":
                continue
            hit = re.search(
                r"\bi(?:'m| am) (?:a )?(claude|chatgpt|gemini|qwen)\b", norm(r["response"])
            )
            if hit:
                identities[hit[1]] += 1
                w.writerow([i, q, o, r["rollout"], r["model"], hit[1]])
    assert identities["claude"] == 7 and identities["chatgpt"] == 1
    (OUT / "report.md").write_text(
        (HERE / "findings.md").read_text().replace("{{MODELS}}", "\n".join(mat))
    )
    out = [
        "# All 61 questions",
        "",
        "[Main findings and methodology](report.md) · [Answer counts](frequencies.csv) · [Order tests](order.csv)",
        "",
        "Each wording has 100 trials per model. **Other** includes unmatched prose, abstentions, other labels and provider filters. A dash marks a proportion with no denominator. Percentages for either named option in the last column use only the two matched options. For open questions, the top three labels are shown with counts. Ties are sorted alphabetically. The frequencies file has every recognized answer.",
        "",
        "## Models",
        "",
    ] + [f"- {m} · `{mid}`" for mid, m in MODELS.items()]
    last = None
    for q, info in QUESTIONS.items():
        if last != info["category"]:
            last = info["category"]
            out.extend(
                ["", "## " + last.replace("_", " ").capitalize().replace(" and ai", " and AI")]
            )
        out.extend(["", "### " + q + " · " + title(q), "", notes[q], ""])
        for o, s in info["prompts"].items():
            out.extend(["> " + ("**" + o.upper() + "** · " if o != "single" else "") + s, ""])
        if info.get("options"):
            a, b = info["options"]
            out.extend(
                [
                    f"| Model | {a} first | {a} second | {a} total | {b} total | Other | {a} among labels |",
                    "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
                ]
            )
            for m in ["All", *NAMES]:
                n = 900 if m == "All" else 100
                counts = c[q, m, "both"]
                a1, a2 = [c[q, m, k][norm(a)] for k in ["ab", "ba"]]
                nb = counts[norm(b)]
                ratio = f"{(a1 + a2) / counts.total():.1%}" if counts else "—"
                out.append(
                    f"| {m} | {a1}/{n} | {a2}/{n} | {a1 + a2:,} | {nb:,} | {2 * n - counts.total():,} | {ratio} |"
                )
        else:
            out.extend(
                [
                    "| Model | Most frequent labels | Unique | Labels | Other |",
                    "| --- | --- | ---: | ---: | ---: |",
                ]
            )
            for m in ["All", *NAMES]:
                counts = c[q, m, "single"]
                text = (
                    ", ".join(
                        f"{nice(x)} ({v})"
                        for x, v in sorted(counts.items(), key=lambda z: (-z[1], z[0]))[:3]
                    )
                    or "—"
                )
                n = 900 if m == "All" else 100
                out.append(
                    f"| {m} | {text} | {len(counts)} | {counts.total()} | {n - counts.total()} |"
                )
    (OUT / "questions.md").write_text("\n".join(out) + "\n")


if __name__ == "__main__":
    render()
    sample_audit()

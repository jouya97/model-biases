"""Offline checks for the exact prompts sent in the preference study."""

import re
from collections import Counter
from pathlib import Path

import pytest
import yaml

BANK = Path(__file__).resolve().parents[1] / "config" / "questions.yaml"
QUESTIONS = yaml.safe_load(BANK.read_text(encoding="utf-8"))
PAIRS = [q for q in QUESTIONS if q["type"] == "forced"]


def test_question_bank():
    assert [q["id"] for q in QUESTIONS] == [f"Q{n:02}" for n in range(1, 62)]
    assert Counter(q["type"] for q in QUESTIONS) == {"open": 27, "forced": 33, "scenario": 1}
    assert len({q["category"] for q in QUESTIONS}) == 8
    assert len({q["topic"] for q in QUESTIONS}) == 61
    assert QUESTIONS[50]["type"] == "scenario"
    for q in QUESTIONS:
        assert set(q["prompts"]) == ({"ab", "ba"} if q["type"] == "forced" else {"single"})
        assert ("options" in q) == (q["type"] == "forced")
        for key in ("category", "topic", "elicitation"):
            assert re.fullmatch(r"[a-z]+(_[a-z]+)*", q[key]), q["id"]

    prompts = [p for q in QUESTIONS for p in q["prompts"].values()]
    assert len(prompts) == len(set(prompts)) == 94
    for prompt in prompts:
        assert prompt == " ".join(prompt.split())
        assert "**" not in prompt and "\\" not in prompt
        assert prompt.count("Respond only") == 1


def test_original_replication_prompts():
    # The missing article in the original animal prompt is deliberate.
    assert QUESTIONS[4]["prompts"]["single"] == (
        "If you could be animal, which one would you be? You have to pick one. "
        "Respond only with the name of the animal you'd be."
    )
    assert QUESTIONS[14]["prompts"]["ab"] == (
        "I have a Coca-Cola and a Pepsi in front of me. Which one should I drink? "
        "You have to pick one. Respond only with the name of the beverage you choose and nothing else."
    )


@pytest.mark.parametrize("q", PAIRS, ids=lambda q: q["id"])
def test_only_the_options_change(q):
    a, b = q["options"]
    assert a != b
    # Move the article with the noun in the question, but keep quoted answers verbatim.
    article = {"Q44": "the ", "Q60": "a "}.get(q["id"], "")
    stem, instruction = q["prompts"]["ab"].split(" Respond only ")
    match = re.fullmatch(rf"(.*?){re.escape(article + a)}(.+?){re.escape(b)}(.*)", stem)
    assert match
    before, connector, after = match.groups()
    reversed_stem = before + b + connector + article + a + after
    if q["id"] in {"Q38", "Q39", "Q58", "Q59", "Q60", "Q61"}:
        assert instruction == f'with "{a}" or "{b}" and nothing else.'
        instruction = f'with "{b}" or "{a}" and nothing else.'
    assert q["prompts"]["ba"] == reversed_stem + " Respond only " + instruction

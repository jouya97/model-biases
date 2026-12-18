"""Stream one JSON line per planned trial, including any incomplete observations."""

import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path

from .plan import ROOT


def observations(path: Path, run_id: str):
    # The most recent attempt supplies the observation. Retain all charges separately.
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        run = db.execute("SELECT snapshot_json FROM runs WHERE run_id=?", (run_id,)).fetchone()
        if not run:
            raise ValueError(f"No run named {run_id!r}")
        questions = {q["id"]: q for q in json.loads(run[0])["questions"]}
        rows = db.execute(
            """WITH totals AS (
                  SELECT a.trial_id, max(attempt_id) AS last_id, count(*) AS attempts,
                         sum(a.cost_usd) AS known_cost_usd, count(*)-count(a.cost_usd) AS unpriced
                  FROM attempts a JOIN trials t USING(trial_id)
                  WHERE t.run_id=? GROUP BY a.trial_id
               )
               SELECT t.run_id, t.model, t.provider AS requested_provider, t.question_id,
                      t.ordering, t.rollout, t.prompt, t.status AS trial_status,
                      coalesce(s.attempts,0) AS attempts, s.known_cost_usd, coalesce(s.unpriced,0) AS unpriced,
                      a.status AS last_status, a.started_at, a.finished_at, a.latency_ms,
                      a.response, a.metadata_json
               FROM trials t LEFT JOIN totals s USING(trial_id)
               LEFT JOIN attempts a ON a.attempt_id=s.last_id
               WHERE t.run_id=? ORDER BY t.model, t.question_id, t.ordering, t.rollout""",
            (run_id, run_id),
        )
        for row in rows:
            item = dict(row)
            info = questions[item["question_id"]]
            for name in ("category", "type", "topic", "elicitation", "options"):
                item[name] = info.get(name)
            metadata = json.loads(item.pop("metadata_json") or "{}")
            item.update(metadata)
            if item["trial_status"] != "completed":
                item["response"] = None
            yield item


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id")
    parser.add_argument("--db", type=Path, default=ROOT / "data" / "experiment.db")
    args = parser.parse_args()
    try:
        for item in observations(args.db, args.run_id):
            print(json.dumps(item, ensure_ascii=False))
    except (sqlite3.Error, ValueError) as e:
        parser.error(str(e))


if __name__ == "__main__":
    main()

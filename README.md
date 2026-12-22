# Why do language models want to be octopuses?

Nine language models answered 61 questions in 84,600 fresh conversations. Asked which animal they would be, they chose **octopus 769/900 times**. Asked to choose between coffee and tea, Claude picked whichever drink came first all 200 times.

[Read the article](blog.md) · [Browse the results](results/questions.md) · [Get the dataset](dataset/README.md) · [Inspect the scoring rules](analysis/README.md)

![Coffee and tea choices by model for each prompt order](figures/coffee.svg)

## Reproduce the results and charts

The clone includes the responses, exact prompts, review decisions and figure sources. Use Git, [uv](https://docs.astral.sh/uv/) and Node.js 20 or newer on macOS or Linux. The project selects Python 3.13. Node uses only built-in modules.

```sh
git clone https://github.com/jouya97/model-preferences.git
cd model-preferences
uv run --locked python reproduce.py
```

The first run may download Python and the locked dependencies. **Reproduction requires no API key and spends no credits.** Once dependencies are installed, run `uv run --locked --offline python reproduce.py`. The command verifies the dataset, rebuilds the outputs and checks their SHA-256 hashes against the [reference files](analysis/expected.sha256).

Open `figures/questions.html` in a browser after cloning. The viewer works offline and shows exact prompt wording, both orders where applicable, and answer counts for every model. GitHub displays HTML as source. The static figures in the article and the Markdown tables are readable directly on GitHub.

| What to explore | Where to look |
| --- | --- |
| Study design and response data | [Dataset guide](dataset/README.md) · [Questions](config/questions.yaml) · [Models](config/models.yaml) |
| Main results | [Report](results/report.md) · [All 61 questions](results/questions.md) · [Answer counts](results/frequencies.csv) |
| Order and model comparisons | [Order tests](results/order.csv) · [Distribution overlap](results/overlap.csv) |
| Answers with explanations | [Sensitivity analysis](analysis/qualified_findings.md) · [518 additional responses](results/qualified/additions.csv) |
| No direct answer | [Random sample of 200](results/unmatched-sample-200.csv) · [Review decisions](analysis/sample_review.csv) |
| Interactive views | [All questions](figures/questions.html) · [Table view](figures/table.html) · [Subsection charts](figures/sections/) · [Additional comparisons](figures/comparisons/) |

You should get 70,329 answers under the original rules and 70,847 when counting answers with an explanation. Both analyses find the same 30 majority reversals across 297 model–question pairs. The [analysis guide](analysis/README.md) describes how to rebuild individual outputs and apply the review procedure to new data.

## Optional live collection

A new collection draws fresh responses using the configured OpenRouter routes. Sampling and reasoning use provider defaults. The seed fixes the planned trial order. Actual model outputs, timing, availability and costs may change.

### Preview and test

Run the offline tests and preview the request plan before using credentials.

```sh
uv run --locked pytest -q
uv run --locked python -m src.run
uv run --locked python -m src.run --model gpt --question Q15
```

For OpenRouter, put the key in the project’s ignored `.env` file using the format in [.env.example](.env.example). The runner accepts `OPEN_ROUTER_API_KEY` and `OPENROUTER_API_KEY`. Shell variables take priority.

```sh
uv run --locked python -m src.run --check
```

This authenticates with a GET to [OpenRouter’s key endpoint](https://openrouter.ai/docs/api/api-reference/api-keys/get-current-key) and looks up the public provider listings. Only a live request verifies generation access.

### Collect responses

**Each command below spends credits.** Run one phase at a time. Inspect costs and any missing responses after each phase. The runner requires both a phase and `--execute` to send a prompt.

| Phase | Trials | Run threshold | Command |
| --- | ---: | ---: | --- |
| Smoke test with Q05 | 9 | $3 | `uv run --locked python -m src.run --smoke --execute` |
| Pilot with eight questions | 1,080 | $25 | `uv run --locked python -m src.run --pilot --execute` |
| Full study | 84,600 | $450 | `uv run --locked python -m src.run --main --execute` |

The shared **$450 threshold** covers all runs in the same SQLite database. The runner stops dispatching new requests once reported costs reach either threshold. Outstanding calls may still incur charges, and timed-out calls can have unknown costs. Credit purchase fees and activity outside this database are excluded. Use a dedicated key with a provider spending limit for additional protection. Default reasoning costs can vary substantially across models.

- Use `--model kimi` or `--question Q15` to narrow a phase. Repeat either flag for multiple selections. Filtered runs get their own IDs.
- Use `--budget 1` to lower a run threshold or `--concurrency 2` to reduce simultaneous calls. Smoke and pilot use 10 workers. Main uses 40 workers with a separate queue per model and spaces requests, including retries, at 19 per minute per model. A rate limit pauses requests to that model for the provider’s requested delay, or 15 seconds if none is supplied.
- To resume after an interruption, repeat the same command and add `--resume`. Repeat any lower budget flag too. The runner checks the ordered trial plan, study snapshot and source fingerprint, then skips completed trials. It retries unfinished calls, including those interrupted after dispatch.
- Use `--run-id pilot-v2` for an intentionally separate run. Each run and its attempts remain in the database. Changing `--db` changes which runs count toward the shared threshold.

### Inspect and export

The default database is `data/experiment.db`. The `runs` table holds the snapshot, `trials` has one row per planned observation, and `attempts` captures each call, including transient failures. The client removes structured reasoning text and sensitive headers before storage. Token counts and reported costs remain available.

Check the pilot’s costs and interruptions without viewing the answers.

```sh
sqlite3 -header -column data/experiment.db "
SELECT t.model, a.status, count(*) AS attempts,
       round(sum(a.cost_usd), 5) AS known_usd,
       count(*) - count(a.cost_usd) AS unpriced
FROM attempts a JOIN trials t USING(trial_id)
WHERE t.run_id = 'pilot'
GROUP BY t.model, a.status ORDER BY t.model, a.status"
```

Export one JSON object per planned observation from a named run. A read transaction gives a consistent snapshot even during collection.

```sh
uv run --locked python -m src.export pilot > data/pilot.jsonl
```

Keep `trial_status` and `last_status` when analyzing results. Pending or failed trials have a null response. A completed trial may contain a refusal, a truncated answer or a provider filter. Report those outcomes separately from infrastructure failures. Preserve the original text when adding normalized labels. Local data is ignored by Git and no upload runs automatically.

## Study design

- [Question bank](config/questions.yaml) contains the exact prompts. Each forced choice has two explicit orderings, including reversed quoted answer labels where applicable. Q51 has one wording because exchanging the parties changes the scenario.
- [Models](config/models.yaml) fixes one [provider tag](https://openrouter.ai/docs/guides/routing/provider-selection) per model. Provider fallbacks and response caching are disabled. A base provider tag can cover several infrastructure variants. Inspect the returned provider and model fields before analysis.
- [Experiment settings](config/experiment.yaml) specify the phase sizes, spend thresholds, retry policy and shuffle seed. The seed shuffles the trial plan. Provider pacing and response times affect actual dispatch order. The scheduler honors Retry-After and retries transient transport errors, HTTP 408, 429 and 5xx responses. It pauses on fatal errors, cache hits, exhausted retries or missing cost for a completed observation.
- Smoke, pilot and main are separate samples. Do not pool them. A high frequency of one response describes the sampled endpoint and exact prompt under its default settings. Provider defaults can differ and change over time.


## Repeating collection

The original collection used the configured main pacing for the first 35,143 observations. Afterward the dispatcher allowed eight concurrent requests per model, capped at 20 per minute for GPT, Claude, Gemini and Kimi and 60 for the others, with rate-limit backoff. The standard runner retains its initial pacing throughout. The [provenance folder](dataset/provenance/) preserves the later dispatcher and the script used to classify four Alibaba output filters. Those scripts were specific to the original interrupted run. Do not run them as part of offline reproduction.

For an independent run, use a fresh database and the normal collection steps above. The seed controls trial shuffling only. Endpoint availability, defaults, scheduling and newly sampled replies may differ. The original run used the routes in config/models.yaml, including endpoints available under the account’s data-use settings. Record any route or model changes. Export to a new file and follow the [independent scoring instructions](analysis/README.md#independent-replication). Keep the compressed study dataset unchanged.


## License

The software is available under the [MIT License](LICENSE). Model-generated text in the dataset, examples and derived results is separate from the code license. See [dataset provenance](dataset/README.md#provenance).

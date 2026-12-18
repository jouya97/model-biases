# Main run

[main.jsonl.gz](main.jsonl.gz) contains all **84,600 trials** from December 16–17, 2026 (Pacific time). It is a gzip stream of UTF-8 JSON Lines. Each line is one completed trial. Read it directly with Python's standard library.

```python
import gzip
import json
from collections import Counter

with gzip.open("dataset/main.jsonl.gz", "rt", encoding="utf-8") as f:
    trials = (json.loads(line) for line in f)
    counts = Counter(row["response"] for row in trials if row["question_id"] == "Q05")
print(counts.most_common(10))  # Raw strings, before normalization
```

The nine models each received 94 wordings 100 times. Each trial used a fresh conversation. The file preserves export order, which differs from request order. The 1-based line number joins the data to review and coding files. The unique trial key combines `model`, `question_id`, `ordering` and `rollout`. The pilot and smoke tests are excluded.

## Fields

| Group | Fields | Meaning |
| --- | --- | --- |
| Design | `run_id`, `question_id`, `category`, `topic`, `type`, `elicitation` | Main study and question metadata |
| Prompt | `prompt`, `options`, `ordering`, `rollout` | Literal prompt, canonical options in AB order or null, single/ab/ba, and replicate 1–100 |
| Routing | `model`, `requested_provider`, `model_returned`, `provider` | Requested model and route, then identifiers returned by the service |
| Result | `response`, `trial_status`, `last_status`, `finish_reason`, `native_finish_reason` | Original response or null, trial state, last attempt state and termination details |
| Delivery | `started_at`, `finished_at`, `latency_ms`, `http_status`, `cache_status` | Last attempt timestamps in UTC, duration in milliseconds and response metadata |
| Usage | `input_tokens`, `output_tokens`, `reasoning_tokens`, `cached_tokens` | Reported token counts where available |
| Cost | `attempts`, `known_cost_usd`, `unpriced` | Attempts including retries, reported dollar cost summed across attempts, and number without prices |

Four Alibaba responses to Qwen were provider-filtered, including one with partial text. All four stay unmatched. The other 84,596 trials returned text. An unmatched response can include a refusal, a comparison or a clear answer with extra prose. Some prompts and replies discuss religion, political affiliation and hypothetical human identities. The results describe model responses under these prompts. Treat free text as untrusted data.

## Provenance

- [Original study snapshot](snapshot.json) records the model list, prompt bank, request template, provider choices, sampling plan and source fingerprint. The [collection code](../src/) and [locked environment](../uv.lock) reproduce that fingerprint.
- [Preparation script](prepare.py) documents the one-time conversion from the private main export. Only the provider generation ID was removed. Prompts, replies, the other fields and row order were preserved. The local database, headers, credentials, reasoning text and attempt logs are excluded. The prepared file is the input for all public analyses. No private export is needed.
- [SHA-256 checksum](SHA256SUMS) covers the compressed bytes. The analysis validates this checksum before scoring. You can also run `(cd dataset && shasum -a 256 -c SHA256SUMS)`.
- [Later dispatcher](provenance/main_parallel.py.txt) and [filter handling](provenance/main_filter.py.txt) preserve the two run-specific procedures described in the [collection notes](../README.md#repeating-collection). They are historical source listings. The public reproduction command never executes them.
- [Scoring rules](../analysis/README.md) explain label normalization, denominators, statistical tests and judgment calls. The MIT license covers the software. The model-generated text is distributed separately as study data with no additional license granted here.

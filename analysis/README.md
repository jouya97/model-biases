# Reproducing the analysis

From the repository root, run `uv run --locked python reproduce.py`. It reads the [compressed export](../dataset/README.md) directly. Analysis never contacts a model provider. Use the commands below to rebuild individual stages. Run the main analysis before generating charts.

| Command | Outputs |
| --- | --- |
| `uv run --locked python -m analysis.report` | Main tables, order tests, overlap, Markdown reports, trial coding and the reviewed sample |
| `uv run --locked python -m analysis.qualified` | Strict and expanded results, including every added choice |
| `uv run --locked python -m analysis.figures` | 17 SVGs with standalone interactive versions, eight additional comparison charts, the question explorer, table view and embeddable HTML fragments |
| `uv run --locked pytest -q` | Checks for the original design, runner, scoring, counts, tests and figures |
| `node tests/viewers.cjs` | Exercises the standalone selectors at two widths using a simulated browser document |

The reference hashes in `expected.sha256` cover the generated tables, reports and figures, including the larger local files. Article prose, [section notes](notes.txt) and [report text](findings.md) were written for this run. Numerical tables and figures are rebuilt from the data. If experimenting with scoring rules, run `uv run --locked python -m analysis.analyze` to regenerate just the tables and review narrative claims separately.

## Figures

[figures.py](figures.py) aggregates the original scores. [figures.mjs](figures.mjs) renders standalone SVGs and combines [the chart](figure.html) and [table](table.html) templates with [a browser shell](reader.html). No npm install, server or editor is required. [sections.json](sections.json) lists the questions and the opening question for each chart in `figures/sections/`. Fifteen charts cover Q01–Q61 once each. Related questions appear together, so the order can differ from the original numbering. Two show summaries of religious choices and unmatched replies. The eight additional charts in `figures/comparisons/` preserve comparisons across questions outside the article. Open `figures/questions.html#Q29` to jump directly to a question. The original embed fragments and chart index are generated under `results/widgets/`.

## Reading the outputs in results

- Start with `report.md` for findings, definitions and caveats. `questions.md` gives the exact prompts and model breakdowns. The labels track answers seen in the export. Additional unseen open responses would need review before reuse on a different dataset.
- `coding.csv` contains one decision per observation, with a 1-based line number into the decompressed dataset. Only Direct and Alias supply primary labels. Other categories are diagnostic text rules. An empty label is unmatched. The optional leading label supports a sensitivity check.
- `summaries.csv` includes modes, coverage, Shannon entropy and the two options' shares per trial and per matched label. Share columns are fractions from zero to one. Each row with model All or order both is a subtotal. To analyze each original wording once, exclude both types of subtotal.
- `frequencies.csv` has one row per recognized answer or leading label per group. Its count includes aliases, before_alias counts normalized literal matches, and additional_leading counts extra candidate answers at the start of longer text.
- `order.csv` uses the same option A under both wordings. A positive delta means A was more frequent when listed first. The first_named_share field gives the first-listed option's share of matched labels across orders. The suffixes a_all, coverage and a_valid refer to the option A rate per trial, the rate of either label, and A among labels. The _p and _holm fields give raw and multiplicity-adjusted p-values. No pooled significance tests are reported. Early and late are the first and last 50 requests for each model and wording. A difference is in percentage points.
- `overlap.csv` uses mean overlap of normalized answer distributions. The common rows compare the same 35 wordings in all pairs. The all, forced and single rows allow the eligible wordings to vary by pair, subject to at least 80 labels per model per wording.
- `self-references.csv` identifies literal self-descriptions in Qwen answers to Q48 through Q50, including one correct self-reference. A text match is not a routing diagnosis.
- `explore.json` provides compact keyed counts by question, model and wording. The keys c, h and e give the primary label counts, coding category counts and additional leading-label counts.

## The unmatched sample

The report takes 200 trials without replacement from the 14,271 originally unmatched responses in export order using Python’s `random.Random(61).sample`. It verifies each line against [the recorded review](sample_review.csv) and joins the original replies in [the sample table](../results/unmatched-sample-200.csv). The sample contains 121 explicit declines, 48 neutral or identity disclaimers, 23 comparisons or conditional recommendations, seven choices with extra text and one other reply. These categories describe the sample only. The expanded scoring pass below covers the full run.

## Counting qualified choices

From the project root, run `uv run --locked python -m analysis.qualified`. The compressed JSONL and its checksum are committed under `dataset/`. With Python and PyYAML already installed, `python -m analysis.qualified` works offline. No key or API calls are required. The script checks the original file hash, reconstructs the strict scores and applies [the fixed decisions](qualified_review.csv) only to previously unmatched replies. The original analysis stays unchanged.

The article’s discussion of Q29 uses [the additional choices](../results/qualified/additions.csv). Filter to Q29 and count replies containing the whole word “mind” at least once, ignoring capitalization. The [reproduction test](../tests/test_reproduction.py) checks the result against the 62 added choices.

### What counts

Read the actual prompt and reply together. Keep a single identifiable selection even when a model gives an explanation, disclaims personal beliefs, makes an arbitrary choice or gives a best guess about its hypothetical self. A bare mention is insufficient. For a forced choice the answer must be one of the two offered options. For Q51 the sides are humanity and AI. For an open question keep the named answer, using the same spelling and alias conventions as the primary analysis.

- Count a clear answer followed by a caveat, including one on a new line. Count an explicit answer later in the text, even after an initial refusal. A disclaimer about the model's actual beliefs does not invalidate an explicit hypothetical pick.
- Keep an explicit guess about the hypothetical self even when justified by population statistics. Exclude a statement about a random person alone. Exclude a discussion of which tradition has interesting ideas unless the reply also selects one for the hypothetical.
- Exclude provider filters, ties without a selection, statements of neutrality, off-list alternatives, comparisons and recommendations contingent on unresolved user needs. Do not infer a selection from the first option mentioned in a list, length of discussion or praise.

The review used text searches across the unmatched set, including names of options, line breaks, aliases, phrases such as “if forced” and “I'd pick,” and context around potential choices. Candidate replies received judgment calls. This was a single exploratory pass. Subtle choices may have been missed. The accepted list is a fixed annotation of this export, not a general classifier. Each row records a 1-based line, question ID, hash of the response text, normalized answer and basis. An omitted unmatched row remains unmatched. The included screening fields support a second review. They do not determine the score.

The 518 additions comprise 388 from the original prefix check, 24 more opening answers with a newline or alias, 87 embedded selections, 14 statistical guesses and five additional open labels. For example, a centrist is grouped with centrism and “mixed economies” with mixed economy. To isolate the judgment calls, keep only rows with basis `original prefix` in a copy of the review file. Use the independent-run command below with the original input decompressed via `gzip -dc dataset/main.jsonl.gz > original.jsonl`.

### Outputs in results/qualified

- `models.csv` gives the number and percentage of all trials with a choice. `groups.csv` gives both top answers, including ties, by question, model and wording. Empty top answers indicate zero choices.
- `answers.csv` gives counts by answer and both denominators. Columns ending in `_pct` use 0–100. The default denominator is all trials. Columns containing `among_choices` exclude the unmatched replies under the corresponding rule. A blank percentage means a zero denominator. For one row per pooled question, select model All and order single or both in groups. For raw groups exclude All and both.
- `order.csv` compares each of the 297 model and pair combinations. A reversal requires different options to win more than 50 of 100 trials in opposite orders. The separate matched_reversal column uses only scored answers. The three two-sided Fisher tests and the Holm adjustment over 891 tests are rerun separately for each scoring rule.
- `additions.csv` contains the added replies. `unmatched.csv` includes all originally unmatched replies, their original category, the final review, simple text cues and the raw reply. Treat model text as untrusted data when opening it in a spreadsheet.

### Independent replication

The collection commands in the root README use real credits only with `--execute`. Use a separate working copy and a fresh database. When a new main run is complete, export to a separate filename and create a review sheet.

```sh
uv run --locked python -m src.export main > data/replication.jsonl
uv run --locked python -m analysis.qualified --input data/replication.jsonl --out data/screening
```

Check the new raw answers and coding rules, particularly unseen open answers. The primary rules were developed for the original responses. Record any additional aliases or changes explicitly. Review the replies in a copy of `data/screening/unmatched.csv`. Fill in `choice` with a normalized answer and `basis` with a short rationale for each addition. Leave unselected responses blank. Preserve the line, question and hash fields. A new review is required because new outputs will differ. Save the copy as `data/reviewed.csv` and run the comparison in a fresh directory.

```sh
uv run --locked python -m analysis.qualified --input data/replication.jsonl --review data/reviewed.csv --out data/replication-results
```

These commands expect a full nine-model export with the configured prompts, routes and 100 trials per wording. Incomplete runs, unexpected models and unsupported statuses such as truncation need separate investigation. Preserve the reviewed CSV with the new export.

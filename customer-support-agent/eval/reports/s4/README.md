# Sprint 4 empirical evidence — 15/12/2026

All HTTP eval runs use synthetic ShopX data on the same local Windows environment, real
Ollama qwen2.5:3b, E5 snapshot and 100 fixed-seed orders. See [Evaluation Report](../../../docs/EVAL_REPORT.md)
for method, limitations, selected candidate and release gates.

## Reading the artifacts

Each run contains:

- `metadata.json`: commit, prompt, model label, KB and dataset hashes, local HTTP endpoint.
- `experiment.json`: model digest, embedding revision, config file SHA, hardware, fixture and protocol.
- `results.jsonl`: 65 responses/checks for 60 cases, with failed turns retained.
- `report.md`: deterministic HTTP report. An eval exit code of 1 means one or more cases failed.
- `traces.jsonl`: one sanitized trace per response, matched by trace ID. Excludes session ID,
  raw provider output, database files, and logs unrelated to an eval turn.

`compare-*/comparison.json` summarizes matched runs; `comparison.csv` contains per-case/turn
changes and latencies. Reproduce comparisons with `python -m eval.compare_runs BEFORE AFTER --out NEW_DIR`.
The historical runs are preserved even when the configuration was rejected. The same-model
`self-judge` and `self-judge-structured` artifacts demonstrate the unstructured grading error and
structured grading results; neither is independent, approved human-calibrated acceptance.
The CSV human review templates have blank scores. Use the most recent candidate's template for
actual human grading; do not combine rows with different fingerprints.

`structured-v3-review` repeats the final configuration after the review fixes in #249 and #252.
It is a regression check only: human grading stays on the `structured-v3-final` template, whose
answers the reviewers are already scoring.

`cache-benchmark.json` compares a full and reuse index rebuild with identical KB/revision; equality
is checked via SHA-256 of arrays and metadata. This measures ingestion time, not chat p95.

Do not use deterministic contract pass rate as correctness, or observed p95 as formal NFR-06.
No real customer data or credentials are included.

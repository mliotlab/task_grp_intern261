# ERA-72 research lifecycle extension

The API baseline #209 is merged. Use a development/test stack with real workers and a text PDF
containing privileged-account policy. Warm the E5 model before timing; ensure the API and
workers use the declared LLM/embedding configuration. Use mock LLM first to verify plumbing.

```powershell
$env:ERA_LOAD_MODE="research"
$env:ERA_LOAD_PDF="C:\path\to\policy.pdf"
$env:ERA_LOAD_REPORT="loadtest/results/research.json"
python -m locust -f loadtest/research.py --headless --host http://localhost:8000 -u 2 -r 1 -t 5m --stop-timeout 220 --csv loadtest/results/research --html loadtest/results/research.html
```

Each user creates/ingests its own collection before measuring repeated jobs, then deletes that
collection on stop. Only newly created synthetic collections are deleted. Accounts remain.
NFR-03 uses p95 `finished_at - created_at` ≤180 seconds, including queue/retries; it never uses
`updated_at`. First queue wait and recorded `processing_ms` are separate metrics. Processing is
a lower bound when a worker attempt was lost, as documented in DESIGN 6.4.
Failed/cancelled/timed-out/malformed jobs, abstentions without citations and incomplete five-step
pipelines fail the run. Both measured HTTP endpoints also need
≥20 samples and p95 ≤300 ms; research totals need ≥20 successes. Increase duration as needed.
Ingestion setup is not a 100-page benchmark: use the separate ERA-62 results for that target.

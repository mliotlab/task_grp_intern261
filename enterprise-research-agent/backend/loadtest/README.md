# ERA-72 API load baseline

Run only against a development/test stack. Each Locust user creates a synthetic account and
reads its own `/v1/auth/me`, `/v1/collections`, `/v1/research`; credentials are not saved.
Before timing, each account seeds 3 collections and 50 synthetic research jobs and waits for
terminal job states. Measured lists use nonzero offsets (collections: limit 2/offset 1;
research: limit 20/offset 20); empty/underfilled pages fail. JSON `dataset` records seeded
account/collection/job counts and per-account volumes. Setup is excluded from latency gates.
Use a disposable mock-LLM test stack: seed jobs contain no documents and do not certify report
quality or realistic report sizes. Collections/jobs are deleted on stop; synthetic accounts remain.
Install `pip install -e ".[dev,load]"` from `backend`. Create `loadtest/results` first.

```powershell
$env:ERA_LOAD_MODE="api"
$env:ERA_LOAD_ENVIRONMENT="dev"
$env:ERA_LOAD_HARDWARE="describe the target server CPU/RAM"
$env:ERA_LOAD_REPORT="loadtest/results/api.json"
python -m locust -f loadtest/api.py --headless --host http://localhost:8000 -u 2 -r 1 -t 2m --csv loadtest/results/api --html loadtest/results/api.html
```

Rate limiting (`RATE_LIMIT_*`, S4-N01) stays on by default: setup registers and logs in every
Locust user from one IP and the API mode creates 50 jobs per user, so above 10 users start the
API with higher limits or `RATE_LIMIT_ENABLED=false` and note it in the report.

The JSON reports endpoint count/failures/p95, client platform, declared target environment,
hardware and model configuration. Startup/auth traffic is labelled `setup/` and excluded from
the p95 gate; any setup or workload failure still fails the run. Pass requires at least 20
samples **per endpoint**, no errors and p95 ≤300 ms. A run without samples cannot pass.
Increase duration if setup/ingestion leaves too few samples. This baseline does not measure
research jobs or ingestion; JSON lists unmeasured scopes. Results describe only the configured
load/target, not a production SLA. Do not infer real-model performance from a mock-LLM stack.

Commit the reviewed summary and environment description in a separate evidence PR; keep raw
reports ignored. Pin the tested commit SHA in that evidence and rerun after pipeline changes.
Research lifecycle measurements are added by the separate ERA-72 research batch.

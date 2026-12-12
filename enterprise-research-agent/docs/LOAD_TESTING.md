# ERA-72 load measurements on GitHub Actions

Merge the ERA-72 API baseline and research extension before this workflow. After the workflow
is on main, open **Actions → ERA load measurement (manual) → Run workflow** and choose 1–4 users.
API/research duration defaults to 5 minutes each; choose 10 minutes when setup/slow jobs leave
too few samples. Locust includes setup in that wall-clock duration. The run builds isolated
Docker API/workers/Postgres/Redis with an E5 warmup and synthetic policy PDF.
API setup creates 3 collections/50 synthetic history jobs per user and waits for them to settle;
nonempty paginated list responses are required. Reports include seed volume. This no-document
history fixture measures list query overhead; research separately uses the text PDF/report flow.

Download `era-load-measurements` from the run's Artifacts. JSON records p95, sample/failure counts,
environment, commit and declared model/hardware settings; HTML/CSV give Locust details. Below
20 samples per endpoint/job or any error makes the run fail. The minimum duration is not a
guarantee of enough samples; increase duration for a slow target.

This CI run uses **mock LLM with real E5/DB/queues**. It proves stack performance in that declared
environment, not production/Gemini latency or report quality. For real-model acceptance, run the
same scenarios against a dedicated test target and record its configuration/concurrency.
The ingestion setup PDF is not a 100-page benchmark; retain ERA-62 evidence for that criterion.

Before closing NFR-03, publish a small evidence PR with the target commit, run link, hardware,
provider/model settings, requests/users/duration, error counts and p95 for every measured scope.
Never substitute unit/HTTP-fixture results for real backend measurements.

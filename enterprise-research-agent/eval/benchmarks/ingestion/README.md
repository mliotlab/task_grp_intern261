# ERA-62 — Ingestion Performance Benchmark

This benchmark measures the production document-ingestion pipeline against **NFR-03: ingest a 100-page PDF in no more than 120 seconds**.

It compares the configured local embedding provider (`intfloat/multilingual-e5-small`) with Gemini (`gemini-embedding-2`) using the same 100-page PDF fixture and the same parsing and chunking configuration.

## Benchmark implementation

The runner is [`benchmark_ingestion.py`](./benchmark_ingestion.py). It reuses the production `process_document()` entry point rather than implementing a second version of parsing, chunking, embedding, or persistence.

For each run, the runner:

1. Validates that the input is a 100-page PDF.
2. Creates temporary `User`, `Collection`, and queued `Document` records in PostgreSQL.
3. Calls `process_document()` directly, bypassing RQ enqueue and queue-wait time.
4. Reads the final document status and persisted chunk count.
5. Writes a JSON result and a log file under `eval/benchmarks/ingestion/results/`.
6. Deletes the benchmark document, chunks, collection, and user from PostgreSQL.

The PostgreSQL database must be reachable and the input PDF must be accessible from the machine running the command. An RQ worker is not needed because the runner calls the production task function directly.

## Run the benchmark

Run commands from the `backend/` directory so the application loads the expected environment configuration.

### Local embedding

```bash
EMBEDDING_PROVIDER=local python ../eval/benchmarks/ingestion/benchmark_ingestion.py \
  /tmp/era62/NIST-SP-800-34r1-upd1-100p.pdf
```

### Gemini embedding

```bash
EMBEDDING_PROVIDER=gemini python ../eval/benchmarks/ingestion/benchmark_ingestion.py \
  /tmp/era62/NIST-SP-800-34r1-upd1-100p.pdf
```

For Gemini, `GEMINI_API_KEY` must be configured in the environment or application `.env` file. The provider override on the command line selects the provider for that run without editing `.env`.

Each run prints its JSON result and writes files similar to:

```text
eval/benchmarks/ingestion/results/
├── <timestamp>-local.json
├── <timestamp>-local.log
├── <timestamp>-gemini.json
└── <timestamp>-gemini.log
```

The runner exits with code `0` when ingestion reaches `ready` and the measured `total_seconds` is at or below 120 seconds. It exits with code `1` when NFR-03 is not met (or the run does not complete successfully). A non-zero exit code can therefore indicate a completed benchmark that failed the performance target; inspect the JSON result to distinguish that from an ingestion error.

## Measurement definitions

| Metric | Definition |
|---|---|
| `parse_seconds` | Time spent extracting page text from the PDF. |
| `chunk_seconds` | Time spent applying the configured chunking strategy. |
| `embed_seconds` | Time spent embedding all chunks. This includes rate-limit and retry waits. |
| `rate_limit_wait_seconds` | Cumulative time spent waiting for the application's rolling-window embedding quota. |
| `retry_wait_seconds` | Cumulative sleep time after retryable Gemini HTTP 429 responses. |
| `persist_seconds` | Time spent deleting/replacing chunks, inserting embeddings, and committing the document as ready. |
| `total_seconds` | Production task elapsed time, from the beginning of `_process_document()` through successful persistence. This is the value used for the NFR-03 pass/fail decision. |
| `pipeline_seconds` | Wall-clock time around the direct `process_document()` call in the runner. It is a cross-check of `total_seconds` and includes the small wrapper overhead. |
| `embedding_chunks_per_second` | Persisted chunk count divided by `embed_seconds`. |

`rate_limit_wait_seconds` and `retry_wait_seconds` are **subsets of** `embed_seconds`; do not add them to `embed_seconds` or `total_seconds` a second time.

The application's Gemini limiter is a process-local rolling 60-second window. Its wait metric records time spent waiting for the configured application-side limit; it does not independently measure or prove Google's account/project quota.

## Recorded benchmark results — 2026-12-03

### Input and environment

| Item | Value |
|---|---|
| PDF | `NIST-SP-800-34r1-upd1-100p.pdf` |
| Pages | 100 |
| File size | 657,990 bytes |
| SHA-256 | `32d9c29d8899b2c26be7cd145153e582db9f1cc11ba62245c573286373d769ec` |
| Chunks produced | 366 (both runs) |
| OS | macOS 27.0.1 |
| Architecture | Apple Silicon / `arm64` |
| CPU cores reported | 8 |
| RAM reported | 8 GiB |
| Python | 3.13.9 (Anaconda build) |

### Configuration shared by both runs

| Setting | Value |
|---|---:|
| Embedding dimension | 384 |
| Embedding batch size | 32 |
| Application embedding limit | 80 texts/minute |
| Chunk strategy | `advanced` |
| Chunk size | 1,000 characters |
| Chunk overlap | 150 characters |

Provider-specific models:

- Local: `intfloat/multilingual-e5-small`
- Gemini: `gemini-embedding-2`

### Results

| Metric | Local | Gemini |
|---|---:|---:|
| `pipeline_seconds` | **34.090 s** | **304.590 s** |
| `total_seconds` | 34.087 s | 304.588 s |
| Parse | 0.371 s | 0.442 s |
| Chunk | 0.005 s | 0.006 s |
| Embed | 33.163 s | 303.848 s |
| Rate-limit wait | 0.000 s | **280.107 s** |
| Retry wait | 0.000 s | 0.000 s |
| Persist | 0.532 s | 0.275 s |
| Embedding throughput | 11.036 chunks/s | 1.205 chunks/s |
| Document status | `ready` | `ready` |
| NFR-03 (≤120 s) | **PASS** | **FAIL** |

The Local run completed in approximately 34.1 seconds, meeting NFR-03 with about 85.9 seconds of headroom. The Gemini run completed successfully at the ingestion level (`status: ready`) but exceeded the NFR-03 time target by approximately 184.6 seconds.

The Gemini limiter wait accounted for approximately **92.0% of the measured pipeline time**. Subtracting the measured limiter wait from `embed_seconds` leaves approximately 23.74 seconds for the remaining embedding work. No retry wait was recorded in this run.

With 366 chunks and an application-side limit of 80 texts/minute, the simple quota-throughput lower bound is:

```text
366 chunks / 80 texts per minute × 60 seconds = 274.5 seconds
```

This is already above the 120-second target, before accounting for API processing and the rest of the ingestion pipeline. A theoretical rate of at least 183 texts/minute would be needed to process 366 chunks in 120 seconds, even with no other overhead. This calculation is a planning estimate, **not** a recommendation to raise the configured limit: any change must be checked against the actual Gemini quota assigned to the project/model.

## Interpretation and limitations

- These are **one observed run per provider**, not repeated trials. Treat them as an initial baseline, not a statistically stable performance guarantee.
- Both runs used the same PDF SHA-256, page count, chunk count, chunking strategy, and machine configuration. The runs occurred separately; background system load and other runtime variation were not controlled.
- `embed_seconds` includes provider initialization and embedding work. For Local, the lazily initialized sentence-transformer model is loaded on the first use in the benchmark process, so the recorded time includes that first-load cost.
- The Gemini rate limiter is process-local. Its configured value is an application-side control and may not represent the provider's complete quota policy or limits shared across multiple worker processes.
- The Gemini result reached `ready`; its NFR-03 failure is a performance failure, not a parsing, embedding, or persistence failure.
- Preserve the raw JSON and log files alongside this README so the results can be reviewed and reproduced.

## Conclusion

For this 100-page PDF on the recorded Apple Silicon environment, the Local embedding configuration met NFR-03. Gemini completed ingestion but did not meet the 120-second target with the current application-side limit of 80 texts/minute; rate-limit waiting was the dominant contributor. Further Gemini optimization must be evaluated against the actual project quota rather than by arbitrarily increasing the local limiter.

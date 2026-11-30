# ADR-0002: Job Queue for Ingestion and Research

**Status:** Accepted — approved by mentor  
**Date:** 18/11/2026 · **Updated:** 28/11/2026  
**Deciders:** ERA team and mentor

## Context

The Enterprise Research Agent (ERA) performs background operations that may take seconds to minutes, including document ingestion and research execution. These operations must run outside the API request lifecycle so that API requests remain responsive and background processing can be handled independently.

Under **FR-02**, uploaded documents are processed asynchronously through parsing, chunking, embedding generation, and persistence. The application exposes document lifecycle states such as `QUEUED`, `PROCESSING`, `READY`, and `FAILED`.

Under **FR-05**, research requests trigger a multi-step pipeline that retrieves evidence and generates reports with citations. These tasks must execute in background workers rather than keeping HTTP requests open until the research is complete.

The queue architecture must support the following requirements:

- **NFR-03:** Long-running background operations must not block API request handling.
- **NFR-04:** Background jobs must support bounded retries, idempotent processing, and recovery when workers restart.
- **NFR-06:** Request and job execution must be traceable through structured logs containing `request_id`, `job_id`, and execution timing.
- **NFR-08:** The services must be deployable through Docker Compose and included in the CI deployment workflow.

The existing ERA architecture uses PostgreSQL as the source of truth for application entities and business lifecycle states. Redis and RQ are used to dispatch and execute background jobs.

The queue must coordinate job execution without becoming the authoritative storage for document or research-job state.

### Decision Drivers

- Keep long-running ingestion and research operations outside API request handling.
- Support bounded retries and recovery from worker interruptions.
- Preserve PostgreSQL as the source of truth for application state.
- Separate ingestion and research workloads so they can be monitored and scaled independently.
- Propagate `request_id` and `job_id` across API, queue, and worker execution.
- Reuse existing Python and Docker Compose infrastructure.
- Minimize operational complexity within the project's implementation timeline.

## Options Considered

### Option A — Redis + RQ (Selected)

Redis provides the queue backend, while RQ provides the Python API for enqueueing functions and executing them in separate worker processes.

**Advantages**

- RQ supports ordinary importable Python functions as background jobs.
- Redis is already part of the ERA infrastructure, so no additional broker service is required.
- Named queues allow ingestion and research workloads to be separated.
- RQ supports job lifecycle tracking, failure registries, timeouts, and configurable retry policies.
- Worker processes can be deployed and scaled independently.
- Its relatively simple programming model is suitable for the current project scope.

**Limitations**

- RQ provides fewer advanced workflow orchestration features than Celery.
- Redis availability and persistence affect queued job metadata.
- Jobs may be executed again after retries or recovery, so task implementations must be idempotent.
- Delayed retries require the RQ scheduler to be enabled on workers.
- RQ's default pickle serializer requires Redis and all queue producers to be treated as trusted. Deserializing an untrusted pickle payload can execute arbitrary code in the worker process.

### Option B — Redis + Celery

**Advantages**

- Celery provides richer distributed-task capabilities, including routing, scheduling, rate limits, chains, groups, and chords.
- Redis can be reused as the broker.
- More suitable for complex workflows and advanced task orchestration.

**Limitations**

- Requires more configuration and operational concepts than the current ERA workflows need.
- Introduces migration and implementation overhead despite the existing RQ-based worker architecture.
- Its additional capabilities are not currently justified by the project's scale and timeline.

### Option C — Redis + arq

**Advantages**

- Native asyncio support.
- Lightweight integration with asynchronous Python applications.
- Supports job scheduling and retry behavior.

**Limitations**

- Requires the team to adopt an asynchronous execution model throughout the relevant worker code.
- Smaller ecosystem and less existing project experience compared with RQ.
- The additional asynchronous complexity is not necessary for the current ingestion and research workloads.

## Decision

The ERA system will use **Redis as the queue backend and RQ as the Python job-queue library** for asynchronous document ingestion and research processing.

The decision is detailed as follows.

### Queue Separation

The application will use two named Redis-backed RQ queues:

- `ingestion` — document parsing, chunking, embedding generation, and persistence.
- `research` — research pipeline execution, including retrieval and report generation.

The API enqueues jobs and returns without waiting for worker execution.

### Worker Architecture

Ingestion and research will run as two separate worker services in Docker Compose:

- `worker-ingestion` listens to the `ingestion` queue.
- `worker-research` listens to the `research` queue.

Both workers use the backend application image and shared configuration, but execute separate RQ worker processes.

Example commands:

```bash
rq worker ingestion --url "$REDIS_URL" --with-scheduler

rq worker research --url "$REDIS_URL" --with-scheduler
```

The scheduler is enabled because the current retry configuration uses delayed intervals. Each worker must be started with scheduler support to process scheduled retries.

The separation allows ingestion and research workloads to be monitored and scaled independently without changing the API architecture.

### Job Payload and Identification

Queue arguments must contain stable identifiers and small control parameters only.

Examples:

- `document_id` for ingestion jobs.
- `research_job_id` for research jobs.
- `request_id` for request tracing.

Large document contents, uploaded binaries, embedding batches, and report payloads must not be copied into Redis job arguments. Workers retrieve the required data from the designated storage and PostgreSQL records.

The database entity ID is used as the corresponding RQ job ID where appropriate, allowing the application to identify and manage related queue executions.

Job identity alone does not guarantee idempotency. Worker functions and database operations must remain safe when the same task is retried or re-enqueued.

### PostgreSQL as the Source of Truth

PostgreSQL remains the authoritative source for business and application state:

- `documents.status` stores document ingestion state.
- `research_jobs.status` stores research execution state.
- `research_jobs.steps` stores research progress.
- Related error and result fields store the outcome of processing.

RQ job states and registries are operational execution metadata. The API must retrieve user-visible document and research-job states from PostgreSQL rather than relying exclusively on Redis or RQ status.

### Retry Policy and Failure Handling

Transient job failures will use bounded retries:

```python
Retry(max=2, interval=[10, 30])
```

This allows up to two retries after the initial attempt, with delays of 10 seconds and 30 seconds.

The retry policy applies to recoverable failures. Permanent input or validation errors should not be retried.

The corresponding PostgreSQL business state must reflect the actual processing outcome:

- When a transient failure occurs and retry attempts remain, the worker records the error from the failed attempt and changes the business state back to `QUEUED`.
- The job remains in `QUEUED` while waiting for its scheduled retry. This is a non-terminal state, not an active processing state.
- When the next attempt is claimed, the worker transitions the document to `PROCESSING` or the research job to `RUNNING`.
- A permanent failure may be marked `FAILED` immediately when it is determined to be non-retryable.
- A retryable job is marked `FAILED` only after all configured retries have been exhausted.

For research jobs, the previous attempt's error and step information may remain available while the job is queued for retry. They are reset when the next attempt is successfully claimed.

The worker implementation must avoid marking a document or research job as `FAILED` on every intermediate exception before RQ has completed its retry policy.

### Worker Recovery and Reconciliation

Worker restart and Redis data loss are separate failure scenarios.

RQ maintains job execution information in Redis registries, but worker restart alone must not be treated as a guarantee that every interrupted job will automatically resume.

The application will use a **reconciliation mechanism (reconciler)** as defined in the Design Doc, Section 4.5.

The reconciler is responsible for identifying database jobs that remain in queued or processing states without corresponding active queue execution and safely re-enqueueing them or marking them for recovery according to the defined recovery rules.

The reconciler is the selected application-level recovery mechanism for the current scope. A transactional-outbox implementation is not required by this decision.

### Request Tracing

The API must propagate `request_id` to the corresponding RQ job through job metadata.

Workers must retain the request correlation information and include it in structured logs together with:

- `request_id`
- `job_id`
- Processing step
- Execution duration
- Final job outcome

This allows a request to be traced from API submission through queue execution and worker completion.

### Redis Configuration and Persistence

Redis must:

- Be accessible only through the private application network.
- Use environment-based connection configuration such as `REDIS_URL`.
- Keep credentials and secrets outside source control.
- Have persistence configured according to the expected recovery requirements.

AOF with `appendfsync everysec`, together with periodic RDB snapshots, is the initial recommended persistence profile.

The final persistence policy must be validated against the deployment's recovery-point and latency requirements.

Redis persistence, worker recovery, and PostgreSQL business-state consistency must be tested as separate concerns.

## Consequences

### Positive

- Long-running ingestion and research operations execute outside API request handling.
- Existing Redis infrastructure and Python worker code can be reused.
- Separate worker services provide independent monitoring and scaling for ingestion and research.
- PostgreSQL remains authoritative for document and research-job state.
- Bounded retry policies support recovery from transient failures.
- The reconciler provides an application-level recovery path for interrupted or missing queue executions.
- Request tracing remains consistent across API, queue, and worker execution.
- The architecture avoids introducing another broker service.

### Negative / Risks

- Redis becomes an operational dependency for dispatching background jobs.
- Redis data loss may remove pending queue metadata and require reconciliation.
- RQ has fewer advanced workflow orchestration capabilities than Celery.
- Retries and recovery may execute a job more than once; worker operations must be idempotent.
- Separate worker services increase the number of Docker Compose services to configure and monitor.
- Delayed retries depend on scheduler-enabled workers.
- The default RQ pickle serializer can execute arbitrary code when malicious or untrusted pickle payloads are deserialized. Redis must therefore remain private and accessible only to trusted application components.
- Reconciliation may introduce recovery delays and requires careful validation against concurrent job execution.

### Operational Responsibilities

- Configure `worker-ingestion` and `worker-research` as separate Docker Compose services.
- Enable the RQ scheduler on workers that process delayed retries.
- Set explicit job timeouts and a maximum of two retries for transient failures.
- Keep job arguments small and use stable database identifiers.
- Propagate `request_id` through RQ job metadata.
- Ensure worker task implementations are idempotent.
- Preserve PostgreSQL as the source of truth for user-visible application state.
- Ensure intermediate retry failures do not prematurely transition business records to terminal `FAILED` states.
- Monitor Redis health, queue depth, worker heartbeats, scheduled jobs, and failed-job registries.
- Test graceful worker shutdown, forced worker termination, retry behavior, and Redis restart separately.
- Implement and test the reconciler described in Design Doc Section 4.5.
- Configure Redis authentication, network isolation, persistence, and backup procedures.
- Restrict Redis access and job production to trusted services because of the default pickle serializer.
- Verify that the API returns promptly after enqueueing rather than waiting for background execution.

## Revisit This Decision When

Reconsider RQ if ERA requires:

- Complex task graphs or cross-service workflows.
- Advanced broker-level routing or delivery guarantees.
- Substantially higher task throughput or more advanced worker management.
- Non-Python job consumers.
- Streaming progress or orchestration capabilities that cannot be reasonably supported by the current worker architecture.

At that point, compare Celery with Redis, RabbitMQ, and managed queue services using measured workload requirements and operational complexity.

## References

- [Design Doc — Enterprise Research Agent](../DESIGN.md), especially Sections 3.1, 4.3, and 4.5.
- [ADR-0001 — Architecture Decision Records](0001-record-architecture-decisions.md).
- [RQ Documentation — Overview](https://python-rq.org/docs/).
- [RQ Documentation — Workers](https://python-rq.org/docs/workers/).
- [RQ Documentation — Scheduling](https://python-rq.org/docs/scheduling/).
- [RQ Documentation — Exceptions and Retries](https://python-rq.org/docs/exceptions/).
- [Redis Documentation — Persistence](https://redis.io/docs/latest/operate/oss_and_stack/management/persistence/).
# Research job controls (FR-10)

Open a job from its research URL. **Cancel job** is available while queued/running and asks for
confirmation. **Retry job** is available only after failure. Completed/cancelled jobs have neither.

While a request is pending the control is disabled. After success, the UI fetches the current
job and resumes polling where appropriate. If another worker/tab changes the state (409), the
UI shows the API message and refreshes; it never repeats the POST automatically.

Backend dependency: ERA-58 / PR #154 implements `POST /v1/research/{id}/cancel` and `/retry`.
#154 is merged on main. Validate this frontend against that deployed version; local mock success
is not integration acceptance. ERA-81 timing fields distinguish creation, worker start/finish
and recorded worker time; the UI never uses `updated_at` as completion time.
Worker time is shown only when `finished_at` exists. Queued/running jobs hide it, including
after manual retry when `processing_ms` still contains previous attempts.
A running worker may stop at a step boundary after cancellation; the API status is authoritative.

Run `npm run test -- --run src/components/JobActions.test.tsx` from `frontend` for focused checks.

The progress view reserves all five stages (plan/retrieve/extract/write/verify) before the API
reports each stage, and follows an explicit running stage when present. A 404/409 refreshes the
job without repeating the action; a 401 clears the session and returns to sign-in.
Export requires succeeded status and nonblank Markdown. Print uses block flow so long reports
remain readable across pages; source text and filenames wrap inside the panel on narrow screens.

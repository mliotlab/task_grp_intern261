# Research history (FR-08)

Sign in and choose **History** in the main navigation (`/history`).
The page lists your research jobs newest first; select a question to reopen its report or progress.

- Search matches question text, ignoring case. Leading/trailing spaces are removed.
- `%` and `_` are literal search text, not SQL wildcards; `&` is safely URL-encoded.
- Search/page state is stored in the URL, so opening a report and pressing Back restores it.
- If another tab removes jobs, an out-of-range page returns to the last available page.
- Results use server pagination: 20 jobs per page. A new search returns to the first page.
- Empty results and request failures are shown explicitly; **Try again** repeats only the GET.
- Authentication and ownership remain enforced by the API; no other user's history is cached locally.

The UI uses `GET /v1/research?q=...&limit=20&offset=...` (ERA-57).
Run `npm run test -- --run src/pages/HistoryPage.test.tsx` from `frontend` for focused checks.

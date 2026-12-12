# Documentation – Enterprise Research Agent

Templates: [`/docs/templates`](../../docs/templates/).

| Document | Path | Due | Status |
|---|---|---|---|
| Product Requirements | `PRD.md` | Sprint 1 | Merged PRD v1 |
| Design Doc v0 → v1 | `DESIGN.md` | Sprint 1 → 2 | Merged Design v1; updated per feature PR |
| API contract (generated) | `api/openapi.yaml` | continuous, checked in CI | Generated contract, checked in backend CI |
| ADRs | `adr/` | as decisions are made | 8 records (0001–0005, 0007, 0009, 0010) |
| Test Plan | [`TEST_PLAN.md`](TEST_PLAN.md) | Sprint 3 | Merged #162; v1.2 follow-up #210 refreshes main baseline, automation and open PR evidence |
| Evaluation Report | `EVAL_REPORT.md` | Sprint 3 | ⬜ |
| Load test results (Locust) | `reports/load-test.md` | Sprint 3 | ⬜ |
| Release Notes · Runbook · Postmortem | `RELEASE_NOTES.md` · `RUNBOOK.md` · `POSTMORTEM.md` | Sprint 4 | ⬜ |
| Weekly Status Reports | `reports/WSR-S<n>.md` | Every Friday | ⬜ |

ADR-0003/0004/0005/0007/0009/0010 are already recorded. ADR-0006 (polling vs SSE) remains a possible future decision.

ERA-84: [Runbook](RUNBOOK.md) covers startup, migrations, backup/restore and incident handling.
External fresh-clone ≤15-minute acceptance and restore execution evidence remain pending.

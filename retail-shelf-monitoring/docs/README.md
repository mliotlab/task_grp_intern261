# Documentation – Retail Shelf Monitoring

Templates: [`/docs/templates`](../../docs/templates/).

| Document | Path | Due | Status |
|---|---|---|---|
| Product Requirements | `PRD.md` | Sprint 1 | ⬜ |
| Design Doc v0 → v1 (incl. row/gap/fill-rate algorithm) | `DESIGN.md` | Sprint 1 → 2 | 🟨 Draft; architecture and open decisions documented |
| ADRs | `adr/` | as decisions are made | 🟨 1 accepted, 4 proposed |
| Model Card | `../models/<version>/MODEL_CARD.md` | Sprint 3 | ⬜ |
| Test Plan | `TEST_PLAN.md` | Sprint 3 | ⬜ |
| Evaluation Report (mAP, gap P/R, latency, gap labeling rules) | `EVAL_REPORT.md` | Sprint 3 | ⬜ |
| Release Notes · Runbook · Postmortem | `RELEASE_NOTES.md` · `RUNBOOK.md` · `POSTMORTEM.md` | Sprint 4 | ⬜ |
| Weekly Status Reports | `reports/WSR-S<n>.md` | Every Friday | ⬜ |
| Dataset EDA Report (`sku110k-shelf-v2`) | `reports/sku110k_eda.md` | Sprint 1 | ✅ |
| Pretrained Baseline Report (`yolo26s`) | `reports/baseline_yolo26s.md` | Sprint 1 | ✅ |
| YOLO26s Fine-Tuning Report (`sku110k-shelf-v2`) | `reports/finetune_yolo26s.md` | Sprint 2 | ✅ |
| YOLO26s Fine-Tuning v2 Report (`sku110k-shelf-v2`) | `reports/finetune_yolo26s_v2.md` | Sprint 2 | ✅ |

Current ADRs: `0001-record-architecture-decisions` (Accepted), `0002-gap-detection-rule` (Proposed), `0003-post-processing-rule` (Proposed), `0004-yolo26s-finetuning-strategy` (Proposed, amended by ADR-0007), `0007-yolo26s-finetuning-v2-strategy` (Proposed; `0005`–`0006` reserved on `feat/139-rsm-postprocess-gap-v2`).
Suggested next ADRs: `0005-database-sqlite-vs-postgres`, `0006-detector-model-and-license`, `0007-experiment-tracking`.

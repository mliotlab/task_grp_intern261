# Weekly Status Report – Sprint 2 (23/11 – 05/12/2026)

**Project:** Retail Shelf Monitoring (RSM) · **Scrum Master:** Trần Tất Nguyên · **Status:** 🟡 Amber

## 1. TL;DR

Sprint 2 delivered the walking skeleton (analyze/alert API, PostgreSQL persistence, post-processing v1, Docker Compose + CI smoke test, Design Doc v1) and a fine-tuned YOLO26s (`val_spike50` mAP@0.5: 0.3753 pretrained baseline → 0.9250; full `val` mAP@0.5: 0.9335). Not finished: post-processing v2 (#139) is researched and awaiting team/mentor feedback, and the real YOLO weights are not yet wired into the API (#144). Needed: feedback on ADR-0005/0006 and the post-processing v2 approach.

## 2. Sprint goal and outcome

**Goal:** Deliver the walking skeleton from image upload through detector, post-processing, persistence, and a Dockerized API response.
**Outcome:** **Partially achieved** — API, persistence, post-processing v1, Docker/CI and fine-tuning are done; the API still runs against a fake detector in tests (#144), and post-processing v2 / Sprint 2 ADRs (#139, #47) remain open.

## 3. Work progress

| Issue | Owner | Status | PR | Notes |
|---|---|---|---|---|
| #40 [FR-01][FR-06][FR-07] Implement analyze, health, and alert API endpoints | Nguyên | Done | [#91](https://github.com/mliotlab/task_grp_intern261/pull/91) | `POST /v1/analyze`, alert list/resolve; validates uploads, stores original + annotated images, hands off to persistence. Uses a fake detector in tests. |
| #41 [FR-04][FR-05][FR-07] Persist analysis history and alerts | Nguyên | Done | [#73](https://github.com/mliotlab/task_grp_intern261/pull/73) | SQLAlchemy models, image storage, alert lifecycle (`no_detection` / `low_fill`, UTC `resolved_at`). |
| #42 [FR-03][FR-04] Post-processing v1 | Phú | Done | [#66](https://github.com/mliotlab/task_grp_intern261/pull/66), [#81](https://github.com/mliotlab/task_grp_intern261/pull/81) | Row clustering, gap detection, fill rate, StoreROI, rescaling; #81 adds valid-set gap evaluation script and report. |
| #43 [NFR-06] Docker Compose (API + PostgreSQL) and CI smoke test | Nguyên | Done | [#140](https://github.com/mliotlab/task_grp_intern261/pull/140) | API waits for healthy PostgreSQL; CI checks `GET /health`; local upload-to-PostgreSQL smoke script added. |
| #44 [Task] Update Design Doc to v1 | Nguyên | Done | [#168](https://github.com/mliotlab/task_grp_intern261/pull/168) | Implementation-status table, API/contract updates, v0 open questions resolved. |
| #46 [NFR-01][NFR-06] First YOLO fine-tuning experiment | Phú | Done | [#128](https://github.com/mliotlab/task_grp_intern261/pull/128) | ADR-0004, two-stage configs (`freeze=11 → 3`), local reproduction notebook. Runs executed on Colab L4. |
| #137 [NFR-01][NFR-06] Record fine-tuning results and baseline comparison | Phú | Done | [#138](https://github.com/mliotlab/task_grp_intern261/pull/138) | Results ledger and `finetune_yolo26s.md` report (see §4). *(added during sprint)* |
| #102 [Bug][FR-06][NFR-04] Reject empty and oversized-dimension uploads | Nguyên | Done | [#125](https://github.com/mliotlab/task_grp_intern261/pull/125) | Empty/undecodable → `422 INVALID_IMAGE`; oversize → `413 IMAGE_TOO_LARGE` before decoding. *(added during sprint)* |
| #175 [FR-02][FR-05][FR-06] Analysis history filtering and annotated-image endpoints | Nguyên | Done | [#185](https://github.com/mliotlab/task_grp_intern261/pull/185) | `GET /v1/analyses` (store/time filters, limit, ordering) and image retrieval with path-traversal protection; replaces `501` stubs. *(added during sprint)* |
| #139 [FR-03][FR-04][NFR-02] Improve post-processing and gap detection v2 | Phú | In progress | – | Two-stage design researched and evaluated; shared for feedback, not yet submitted as PR (see §4, §6). |
| #144 [FR-01][NFR-06] Integrate YOLO26s epoch-20 weights into the analysis API | Nguyên | Not started / carried over | – | Real `YoloDetector.detect()` still pending; moved to Sprint 3. |
| #47 [Task] Sprint 2 ADRs and WSR-S2 | Phú | In progress | – | ADR-0004 merged (#128); ADR-0005/0006 (post-processing v2) are drafts pending feedback; this WSR submitted. |

## 4. Metrics

- Issues completed / committed: **6/7** committed Sprint 2 issues (`#40`, `#41`, `#42`, `#43`, `#44`, `#46` done; `#47` open). Additional **3** issues completed (`#102`, `#137`, `#175`). `#139` and `#144` remain open.
- PRs merged: **10** (`#66`, `#73`, `#81`, `#91`, `#125`, `#128`, `#138`, `#140`, `#168`, `#185`) · Average time from PR open to merge: **~20.7 hours** (range 5.6–47.1 h; first-review time not measured separately).
- CI pass rate on `main`: all merged PRs ended with green checks (one transient failed run on #73, fixed before merge) · Test coverage: **91%** (`108 passed`, per #185).
- Product metrics:
  - **Fine-tuning (NFR-01, `sku110k-shelf-v2`, 1,000/200/200 split, `imgsz=1920`)** – selected detector: YOLO26s Stage 2, epoch 20, one2many + NMS `iou=0.6`, `conf=0.3802`:
    | Model | `val_spike50` mAP@0.5 / 0.5:0.95 | `val` mAP@0.5 / 0.5:0.95 |
    |---|---|---|
    | Pretrained YOLO26s (Sprint 1 baseline) | 0.3753 / 0.1731 | – |
    | Fine-tuned Stage 2 ep20 o2m | **0.9250 / 0.5976** | **0.9335 / 0.6002** |
    - `val` F1 = 0.8958, duplicate rate 0.15%, detector-only GPU p95 ≈ 142–145 ms (`142.2 ms` on `val_spike50`, `145.3 ms` on `val`; end-to-end API latency belongs to #180); GPU budget used 3.77 / 10.0 h. Late-epoch overfitting observed (ep80 lower than ep20), so ep20 was selected. The 200-image `test` split is not used for training or selection.
  - **Post-processing v2 (NFR-02) on Roboflow v4 `valid`** (30 images, 161 GT gaps), default `config.yaml`, matching `v_overlap ≥ 0.50`, `IoU_x ≥ 0.50`:
    | Stage | TP | FP | FN | Precision | Recall | F1 |
    |---|---:|---:|---:|---:|---:|---:|
    | Stage 1 (high-recall geometry) | 139 | 166 | 22 | 0.4557 | 0.8634 | 0.5966 |
    | + Stage 2A (low-conf suppressor) | 136 | 103 | 25 | 0.5690 | 0.8447 | 0.6800 |
    | + Stage 2B (SigLIP2 context judge) | 129 | 56 | 32 | **0.6973** | **0.8012** | **0.7457** |

    Recall passes NFR-02 (≥ 0.70); Precision is 0.003 below the 0.70 target. Stage 2B adds latency (mean ≈ 195 ms, p95 ≈ 437 ms per image vs ≈ 22 ms for Stage 1). Main remaining errors: `interior_unannotated_space` FP (22), `edge_gap_fp` (22), `missed_below_threshold_or_row_split` FN (18).
- Hours per member: **TBD** — to be filled from the team's time records.

## 5. Demo

- Fine-tuning report: [`docs/reports/finetune_yolo26s.md`](./finetune_yolo26s.md) (training curves in PR #138).
- Post-processing v2 evaluation on Roboflow v4 `valid`: per-stage report and visualizations are local (`var/eval_runs/`, not committed).
- Docker Compose + PostgreSQL smoke test evidence and reproduction steps: PR #140.
- API history/image endpoint test evidence: PR #185 (`108 passed`, 91% coverage).

## 6. Technical decisions

- [ADR-0004 – YOLO26s fine-tuning strategy](../adr/0004-yolo26s-finetuning-strategy.md) (merged, PR #128): two-stage progressive unfreezing, single-pass `imgsz=1920`.
- [Design Doc v1](../DESIGN.md) (PR #168): documents the Sprint 2 walking skeleton and resolved v0 questions.
- **Proposed, not yet merged:** ADR-0005 (post-processing v2 two-stage architecture) and ADR-0006 (Stage 2 gap verification: low-confidence suppressor 2A + SigLIP2 judge 2B) on branch `feat/139-rsm-postprocess-gap-v2`, awaiting feedback.
- Selected working detector: YOLO26s Stage 2 epoch 20, one2many + NMS `iou=0.6`, at best-F1 confidence 0.3802.

## 7. Risks and issues

| ID | Description | Impact (H/M/L) | Likelihood (H/M/L) | Mitigation | Owner | Status |
|---|---|---:|---:|---|---|---|
| R1 | CPU latency measured on images larger than the NFR-03 limit; end-to-end API latency not yet measured. | H | L | Fine-tuned model evaluated at single-pass `imgsz=1920`; GPU p95 ≈ 142–145 ms measures detector inference only. End-to-end API and CPU latency will be measured in #180. | Nguyên / Phú | Open |
| R2 | Pretrained COCO semantics do not match the single-class product definition. | H | H | Fine-tuned YOLO26s on `val_spike50`: mAP@0.5 0.3753 → 0.9250 (full `val`: 0.9335). | Phú | Closed |
| R3 | Row-grouping heuristics fail on stacked/oblique displays. | M | M | Post-processing v2 (tilted tier tracking, stack consolidation) under review in #139. | Phú | Open |
| R4 | PostgreSQL runtime integration not implemented. | H | M | Compose service, health gating, and upload smoke test done in #140; automated CI upload smoke is #177. | Nguyên | Mitigated |
| R5 | The gap `test` split must remain untouched while tuning. | H | L | Tune only on `valid`; use `test` only for the final report (#181). | Phú / Nguyên | Controlled |
| R6 | Post-processing v2 Precision (0.6973) is just under NFR-02 (0.70) and Stage 2B adds ~200 ms/image. | H | M | Collect team/mentor feedback; tune Stage 2B threshold on `valid`; verify latency impact in the load test. | Phú | Open |
| R7 | The API is verified only with a fake detector; real YOLO weights are not integrated yet. | H | M | Complete #144 first in Sprint 3, then run load test (#180) and held-out evaluation (#181). | Nguyên | Open |
| R8 | Upstream `opentelemetry-api` 1.46.0 breaks `fastapi` in CI. | M | L | Pinned `opentelemetry-api>=1.44,<1.46` in #185; remove the pin once upstream is fixed. | Nguyên | Mitigated |

## 8. Retrospective

**Keep:** Evidence-rich PR descriptions (tests, screenshots, reproduction steps), ADR-driven decisions, and keeping the `test` split untouched · **Fix:** Sprint scope drifted (3 unplanned issues; ADRs and v2 post-processing finished late), and the real detector integration was left to the end · **Actions:** Start #144 at the beginning of Sprint 3, get feedback on ADR-0005/0006 before further tuning, and keep issue status/links up to date in the same day as PR merges.

## 9. Next sprint plan

**Goal:** Integrate the real fine-tuned detector, finalize post-processing v2, and measure NFR-01/02/03 on the held-out test set. · **Committed issues:**

- [#144 – Integrate verified YOLO26s epoch-20 weights into the analysis API](https://github.com/mliotlab/task_grp_intern261/issues/144)
- [#139 – Improve post-processing and empty-gap detection v2](https://github.com/mliotlab/task_grp_intern261/issues/139)
- [#47 – Finalize Sprint 2 ADRs (ADR-0005/0006)](https://github.com/mliotlab/task_grp_intern261/issues/47)
- [#176 – Add structured JSON request logging](https://github.com/mliotlab/task_grp_intern261/issues/176)
- [#177 – Automate PostgreSQL smoke test in RSM CI](https://github.com/mliotlab/task_grp_intern261/issues/177)
- [#178 – Build Streamlit dashboard](https://github.com/mliotlab/task_grp_intern261/issues/178)
- [#179 – Batch shelf-analysis CLI with CSV export](https://github.com/mliotlab/task_grp_intern261/issues/179)
- [#180 – Run 100-request API load test](https://github.com/mliotlab/task_grp_intern261/issues/180)
- [#181 – Held-out test evaluation and Evaluation Report](https://github.com/mliotlab/task_grp_intern261/issues/181)
- [#182 – Write Test Plan and verify API test coverage](https://github.com/mliotlab/task_grp_intern261/issues/182)
- [#183 – Add ML, post-processing, and CLI test cases to Test Plan](https://github.com/mliotlab/task_grp_intern261/issues/183)
- [#184 – Update Design Doc for Sprint 3 changes and submit WSR-S3](https://github.com/mliotlab/task_grp_intern261/issues/184)

## 10. Help needed from mentor

- Review the post-processing v2 approach (ADR-0005/0006: two-stage cascade with a zero-shot SigLIP2 verifier) and advise on closing the remaining Precision gap (0.6973 → ≥ 0.70) versus its latency cost.
- Confirm whether using a zero-shot verifier model (extra dependency and ~200 ms/image) is acceptable for the NFR-03 latency target.
- Confirm that the 30-image `test` gap set remains held out for the final NFR-02 report.

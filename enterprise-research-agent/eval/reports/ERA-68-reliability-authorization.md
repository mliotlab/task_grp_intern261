# Kiểm chứng độ tin cậy và phân quyền (ERA-68)

Bằng chứng tự động cho NFR-04 (độ tin cậy) và NFR-05 (phân quyền) dùng trong Evaluation Report. Tài liệu này tổng hợp test đã có từ ERA-35, ERA-45, ERA-55, ERA-56, ERA-57, ERA-58 và bổ sung phần còn thiếu, không viết lại các test cũ.

## Cách chạy lại

```bash
make infra        # PostgreSQL + Redis
make verify-nfr   # chạy bộ test NFR-04/NFR-05, ghi eval/reports/nfr04-nfr05-junit.xml
```

File JUnit XML không commit (`.gitignore`); bảng dưới đây ghi lại lần chạy dùng cho báo cáo.

## Kết quả lần chạy

| Mục | Giá trị |
| --- | --- |
| Ngày chạy | 2026-12-04 |
| Mã nguồn | `main` dd4767a (đã có #154 ERA-58) |
| Môi trường | Python 3.13, PostgreSQL 16, Redis 7.0, RQ 3.0.0, SQLAlchemy 2.1, FastAPI 0.163 |
| Kết quả | **209/209 pass**, 0 fail, 0 skip, 83 s |

| File test | Số test |
| --- | --- |
| `tests/integration/test_research_worker.py` | 47 |
| `tests/unit/test_upload_helper.py` | 41 |
| `tests/integration/test_ownership.py` | 18 |
| `tests/integration/test_reconciler.py` | 18 |
| `tests/integration/test_collections_documents_api.py` | 16 |
| `tests/integration/test_ingestion_retry.py` | 14 |
| `tests/integration/test_research_cancel_retry_api.py` | 13 |
| `tests/integration/test_research_history_api.py` | 13 |
| `tests/unit/test_security.py` | 12 |
| `tests/integration/test_auth_api.py` | 6 |
| `tests/integration/test_collection_delete_api.py` | 6 |
| `tests/integration/test_chunks_api.py` | 5 |

## Bằng chứng theo tiêu chí

Test đánh dấu **(mới)** được thêm ở ERA-68.

### 1. Tự động retry tối đa hai lần (NFR-04)

Hai lớp cùng giới hạn: RQ `Retry(max=2)` và ngân sách `attempts` 3 lượt trong DB. Retry RQ chạy qua worker RQ thật; job đặt lịch được đưa lại hàng đợi ngay thay vì chờ 10/30 s.

| Test | Chứng minh |
| --- | --- |
| `test_ingestion_retry.py::test_rq_retries_ingestion_at_most_twice` **(mới)** | Ingestion qua RQ thật: lỗi tạm thời 2 lần thì lần 3 `ready`; lỗi 3 lần thì `failed` với `attempts = 3`. Worker chạy 4 lượt nhưng `process_file` chỉ được gọi 3 lần |
| `test_research_worker.py::test_rq_exhausts_two_retries_then_persists_terminal_failure` | Research qua RQ thật: `retries_left` 2 → 1 → 0, LLM được gọi đúng 3 lần, rồi `failed` |
| `test_research_worker.py::test_retry_requires_business_budget_and_rq_context` | Chỉ retry khi còn cả lượt RQ lẫn ngân sách `attempts` |
| `test_ingestion_retry.py::test_permanent_error_fails_on_first_attempt` | Lỗi vĩnh viễn không retry |

### 2. Worker khởi động lại không làm mất job (NFR-04)

Worker chết được mô phỏng bằng job RQ `started` có execution hết hạn (heartbeat dừng), đúng dấu vết RQ để lại khi work-horse bị kill.

| Test | Chứng minh |
| --- | --- |
| `test_reconciler.py::test_abandoned_ingestion_is_recovered_and_completed_by_the_worker` **(mới)** | Tài liệu kẹt `processing` → reconciler đưa về `queued` → worker mới xử lý xong, `ready`, `attempts = 2`, có chunk |
| `test_reconciler.py::test_abandoned_research_job_is_recovered_and_completed_by_the_worker` | Tương tự cho research job, kết thúc `succeeded` có trích dẫn |
| `test_reconciler.py::test_stale_queued_document_without_rq_job_is_enqueued` | Redis mất job (ví dụ restart không persistence) → enqueue lại |
| `test_reconciler.py::test_stale_running_job_out_of_attempts_is_failed_not_enqueued` | Hết lượt thì `failed`, không lặp vô hạn |
| `test_reconciler.py::test_overlapping_reconcilers_enqueue_a_job_only_once` | Hai reconciler chạy cùng lúc không enqueue trùng |
| `test_reconciler.py::test_enqueue_replaces_ended_rq_jobs_but_keeps_a_live_one` | Enqueue lại cùng id không thừa hưởng TTL cũ (#154) |

### 3. Upload idempotent (NFR-04)

| Test | Chứng minh |
| --- | --- |
| `test_collections_documents_api.py::test_duplicate_upload_is_idempotent_and_does_not_reenqueue_failed_row` | Tải lại cùng nội dung (kể cả khác tên) trả cùng `id`, chỉ 1 file, chỉ enqueue 1 lần |
| `test_collections_documents_api.py::test_concurrent_duplicate_upload_integrity_error_returns_winner_and_cleans_loser_file` | Hai upload trùng đồng thời: một bản ghi, file của bên thua bị dọn |
| `test_ingestion_retry.py::test_only_queued_documents_are_claimed` | Job ingestion giao trùng không xử lý lại tài liệu đã `processing`/`ready`/`failed` |
| `test_research_worker.py::test_direct_worker_persists_report_and_progress` | Job research giao trùng không chạy lại |

### 4. Phân quyền ở mọi endpoint, gồm endpoint mới của Sprint 3 (NFR-05, FR-07)

| Test | Chứng minh |
| --- | --- |
| `test_ownership.py::test_protected_route_list_matches_openapi` | Danh sách 13 route cần đăng nhập khớp OpenAPI |
| `test_ownership.py::test_every_protected_route_rejects_unauthenticated_requests` | 13 route × 9 loại token xấu (thiếu, sai scheme, sai chữ ký, `alg: none`, không hạn, hết hạn, user đã xóa, …) đều 401 và không ghi gì |
| `test_ownership.py::test_every_protected_route_has_a_cross_user_test` **(mới)** | Mỗi route trỏ tới một test chứng minh user B không chạm được dữ liệu của A; thêm route mới mà thiếu test này thì CI fail |

Test truy cập chéo cho endpoint mới của Sprint 3 (đều trả 404 giống tài nguyên không tồn tại và không thay đổi dữ liệu):

| Endpoint | Test |
| --- | --- |
| `GET /v1/chunks/{chunk_id}` | `test_chunks_api.py::test_other_user_gets_same_404_as_missing_chunk` |
| `DELETE /v1/collections/{collection_id}` | `test_collection_delete_api.py::test_other_user_gets_same_404_and_nothing_is_deleted` |
| `GET /v1/research` | `test_research_history_api.py::test_history_only_returns_the_callers_jobs` |
| `POST /v1/research/{job_id}/cancel`, `/retry` | `test_research_cancel_retry_api.py::test_other_users_cannot_cancel_or_retry` |

Các phần khác của NFR-05: mật khẩu băm bcrypt (`test_auth_api.py::test_register_stores_only_a_bcrypt_hash`), JWT có hạn (`test_auth_api.py::test_login_returns_jwt_with_expiry`), giới hạn loại và dung lượng file (`test_upload_helper.py`, `test_collections_documents_api.py::test_upload_rejects_empty_invalid_and_oversized_files`).

## Giới hạn

- Worker chết được mô phỏng qua execution hết hạn trong Redis, không kill process thật. Kiểm tra tay khi cần: `docker compose kill worker` giữa lúc xử lý, rồi `docker compose up -d worker` và theo dõi job về `ready`/`succeeded`.
- Retry có lịch 10/30 s được đẩy lại hàng đợi ngay trong test, nên không đo thời gian chờ thật.
- Smoke test đầu-cuối trên Docker (NFR-08) chạy riêng trong CI, không nằm trong `make verify-nfr`.

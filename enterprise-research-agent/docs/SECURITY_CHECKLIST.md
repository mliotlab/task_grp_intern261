# Security Checklist (ERA-82)

Rà soát bảo mật toàn repo trước khi release. Mỗi mục có kiểm soát đang áp dụng và test làm bằng chứng. Đường dẫn test tính từ `backend/tests/`.

ERA-82 gồm hai PR để mỗi PR dưới 400 dòng: phần A (`feat/ERA-82-security-hardening`) sửa thông báo lỗi ingestion, cấu hình JWT, `X-Request-ID`, CORS; phần B (`feat/ERA-82-rate-limit-checklist`) thêm rate limit và tài liệu này.

## Cách chạy lại

```bash
make infra                         # PostgreSQL + Redis
make test                          # toàn bộ test backend + frontend
make verify-nfr                    # bộ bằng chứng NFR-04/NFR-05 (ERA-68)
cd backend && pip-audit .          # lỗ hổng dependency Python
cd frontend && npm audit --omit=dev
```

## Kết quả lần chạy

| Mục | Giá trị |
| --- | --- |
| Ngày chạy | 2026-12-10 |
| Mã nguồn | `main` 563d435 + thay đổi của S4-N01 |
| Backend | **677 pass**, 1 skip (test Gemini thật, cần `ERA_RUN_GEMINI_TESTS=1`), 0 fail |
| Các file test bảo mật ở bảng dưới | 129/129 pass |
| Frontend | 79/79 pass (Vitest), `npm run build` thành công |
| `ruff check` | sạch |
| `pip-audit .` (backend) | không có lỗ hổng đã biết |
| `npm audit --omit=dev` | 1 high, 1 moderate, cùng gốc `react-router` 6.30.6 (xem Mục 3) |

## 1. Checklist

| # | Hạng mục | Kiểm soát | Bằng chứng | Trạng thái |
| --- | --- | --- | --- | --- |
| 1 | Mật khẩu | bcrypt (`gensalt()` mặc định), băm SHA-256 trước để mật khẩu dài hơn 72 byte không bị cắt. DB chỉ lưu hash | `integration/test_auth_api.py::test_register_stores_only_a_bcrypt_hash`, `test_long_unicode_password_works`; `unit/test_security.py::test_password_hash_roundtrip`, `test_long_password_beyond_bcrypt_72_bytes`, `test_verify_password_with_malformed_hash_is_false` | ✅ |
| 2 | Đăng nhập | Sai mật khẩu và email không tồn tại trả cùng 401, cùng thời gian xử lý (luôn verify với hash giả) | `integration/test_auth_api.py::test_wrong_password_and_unknown_email_get_the_same_401` | ✅ |
| 3 | JWT | Bắt buộc `exp` và `sub`, hết hạn sau 60 phút. Chỉ cho HS256/HS384/HS512. `APP_ENV=prod` từ chối secret dưới 32 byte hoặc chứa `change-me` | `unit/test_security.py::test_token_roundtrip`, `test_expired_token_rejected`, `test_tampered_token_rejected`, `test_token_without_expiry_rejected`, `test_prod_rejects_default_or_short_jwt_secret`, `test_prod_accepts_random_secret_and_dev_keeps_its_default`, `test_only_hmac_jwt_algorithms_are_allowed`; `integration/test_auth_api.py::test_login_returns_jwt_with_expiry`, `test_protected_endpoint_accepts_token_and_rejects_bad_ones` | ✅ |
| 4 | Xác thực mọi route | Mọi route trừ `/health`, `/auth/register`, `/auth/login` đều cần Bearer token. Danh sách route được đối chiếu với OpenAPI | `integration/test_ownership.py::test_every_protected_route_rejects_unauthenticated_requests`, `test_protected_route_list_matches_openapi`; `integration/test_collections_documents_api.py::test_all_five_endpoints_reject_invalid_expired_and_deleted_users` | ✅ |
| 5 | Ownership | Tài nguyên của người khác trả 404 giống hệt tài nguyên không tồn tại. Route mới mà thiếu test truy cập chéo thì CI fail | `integration/test_ownership.py::test_user_cannot_reach_another_users_data`, `test_state_changing_routes_never_act_on_another_users_data`, `test_citations_never_expose_another_users_document`, `test_every_protected_route_has_a_cross_user_test` | ✅ |
| 6 | Upload: kích thước | Đọc theo luồng, dừng ở `MAX_UPLOAD_MB` (20 MB), trả 413, không để lại file tạm | `integration/test_collections_documents_api.py::test_upload_rejects_empty_invalid_and_oversized_files`; `unit/test_upload_helper.py::test_stage_pdf_rejects_empty_corrupt_encrypted_and_oversized_without_leaking_temp_files` | ✅ |
| 7 | Upload: loại file | Chỉ PDF, DOCX, Markdown. Kiểm tra đuôi file, `Content-Type` và magic bytes. Markdown phải là UTF-8. Tên file bị bỏ đường dẫn và giới hạn độ dài, file lưu bằng UUID | `unit/test_upload_helper.py::test_validate_content_type_per_extension`, `test_normalize_filename_strips_paths_and_bounds_length`, `test_normalize_filename_rejects_unsupported_types`; `integration/test_collections_documents_api.py::test_upload_rejects_invalid_docx_and_markdown` | ✅ |
| 8 | Upload: file độc | DOCX: từ chối macro/VBA, file OLE (Word cũ hoặc DOCX bị mã hoá), XML có `DOCTYPE` (chặn XXE), file hỏng, tổng kích thước giải nén khai báo vượt 200 MiB (zip bomb). PDF: từ chối file mã hoá, hỏng, không có trang | `unit/test_upload_helper.py::test_stage_rejects_docx_zip_bomb`, `test_stage_rejects_invalid_docx_and_markdown_without_leaking_temp_files` | ✅ |
| 9 | Thông báo lỗi ingestion (R7) | Worker không lưu nguyên văn exception nữa. Chỉ lưu thông báo đã phân loại: lỗi nội dung giữ câu đã viết sẵn, file mất, không xử lý được, lỗi tạm thời sẽ retry, lỗi nội bộ | `integration/test_ingestion_retry.py::test_permanent_error_fails_on_first_attempt_with_a_safe_message`, `test_retryable_error_with_retries_left_requeues_and_raises`, `test_last_attempt_marks_failed_without_raising` | ✅ |
| 10 | Lỗi API | Mọi lỗi theo dạng `{"error":{code,message,request_id}}`. Lỗi 422 không lặp lại dữ liệu người dùng gửi lên. Lỗi 500 không trả stack trace | `unit/test_errors_and_pagination.py::test_validation_error_lists_fields_without_echoing_input`, `test_unauthorized_uses_error_format`, `test_unknown_route_uses_error_format`; `integration/test_collections_documents_api.py::test_storage_and_db_failures_clean_up_files_and_queue_failure_keeps_queued` (500 `internal_error`) | ✅ |
| 11 | `X-Request-ID` | Chỉ nhận giá trị khớp `[A-Za-z0-9._-]{1,64}`, giá trị khác bị thay bằng UUID mới, tránh chèn dòng giả vào log | `unit/test_health_and_contract.py::test_request_id_is_propagated`, `test_unsafe_request_id_is_replaced` | ✅ |
| 12 | CORS | Chỉ origin trong `CORS_ORIGINS`, không bật credentials. Chỉ cho `GET/POST/DELETE` và header `Authorization`, `Content-Type`, `X-Request-ID`. Expose `X-Request-ID`, `Retry-After` cho frontend | `unit/test_health_and_contract.py::test_cors_allows_only_the_configured_origin` | ✅ |
| 13 | Rate limit | Redis, cửa sổ cố định 1 phút. Đăng ký và đăng nhập: 10 lần/phút theo IP. Upload, tạo research, retry: chung 60 lần/phút theo user. Vượt thì 429 `rate_limited` kèm `Retry-After`. Request chưa xác thực bị 401 trước khi được đếm | `integration/test_rate_limit.py` (6 test: giới hạn login theo IP, giới hạn đăng ký, giới hạn ghi theo user và không ảnh hưởng user khác, không đếm request chưa xác thực, fail-open khi Redis lỗi, tắt hẳn khi `RATE_LIMIT_ENABLED=false`) | ✅ |
| 14 | `.env` và secret | `.env` nằm trong `.gitignore`, `git log --all -- '*.env'` không có lần commit nào. Quét mẫu khoá API, private key, token trong toàn repo: không thấy. CI dùng secret giả `ci-only-...`. Settings giữ secret bằng `SecretStr` nên không lộ khi log | `.gitignore`; `.env.example` chỉ có giá trị mẫu; item 3 | ✅ |
| 15 | Hiển thị Markdown | Frontend render câu trả lời bằng `react-markdown` + `rehype-sanitize`, không dùng `dangerouslySetInnerHTML` | `frontend/src/pages/ResearchPage.test.tsx` ("does not render HTML or scripts from the report (XSS)") | ✅ |
| 16 | Dependency | Dependabot cho pip, npm, GitHub Actions. `pip-audit` sạch. `npm audit` xem Mục 3 | `.github/dependabot.yml` | 🟨 xem Mục 3 |

## 2. Lỗi tìm thấy và đã sửa trong S4-N01

| Mức | Vấn đề | Sửa |
| --- | --- | --- |
| High | Không có rate limit: có thể dò mật khẩu không giới hạn, spam tạo job làm tốn quota LLM | `app/api/rate_limit.py`, gắn vào register, login, upload, tạo research, retry |
| High | Ingestion lưu `Tên lỗi: nội dung` từ exception, lộ đường dẫn file trên server và thông báo nội bộ của thư viện qua `GET /documents/{id}` (R7) | `safe_failure_message()` trong `workers/ingestion/tasks.py`. Thông báo kích thước DOCX cũ ghi sai "20 MiB", đã sửa |
| High | Prod chạy được với `JWT_SECRET=change-me` mặc định, `JWT_ALGORITHM` nhận giá trị bất kỳ | Validator trong `app/core/config.py`, `jwt_algorithm` chỉ nhận HS256/384/512 |
| Medium | `X-Request-ID` từ client được ghi thẳng vào log và response | Lọc theo regex trong `app/main.py` |
| Low | CORS cho mọi method và header | Giới hạn method/header, thêm `expose_headers` |
| Low | `cross-spawn` 7.0.6 trong devDependency (critical, chỉ khai thác được trên Windows khi chạy tooling) | `npm audit fix` không breaking, lên 7.1.2. Frontend vẫn 79/79 pass và build được |

## 3. Kết quả npm audit

`npm audit --omit=dev` (chỉ code được đóng gói ra trình duyệt):

| Gói | Mức | Đánh giá |
| --- | --- | --- |
| `react-router` 6.30.6 (kéo theo `react-router-dom`) | High | Không khai thác được trong app này. Open redirect qua `<Link>`/`useNavigate`: mọi đích điều hướng đều do app tự tạo, chỗ duy nhất lấy từ ngoài là `LoginPage` đọc `location.state.from.pathname`, đây là router state chứ không phải query string nên người ngoài không gửi link để điều khiển được. `redirect()` và SSR `deserializeErrors`: app là SPA dùng `BrowserRouter`, không dùng hai thứ này. ReDoS trong `matchPath`: route là hằng số trong code, chỉ ảnh hưởng tab của chính người dùng. Bản sửa yêu cầu lên v7 (breaking) |

`npm audit` cả devDependency còn `vitest`/`tinypool`, `vite`/`esbuild` (dev server). Các gói này chỉ chạy trên máy dev và CI, không nằm trong bản build. Sửa cần lên major Vite/Vitest.

## 4. Rủi ro còn lại

Không còn lỗi mức High chưa xử lý. Các điểm dưới đây được chấp nhận có lý do hoặc chuyển sang việc sau.

| Rủi ro | Lý do chấp nhận / hướng xử lý | Owner |
| --- | --- | --- |
| Rate limit theo IP dùng `request.client.host`. Sau reverse proxy mọi người dùng sẽ chung một IP | App không tự đọc `X-Forwarded-For` vì client tự đặt được. Khi deploy sau proxy cần đặt `--forwarded-allow-ips` của uvicorn đúng IP của proxy | R1 |
| Rate limit cho qua khi Redis lỗi (fail-open) | Redis lỗi thì queue cũng dừng. Chặn toàn bộ API vì limiter sẽ làm sự cố nặng hơn. Có log cảnh báo | R1 |
| Đăng ký trả 409 cho email đã tồn tại, lộ email nào đã có tài khoản | PRD yêu cầu báo trùng email. Rate limit làm chậm việc dò hàng loạt | R1 |
| Không thu hồi được JWT trước khi hết hạn | Token sống 60 phút. Đăng xuất chỉ xoá token ở trình duyệt | R1 |
| Token lưu trong `localStorage` | Nếu có XSS thì token bị đọc. Đã giảm bằng `rehype-sanitize`, không có chỗ render HTML thô | R4 |
| `react-router` v6 có advisory (Mục 3) | Không khai thác được với cách app đang dùng. Sẽ thành khai thác được nếu sau này đưa giá trị từ URL (ví dụ `/login?next=...`) thẳng vào `navigate()` hoặc `<Link>`; trước khi nâng cấp, mọi đích điều hướng phải do app tự tạo. Nâng lên v7 trong PR riêng | R4 |
| Vite/Vitest dev có advisory | Chỉ ảnh hưởng máy dev. Không mở dev server ra mạng ngoài. Nâng major trong PR riêng | R4 |
| DOCX nhiều entry nhỏ | Số entry chỉ bị giới hạn gián tiếp bởi trần 20 MB của file nén | R2 |
| `/docs` và `/openapi.json` mở công khai | Không chứa dữ liệu người dùng. Có thể tắt khi `APP_ENV=prod` nếu mentor yêu cầu | R1 |
| `docker-compose.yml` có JWT secret dự phòng cho dev | Giá trị chứa `change-me` nên bị validator chặn khi `APP_ENV=prod` | R1 |
| Ingestion chưa ghi `request_id` của request upload | Phần còn lại của R7 (DESIGN Mục 11), không ảnh hưởng bảo mật | R1 + R2 |

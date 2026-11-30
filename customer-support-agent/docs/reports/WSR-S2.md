# Weekly Status Report · Sprint 2
**Dự án** · Customer Support Agent / ShopX (Team AIE-01) · **Phụ trách báo cáo** · Nguyễn Quốc Trọng
**Trạng thái** · Green · **Mốc đối chiếu** · Sprint 2, 01/12/2026

## 1. Tóm tắt
Nhóm đã hoàn thành walking skeleton end-to-end của Sprint 2: `chat-api` và `order-api` chạy trọn gói qua Docker Compose kết nối Ollama local (`qwen2.5:3b`), truy xuất chính sách có trích dẫn (`FR-02`, `FR-03`), tra cứu đơn hàng có xác minh email (`FR-04`), ghi JSON trace có che email kể cả dạng `%40` (`NFR-03`, `NFR-07`), và chạy đánh giá tất định 10 ca (`--ci`) kèm upload artifact tự động trên GitHub Actions (`NFR-08`). Bộ baseline 30 ca qua HTTP đã được chạy và ghi nhận đầy đủ; Design Doc v1 và ADR-0002 (`Accepted`) đã hoàn thiện.

## 2. Mục tiêu và kết quả
Mục tiêu Sprint 2 gồm hoàn thiện pipeline RAG + Order Lookup qua HTTP, đóng gói Docker/Ollama, đảm bảo tracing/bảo mật log, kích hoạt CI `--ci` và có số liệu baseline 30 ca. Toàn bộ các đầu mục kỹ thuật trọng tâm đều đạt; phần duy nhất cần tối ưu tiếp ở Sprint 3 là tỷ lệ citation trên model `qwen2.5:3b` (hiện bị over-refusal ở 7/11 ca policy).

## 3. Tiến độ
| Đầu ra | Phụ trách | Trạng thái |
| --- | --- | --- |
| Nạp KB, VectorRetriever, Prompt v2, Order tool, bộ HTTP eval & 10 ca `--ci`, chạy baseline 30 ca Ollama | Khôi | Đã merge (bao gồm [#103](https://github.com/mliotlab/task_grp_intern261/pull/103) và báo cáo `eval_20261130T131243390418Z`). |
| Order API giả lập (`FR-04`), nối Chat API, JSON tracing (`NFR-07`), chuẩn hóa lỗi `500`/`503` và vá rò rỉ email `%40` (`NFR-03`) | Trọng | Đã merge trong [#76](https://github.com/mliotlab/task_grp_intern261/pull/76). |
| Docker Compose, Dockerfile PyTorch CPU-only, init service `kb-ingest`, kết nối Ollama local (`qwen2.5:3b`) & unit test coverage ~92% | Trọng | Đã merge trong [#77](https://github.com/mliotlab/task_grp_intern261/pull/77). |
| Nối `make eval-ci` với `LLM_PROVIDER=mock` và upload artifact `csa-eval-report` (`*.csv`, `*.md`) trên CI (`NFR-08`) | Trọng | Đã mở PR [#<số-PR-75>] (đóng `#75`), chờ Mentor approve. |
| Tổng hợp `DESIGN.md` v1, chuyển `ADR-0002` sang `Accepted` và báo cáo `WSR-S2.md` | Trọng | Đang nộp qua PR đóng `#78`. |

## 4. Chỉ số
- **HTTP Baseline 30 ca (`ollama/qwen2.5:3b`, prompt `v2`, commit `70ecc1c`):** [eval_20261130T131243390418Z.md](../../eval/reports/eval_20261130T131243390418Z.md)
  - Tổng quan: **12/19 ca trong phạm vi S2 đạt**, **7 ca fail**, **11 ca thuộc Sprint 3** (`hof-*`, `atk-*`, `ord-106`).
  - Tool name & call count: **19/19** · Verified-order: **3/3** · Denied/incomplete privacy: **4/4** · No-source (`pol-108`): **1/1** · Citation: **4/11**.
  - Observed p95 (30 lượt, gồm warm-up): **2095.3 ms**.
- **CI Eval tất định (`--ci`, `LLM_PROVIDER=mock`):** **10/10 đạt** (Citation `5/5`, Tool `10/10`, Tool args spy `10/10`, Verified-order `1/1`, Privacy `3/3`, No-source `1/1`, p95 **17.7 ms**).
- **Chất lượng code & CI:** `pytest --cov` đạt **~92%**, `ruff check` & `ruff format --check` xanh, 4/4 job trên `CSA CI` (`changes`, `lint-test`, `eval`, `docker`) chạy tự động và xuất artifact `csa-eval-report`.
- **Bằng chứng log & bảo mật (`NFR-03`, `NFR-07`):** Log `chat-api` xuất JSON chuẩn có `trace_id` khớp `X-Request-ID`, đầy đủ `latency_ms`, `retrieved_doc_ids`, `tools_called`; email truyền qua query `httpx` ở cả dạng thường lẫn `%40` đều được mask thành công.

## 5. Demo
Kịch bản demo cuối Sprint 2 trên môi trường Docker Compose + Ollama local (`qwen2.5:3b`):
1. Khởi động stack: `docker compose up -d --build` (kiểm tra `kb-ingest` hoàn tất, `GET /health` của `chat-api :8000` và `order-api :8001` trả `200`).
2. **Luồng Policy RAG (`FR-03`):** Gửi câu hỏi chính sách giao hàng/đổi trả tới `POST /v1/chat` $\rightarrow$ xác nhận câu trả lời kèm `citations` có `doc_id` và `snippet` hợp lệ.
3. **Luồng Order Lookup & Bảo mật (`FR-04`, `NFR-03`):**
   - Gửi mã đơn thiếu email $\rightarrow$ agent hỏi bổ sung, **không gọi** `order-api`.
   - Gửi mã đơn sai email $\rightarrow$ trả thông báo lỗi chung, không lộ trạng thái đơn.
   - Gửi đúng cặp `SX-000001` + email khớp `var/orders.json` $\rightarrow$ trả trạng thái đơn và ngày giao dự kiến.
4. **Kiểm chứng Tracing & CI (`NFR-07`, `NFR-08`):** Mở `docker compose logs chat-api` đối chiếu `trace_id` khớp `X-Request-ID` và xác nhận không có email/stack trace bị lộ; mở GitHub Actions xem 4/4 job xanh và gói artifact `csa-eval-report`.

## 6. Quyết định kỹ thuật
- Chốt **ADR-0002 (`Accepted`)**: dùng **Ollama local (`qwen2.5:3b`, `< 7B`)** cho dev/eval HTTP và giữ **`LLM_PROVIDER=mock`** làm mặc định cho CI tất định.
- Đóng gói `Dockerfile` bản PyTorch CPU-only và tách `kb-ingest` thành init-container để tái lập môi trường trên máy không có GPU rời; nâng `LLM_TIMEOUT_SECONDS=120` cho lượt nạp model lần đầu trên CPU.

## 7. Rủi ro và việc còn mở
- **Over-refusal trên `qwen2.5:3b` (7/11 ca citation fail):** Các ca `pol-002`, `pol-102`, `pol-103`, `pol-104`, `pol-106`, `pol-109`, `pol-110` trả về câu từ chối mặc định dù KB có dữ kiện. Cần phân tích điểm cosine thực tế của từng ca và tinh chỉnh `min_score`/`top_k` cùng prompt ở Sprint 3.
- **Khởi động nguội trên CPU:** Lượt gọi đầu tiên nạp `qwen2.5:3b` mất ~78s; cần quy trình warm-up trước khi đo p95 chính thức theo `NFR-06`.

## 8. Retro
- **Điểm làm tốt:** Phối hợp tách biệt hợp đồng API giữa AI và Backend giúp ghép luồng trơn tru; phát hiện sớm và vá triệt để lỗ hổng rò rỉ email dạng `%40` trong log `httpx`; đạt coverage ~92% và CI tự động hóa hoàn toàn.
- **Điểm cần cải thiện:** Siết chặt kỷ luật Git & Review theo ruleset mới của Lab Manager — mọi lượt review chéo giữa thành viên phải ghi rõ hạng mục đã kiểm tra/bắt buộc sửa/gợi ý (chỉ dùng **Comment** / **Request changes**, tuyệt đối không tự bấm Approve), tách nhánh sạch từ `main` mới nhất và giữ PR dưới 400 dòng.

## 9. Sprint tới
Các đầu việc dự kiến khởi tạo issue đầu Sprint 3:
- Tối ưu retrieval (`min_score`, `top_k`) và prompt v3 để khắc phục 7 ca over-refusal trên `qwen2.5:3b`.
- Triển khai Ticket Service (`FR-05`), luồng chuyển nhân viên `handoff_to_human` (`FR-06`) kèm chống tạo trùng khi retry, và quản lý ngữ cảnh phiên nhiều lượt (`FR-07`).
- Hoàn thiện giao diện `chat_app` (`FR-01` UI) và lớp guardrail chống prompt injection / ngoài phạm vi (`NFR-05`).
- Mở rộng bộ eval lên $\ge 60$ câu (kèm $\ge 10$ ca an toàn), bổ sung LLM-as-a-judge và đo p95 chính thức (`NFR-06`).

## 10. Hỗ trợ từ mentor
- Review và Approve PR [#<số-PR-75>] (CI `--ci`) và PR đóng `#78` (`DESIGN.md` v1, `ADR-0002`, `WSR-S2.md`).
- Cho ý kiến định hướng xử lý 7 ca over-refusal trên `qwen2.5:3b` và chốt tiêu chí chấm điểm (judge rubric) cùng phạm vi `FR-09` trước khi mở các issue Sprint 3.

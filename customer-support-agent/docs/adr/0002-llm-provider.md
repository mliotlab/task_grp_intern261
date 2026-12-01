# ADR-0002 · Chọn provider LLM cho ShopX
**Trạng thái** · Accepted · **Ngày soạn** · 21/11/2026 · **Ngày chốt** · 01/12/2026
**Người đề xuất** · Trần Minh Khôi · **Người phối hợp** · Nguyễn Quốc Trọng · **Người chốt** · Nguyễn Trần Anh Quân

## Bối cảnh
Dự án ShopX Customer Support Agent cần một LLM provider ổn định cho luồng sinh câu trả lời RAG kèm trích dẫn (`FR-03`), gọi tool theo JSON schema (`FR-04`) và ghi nhận độ trễ/token (`NFR-07`). Provider cần vận hành được trên máy cá nhân của nhóm (bao gồm máy không có GPU rời), không phát sinh rủi ro chi phí/quota bất ngờ và tách biệt rõ với luồng kiểm thử tự động trên CI (`NFR-08`).

## Các phương án
| Phương án | Lợi ích | Hạn chế / Rủi ro |
| --- | --- | --- |
| API do mentor cấp | Đồng nhất tốc độ giữa các máy, chất lượng tiếng Việt và tool calling cao. | Phụ thuộc quota/ngân sách, quản lý API key và kết nối mạng ngoài. |
| **Ollama chạy local (`qwen2.5:3b`, `< 7B`)** | Không tốn phí API, không cần chia sẻ credential, dữ liệu chạy hoàn toàn nội bộ, tương thích giao thức Chat Completions + tool calling. | Tốc độ phụ thuộc phần cứng (máy không GPU mất ~78s cho lượt warm-up đầu tiên); cần hiệu chỉnh prompt để tránh từ chối quá gắt. |

## Quyết định
Chốt sử dụng **Ollama chạy local với model `qwen2.5:3b` (nhóm `< 7B`)** cho môi trường phát triển, demo và chạy đánh giá baseline HTTP theo phê duyệt của Mentor.

Đồng thời giữ **`LLM_PROVIDER=mock`** làm cấu hình mặc định trong `.env.example`, `Makefile` (`make eval-ci`) và GitHub Actions (`.github/workflows/csa-ci.yml`) để pipeline CI luôn chạy nhanh, tất định, không cần tải model hay cấp credential.

## Bằng chứng kiểm chứng Sprint 2
- **Adapter & Docker Runtime:** Adapter đọc `LLM_PROVIDER`, `LLM_MODEL`, `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_TIMEOUT_SECONDS`. Trên môi trường Docker + WSL 2 kết nối Ollama host Windows (`OLLAMA_HOST=0.0.0.0`, cổng `11434`, `LLM_TIMEOUT_SECONDS=120`), toàn bộ luồng hỏi chính sách và 3 ca tra cứu đơn (thiếu/sai/đúng email) chạy ổn định, không lộ PII hay credential trong log.
- **Kết quả Baseline 30 ca qua HTTP (`ollama/qwen2.5:3b`, prompt `v2`, commit `70ecc1c`):** Xem [eval_20261130T131243390418Z.md](../../eval/reports/eval_20261130T131243390418Z.md) — Tool calling đạt **19/19**, tra đơn đã xác minh đạt **3/3**, kiểm tra bảo mật/từ chối đạt **4/4**, ca không có nguồn đạt **1/1**, Observed p95 **2095.3 ms**.
- **Luồng CI tất định (`--ci`):** Đạt **10/10** ca với `LLM_PROVIDER=mock` (p95 **17.7 ms**), tự động xuất artifact `csa-eval-report`.

## Hệ quả và việc cần làm tiếp
- Các máy không có GPU rời cần cấu hình `LLM_TIMEOUT_SECONDS=120` trong `.env` local và gọi warm-up 1 lượt `/v1/chat` trước khi chạy eval HTTP.
- Nhóm giữ nguyên giao diện cấu hình biến môi trường để có thể chuyển sang provider/model lớn hơn ở Sprint 3 (nếu cần) mà không phải sửa logic nghiệp vụ.
- Ở Sprint 3, tập trung tối ưu prompt và ngưỡng retrieval (`min_score`/`top_k`) cho `qwen2.5:3b` nhằm xử lý 7 ca bị over-refusal (citation `4/11`) ghi nhận trên bản baseline Sprint 2. [Notebook](../../notebooks/rag_spike_s1.ipynb) · [Bàn giao phần AI](../SPRINT_2_AI_HANDOFF.md)

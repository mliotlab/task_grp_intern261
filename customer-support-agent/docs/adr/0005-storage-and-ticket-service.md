# ADR-0005 · Lưu trữ SQLite và kiến trúc 3 lớp cho Ticket Service
**Trạng thái** · Accepted · **Ngày soạn** · 03/12/2026
**Người đề xuất** · Nguyễn Quốc Trọng · **Người phối hợp** · Trần Minh Khôi · **Người chốt** · Nguyễn Trần Anh Quân

## Bối cảnh
Sprint 3 yêu cầu lưu trữ bền vững ticket hỗ trợ (`FR-05`) và ticket chuyển nhân viên ưu tiên cao kèm tóm tắt hội thoại (`FR-06`), đồng thời cung cấp REST API cho Admin UI (`FR-08`). Hệ thống cần khởi động gọn bằng `docker compose up`, tránh tạo trùng ticket khi client hoặc tool retry, và vẫn tách bạch ranh giới giữa lớp HTTP, nghiệp vụ và lưu trữ.

## Các phương án
| Phương án | Lợi ích | Hạn chế |
| --- | --- | --- |
| Tách container thứ 3 (`ticket-api :8002`) | Tách biệt hoàn toàn tiến trình với `chat-api`. | Tăng độ phức tạp cấu hình Docker/CI, phát sinh thêm độ trễ gọi HTTP nội bộ cho quy mô dự án 4 tuần. |
| **SQLite + router `/v1/tickets` trong `chat_api` (tách 3 lớp)** | Không cần thêm container hay DB server ngoài; lưu bền vững qua volume `var/`; dễ tách thành service riêng về sau nhờ tách lớp rõ ràng. | Giới hạn ghi đồng thời cao của SQLite (chấp nhận được ở quy mô demo/eval). |

## Quyết định
Theo phê duyệt của Mentor, chọn **SQLite (`var/tickets.db`, cấu hình qua `TICKETS_DB_PATH`)** và gắn router **`/v1/tickets`** ngay trong `chat_api` (không tách container thứ 3), với cấu trúc tách rõ **3 lớp**:
1. **Repository (`support_agent/tickets/repository.py`):** Chỉ thực hiện truy vấn SQLite thuần (CRUD).
2. **Service (`support_agent/tickets/service.py`):** Chứa luật nghiệp vụ (sinh mã `TK-XXXXXX`, chống tạo trùng bằng `idempotency_key`, ép `priority=high` và bắt buộc `conversation_summary` khi handoff, kiểm tra chuyển trạng thái `open -> in_progress -> resolved`).
3. **Router (`services/chat_api/routers/tickets.py`):** Chỉ xử lý HTTP validation, dependency injection và ánh xạ mã lỗi (`201`/`200`/`404`/`409`/`422`).

## Hệ quả
- Tool `create_ticket` và `handoff_to_human` ở tầng AI gọi trực tiếp vào `TicketService`, không truy cập xuống SQLite.
- Nếu cần tách `ticket-api` riêng ở phiên bản mở rộng, chỉ cần chuyển `routers/tickets.py` sang FastAPI app mới mà giữ nguyên `service.py` và `repository.py`.
- File `var/tickets.db` không được commit lên Git; unit/API test dùng `tmp_path` cô lập hoàn toàn.

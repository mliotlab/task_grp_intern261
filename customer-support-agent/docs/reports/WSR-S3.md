# WSR-S3 — ShopX Customer Support Agent

Ngày cập nhật 03/12/2026. Scrum Master / AI Engineer: Khôi. Backend: Trọng.
Trạng thái: In Progress; chưa kết thúc sprint.

## Mục tiêu và phần việc

Khôi phụ trách AI ticket/handoff, dùng history, guardrail, citation, eval v1,
LLM-as-judge, EVAL_REPORT và WSR-S3. Trọng phụ trách SQLite/REST, lưu phiên,
tracing chi phí, UI, TEST_PLAN và DESIGN v2 cùng phép đo latency chính thức.

## Tiến độ của Khôi

- Đã chuẩn bị orchestration có xác minh tra đơn nhiều lượt và ràng buộc session.
- Đã nối contract TicketService của Trọng; chỉ báo ticket/handoff sau receipt lưu thành công.
- Đã thêm guardrail quy tắc và chặn thao tác ghi từ câu phủ định/câu hỏi về quy trình.
- Đã thêm prompt v3, đối chiếu quote gốc và trace nguyên nhân fallback.
- Đã chuẩn bị 60 ca / 65 lượt, 10 attack, kiểm từng lượt và 15 đề bài cho Trọng soạn thêm.
- Đã có rubric judge, công cụ chọn 20 mẫu chấm độc lập và đối chiếu fingerprint.
- Đã kiểm local 104 test, và 110 test khi dùng thêm snapshot SQLite của Trọng; S2 mock CI 10/10.
- Đã chia bảy nhóm PR nhỏ và chuẩn bị script push; chưa push/merge thành công từ phiên này.

## Phối hợp và trở ngại

PR Backend #147/#149/#150 đang là dependency cần tích hợp. Chưa thay thế công việc
TEST_PLAN/DESIGN/UI của Trọng. Đã đối chiếu schema và chạy 6 integration test với module SQLite.
Trọng bổ sung 15 ca theo các slot be-301..315, gồm case cần kiểm DB/log/concurrency trực tiếp.
GitHub connector trả 403 khi tạo branch/issue; git CLI lỗi DNS. Code giữ trong checkout riêng,
không sửa bản làm việc cũ còn uncommitted changes.

Chưa có Docker/Ollama chạy được trong môi trường kiểm tra. Bảy lỗi citation baseline
vẫn cần rerun với Qwen thật; prompt v3 và unit tests chưa phải bằng chứng model đã cải thiện.
Chưa có điểm chấm tay hay kết quả judge thật để ghi tỷ lệ chất lượng.

## Công việc tiếp theo và điều kiện hoàn tất

1. Push và mở các PR theo thứ tự trong AI handoff; lấy review, approval và CI xanh.
2. Ghép phần Backend, chạy 30 ca đối chứng và toàn bộ v1 bằng provider thật.
3. Mỗi người chấm 10 mẫu, đối chiếu judge; Trọng cung cấp benchmark 50 lượt và test Backend.
4. Cập nhật EVAL_REPORT/TEST_PLAN theo kết quả thực tế, demo và chốt với mentor.

Chỉ chuyển Done khi đã merge và nghiệm thu theo CONTRIBUTING.md.
Xem [EVAL_REPORT](../EVAL_REPORT.md) và [AI handoff](../SPRINT_3_AI_HANDOFF.md).

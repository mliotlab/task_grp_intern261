# Weekly Status Report · Sprint 1

**Dự án** · Customer Support Agent / ShopX · **Scrum Master** · Trần Minh Khôi
**Trạng thái** · Amber · **Mốc đối chiếu** · `d7ac0eb`, 30/11/2026

## 1. Tóm tắt

`main` có kế hoạch Sprint 1, 21 tài liệu chính sách và 30 ca eval v0. Bản PRD và Design trên mốc đối chiếu còn là khung mẫu. Phần AI của hai tài liệu đã được soạn để review cùng Trọng. Notebook TF-IDF chạy lại đủ 10 câu phát triển.

## 2. Mục tiêu và kết quả

Mục tiêu Sprint 1 gồm PRD v1.0, Design v0, ít nhất 20 tài liệu ShopX và 30 ca eval v0. Số lượng KB và eval đạt mục tiêu. PRD và Design còn cần tích hợp phần bổ sung và xác nhận bản chung.

## 3. Tiến độ

| Đầu ra | Phụ trách | Trạng thái tại mốc đối chiếu |
| --- | --- | --- |
| Kế hoạch, 10 policy thuộc Returns, Warranty và Promotions, 12 ca eval mới | Khôi | Đã merge trong [#23](https://github.com/mliotlab/task_grp_intern261/pull/23). |
| Policy và ca eval bổ sung phần Backend | Trọng | Đã merge trong [#26](https://github.com/mliotlab/task_grp_intern261/pull/26) và [#31](https://github.com/mliotlab/task_grp_intern261/pull/31). |
| PRD, Design | Khôi và Trọng | [#25](https://github.com/mliotlab/task_grp_intern261/pull/25) và [#24](https://github.com/mliotlab/task_grp_intern261/pull/24) đã merge. Nội dung phần AI được chuẩn bị cho lượt review tiếp theo. |
| Notebook RAG | Khôi | Chạy lại trên KB tại mốc đối chiếu. Có output cho đủ 10 câu và nhận xét cho hai câu trích chưa đạt. |

## 4. Chỉ số

- **KB và eval v0** · 21 file nội dung, 30 ID eval riêng. Tập v0 gồm 12 ca policy, 8 ca order, 5 ca handoff và 5 ca attack.
- **Notebook** · Nguồn đúng trong top 4 ở 8/8 câu có nguồn, kiểm tra cụm từ đạt 6/8, từ chối 2/2 câu thiếu dữ kiện. Kết quả dùng bộ phát triển riêng và baseline trích xuất.
- Số giờ, tỷ lệ CI và thời gian review trung bình chưa có số liệu xác nhận cho Sprint 1.

## 5. Demo

Mở `customer-support-agent/notebooks/rag_spike_s1.ipynb`. Dùng `dev-01` để xem câu trả lời có nguồn, `dev-06` để xem trường hợp tìm đúng tài liệu nhưng chọn sai đoạn, và `dev-10` để xem hành vi thiếu dữ kiện.

## 6. Quyết định kỹ thuật

Dùng TF-IDF theo mục và trích xuất nguyên văn cho spike. ADR về provider cần xác nhận model, endpoint, quota hoặc tài nguyên trước khi đánh giá câu trả lời sinh bởi LLM.

## 7. Rủi ro và việc còn mở

Rà lại sự nhất quán giữa điều kiện trong policy và nhãn của từng case. Chốt nội dung PRD, Design chung và nguồn lực chạy model với Trọng và mentor.

## 8. Retro

Ghi nhận từ việc chạy lại spike. Giữ bộ phát triển riêng và lưu đoạn nguồn để review. Bổ sung kiểm tra chất lượng đoạn trích ở Sprint 2 vì đúng tài liệu vẫn có thể chọn sai câu.

## 9. Sprint tới

Thực hiện [issue #42](https://github.com/mliotlab/task_grp_intern261/issues/42) cho phần AI Sprint 2. Mục tiêu gồm nạp KB, trả lời policy có citation, tra đơn đã xác minh và eval qua Chat API.

## 10. Hỗ trợ từ mentor

Xác nhận quyết định provider/model và review PRD, Design bản tích hợp. Cập nhật các số liệu của buổi Sprint Review khi có nguồn xác nhận.

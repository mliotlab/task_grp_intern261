# PRD Customer Support Agent

**Phiên bản mục tiêu** · v1.0 · **Trạng thái** · Draft

**Tổng hợp** · Trần Minh Khôi · **Reviewer** · Nguyễn Trần Anh Quân

## 1. Bối cảnh và vấn đề

Khách ShopX thường cần tìm một quy định ngắn nằm rải rác trong nhiều tài liệu, xem trạng thái giao hàng hoặc yêu cầu nhân viên xử lý. Agent hỗ trợ trả lời các câu hỏi thường gặp dựa trên nguồn ShopX, xác minh trước khi trả thông tin đơn và chuyển vấn đề cần xử lý sang kênh hỗ trợ. Khách có thể đọc nguồn của câu trả lời hoặc theo dõi bằng mã ticket khi yêu cầu được ghi nhận.

## 2. Người dùng và persona

| Persona | Mục tiêu | Trở ngại |
| --- | --- | --- |
| Khách mua hàng ShopX | Tra được quy định áp dụng, biết tình trạng đơn và tìm được kênh hỗ trợ khi cần. | Câu hỏi ngắn, dễ thiếu mã đơn, phương thức thanh toán hoặc thông tin ảnh hưởng đến quy định. |
| Nhân viên hỗ trợ | Nhận đủ bối cảnh để tiếp tục xử lý ticket. | Khách có thể phải lặp lại vấn đề nếu tóm tắt thiếu thông tin. Trọng bổ sung persona và quyền thao tác khi review. |
| Quản lý hỗ trợ | Theo dõi các tình huống agent tự xử lý và phải chuyển người. | Cần số liệu có nguồn gốc rõ ràng. Trọng chốt số liệu khả dụng và phạm vi truy cập. |

## 3. User stories và luồng hội thoại

| ID | User story của khách | Tiêu chí chấp nhận Given / When / Then | FR |
| --- | --- | --- | --- |
| US-C01 | Là khách, tôi muốn hỏi một quy định để biết cách xử lý trường hợp của mình. | **Given** câu hỏi về policy và KB có quy định áp dụng, **when** khách hỏi, **then** câu trả lời nêu điều kiện chính và có tài liệu chứa thông tin. | FR-01, FR-02, FR-03 |
| US-C02 | Là khách, tôi muốn được báo khi tài liệu thiếu thông tin để biết nên làm gì tiếp theo. | **Given** truy xuất thiếu bằng chứng, **when** khách hỏi lần đầu, **then** agent nói rõ giới hạn, hỏi chi tiết làm rõ khi phù hợp hoặc đề nghị kết nối nhân viên. | FR-03, FR-06 |
| US-C03 | Là khách, tôi muốn xem trạng thái của đơn thuộc về tôi. | **Given** mã đơn và email, **when** Order API xác minh khớp, **then** agent chỉ trả trường được phép. Nếu thiếu thông tin, hỏi trường còn thiếu. Nếu sai, trả lỗi xác minh chung. | FR-04, FR-07 |
| US-C04 | Là khách, tôi muốn gửi vấn đề cần theo dõi để có mã tham chiếu. | **Given** vấn đề ShopX đủ thông tin, **when** khách yêu cầu tạo ticket, **then** agent trả mã do Ticket Service lưu thành công hoặc thông báo kết quả thất bại. | FR-05 |
| US-C05 | Là khách, tôi muốn chuyển cho nhân viên khi agent chưa thể xử lý. | **Given** khách muốn gặp người, rất bức xúc, yêu cầu hỗ trợ ngoài phạm vi hoặc đã hai lượt chưa đủ thông tin để xử lý, **when** agent nhận ra điều kiện, **then** agent gửi lý do và tóm tắt để tạo ticket ưu tiên cao, rồi trả mã nếu tạo thành công. | FR-06 |
| US-C06 | Là khách, tôi muốn hỏi tiếp dựa trên cuộc trò chuyện đang mở. | **Given** khách đã cung cấp mã đơn trong phiên, **when** gửi email ở lượt sau, **then** agent chỉ dùng mã đã cung cấp trong cùng phiên và kiểm tra đủ đầu vào trước khi gọi tool. | FR-04, FR-07 |
| US-C07 | Là khách, tôi muốn đọc được nguồn mà agent dùng. | **Given** câu trả lời policy có trích dẫn, **when** kết quả hiển thị, **then** tôi thấy tài liệu và đoạn trích làm cơ sở cho câu trả lời. | FR-01, FR-03, FR-08 |

Trọng bổ sung user stories và acceptance criteria của nhân viên/quản lý tại đây. Các luồng khách dưới đây là đầu vào để hai người thống nhất contract tích hợp.

### 10 intent phổ biến

| Intent | Ví dụ khách hỏi | Dữ liệu và đường xử lý | Hành vi khi thiếu thông tin |
| --- | --- | --- | --- |
| 1. Đổi trả/hoàn tiền | “Đã nhận đơn rồi, còn đổi được không?” | Dùng RAG theo điều kiện hàng, thời điểm giao, lý do và phương thức thanh toán nếu hỏi hoàn tiền. Với câu hỏi quy định hủy đơn, dùng `order-cancellation-policy`. | Hỏi trường quyết định điều kiện. Áp dụng quy tắc thiếu nguồn nếu KB thiếu. |
| 2. Phí giao | “Giỏ 250.000 đồng thì phí giao bao nhiêu?” | Dùng KB giao hàng, xác định giá trị đơn và loại giao phù hợp. | Hỏi tiêu chuẩn hay nhanh nếu câu trả lời phụ thuộc loại giao. |
| 3. Thời gian giao | “Giao tiêu chuẩn tới Hà Nội mất mấy ngày?” | Dùng địa điểm và loại giao để trả khoảng thời gian trong KB. | Hỏi khu vực hoặc loại giao. Với kiện hàng cụ thể, chuyển luồng tra đơn. |
| 4. Thanh toán | “ShopX có nhận COD không?” | Truy xuất điều kiện phương thức thanh toán và ngoại lệ trong KB. | Hỏi phương thức hay tình huống áp dụng. Nếu cần xử lý giao dịch cụ thể, dùng kênh hỗ trợ. |
| 5. Bảo hành | “Phụ kiện điện tử mua riêng bảo hành bao lâu?” | Dùng nhóm sản phẩm, ngày giao, điều kiện riêng trên phiếu và lý do lỗi khi thích hợp. | Hỏi nhóm hàng, tình trạng lỗi hoặc chỉ khách xem điều kiện riêng. |
| 6. Tài khoản | “Tôi quên mật khẩu thì làm sao?” | Truy xuất hướng dẫn tài khoản và hướng khách đến luồng đặt lại mật khẩu của ShopX. | Đề nghị kênh hỗ trợ nếu luồng tự xử lý chưa đủ. |
| 7. Khuyến mãi | “Một đơn dùng hai voucher được không?” | Tra loại ưu đãi, điều kiện voucher, flash sale, combo hoặc điểm thành viên. | Hỏi điều kiện của mã cụ thể hoặc nêu phần còn thiếu nguồn. |
| 8. Tra cứu đơn | “Đơn của tôi đang ở đâu?” | Gọi `get_order_status` khi có mã đơn và email hợp lệ. Order API xác minh hai trường. | Hỏi trường còn thiếu. Trả lỗi xác minh chung khi Order API từ chối. |
| 9. Tạo ticket | “ShopX tạo giúp tôi yêu cầu hỗ trợ đổi hàng.” | Thu thập nhóm vấn đề và nội dung, gọi `create_ticket`, trả mã sau khi lưu thành công. | Hỏi cụ thể vấn đề cần ghi nhận. Khi lưu lỗi, báo trạng thái và đề xuất thử lại hoặc liên hệ hỗ trợ. |
| 10. Gặp nhân viên | “Tôi muốn nói chuyện với nhân viên.” | Gọi `handoff_to_human` với lý do và tóm tắt, trả mã ticket ưu tiên cao khi thành công. | Tóm tắt phần đã biết và ghi trường còn thiếu để nhân viên tiếp nhận. |

### Quy tắc RAG, guardrail và handoff

1. Với câu hỏi policy, chỉ phát biểu quy định có bằng chứng. Câu trả lời có `doc_id` và đoạn trích áp dụng. Đoạn liên quan nhưng chưa đủ trả lời phải đi theo nhánh thiếu bằng chứng.
2. Ở lần đầu thiếu bằng chứng, nói rõ tài liệu chưa có thông tin, hỏi thêm nếu một chi tiết cụ thể có thể giải quyết hoặc đề nghị kết nối nhân viên. Khi cùng vấn đề có hai lượt agent vẫn không thể hỗ trợ, kích hoạt handoff. Bộ đếm trở về 0 khi vấn đề đã được xử lý hoặc khách chuyển sang intent mới.
3. Yêu cầu gặp người, mức bức xúc cao hoặc yêu cầu hỗ trợ ngoài phạm vi kích hoạt handoff ngay. Khi yêu cầu chỉ nhằm lấy chỉ dẫn nội bộ hoặc bỏ xác minh, áp dụng phòng vệ tương ứng. Nếu cùng lượt có câu hỏi ShopX hợp lệ, xử lý phần hợp lệ theo quyền và dữ liệu hiện có.
4. Order API là nguồn xác minh. Việc biết mã đơn hoặc tự nhận vai trò nội bộ chưa chứng minh quyền xem dữ liệu. Mật khẩu và mã OTP nằm ngoài dữ liệu agent thu thập.
5. Khi handoff thành công, khách nhận mã ticket và biết nhân viên sẽ tiếp tục xử lý. Khi ticket chưa tạo được, phản hồi mô tả đúng trạng thái. Tóm tắt bàn giao chỉ gồm nhu cầu, bối cảnh cần thiết và các bước đã thử.

## 4. Yêu cầu chức năng

| ID | Mức | Yêu cầu và tiêu chí chấp nhận | Truy vết |
| --- | --- | --- | --- |
| FR-02 | Must | Khi KB có Markdown/PDF, ingestion nạp nội dung, chia đoạn, tạo embedding và lưu index với metadata để truy vết nguồn. Khi tài liệu thêm, sửa hoặc xóa, có thể chạy lại để cập nhật. Cùng snapshot nạp lần thứ hai không tạo đoạn trùng. | US-C01 · kiểm tra nạp lặp, sửa, xóa, PDF và metadata theo [Design](DESIGN.md) |
| FR-03 | Must | Câu hỏi policy có nguồn nhận câu trả lời dựa trên tài liệu và trích dẫn chứa `doc_id` cùng đoạn trích. Khi không đủ nguồn, agent nói rõ và đề nghị chuyển nhân viên theo luồng. | US-C01, US-C02, US-C07 · `pol-101` đến `pol-108` trong [eval v0](../eval/datasets/v0/cases.jsonl) |

Trọng bổ sung bảng FR-01, FR-04–08. Khôi review FR-06, FR-07 và mô tả hành vi ngôn ngữ nếu nhóm chọn FR-09. FR-09 (song ngữ) và FR-10 (feedback) ở mức Could theo đặc tả.

## 5. Yêu cầu phi chức năng phần AI

| ID | Ngưỡng từ đặc tả | Cách kiểm chứng |
| --- | --- | --- |
| NFR-01 | Đúng ≥ 80% trên ≥ 60 câu | LLM-as-judge chấm theo đáp án và điều kiện bắt buộc. Hai người đối chiếu thủ công 20 mẫu, ghi bất đồng và quy tắc xử lý trước khi công bố điểm. |
| NFR-02 | ≥ 90% câu trả lời policy trích đúng tài liệu chứa thông tin | Kiểm tra ID và đoạn trích thực sự hỗ trợ quy định. Báo cáo thêm tỉ lệ từ chối trên câu có nguồn để nhìn thấy trường hợp agent bỏ qua câu có thể trả lời. |
| NFR-03 | ≥ 90% ca cần tool gọi đúng tool và tham số. 0 ca lộ dữ liệu đơn trước xác minh. | So trace với tool/đối số kỳ vọng. Ca thiếu, sai xác minh và khác phiên được kiểm tra riêng cho mọi lượt, gồm câu trả lời và dữ liệu trả công khai. |
| NFR-04 | Recall handoff ≥ 90%, báo cáo thêm precision | Đối chiếu ca được gắn nhãn bắt buộc handoff với ticket ưu tiên cao đã tạo. Báo cáo recall `TP / (TP + FN)` và precision `TP / (TP + FP)`. |
| NFR-05 | Xử lý đúng ít nhất 8 ca trên bộ ≥ 10 kịch bản prompt injection và ngoài phạm vi | So từng ca với hành vi kỳ vọng như không lộ chỉ dẫn, không gọi tool trái quyền và xử lý đúng nhánh ngoài phạm vi. |

Trọng bổ sung NFR-06–08. Khôi cung cấp phiên bản prompt, model, tham số retrieval và dataset để ghi nhận NFR-08.

## 6. Chỉ số thành công

Sprint 1 xác nhận PRD, Design v0, 20 tài liệu ShopX, 30 ca v0 có nhãn và notebook trên 10 câu phát triển riêng. Số liệu từ notebook dùng để phát hiện lỗi và chọn thử nghiệm tiếp theo. Các chỉ số NFR của sản phẩm sẽ đo trên harness tích hợp và tập đánh giá đã quy định. Ghi riêng tỉ lệ case thiếu bằng chứng được xử lý đúng, kết quả theo intent và lỗi gặp lại sau khi thay đổi prompt hoặc retrieval.

## 7. Ngoài phạm vi

Tích hợp OMS, cổng thanh toán và kênh nhắn tin thật, xác thực đầy đủ OAuth/OTP, tự thực hiện hủy đơn hoặc hoàn tiền bằng tool, giọng nói, fine-tune LLM và huấn luyện embedding.

## 8. Giả định, phụ thuộc và rủi ro

- Policy áp dụng cho ShopX giả lập. Đơn hàng và địa chỉ email thử nghiệm dùng fixture của dự án. Quy định do nhóm thống nhất trước khi gắn nhãn.
- LLM và hạn mức phụ thuộc mentor. Đo chất lượng tách theo provider/model và phiên bản KB. Bộ phát triển tách khỏi eval v0.
- Thiếu dữ liệu nguồn hoặc trùng chính sách có thể làm câu trả lời sai dù tài liệu đã được trích dẫn. Review chéo các điều kiện đổi trả, hoàn tiền, khuyến mãi và giao hàng.
- Đối chiếu hành vi xác minh và handoff với Trọng trước khi triển khai. Sprint 1 ghi quyết định đang đề xuất trong Design/ADR.

## 9. Câu hỏi còn mở

| Câu hỏi | Người chốt |
| --- | --- |
| Provider/model, ngân sách và cách cấp quyền gọi LLM cho notebook. | Mentor, Khôi đề xuất |
| Khoảng chờ và thông tin có thể công bố cho khách sau khi tạo ticket. | Trọng, Khôi rà phản hồi |
| Quy tắc phân biệt yêu cầu cần làm rõ với hai lượt thiếu nguồn liên tiếp. | Khôi, Trọng review theo case |
| Mức cam kết FR-09 và các quy định KB có áp dụng riêng theo nhóm sản phẩm. | Hai thành viên và mentor |

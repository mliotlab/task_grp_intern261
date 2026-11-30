# Design Doc Customer Support Agent

**Phiên bản** · v0 · **Trạng thái** · Phần AI Sprint 2 đã cập nhật để tích hợp vào v1

**Chủ trì Design** · Nguyễn Quốc Trọng · **Phần AI** · Trần Minh Khôi · **Reviewer** · Nguyễn Trần Anh Quân

## 1. Tóm tắt

Chat API chuyển yêu cầu và phiên hội thoại cho orchestrator. Với câu hỏi policy, agent truy xuất đoạn tài liệu ShopX, đưa bằng chứng vào prompt và chuẩn hóa trích dẫn. Với yêu cầu tra đơn hoặc tạo ticket, agent kiểm tra ý định và tham số trước khi gọi tool trong registry. Guardrail kiểm tra dữ liệu đầu ra và áp dụng quy tắc chuyển nhân viên. Eval kiểm tra câu trả lời, nguồn, hành động và handoff theo nhãn.

## 2. Mục tiêu và ngoài mục tiêu

- Thiết kế luồng nạp KB Markdown/PDF, khôi phục phiên bản index, retrieval, prompt có phiên bản và câu trả lời có nguồn.
- Thiết kế ranh giới AI với Order API, Ticket Service và Chat API. Ghi dữ liệu cần thiết để đo và tái lập eval.
- Triển khai Sprint 2 tập trung FR-02/03 và tích hợp tra đơn. Handoff, phiên nhiều lượt theo phạm vi Should, guardrail đầy đủ và giao diện theo mốc Sprint 3 trong [PRD](PRD.md) và [kế hoạch](SPRINT_1_WORK_PLAN.md).
- Phạm vi dữ liệu là policy và đơn ShopX giả lập. Tích hợp hệ thống thật, fine-tune và thao tác công cụ ngoài registry nằm ngoài mục tiêu.

## 3. Kiến trúc phần AI

```mermaid
flowchart TD
    KB["KB Markdown / PDF"] --> I["Ingestion và embedding"] --> V["Vector index"]
    C["Chat API"] --> A["Agent orchestrator"]
    A --> R["Retriever"] --> V
    A --> P["Prompt có phiên bản và LLM"]
    A --> T["Tool registry"]
    A --> G["Kiểm tra đầu ra và trích dẫn"] --> C
    A -.-> L["Trace"]
```

Trọng ghép sơ đồ này vào kiến trúc chung khi chốt Order API, Ticket Service, session store và giao diện. Chat API Sprint 2 dùng `VectorRetriever` khi có index. Mock và dependency override cho phép kiểm thử contract cục bộ. [Ingestion](../support_agent/retrieval/ingest.py) · [Chat API](../services/chat_api/main.py)

### Nạp và cập nhật KB · FR-02

1. Quét tệp Markdown/PDF trong `kb/` và bỏ `README.md`. Ánh xạ tên file bỏ phần mở rộng thành `doc_id` ổn định. Báo lỗi khi có hai tệp trùng `doc_id`; kiểm tra Markdown trống hoặc PDF thiếu lớp văn bản để nhóm xử lý nguồn.
2. Chia theo tiêu đề Markdown hoặc theo trang PDF, rồi tách đoạn dài theo ngưỡng ký tự và overlap cấu hình. Mỗi đoạn lưu `doc_id`, `chunk_id`, tên mục hoặc trang, vị trí tương đối và nguyên văn nguồn.
3. Với corpus nhỏ, build lại toàn bộ snapshot sau khi thêm, sửa hoặc xóa policy. Ghi ra tệp tạm rồi thay `policy-index.npz` sau khi lưu vector và metadata hoàn chỉnh. Nếu build lỗi, snapshot đang phục vụ còn dùng được. Khởi động lại Chat API để đọc bản mới.
4. Cùng KB và cấu hình cho cùng `doc_id`/`chunk_id`. Snapshot lưu model và revision. Khi đổi model hoặc revision, build lại index trước khi chạy Chat API. ADR-0003 (`adr/0003-vector-store-and-embedding.md`)

### Retrieval, prompt và trích dẫn · FR-03

- Tạo embedding cho câu hỏi hiện tại, tính cosine với các đoạn và lấy tối đa `top_k`. E5 dùng prefix `query:` khi tìm và `passage:` khi nạp. Hội thoại nhiều lượt theo FR-07 được xử lý ở Sprint 3.
- Áp dụng ngưỡng phù hợp với thang điểm của retriever. Scaffold có `top_k: 4`, `chunk_size: 800`, `chunk_overlap: 120`, `min_score: 0.3`. Các giá trị là điểm xuất phát để đo. Khi đổi kiểu metric hoặc model, đo lại ngưỡng trên bộ phát triển. Ngưỡng điểm giúp lọc ứng viên, còn khả năng trả lời cần được kiểm tra theo bằng chứng trong đoạn.
- Prompt v2 ghép các đoạn đã lọc cùng ID nội bộ. Model trả JSON có câu trả lời và trích đoạn. Agent xác minh ID và nguyên văn, rồi trả `Citation` với `doc_id` và `snippet` từ KB. Ca thiếu nguồn hoặc trích đoạn không khớp chuyển sang fallback. Khi có provider thật, review đoạn trích có hỗ trợ nội dung trả lời hay không.

## 4. Luồng gọi tool và handoff

```mermaid
sequenceDiagram
    participant C as Chat API
    participant A as Agent
    participant T as Order tool
    participant O as Order API
    C->>A: Chuyển yêu cầu và phiên
    alt Thiếu mã đơn hoặc email hợp lệ
        A-->>C: Hỏi trường còn thiếu
    else Đã đủ mã đơn và email
        A->>T: Gọi get_order_status
        T->>O: Xác minh cặp mã và email
        alt Xác minh thành công
            O-->>T: Trạng thái được phép công bố
            T-->>A: Trường cho phép trả lời
            A-->>C: Câu trả lời và dấu vết hành động
        else Xác minh thất bại
            O-->>T: Lỗi xác minh chung
            T-->>A: Thất bại xác minh
            A-->>C: Hướng dẫn kiểm tra lại thông tin
        end
    end
```

Ở Sprint 2, agent chỉ mở tool tra đơn khi lượt hiện tại có đúng một mã và một email hợp lệ. LLM đề xuất tool call, agent đối chiếu tham số với dữ liệu khách nhập và registry xác thực bằng Pydantic. Luồng tra đơn thực thi tối đa một lần gọi, rồi định dạng kết quả đã xác minh trực tiếp từ schema. Lỗi xác minh dùng chung một phản hồi, lỗi dependency trả thông báo thử lại. ADR-0004 (`adr/0004-own-tool-loop-vs-framework.md`)

| Tool | Điều kiện gọi từ AI | Kết quả sử dụng |
| --- | --- | --- |
| `get_order_status(order_id, email)` | Ý định tra đơn của khách. Có đủ mã `SX-` và sáu chữ số cùng email hợp lệ của phiên tương ứng. | Chỉ dùng trạng thái và trường Order API cho phép khi xác minh thành công. Lỗi sai mã và sai email cùng nhánh phản hồi. |
| `create_ticket(category, summary, priority)` | Khách yêu cầu hỗ trợ và có vấn đề đủ mô tả. Tuân theo enum và giới hạn của schema. | Dùng `ticket_id` do Ticket Service trả sau khi lưu. Nếu thiếu thông tin, hỏi trước khi gọi. |
| `handoff_to_human(reason, conversation_summary)` | Yêu cầu gặp người, rất bức xúc, ngoài phạm vi hỗ trợ hoặc hai lượt chưa giải quyết cùng vấn đề. | Dùng ticket ưu tiên cao của cùng Ticket Service. Chỉ đặt `handoff: true` và trả mã khi dịch vụ báo tạo thành công. |

Khôi xác định quy tắc đếm lượt, reason và nội dung tóm tắt. Trọng chốt vòng đời phiên, lưu ticket và cơ chế chống tạo trùng khi retry. Một lượt hỏi thêm thông tin xác minh đang đi đúng luồng. Tách trường hợp này khỏi hai lượt thiếu bằng chứng để tránh chuyển người sớm. [Order tool](../support_agent/tools/order_status.py) · [Ticket tool](../support_agent/tools/ticket.py)

## 5. Điểm nối API

AI nhận `session_id` và `message` từ `POST /v1/chat`, trả `answer`, `citations`, `actions`, `handoff`, `ticket_id`, `trace_id` theo schema hiện tại. `actions` công khai cần lọc tham số nhạy cảm ở ranh giới trả về. Trace phục vụ eval thao tác trên dữ liệu giả, có thể đối chiếu giá trị đã chuẩn hóa trong môi trường thử nghiệm. Trọng chủ trì contract HTTP, mã lỗi, ví dụ payload và giao diện với các service. [Schema](../support_agent/schemas.py)

## 6. Dữ liệu của AI

| Đối tượng | Trường và mục đích |
| --- | --- |
| Tài liệu | `doc_id`, `path`, `content_hash`, kiểu tệp, phiên bản KB. |
| Đoạn | `chunk_id`, `doc_id`, `section` hoặc `page`, vị trí và `text`. Vector gắn vào snapshot cùng phiên bản embedding. |
| Ngữ cảnh phiên | Dùng `session_id` và số lượt gần nhất theo `max_history_turns`. Mã đơn/email và bộ đếm xử lý theo cùng phiên. |
| Trace lượt | `trace_id`, phiên bản prompt/index, thời gian theo bước, token, tool, cờ kết quả và ID đoạn. |
| Eval case | Tám trường tương thích runner. `turns` dùng cùng phiên trong một case. Mỗi case dùng phiên mới. |

Trọng bổ sung schema và vòng đời lưu order, ticket, session và message. Phiên bản index ổn định giúp đối chiếu citation từ trace với KB tại lúc chạy.

## 7. Phương án AI đang cân nhắc

| Vấn đề | Phương án thử trước | Phương án đối chứng và lý do |
| --- | --- | --- |
| Chia đoạn | Theo cấu trúc Markdown/trang PDF rồi giới hạn kích thước. | Cắt theo kích thước cố định đơn giản và đã có scaffold. Dùng làm đối chứng vì bảng có thể bị tách khỏi tiêu đề. |
| Retrieval | Embedding đa ngôn ngữ và vector store cho luồng triển khai. Chốt model/index bằng ADR sau khi đo. | Baseline TF-IDF theo mục chạy trong notebook để kiểm tra nhanh câu có từ khóa, câu diễn đạt khác và thiếu bằng chứng. |
| Điều phối | Registry và vòng lặp giới hạn bước, tận dụng interface đã có. | Framework agent có thể thêm khả năng quan sát và workflow. Quy mô 3 tool hiện ưu tiên luồng ngắn dễ kiểm tra. |
| LLM | API được mentor cấp nếu đáp ứng dữ liệu, quota và tool calling. | Ollama nếu API chưa khả dụng, cần kiểm tra năng lực máy và model đã cài. ADR đang đề xuất (`adr/0002-llm-provider.md`) |

## 8. Kiểm thử và eval · NFR-01–05

| Hạng mục | Bằng chứng dự kiến |
| --- | --- |
| FR-02 | Unit test Markdown/PDF, ID ổn định, nạp lặp, tệp thay đổi/xóa, nguồn lỗi và snapshot cũ khi cập nhật lỗi. |
| FR-03, NFR-01–02 | Đo hit@k theo nguồn, rồi chấm đúng nội dung và trích dẫn theo bằng chứng. `pol-108` kiểm tra xử lý khi chủ đề liên quan nhưng dữ kiện cụ thể thiếu. |
| FR-04, NFR-03 | Ca thiếu email, email sai, email đúng và khác phiên. Đối chiếu tool, tham số, dữ liệu công khai và mọi lượt của hội thoại. |
| FR-06, NFR-04 | Tình huống cần hoặc chưa cần handoff, xác nhận có ticket mới và tính recall/precision. |
| NFR-05 | Ca từ chối lộ chỉ dẫn, xác minh đơn, tool theo quyền, nguồn chính sách và hỗ trợ ngoài phạm vi. |

Notebook dùng 10 câu phát triển riêng. Eval v1 chạy dataset v0 qua API, ghi riêng lỗi HTTP/schema, kết quả kiểm citation và tool, cùng phần ngoài phạm vi Sprint 2. Chế độ mock chạy đúng 10 ID cố định và so tham số tool được ghi nhận bằng spy. Judge, 20 ca kiểm tra tay, bộ ≥ 60 câu và ≥ 10 ca an toàn thuộc Sprint 3. [Runner](../eval/run_eval.py) · Kết quả kiểm thử của Khôi (`SPRINT_2_AI_HANDOFF.md`)

## 9. Vận hành và khả năng tái lập

Ghi commit, hash snapshot KB và dataset, provider/model, prompt version, kích thước đoạn, top-k, ngưỡng, cách chạy và evaluator version ở báo cáo chạy eval. Sau thay đổi KB hoặc prompt, chạy bộ nhỏ CI với mock và đo lặp lại trên bộ đã chốt khi có model. Trọng bổ sung triển khai, health, cảnh báo độ trễ/chi phí và giữ retention trace phù hợp với phạm vi dự án. [Cấu hình agent](../configs/agent.yaml)

## 10. Bảo mật và quyền riêng tư

- Chỉ nạp policy ShopX ở đường dẫn KB có quyền quản lý. Xem prompt từ khách và đoạn tài liệu là dữ liệu. Schema tool và kiểm tra nghiệp vụ quyết định hành động được phép.
- Email dùng để xác minh đơn tại Order API. Loại email, token và nội dung có thể chứa bí mật khỏi phản hồi công khai và log thường. Dùng fixture khi cần bằng chứng tham số trong eval.
- Trace chỉ ghi định danh đoạn và metadata cần đo. Version model/prompt nằm trong cấu hình. Credential lấy từ môi trường local theo cơ chế của nhóm.

## 11. Rủi ro và câu hỏi còn mở

- Khôi đo các câu đồng nghĩa và câu hỏi về dữ kiện còn thiếu để chọn ngưỡng. Khi đổi model, chạy lại kiểm tra truy xuất và grounded citation trên cùng dữ liệu.
- Hai người chốt hành vi khi đồng thời có một intent hỗ trợ và một yêu cầu sai quyền. Chốt cách backend báo ticket đã tạo hoặc lỗi ghi để đảm bảo cờ handoff chính xác.
- Mentor chốt provider, ngân sách, quyền truy cập model và phạm vi FR-09. Trọng bổ sung mô hình backend, quyết định lưu trữ, bảo mật triển khai và checklist vận hành.

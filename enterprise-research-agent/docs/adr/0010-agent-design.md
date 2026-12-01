# ADR-0010: Thiết kế điều phối Research Agent

**Status:** Accepted

**Date:** 29/11/2026

**Updated:** 01/12/2026

**Issue:** ERA-46 – Agent Design ADR

**Deciders:** Nhóm SE-AI-02 và mentor Trần Phan Đăng Khôi

**Owner:** R3 – Nguyễn Hoàng Nhân

**Requirements:** FR-03, FR-04, FR-05, FR-07, FR-10, NFR-01, NFR-02, NFR-03, NFR-04, NFR-06, NFR-07

**Related Documents:** Requirement Specification v1.0, [`docs/DESIGN.md`](../DESIGN.md), [`ADR-0002`](0002-job-queue.md), [`ADR-0003`](0003-llm-provider.md)


## 1. Context

Enterprise Research Agent cần cơ chế điều phối (orchestration) cho `worker-research` để nhận câu hỏi nghiên cứu, truy xuất tài liệu thuộc bộ sưu tập của người dùng và tổng hợp báo cáo Markdown có trích dẫn nguồn (`FR-03`, `FR-05`, `FR-07`).

Thiết kế phải thỏa mãn đồng thời các ràng buộc thực tế của dự án:

- **Chất lượng & trích dẫn:** Độ chính xác trích dẫn ≥ 90% (`NFR-01`) và độ bao phủ ý chính ≥ 70% trên bộ 30 câu hỏi (`NFR-02`).
- **Độ trễ & hạn mức API:** Thời gian xử lý `p95 ≤ 180 giây` (`NFR-03`) trong điều kiện sử dụng Gemini API Free Tier có giới hạn chặt về RPM/TPM/RPD (`ADR-0003`). Số bước gọi LLM trong mỗi lượt thực thi pipeline cần hữu hạn, dự đoán được và có trần tổng request rõ ràng khi xảy ra retry.
- **Vận hành bất đồng bộ & theo dõi tiến trình:** Worker RQ chạy đồng bộ (không async), xử lý research job bất đồng bộ với HTTP request thông qua Redis Queue (`ADR-0002`), ghi nhận tiến trình từng bước vào `research_jobs.steps` (`FR-04`, `NFR-06`), hỗ trợ dừng ở ranh giới bước khi người dùng hủy (`FR-10`), và thử lại an toàn tối đa 2 lần khi lỗi tạm thời (`NFR-04`).
- **Khả năng kiểm thử độc lập:** Pipeline phải có khả năng kiểm thử độc lập trong CI bằng `MockAdapter` và query embedding giả lập, không phụ thuộc API key hoặc dịch vụ AI bên ngoài (`NFR-07`), trong khung thời gian triển khai 4 tuần của nhóm.

---

## 2. Options Considered

| Phương án | Ưu điểm | Hạn chế | Đánh giá |
|---|---|---|---|
| **A. Python Pipeline Runner + LangChain LLM Adapter** | Tận dụng trực tiếp `ResearchState`, Hybrid Retrieval (`ERA-39`) và `LLMAdapter` (`ERA-43`); kiểm soát chặt từng bước gọi LLM, ranh giới DB transaction và tiến trình; dễ kiểm thử độc lập. | Nhóm tự quản lý `ResearchState`, điều kiện chuyển bước và xử lý dừng giữa các bước; chưa có sẵn cơ chế lưu checkpoint đồ thị. | **Đề xuất chọn** |
| **B. LangGraph + LangChain** | Hỗ trợ sẵn `StateGraph`, nhánh điều kiện, vòng lặp sửa lỗi và cơ chế checkpoint khi được cấu hình. | Tăng dependency, chi phí học và kiểm thử; cần tích hợp thêm cơ chế quản lý graph state/checkpoint với trạng thái nghiệp vụ trên PostgreSQL và vòng đời job của RQ. Chưa cần thiết cho pipeline tuyến tính hiện tại. | **Deferred** (xem xét khi cần luồng lặp/checkpoint phức tạp) |
| **C. Autonomous ReAct / Tool-Calling Agent** | Linh hoạt với câu hỏi mở cần tự quyết định công cụ và số bước truy vấn. | Số vòng gọi LLM không tất định, dễ vượt quota Free Tier và ngưỡng `p95 ≤ 180s` (`NFR-03`); khó ánh xạ cố định vào `steps[]` (`FR-04`) và khó kiểm soát hợp đồng trích dẫn. | **Không chọn** cho v1.0 |
| **D. Monolithic RAG Chain (`Retrieve → Generate`)** | Ít code nhất, dựng prototype nhanh. | Thiếu lớp điều phối để ghi `steps[]` theo từng pha, kiểm tra `cancelled` giữa các bước, kiểm chứng trích dẫn tách biệt và mở rộng sang `plan` / `extract` ở Sprint 3. | **Không chọn** |

---

## 3. Decision

Chọn **Phương án A – Python Pipeline Runner kết hợp LangChain LLM Adapter**, triển khai trong `backend/workers/research/` theo lộ trình hai giai đoạn trên cùng một kiến trúc:

**Lý do sử dụng LangChain:** LangChain cung cấp interface thống nhất để xây dựng prompt, gọi model và hỗ trợ structured output cho các bước `plan` và `extract` trong Sprint 3, giúp giảm sự phụ thuộc trực tiếp vào Gemini SDK tại tầng Research Pipeline. Cơ chế timeout, retry và phân loại lỗi vẫn được kiểm soát tập trung trong `LLMAdapter`.

### 3.1. Lộ trình Pipeline theo Sprint

- **Sprint 2 – Walking Skeleton (`WALKING_SKELETON_STEPS`: `retrieve → write → verify_citations`):**
  - Trong Sprint 2, `run_pipeline()` mặc định sử dụng `WALKING_SKELETON_STEPS`. Danh sách `STEPS` năm bước được giữ lại cho hướng mở rộng Sprint 3.
  - Khởi tạo `sub_questions = [question.strip()]`, truy xuất qua Hybrid Retrieval (`Dense + BM25 + RRF`, `ERA-39`) có kiểm tra quyền sở hữu `collection_id` / `owner_id` và trạng thái tài liệu `ready`.
  - Mỗi lượt thực thi pipeline gọi tối đa một lần `LLMAdapter.generate_answer()` (`ERA-43`) để sinh báo cáo tiếng Việt gồm 3 mục cố định (`## Tóm tắt`, `## Các phát hiện`, `## Kết luận`). Số request thực tế đến LLM provider có thể tăng theo cơ chế bounded retry của Adapter và RQ. Nếu không truy xuất được đoạn nguồn nào, pipeline trả thẳng báo cáo từ chối chuẩn mà không gọi LLM.
- **Sprint 3 – Full Research Pipeline (`STEPS`: `plan → retrieve → extract → write → verify_citations`):**
  - Bổ sung bước `plan` (tách câu hỏi thành 3–5 câu hỏi con có kiểm tra cấu trúc) và `extract` (rút trích ý chính gắn `chunk_id`), đồng thời đánh giá khả năng kiểm chứng mức độ nguồn hỗ trợ nhận định trên bộ benchmark.

### 3.2. Hợp đồng dữ liệu, trích dẫn và phân tách trách nhiệm

1. **Cô lập tầng AI (`Evidence` → `LLMEvidence`):** Pipeline khử trùng danh sách `Evidence` theo `chunk_id` (giữ thứ tự xuất hiện đầu tiên `1..K`) trước khi chuyển sang `LLMEvidence` bất biến cho `LLMAdapter`, dùng lại chính danh sách đó ở `verify_citations` để ánh xạ `[n]` chính xác về `CitationOut`.
2. **Hợp đồng trích dẫn & từ chối trả lời (Sprint 2):**
   - Khi bằng chứng không đủ trả lời câu hỏi, model trả đúng chuỗi sentinel `NO_EVIDENCE` và code định dạng thành báo cáo 3 mục từ chối chuẩn với `citations = []`.
   - Bước `verify_citations` phân tích cú pháp bằng CommonMark (`markdown-it-py`), chỉ nhận `[n]` và `[1, 2]` (bỏ qua code block, văn bản đã escape và các link CommonMark hợp lệ). Nếu có cả marker hợp lệ và vượt ngưỡng `1..K`, thay marker sai bằng `[trích dẫn không hợp lệ]`; nếu không có trích dẫn hợp lệ nào hoặc sai cấu trúc 3 mục thì ném `ReportContractError`.
3. **Tách AI Pipeline khỏi Worker Lifecycle (`ERA-44` & `ERA-55`):**
   - `run_pipeline()` chỉ xử lý trạng thái nghiên cứu trong bộ nhớ và phát callback tiến trình `(step, status, duration_ms)` kèm kiểm tra `is_cancelled()` giữa các bước.
   - Worker chỉ thực thi pipeline sau khi xác nhận claim thành công (`SELECT ... FOR UPDATE` từ `queued`); mọi cập nhật trạng thái, tiến trình và kết quả đều được bảo vệ bằng `status` và `attempts` qua các DB session ngắn (không giữ kết nối DB trong lúc gọi embedding hoặc LLM). Nếu không xác định được quyền sở hữu sau lỗi commit, worker không tiếp tục thực thi và để **Reconciler (`ERA-55`)** phục hồi job thực sự bị kẹt.
   - Lỗi hợp đồng đầu ra (`ReportContractError`), mất quyền truy cập hoặc hết quota ngày được chốt `failed` ngay không tự động retry. Đối với lỗi tạm thời, worker chỉ chuyển về `queued` khi thực sự còn retry budget và có RQ retry; nếu không còn lượt thì chuyển `failed` khi có thể cập nhật DB an toàn.

---

## 4. Consequences

### Tích cực

- Tái sử dụng trọn vẹn `ERA-39` và `ERA-43`, giảm độ phức tạp tích hợp để hoàn thành Walking Skeleton đúng tiến độ.
- Kiểm soát rõ chi phí quota API (mỗi lượt chạy pipeline ở Sprint 2 gọi tối đa một lần `generate_answer()`, chỉ phát sinh thêm request khi chạy bounded retry của Adapter/RQ), dễ cô lập lỗi và kiểm thử độc lập trong CI bằng `MockAdapter` cùng query embedding giả lập.
- Giữ ranh giới sạch giữa logic nghiên cứu, LLM provider, Research API (`ERA-34`) và cơ chế quản lý hàng đợi/phục hồi job (`ERA-55`).

### Đánh đổi & Giới hạn hiện tại

- Nhóm tự duy trì runner, `ResearchState` và điều kiện chuyển bước; chưa lưu checkpoint kết quả trung gian của từng bước nên mỗi lượt RQ retry sẽ chạy lại pipeline từ đầu.
- Bước `verify_citations` trong Sprint 2 chỉ xác minh cấu trúc báo cáo và tính hợp lệ của tham chiếu nguồn (`1..K`), **chưa chứng minh ngữ nghĩa đoạn nguồn thực sự hỗ trợ từng câu nhận định**; chất lượng trích dẫn và độ bao phủ sẽ được đo lường chính thức theo `NFR-01` và `NFR-02` ở Sprint 3.
- Luồng nghiệm thu đầu-cuối qua HTTP phụ thuộc `ERA-34`, và khả năng phục hồi hoàn chỉnh sau khi worker crash (`NFR-04`) phụ thuộc `ERA-55`.
- **Đánh giá trích dẫn đa ngôn ngữ:** Báo cáo nghiên cứu được sinh bằng tiếng Việt, trong khi corpus NIST chủ yếu sử dụng tiếng Anh. Khi đánh giá `NFR-01` ở Sprint 3, cả LLM-as-Judge và người chấm thủ công cần đối chiếu trực tiếp nhận định tiếng Việt với đoạn nguồn tiếng Anh, kiểm tra tính tương đương về ngữ nghĩa thay vì chỉ dựa trên độ trùng khớp từ khóa, nhằm hạn chế sai lệch do dịch thuật hoặc diễn giải thuật ngữ chuyên ngành.

### Khi nào xem xét lại (Revisit Criteria)

- Cân nhắc bổ sung bước sửa báo cáo có giới hạn (bounded repair) ngay trên Python Runner nếu kết quả evaluation cho thấy tỷ lệ lỗi định dạng hoặc trích dẫn cao, đồng thời đo ảnh hưởng đến quota và latency.
- Xem xét **LangGraph** khi pipeline phát sinh nhiều nhánh điều kiện, vòng lặp hoặc yêu cầu checkpoint/resume mà Python Runner trở nên khó duy trì.

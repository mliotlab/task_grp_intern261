# ADR-0003: Lựa chọn LLM cho Research Pipeline

**Status:** Accepted  
**Date:** 19/11/2026  
**Updated:** 04/12/2026\
**Deciders:** Nhóm SE-AI-02, mentor Trần Phan Đăng Khôi  
**Owner:** R3 – Nguyễn Hoàng Nhân  
**Related Documents:**
- Requirement Specification v1.0
- PRD: Mục 8.1 – Giả định và ràng buộc, Mục 9 – Câu hỏi còn mở (`docs/PRD.md`)
- Design Doc: Mục 4.2 – Luồng nghiên cứu, Mục 9 – Vận hành, Mục 11 – Q3 (`docs/DESIGN.md`)
- ADR-0002 – Job queue, ADR-0010 – Agent design
- RAG spike ERA-14 (`eval/rag_spike.ipynb`)


## 1. Context

Enterprise Research Agent cần LLM để lập kế hoạch nghiên cứu, trích xuất bằng chứng, tổng hợp báo cáo Markdown có trích dẫn và hỗ trợ kiểm tra nội dung trích dẫn.

Các ràng buộc chính từ Requirement Specification v1.0:

- **NFR-01:** Citation correctness ≥90% trên ít nhất 50 trích dẫn.
- **NFR-02:** Coverage ≥70% trên 30 câu hỏi, sử dụng LLM-as-Judge và kiểm tra thủ công 10 mẫu.
- **NFR-03:** p95 research job ≤180 giây.
- **NFR-04:** Retry tối đa 2 lần, không mất job khi worker restart.
- **NFR-05/06:** Quản lý secret qua biến môi trường; log `request_id`, `job_id` và thời gian từng bước.
- **NFR-08:** Hệ thống chạy bằng Docker Compose.

Nhóm có 4 tuần thực hiện, ngân sách API hiện tại bằng 0 USD và chưa xác nhận phần cứng để triển khai local LLM.

## 2. Options Considered

### Option A — Gemini 3.5 Flash-Lite qua Gemini API Free Tier

**Model:** `gemini-3.5-flash-lite`

**Ưu điểm:**
- Miễn phí trong giới hạn Free Tier.
- Tích hợp trực tiếp qua API, không cần GPU server.
- Hỗ trợ structured output cho các bước plan và extract.
- Phù hợp với kiến trúc Research Worker.

**Hạn chế:**
- Phụ thuộc Internet và Gemini API.
- Chịu giới hạn RPM, TPM và RPD.
- Chất lượng và latency cần được kiểm chứng.

**Đánh giá:** Phù hợp nhất với ngân sách, tiến độ và hạ tầng hiện tại. **Lựa chọn chính thức cho Sprint 2–3.**

### Option B — Local LLM qua Ollama

**Model:** Chưa chốt.

**Ưu điểm:**
- Không phụ thuộc quota Gemini API.
- Chủ động vận hành và cấu hình model.
- Có thể triển khai trong hạ tầng do nhóm kiểm soát.

**Hạn chế:**
- Cần RAM/VRAM phù hợp.
- Chưa có phần cứng được xác nhận.
- Chưa có benchmark chất lượng và latency.

**Đánh giá:** Phương án hợp lệ nhưng chưa đủ điều kiện triển khai. **Deferred**, không bị loại do chất lượng.

### Option C — Local LLM trên Google Colab Free

**Ưu điểm:**
- Có thể thử nghiệm model mở trên GPU.
- Không cần đầu tư phần cứng để benchmark ban đầu.

**Hạn chế:**
- GPU và thời lượng phiên chạy không được bảo đảm.
- Không phù hợp làm dịch vụ LLM ổn định cho Research Worker.

**Đánh giá:** Chỉ sử dụng cho thử nghiệm, không chọn làm môi trường triển khai chính.

### Option D — OpenAI API hoặc Paid API khác

**Ưu điểm:**
- Có thêm lựa chọn model.
- Dễ tích hợp theo kiến trúc API.

**Hạn chế:**
- Phát sinh chi phí theo token.
- Nhóm chưa có ngân sách hoặc credit được xác nhận.

**Đánh giá:** Chưa lựa chọn trong điều kiện hiện tại. Chỉ xem xét nếu có ngân sách hoặc API do mentor cung cấp.

## 3. Decision

**Chọn `gemini-3.5-flash-lite` qua Gemini API Free Tier làm model sinh báo cáo cho Research Pipeline trong Sprint 2–3.**

**Lý do lựa chọn & cách tích hợp:**
- Đáp ứng ràng buộc ngân sách API 0 USD trên hạ tầng hiện tại, không yêu cầu GPU server riêng cho bước sinh văn bản.
- Tích hợp qua `ChatGoogleGenerativeAI` (`langchain-google-genai`) đặt sau interface nội bộ `LLMAdapter` (chi tiết tại `ADR-0010`) thay vì gọi trực tiếp Google SDK trong worker nhằm chuẩn hóa message, timeout, thống kê token/latency và cho phép hoán đổi trực tiếp với `MockAdapter` khi chạy CI (`NFR-07`). Bên trong adapter, ngoại lệ `google.genai.errors.APIError` vẫn được kiểm tra trực tiếp để phân loại chính xác lỗi hạn mức (`QuotaFailure` / `RetryInfo`).

**Lộ trình luồng Pipeline**
- **Sprint 2 – Walking Skeleton (`WALKING_SKELETON_STEPS`: `retrieve → write → verify_citations`):** Khởi tạo `sub_questions = [question.strip()]`, truy xuất đoạn văn liên quan qua Hybrid Retrieval (`Dense pgvector + BM25 + RRF`, ERA-39), gọi `gemini-3.5-flash-lite` **một lần ở bước `write`** để tổng hợp báo cáo Markdown có đánh số trích dẫn, sau đó kiểm tra hợp lệ trích dẫn bằng code ở `verify_citations`.
- **Sprint 3 – Full Pipeline (`STEPS` 5 bước: `plan → retrieve → extract → write → verify_citations`):** Kích hoạt đầy đủ bước `plan` (tách `sub_questions` bằng LLM trước `retrieve`) và `extract` (chắt lọc ghi chú bằng chứng bằng LLM trước `write`).

| Stage | Sprint 2 (Walking Skeleton) | Sprint 3 (Full Pipeline) |
|---|---|---|
| Plan | Bỏ qua (`sub_questions = [question]`) | `gemini-3.5-flash-lite` |
| Retrieve | Hybrid Retrieval (`Dense pgvector + BM25 + RRF`) | Hybrid Retrieval (`Dense pgvector + BM25 + RRF`) |
| Extract | Chuyển thẳng top chunks sang `write` | `gemini-3.5-flash-lite` |
| Write | `gemini-3.5-flash-lite` (1 call) | `gemini-3.5-flash-lite` (1 call) |
| Verify citations | Kiểm tra và chuẩn hóa marker bằng code | Kiểm tra marker bằng code + đánh giá mức độ nguồn hỗ trợ nhận định |
| Evaluation | Judge `Gemini 3.8 Flash` (theo Mục 6) | Judge `Gemini 3.8 Flash` (theo Mục 6) |

Embedding model được quyết định riêng tại `ADR-0004` (mặc định chạy local `intfloat/multilingual-e5-small`, không tiêu tốn hạn mức Gemini API).

### 3.1. API Quota

Hạn mức Gemini API Free Tier được áp dụng **theo phạm vi Google Cloud / AI Studio project (không tách theo từng API key)** và hạn mức theo ngày (**RPD**) được cấp lại vào **00:00 giờ Pacific (~15:00 giờ Việt Nam)**.

**Quy hoạch sử dụng project của nhóm:**
- **Giai đoạn phát triển & đánh giá (Sprint 2–3):** Mỗi thành viên tự tạo và sử dụng một Google AI Studio project riêng để tránh nghẽn hạn mức chéo khi cùng phát triển và kiểm thử.
- **Giai đoạn tích hợp đại diện / demo / production:** Hệ thống cấu hình trên **1 project đại diện dùng chung**, khi đó mọi yêu cầu trên môi trường đại diện chia sẻ chung trần hạn mức của project này.

Bảng hạn mức thực tế kiểm tra trực tiếp trên [Google AI Studio – Rate Limit Dashboard](https://aistudio.google.com/rate-limit) (ngày kiểm tra: **01/12/2026**, tier: **Free Tier**, tính trên **1 project**). Hạn mức Free Tier có thể thay đổi theo thời gian, cần kiểm tra lại trên trang trên trước mỗi đợt evaluation:

| Vai trò | Model trên AI Studio | RPM | TPM | RPD / project |
|---|---|---:|---:|---:|
| Generator (Plan / Extract / Write) | `Gemini 3.5 Flash Lite` (`gemini-3.5-flash-lite`) | 15 | 250.000 | 500 |
| LLM-as-Judge (Evaluation) | `Gemini 3.8 Flash` (dự phòng `Gemini 3.6 Flash`, cùng hạn mức) | 5 | 250.000 | 20 |
| Model đối chiếu phụ (Text-out Lite) | `Gemini 3.1 Flash Lite` (`gemini-3.1-flash-lite`) | 15 | 250.000 | 500 |
| Embedding mặc định (`EMBEDDING_PROVIDER=local`) | `intfloat/multilingual-e5-small` (local CPU/GPU) | Không giới hạn API | Không giới hạn API | 0 (chạy local) |

Ghi chú: Trên Google AI Studio thời điểm 01/12/2026, dòng Flash đầy đủ hiện cung cấp `Gemini 3.6 Flash` và `Gemini 3.8 Flash` (không có `3.5 Flash`) với hạn mức Free Tier rất chặt là `5 RPM` và `20 RPD`/project. Với cấu hình tùy chọn `EMBEDDING_PROVIDER=gemini` (`gemini-embedding-2`, giới hạn client `EMBEDDING_MAX_TEXTS_PER_MINUTE=80`), hạn mức chi tiết được theo dõi riêng tại `ADR-0004`.

### 3.2. LLM Calls per Job

- **Sprint 2 Walking Skeleton (`retrieve → write → verify_citations`):** **1 lần gọi** `gemini-3.5-flash-lite` cho mỗi lượt thực thi thành công ngay lần đầu. Các lần gọi đánh giá (Judge) và retry được thống kê riêng.
- **Sprint 3 Full Pipeline (`plan → retrieve → extract → write → verify_citations`, bật mặc định từ `ERA-64B`):** Bước `extract` rút trích toàn bộ evidence đã khử trùng trong **1 lần gọi batch** (`ERA-64A`), và `verify_citations` kiểm chứng tất định bằng parser Markdown (0 lần gọi LLM). Do đó mỗi lượt thực thi gọi **3 lần** trước retry khi có evidence (`plan` + `extract` + `write`), và chỉ **1 lần** (`plan`) khi retrieval rỗng. Lỗi sai hợp đồng ở `plan` hoặc `extract` fallback nội bộ mà không gọi thêm LLM để sửa. Với tối đa 1 retry adapter mỗi bước (`LLM_MAX_RETRIES=1`) và 2 retry RQ cho cả job (`JOB_MAX_RETRIES=2`), cận trên là **6 requests/attempt** và **18 requests/job** qua 3 lượt RQ (không có checkpoint giữa các lượt):

| Stage | Calls/job (Sprint 2) | Calls/job (Sprint 3, có evidence) | Calls/job (Sprint 3, retrieval rỗng) |
|---|---:|---:|---:|
| Plan | 0 | 1 | 1 |
| Retrieve | 0 | 0 | 0 |
| Extract | 0 | 1 | 0 |
| Write | 1 | 1 | 0 |
| Verify citations | 0 | 0 | 0 |
| **Tổng** | **1** | **3** | **1** |

### 3.3. Daily Usage Estimation

Tính theo kịch bản chặt nhất khi toàn bộ lưu lượng chạy chung trên **1 project đại diện (`500 RPD` cho `gemini-3.5-flash-lite`, reset lúc ~15:00 giờ Việt Nam)**:

| Hoạt động | Jobs/ngày | Sprint 2 (1 call/job) | Sprint 3 đầy đủ (3 calls/job) |
|---|---:|---:|---:|
| Development | 20 | 20 | 60 |
| Evaluation (sinh báo cáo) | 15 | 15 | 45 |
| Demo/Testing | 5 | 5 | 15 |
| **Tổng (`gemini-3.5-flash-lite`)** | **40** | **40 (8% của 500 RPD)** | **120 (24% của 500 RPD)** |

Các cột tính trước retry, không phải trần request thực tế. Luồng Sprint 3 đầy đủ dùng 120 requests/ngày theo giả định trên, còn dư 380 requests trong hạn mức 500 RPD; nếu một số job chạm trần 6 requests/attempt (hoặc 18 requests/job qua đủ 3 lượt RQ) thì cần theo dõi dashboard để giới hạn số job chạy đồng thời trong ngày. Fallback ở `plan`/`extract` giữ nguyên số lần gọi nhưng không bảo đảm chất lượng tương đương output hợp lệ.

- **Khả năng chịu tải trên 1 project đại diện:** Ở Sprint 2, 40 jobs/ngày dùng **8% RPD** (dư 460 requests). Ở Sprint 3 đầy đủ 5 bước, 120 requests/ngày dùng **24% RPD** (dư 380 requests cho retry và thử nghiệm). Trong giai đoạn phát triển khi mỗi thành viên dùng project riêng, hạn mức phát triển không lấn vào project demo đại diện.
- **Kế hoạch hạn mức cho `LLM-as-Judge` (`Gemini 3.8 Flash` / `Gemini 3.6 Flash`, trần `5 RPM` và `20 RPD`/project):** Bộ đánh giá chính thức 30 câu hỏi (`NFR-02`) cần **30 requests Judge**, vượt mức `20 RPD` của một project trong 1 ngày. Do đó script đánh giá giới hạn tốc độ gọi `≤ 4 RPM` (~15 giây/request) và chạy làm **2 đợt (15 + 15 câu)** qua mốc reset RPD (~15:00 giờ Việt Nam), tách hoàn toàn khỏi RPD của `gemini-3.5-flash-lite` và không tách thêm project để né hạn mức.

---

## 4. Evaluation Criteria

### 4.1. Initial Spike — 15 câu hỏi v0

| Metric | Threshold đề xuất |
|---|---|
| Coverage | ≥70% ý chính |
| Citation correctness | ≥90% trên các citation kiểm tra |
| Đầu ra Markdown | Mục tiêu 100% phản hồi nhận được vượt qua bước kiểm tra marker. Ghi riêng số lượt lỗi gọi API và số phản hồi bị từ chối. |
| Latency | p95 ≤180 giây |
| API usage | Ghi nhận calls, tokens, latency và lỗi |

Đối với latency, chạy lặp để có tối thiểu khoảng 30 job executions.

Các ngưỡng pilot được đề xuất trước khi chạy spike và cần mentor xác nhận; kết quả 15 câu v0 chưa chứng minh hệ thống đạt NFR chính thức.

### 4.2. Final Evaluation

Đánh giá trên full research pipeline:

- **NFR-01:** Citation correctness ≥90% trên ít nhất 50 trích dẫn lấy mẫu ngẫu nhiên.
- **NFR-02:** Coverage ≥70% trên 30 câu hỏi.
- **LLM-as-Judge:** `Gemini 3.8 Flash` (dòng Flash đầy đủ, mạnh hơn generator `gemini-3.5-flash-lite`), dự phòng `Gemini 3.6 Flash`; sử dụng rubric thống nhất và đối chiếu thủ công ít nhất 10 mẫu (tăng lên ≥15 mẫu nếu quota không đủ phải hạ model Judge).
- **NFR-03:** p95 ≤180 giây.

### 4.3. Decision Rule

Giữ Gemini 3.5 Flash-Lite làm baseline Sprint 2–3 nếu:

- Tích hợp thành công với Research Worker.
- Báo cáo Markdown có marker tham chiếu đúng danh sách đoạn đã truy xuất và có metadata trích dẫn tương ứng.
- Chất lượng và latency đạt các mục tiêu pilot hoặc có kế hoạch khắc phục rõ ràng.
- Quota và chi phí phù hợp nguồn lực nhóm.

Nếu không đạt, nhóm phân tích lỗi từ retrieval, prompting và generation, sau đó cải thiện và kiểm thử lại trước khi xác nhận đáp ứng NFR.

Kết quả final evaluation được sử dụng để quyết định nghiệm thu pipeline v1.0.

---

## 5. Risks & Fallback

| Rủi ro | Xử lý trong Sprint 2–3 |
|---|---|
| 429 tạm thời do RPM/TPM | Adapter backoff theo `RetryInfo` và thử lại tối đa một lần nếu thời gian chờ nằm trong ngưỡng cho phép; nếu cần chờ lâu hơn thì ném lỗi `retryable=True` để RQ lập lịch chạy lại sau `10s` / `30s`. |
| 429 do hết quota ngày (RPD) | Khi `QuotaFailure` xác định đã chạm trần theo ngày (`PerDay`, chỉ reset lúc 00:00 giờ Pacific / ~15:00 giờ Việt Nam), adapter ném lỗi **không retry được** (`LLMRateLimitError(..., retryable=False)`). Worker hủy toàn bộ lượt retry còn lại của RQ (`retries_left = 0`) và chuyển thẳng job sang `failed` với thông báo rõ ràng, tránh RQ chạy lại vô ích sau `10s` và `30s`. |
| Timeout hoặc lỗi mạng/API tạm thời | Áp dụng timeout cho request, ghi lỗi và chuyển lỗi tạm thời còn lại (`retryable=True`) cho worker xử lý theo chính sách retry của RQ. |
| Marker ngoài danh sách đoạn nguồn | Kiểm tra bằng code và chuẩn hóa/loại bỏ trước khi lưu báo cáo và bảng `citations`. |

Retry trong adapter tính theo **lần gọi API** của mỗi lượt chạy. Retry trong RQ tính theo **lượt chạy lại cả job**, tối đa hai lần theo NFR-04. Với các lỗi tạm thời đủ điều kiện ở cả hai tầng, một job ở Sprint 2 tạo tối đa sáu lần gọi sinh báo cáo: ba lượt chạy, mỗi lượt tối đa hai lần gọi.

**Hướng mở rộng:** Đánh giá Redis rate limiter dùng chung khi mở rộng lên 5 bước ở Sprint 3, và đã triển khai cơ chế phục hồi job mồ côi sau khi worker khởi động lại (`ReconcilingWorker`, Design Doc Mục 4.5).

Không tự động chuyển sang API trả phí.

Chỉ sử dụng corpus công khai hoặc dữ liệu giả lập phù hợp giấy phép, không gửi dữ liệu khách hàng thật hay thông tin cá nhân lên Free Tier.

---

## 6. LLM-as-Judge

**Selected Judge:** `Gemini 3.8 Flash` (dự phòng: `Gemini 3.6 Flash`)

Lý do lựa chọn và kiểm soát hạn chế:
- Dùng model dòng **Flash đầy đủ**, mạnh hơn generator `gemini-3.5-flash-lite`. Không dùng `Gemini 3.1 Flash Lite` vì cùng phân khúc Lite và thế hệ cũ hơn model được chấm, judge có thể yếu hơn model bị chấm.
- Chỉ gọi offline trong đợt evaluation, không nằm trên đường phục vụ người dùng. Quota Judge tách riêng với `gemini-3.5-flash-lite`.
- **Hạn chế quota:** Free Tier của `Gemini 3.8 Flash` / `Gemini 3.6 Flash` chỉ có `5 RPM` và `20 RPD`/project (kiểm tra 01/12/2026), không đủ chấm 30 câu trong một lượt. Script đánh giá giới hạn `≤ 4 RPM` và chạy làm **2 đợt 15 câu qua mốc reset RPD (~15:00 giờ Việt Nam)**, không tách thêm project cá nhân để vượt trần hạn mức.
- **Nếu vẫn không đủ quota** phải hạ xuống model yếu hơn, nhóm ghi rõ hạn chế trong báo cáo đánh giá và **tăng số mẫu chấm tay từ 10 (`NFR-02`) lên tối thiểu 15/30 mẫu (50%)**.


---

## 7. Consequences

**Lợi ích:**
- Triển khai nhanh, không yêu cầu GPU server.
- Dễ quản lý prompt, quota và lỗi.
- Có baseline thống nhất để đánh giá.

**Hạn chế:**
- Phụ thuộc Gemini API và Free Tier.
- Chất lượng và latency chưa được xác nhận trước khi chạy spike.


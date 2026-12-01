# ADR-0004: Lựa chọn Embedding Model và Dimensionality

**Status:** Accepted — approved by mentor
**Date:** 23/11/2026
**Updated:** 01/12/2026
**Owner:** R2 – Data & Retrieval
**Deciders:** Nhóm SE-AI-02 và mentor
**Related Documents:** Requirement Specification v1.0, Design Doc v0, ADR-0003, ADR-0007

## 1. Context

Enterprise Research Agent sử dụng embedding model để chuyển document chunks và user queries thành vector representations, phục vụ semantic retrieval trên PostgreSQL với pgvector.

Nhóm đã quyết định sử dụng `intfloat/multilingual-e5-small` làm embedding provider mặc định. `gemini-embedding-2` được tích hợp như một provider thay thế để thử nghiệm và so sánh retrieval quality, embedding throughput và ingestion latency.

Việc lựa chọn embedding model ảnh hưởng trực tiếp đến:

- Retrieval quality trên tài liệu và câu hỏi của hệ thống.
- Embedding dimensionality và PostgreSQL schema.
- Ingestion latency, query latency và resource consumption.
- API quota, chi phí và external service dependency.
- Việc phải re-embed corpus khi thay đổi model hoặc dimension.

Corpus của dự án chủ yếu gồm các tài liệu kỹ thuật tiếng Anh, trong khi evaluation queries có thể sử dụng tiếng Việt. Vì vậy, khả năng cross-lingual retrieval giữa Vietnamese queries và English documents cần được đưa vào quá trình đánh giá.

Schema hiện tại sử dụng `vector(384)`. Vì vậy, cả hai provider phải trả về vector có 384 dimensions để tương thích với database schema.

Document embeddings và query embeddings phải sử dụng cùng model, dimension và preprocessing configuration.

## 2. Options Considered

### Option A – `intfloat/multilingual-e5-small`

| Attribute | Specification |
|---|---|
| Provider | Local inference |
| Model ID | `intfloat/multilingual-e5-small` |
| Embedding dimension | 384 |
| Maximum sequence length | 512 tokens |
| Language support | 94 languages |
| License | MIT |
| Input convention | `query:` và `passage:` prefixes |

**Advantages**

- Chạy local bên trong backend worker.
- Không phụ thuộc external embedding API và API quota.
- Dimension 384 tương thích với schema `vector(384)` hiện tại.
- Không phát sinh API cost cho embedding inference.
- Có thể chủ động chạy lại ingestion và evaluation mà không phụ thuộc quota bên ngoài.
- Phù hợp với việc xây dựng một baseline có tính reproducibility.

**Trade-offs**

- Cần cài đặt và quản lý model dependencies.
- Worker phải dành RAM và CPU cho inference.
- Throughput phụ thuộc phần cứng và batch configuration.
- Input vượt quá giới hạn model có thể bị truncation.
- Phải tuân thủ prefix convention cho query và passage.

### Option B – `gemini-embedding-2`

| Attribute | Specification |
|---|---|
| Provider | Google Gemini API |
| Model ID | `gemini-embedding-2` |
| Default dimension | 3072 |
| Supported dimension range | 128–3072 |
| Recommended dimensions | 768, 1536, 3072 |
| Maximum input length | 8192 tokens |
| Supported modalities | Text, image, audio, video và PDF |

**Advantages**

- Hỗ trợ multilingual và multimodal embedding.
- Input context dài hơn multilingual-e5-small.
- Có thể tùy chỉnh output dimensionality.
- Không cần tải và host model weights trong worker.
- Cung cấp một provider độc lập để so sánh với Local E5.

**Trade-offs**

- Phụ thuộc Internet, API availability và quota.
- Có chi phí khi sử dụng paid tier.
- Cần quản lý API credentials, rate limiting và retry.
- Dữ liệu phải được gửi tới external provider.
- Thay đổi output dimensionality có thể yêu cầu migration database và re-embedding toàn bộ corpus.

**Dimension compatibility**

Gemini Embedding 2 mặc định trả về 3072 dimensions. Google cho phép điều chỉnh bằng `output_dimensionality`.

| Output dimension | Compatibility với schema hiện tại | Nhận xét |
|---:|---|---|
| 384 | Compatible | Giữ được `vector(384)`, nhưng thấp hơn các dimension Google khuyến nghị |
| 768 | Requires migration | Dimension thấp được Google khuyến nghị |
| 1536 | Requires migration | Dimension thấp được Google khuyến nghị |
| 3072 | Requires migration | Default output của model |

Nếu giữ schema hiện tại, request phải thiết lập `output_dimensionality=384` một cách explicit. Không được dựa vào default output của Gemini.

## 3. Decision

**Decision: Sử dụng `intfloat/multilingual-e5-small` làm embedding provider mặc định. Giữ `gemini-embedding-2` làm provider thử nghiệm và phương án thay thế.**

Local E5 được lựa chọn làm default vì:

- Không phụ thuộc external embedding API, RPM, TPM hoặc RPD quota.
- Không phát sinh API cost cho embedding inference.
- Có thể thực hiện ingestion và re-embedding nhiều lần mà không tiêu thụ external API quota.
- Phù hợp với mục tiêu xây dựng baseline có thể tái lập trong quá trình phát triển và đánh giá.
- Dimension 384 tương thích với database schema hiện tại.

Gemini Embedding 2 vẫn được duy trì để thực hiện comparative evaluation. Việc hỗ trợ Gemini không đồng nghĩa với việc lựa chọn Gemini làm default provider.

Kết quả thử nghiệm với Gemini sẽ được sử dụng để đánh giá retrieval quality, cross-lingual performance, throughput và ingestion latency so với Local E5.

### 3.1. Configuration

Provider được lựa chọn thông qua Settings và environment variables.

Cấu hình mặc định:

```dotenv
EMBEDDING_PROVIDER=local
LOCAL_EMBEDDING_MODEL=intfloat/multilingual-e5-small
EMBEDDING_DIM=384
```

Cấu hình thử nghiệm Gemini:

```dotenv
EMBEDDING_PROVIDER=gemini
EMBEDDING_MODEL=gemini-embedding-2
EMBEDDING_DIM=384
```

Implementation phải đảm bảo:

- Local E5 sử dụng `passage:` prefix cho document chunks và `query:` prefix cho retrieval queries.
- Gemini sử dụng cùng model và output dimensionality cho document embeddings và query embeddings.
- Gemini API request phải truyền `output_dimensionality=384` explicit.
- Không trộn vectors từ hai provider trong cùng một retrieval space.

Không thay đổi schema `vector(384)` cho đến khi có quyết định khác được phê duyệt.

### 3.2. Gemini API Quota and Throughput Considerations

Theo Google AI Studio dashboard của project tại thời điểm ghi nhận, quota của Gemini Embedding 2 là:

| Chỉ số | Mức sử dụng hiện tại | Giới hạn |
|---|---:|---:|
| Requests per minute (RPM) | 0 | 100 |
| Tokens per minute (TPM) | 0 | 30.000 |
| Requests per day (RPD) | 0 | 1.000 |

Các giới hạn này có ý nghĩa khác nhau:

- **RPM:** Số lượng API requests tối đa trong một phút.
- **TPM:** Tổng số input tokens tối đa trong một phút.
- **RPD:** Số lượng API requests tối đa trong một ngày.

RPD không phải giới hạn số chunks được embedding mỗi ngày vì một API request có thể chứa nhiều input texts.

Implementation Gemini hiện tại sử dụng:

| Cấu hình | Giá trị |
|---|---:|
| Batch size | 32 texts/request |
| Application-level rate limit | 80 texts/minute |
| Rate limit window | 60 seconds |
| Maximum retries | 2 retries |
| Retry condition | HTTP/API error 429 |

Application-level rate limit được cấu hình thông qua `embedding_max_texts_per_minute` trong Settings.

Cần phân biệt application-level rate limit với Google API quota:

- Application-level limiter đếm số input texts, không đếm số API requests.
- Google RPM đếm số API requests.
- Google TPM đếm số input tokens.
- Google RPD đếm số API requests trong ngày.

Với batch size 32, 300 chunks tương ứng khoảng 10 API requests nếu tất cả batch đều được gửi thành công và không có retry. Vì vậy, RPM 100 hiện không phải giới hạn đáng lo ngại đối với quy mô này.

Tuy nhiên, TPM có thể trở thành giới hạn quan trọng hơn. Giả sử mỗi chunk chứa trung bình khoảng 250 tokens, một batch gồm 32 chunks tương ứng khoảng 8.000 input tokens. Với quota 30.000 TPM, thông lượng lý thuyết tối đa vào khoảng 120 chunks/minute.

Theo ước tính này, 300 chunks cần khoảng 2,5 phút để embedding nếu chỉ xét giới hạn TPM. Trong khi đó, application-level rate limit 80 texts/minute giới hạn thời gian embedding ở khoảng 3,75 phút. Như vậy, với giả định trên, application-level limiter là giới hạn chặt hơn.

Đây chỉ là ước tính vì số tokens thực tế phụ thuộc vào nội dung từng chunk. Implementation hiện chưa có TPM-based rate limiter. Khi sử dụng Gemini, cần đo token count thực tế và cân nhắc giới hạn theo tokens thay vì chỉ theo số lượng texts.

**Giới hạn phạm vi của rate limiter:** Rate limiter hiện tại sử dụng `deque` và `threading.Lock`, nên chỉ chia sẻ quota giữa các threads trong cùng một Python process. Khi chạy nhiều worker processes, mỗi process có bộ đếm riêng. Vì vậy, giới hạn 80 texts/minute hiện không phải global rate limit cho toàn bộ hệ thống.
### 3.3. Estimated Ingestion Throughput

Nhóm đã thực hiện benchmark Local E5 bằng tài liệu `NIST-SP-800-34r1-upd1.pdf` trên MacBook Air M1.

Thông tin môi trường thử nghiệm:

| Chỉ số | Giá trị |
|---|---|
| Tài liệu | `NIST-SP-800-34r1-upd1.pdf` |
| Số trang | 149 |
| Embedding model | `intfloat/multilingual-e5-small` |
| Embedding dimension | 384 |
| Thiết bị inference | Apple MPS |
| Số chunks tạo ra | 526 |

Kết quả đo thời gian:

| Giai đoạn | Lượt gọi đầu tiên | Lượt gọi thứ hai |
|---|---:|---:|
| Parsing | 0,55 s | 0,58 s |
| Chunking | 0,01 s | 0,01 s |
| Embedding | 22,04 s | 5,62 s |
| Tổng thời gian | 22,60 s | 6,22 s |
| Embedding throughput | 23,9 chunks/s | 93,6 chunks/s |

Hai lượt benchmark được thực hiện trong cùng một Python process. Ở lượt thứ hai, model đã được cache nên không phải khởi tạo lại.

Kết quả đo tài nguyên ở cấp process bằng `/usr/bin/time -l`:

| Chỉ số | Giá trị |
|---|---:|
| User CPU time | 11,43 s |
| System CPU time | 3,67 s |
| Maximum resident set size | 954.253.312 bytes (~910 MiB) |
| Peak memory footprint | 2.047.789.792 bytes (~1,91 GiB) |
| Swap usage | 0 |

Các chỉ số tài nguyên trên được ghi nhận cho toàn bộ process, bao gồm import dependencies và cả hai lượt benchmark; không phải mức tiêu thụ riêng của một lượt embedding. Ngoài ra, inference sử dụng Apple MPS nên CPU time không phản ánh đầy đủ mức sử dụng tài nguyên trong quá trình inference.

Theo NFR-03, hệ thống cần xử lý PDF 100 trang trong vòng 2 phút. Trong benchmark này, riêng giai đoạn parsing, chunking và embedding đã xử lý tài liệu 149 trang trong 22,60 giây ở lần chạy đầu tiên và 6,22 giây ở lần chạy tiếp theo.

Kết quả cho thấy giai đoạn Parse → Chunk → Embed đáp ứng ngưỡng thời gian của NFR-03 trong môi trường thử nghiệm này. Tuy nhiên, benchmark sử dụng `process_file()` và chưa bao gồm database insertion, cập nhật document status hoặc các overhead khác của ingestion worker. Vì vậy, chưa đủ cơ sở để kết luận toàn bộ ingestion workflow đáp ứng NFR-03.

### 3.4. Evaluation

Benchmark về throughput và resource consumption của Local E5 đã được thực hiện và ghi nhận tại mục 3.3.

Nhóm vẫn cần thực hiện comparative evaluation giữa Local E5 và Gemini Embedding 2 trên cùng evaluation dataset và corpus để đánh giá retrieval quality và cross-lingual performance.

| Experiment | Embedding model | Dimension | Provider | Trạng thái |
|---|---|---:|---|---|
| E1 | multilingual-e5-small | 384 | Local | Đã benchmark throughput; retrieval quality cần đánh giá |
| G1 | gemini-embedding-2 | 384 | Google API | Chưa thực hiện |

Các tiêu chí đánh giá:

- Source Hit@5.
- Recall@K và MRR nếu phù hợp với evaluation protocol.
- Embedding throughput (chunks/second hoặc chunks/minute).
- Total ingestion latency.
- Local worker CPU và memory usage.
- Gemini API quota consumption.
- Estimated API cost.
- Vietnamese query retrieval over English documents.

Mỗi experiment phải giữ nguyên corpus, chunking strategy, retrieval method và evaluation questions để kết quả có thể so sánh.

Các số liệu đã đo và các số liệu chưa được xác nhận phải được phân biệt rõ ràng. Những kết quả chưa có thực nghiệm sẽ được ghi là Pending measurement, không thay bằng ước tính.
## 4. Consequences

**Benefits**

- Local E5 được sử dụng làm baseline mặc định, không phụ thuộc Gemini API quota.
- Không phát sinh API cost cho embedding inference trong default workflow.
- Có thể so sánh trực tiếp hai embedding providers thông qua cùng abstraction.
- Có khả năng đánh giá Gemini mà không phải thay đổi retrieval pipeline.
- Giữ nguyên dimensionality 384 và database schema hiện tại.

**Trade-offs**

- Local E5 tiêu thụ CPU và RAM của worker.
- Gemini phụ thuộc API availability, network connectivity và quota.
- Duy trì hai providers làm tăng implementation và testing complexity.
- Chất lượng cross-lingual retrieval cần được xác nhận bằng evaluation.
- Thay đổi provider yêu cầu re-embedding corpus để tránh trộn vectors từ hai embedding spaces.
- Gemini Embedding 2 với dimension 384 cần được đánh giá thực nghiệm vì thấp hơn các kích thước được Google khuyến nghị.

**Decision Status:** Accepted — Local E5 là embedding provider mặc định; Gemini Embedding 2 được duy trì như một provider thử nghiệm để phục vụ comparative evaluation.
## References

1. [Multilingual-E5-small Model Card](https://huggingface.co/intfloat/multilingual-e5-small)
2. [Gemini Embedding 2 – Google DeepMind](https://deepmind.google/models/gemini/embedding/)
3. [Gemini Embeddings Documentation](https://ai.google.dev/gemini-api/docs/embeddings)
4. [Gemini API Pricing](https://ai.google.dev/gemini-api/docs/pricing)
5. [Gemini API Rate Limits](https://ai.google.dev/gemini-api/docs/rate-limits)
6. [pgvector Documentation](https://github.com/pgvector/pgvector)
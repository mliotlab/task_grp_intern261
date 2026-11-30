# ADR-0004: Lựa chọn Embedding Model và Dimensionality

**Status:** Proposed  
**Date:** 23/11/2026  
**Owner:** R2 – Data & Retrieval  
**Deciders:** Nhóm SE-AI-02 và mentor (Pending Review)  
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

**Proposed decision: Sử dụng `intfloat/multilingual-e5-small` làm embedding provider mặc định. Giữ `gemini-embedding-2` làm provider thử nghiệm và phương án thay thế.**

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

| Metric | Current Usage | Quota Limit |
|---|---:|---:|
| Requests per minute (RPM) | 0 | 100 |
| Tokens per minute (TPM) | 0 | 30,000 |
| Requests per day (RPD) | 0 | 1,000 |

Các giới hạn này có ý nghĩa khác nhau:

- **RPM:** Số API requests tối đa trong một phút.
- **TPM:** Tổng số input tokens tối đa trong một phút.
- **RPD:** Số API requests tối đa trong một ngày.

RPD không phải giới hạn số chunks được embedding mỗi ngày vì một API request có thể chứa nhiều input texts.

Implementation Gemini hiện tại sử dụng:

| Configuration | Value |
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

Với batch size 32, 300 chunks tương ứng khoảng 10 API requests nếu tất cả batch đều được gửi thành công và không có retry.

Tuy nhiên, throughput thực tế còn phụ thuộc token count của từng chunk. Implementation hiện chưa có TPM-based rate limiter.

**Process-level limitation:** Rate limiter hiện tại sử dụng `deque` và `threading.Lock`, nên chỉ chia sẻ quota giữa các threads trong cùng một Python process. Khi chạy nhiều worker processes, mỗi process có bộ đếm riêng. Vì vậy, giới hạn 80 texts/minute hiện không phải global rate limit cho toàn bộ hệ thống.

### 3.3. Estimated Ingestion Throughput

Previous project observations estimated approximately 100 chunks from a 32-page NIST document.

Giả sử giữ nguyên mật độ chunks:

| Document size | Estimated chunks |
|---|---:|
| 32 pages | 100 |
| 100 pages | 300 |

Với application-level rate limit hiện tại là 80 texts/minute:

\[
T_{\text{embedding}} \approx \frac{N_{\text{chunks}}}{80}
\]

Đối với PDF 100 trang:

\[
T_{\text{embedding}} \approx \frac{300}{80}
= 3.75\text{ minutes}
\]

Đây là ước tính cho embedding stage, chưa bao gồm parsing, chunking, database insertion và overhead khác.

Theo ước tính này, embedding stage có thể vượt NFR-03 nếu giới hạn 80 texts/minute tiếp tục được sử dụng.

Tuy nhiên, đây không phải benchmark chính thức. Nhóm cần đo throughput bằng corpus và configuration thực tế trước khi kết luận khả năng đáp ứng NFR-03.

### 3.4. Evaluation

Trước khi chốt đánh giá cuối cùng, nhóm cần so sánh E5 và Gemini Embedding 2 trên cùng evaluation dataset và corpus.

| Experiment | Embedding model | Dimension | Provider |
|---|---|---:|---|
| E1 | multilingual-e5-small | 384 | Local |
| G1 | gemini-embedding-2 | 384 | Google API |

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

Các số liệu thực nghiệm chưa được xác nhận sẽ được ghi là Pending measurement, không thay bằng ước tính.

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

**Decision Status:** Proposed — Local E5 is the default provider; Gemini Embedding 2 remains an experimental alternative pending comparative evaluation and team/mentor approval.

## References

1. [Multilingual-E5-small Model Card](https://huggingface.co/intfloat/multilingual-e5-small)
2. [Gemini Embedding 2 – Google DeepMind](https://deepmind.google/models/gemini/embedding/)
3. [Gemini Embeddings Documentation](https://ai.google.dev/gemini-api/docs/embeddings)
4. [Gemini API Pricing](https://ai.google.dev/gemini-api/docs/pricing)
5. [Gemini API Rate Limits](https://ai.google.dev/gemini-api/docs/rate-limits)
6. [pgvector Documentation](https://github.com/pgvector/pgvector)
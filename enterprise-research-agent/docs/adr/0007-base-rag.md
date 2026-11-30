# ADR-0007: Lựa chọn RAG Baseline cho Research Pipeline

**Status:** Proposed  
**Date:** 23/11/2026  
**Last Updated:** 30/11/2026  
**Owner:** R2 – Data & Retrieval  
**Deciders:** Nhóm SE-AI-02 và mentor (Pending Review)  
**Related Documents:** Requirement Specification v1.0, PRD.md, Design Doc v0, ADR-0003, ADR-0004

## 1. Context

Enterprise Research Agent cần một retrieval mechanism để tìm các đoạn nội dung liên quan trong tài liệu thuộc collection. Kết quả retrieval được chuyển tới Research Pipeline cùng source metadata để tạo câu trả lời có citations.

Nhóm cần một baseline có thể tái lập và đo lường được, phục vụ việc hoàn thành Walking Skeleton trong Sprint 2 và làm mốc tham chiếu cho những cải tiến sau này.

Implementation hiện tại đã có các thành phần:

- PDF parsing bằng PyMuPDF, giữ lại page metadata.
- Configurable Chunking với Fixed-size Chunking và Recursive Chunking.
- Embedding generation với `intfloat/multilingual-e5-small` là provider mặc định theo quyết định của nhóm; `gemini-embedding-2` được duy trì để thử nghiệm và so sánh theo ADR-0004.
- Vector storage trên PostgreSQL với pgvector, sử dụng `vector(384)`.
- Dense Retrieval sử dụng cosine distance.
- Sparse Retrieval sử dụng BM25Okapi.
- Hybrid Retrieval kết hợp Dense và BM25 bằng Reciprocal Rank Fusion (RRF).
- Research Pipeline sử dụng Hybrid Retrieval trong Walking Skeleton.

RAG baseline hiện tại sử dụng Hybrid Retrieval thay vì chỉ sử dụng Dense Retrieval.

Các tham số retrieval mặc định được cấu hình trong Settings:

| Parameter | Setting | Default |
|---|---|---:|
| Final result count | `retrieval_top_k` | 5 |
| Candidate limit per retriever | `retrieval_candidate_k` | 20 |
| RRF constant | `retrieval_rrf_k` | 60 |

Các tham số có thể được ghi đè thông qua function arguments. Khi chạy evaluation, cần ghi nhận cấu hình thực tế để bảo đảm kết quả có thể tái lập.

## 2. Options Considered

| Option | Description | Advantages | Trade-offs |
|---|---|---|---|
| A. Dense + Exact KNN | Embedding và cosine similarity trên pgvector | Đơn giản, tìm kiếm theo ngữ nghĩa, kết quả chính xác theo distance metric | Có thể bỏ sót từ khóa chính xác; latency tăng khi corpus lớn |
| B. Sparse Retrieval | BM25 | Hiệu quả với keyword, identifier và thuật ngữ chính xác | Không trực tiếp biểu diễn semantic similarity |
| C. Hybrid Retrieval | BM25 + Dense Retrieval + RRF | Kết hợp lexical và semantic search; hợp nhất ranking mà không cần so sánh trực tiếp hai loại score | Tăng độ phức tạp, cần đánh giá candidate retrieval và ranking fusion |
| D. Dense + ANN | HNSW hoặc IVFFlat | Có thể cải thiện tốc độ khi corpus lớn | Trade-off giữa latency và recall; cần benchmark và tuning |

## 3. Decision

**Proposed decision: Chọn Option C – Configurable Chunking + Hybrid Retrieval (Dense + BM25 + Reciprocal Rank Fusion) làm RAG Baseline cho Research Pipeline.**

Hybrid Retrieval được lựa chọn vì kết hợp hai khả năng bổ trợ:

- Dense Retrieval tìm kiếm nội dung có ý nghĩa ngữ nghĩa tương đồng, kể cả khi câu hỏi và tài liệu không sử dụng chính xác cùng từ ngữ.
- BM25 tìm kiếm nội dung có keyword, identifier hoặc technical terms trùng khớp.
- RRF hợp nhất hai danh sách kết quả dựa trên thứ hạng, thay vì cộng trực tiếp cosine score và BM25 score vốn có thang đo khác nhau.

### 3.1. Chunking

Implementation hỗ trợ hai chiến lược chunking thông qua `chunk_strategy`.

**Option 1 – Fixed-size Chunking**

Đối với PDF documents:

- Parsing bằng PyMuPDF và giữ lại page metadata.
- Chunk size: 1.000 ký tự.
- Chunk overlap: 150 ký tự.
- Chunk step: 850 ký tự.
- Không chia chunk xuyên qua ranh giới trang.

Cách tính step:

\[
step = chunk\_size - chunk\_overlap
\]

Với cấu hình hiện tại:

\[
step = 1000 - 150 = 850
\]

**Option 2 – Recursive Chunking**

Implementation sử dụng `RecursiveCharacterTextSplitter` của LangChain:

- Chunk size: 1.000 ký tự.
- Chunk overlap: 150 ký tự.
- Recursive splitting theo các separator để ưu tiên giữ cấu trúc văn bản.
- Giữ lại metadata của document đầu vào.

PDF parser tạo một LangChain Document cho mỗi trang trước khi chunking. Vì vậy, chunking được thực hiện độc lập trên từng page document.

**Current configuration**

Settings hiện tại:

| Parameter | Setting | Default |
|---|---|---|
| Strategy | `chunk_strategy` | `advanced` |
| Chunk size | `chunk_size` | 1.000 |
| Chunk overlap | `chunk_overlap` | 150 |

Recursive Chunking là strategy được cấu hình mặc định. Fixed-size Chunking vẫn được duy trì để phục vụ baseline comparison và evaluation.

Khi ghi nhận benchmark, phải lưu lại strategy, chunk size và overlap thực tế của experiment.

Mỗi chunk giữ lại các metadata cần thiết:

- `document_id`
- `ordinal`
- `text`
- `page`
- `section` (khi metadata có sẵn)

### 3.2. Embedding và Vector Storage

- Sử dụng PostgreSQL với pgvector.
- Lưu vector trong `chunks.embedding`.
- Embedding model và dimensionality tuân theo ADR-0004.
- Embedding provider mặc định theo quyết định của nhóm: `intfloat/multilingual-e5-small`.
- Embedding dimension: 384.
- `gemini-embedding-2` được duy trì như provider thử nghiệm và so sánh.
- Query và document chunks phải dùng cùng provider, model và output dimensionality.

Với Local E5:

- Document chunks sử dụng `passage:` prefix.
- Retrieval queries sử dụng `query:` prefix.

Với Gemini Embedding 2:

- API request phải cấu hình `output_dimensionality=384`.
- Query và document embeddings phải dùng cùng model và dimensionality.

Embedding provider và model được cấu hình thông qua Settings và environment variables, không hardcode model selection trong retrieval implementation.

Database schema hiện tại khai báo:

```python
EMBEDDING_DIM = 384

embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIM))
```

Migration `0001` tạo `chunks.embedding` với kiểu `vector(384)`. Do đó, mọi provider được sử dụng phải trả về vector có đúng 384 dimensions.

Không trộn vectors được sinh từ hai embedding spaces khác nhau trong cùng một retrieval operation.

### 3.3. Retrieval

**Method:** Hybrid Retrieval.

**Components:**

1. Dense Retrieval trên PostgreSQL/pgvector.
2. Sparse Retrieval bằng BM25Okapi.
3. Reciprocal Rank Fusion để hợp nhất hai danh sách kết quả.

#### 3.3.1. Dense Retrieval

Dense Retrieval sử dụng embedding query để tìm kiếm các chunks có vector tương đồng.

- Distance metric: Cosine distance.
- Ranking: Cosine distance tăng dần.
- Candidate limit: `candidate_k`, mặc định 20.
- Similarity score:

\[
similarity = 1 - cosine\_distance
\]

Dense retrieval query sử dụng `Chunk.embedding.cosine_distance(query_vector)`, sắp xếp theo cosine distance tăng dần và giới hạn kết quả bằng `candidate_k`.

Migration `0001` chỉ tạo index thông thường trên `chunks.document_id`; không tạo HNSW hoặc IVFFlat index trên `chunks.embedding`.

Vì vậy, theo database migrations hiện tại, Dense Retrieval sử dụng Exact KNN, chưa triển khai ANN indexing.

#### 3.3.2. BM25 Retrieval

BM25 được triển khai bằng `BM25Okapi` từ thư viện `rank_bm25`.

**Tokenization**

Implementation sử dụng regex:

```python
TOKEN_PATTERN = re.compile(r"(?u)\b\w+(?:[-./]\w+)*\b")
```

Text được chuẩn hóa bằng `casefold()` trước khi tokenization.

Cách tokenization này giữ lại các technical terms có dấu nối hoặc dấu phân cách, ví dụ:

- `800-53`
- `CVE-2024-1234`
- Các identifier có dấu `/` hoặc `.`

**Candidate retrieval**

- BM25 được xây dựng trên các READY chunks thuộc collection mà user được phép truy cập.
- Query được tokenization theo cùng quy tắc.
- Chỉ giữ chunks có ít nhất một token trùng với query tokens.
- Ranking theo BM25 score giảm dần.
- Khi score bằng nhau, sử dụng `chunk_id` làm deterministic tie-breaker.
- Candidate limit: `candidate_k`, mặc định 20.

Implementation không loại bỏ một chunk chỉ vì BM25 score không dương. Candidate được xác định dựa trên sự giao nhau giữa query tokens và document tokens.

**Current implementation limitation**

BM25 hiện tải toàn bộ READY chunks của collection vào memory và xây dựng `BM25Okapi` index cho mỗi retrieval request.

Do đó:

- BM25 index không được lưu và tái sử dụng giữa các requests.
- Chi phí loading, tokenization và xây dựng index phát sinh lại mỗi lần truy vấn.
- Memory consumption và retrieval latency có thể tăng theo kích thước corpus.

Đây là trade-off của baseline hiện tại. Persistent BM25 index và các phương án tối ưu corpus loading có thể được xem xét sau khi có benchmark.

#### 3.3.3. Reciprocal Rank Fusion

RRF hợp nhất Dense và BM25 rankings theo thứ hạng của từng candidate.

\[
RRF(d) =
\sum_{r \in R}
\frac{1}{k + rank_r(d)}
\]

Trong đó:

- \(d\): chunk cần xếp hạng.
- \(R\): các retrieval result lists được hợp nhất.
- \(rank_r(d)\): thứ hạng của chunk trong result list \(r\).
- \(k\): RRF constant.

Cấu hình mặc định:

| Parameter | Setting | Default |
|---|---|---:|
| Dense candidate limit | `retrieval_candidate_k` | 20 |
| BM25 candidate limit | `retrieval_candidate_k` | 20 |
| RRF constant | `retrieval_rrf_k` | 60 |
| Final Top-K | `retrieval_top_k` | 5 |

Candidate limit 20 được áp dụng riêng cho từng retriever. Do đó, trước fusion, tổng số candidates có thể đạt tối đa 40 chunks nếu hai danh sách không có phần tử trùng nhau.

RRF xử lý các trường hợp:

- Chunk chỉ xuất hiện trong Dense results.
- Chunk chỉ xuất hiện trong BM25 results.
- Chunk xuất hiện trong cả hai danh sách.

Một chunk xuất hiện trong cả hai danh sách nhận đóng góp RRF từ cả hai rankings.

Các fused candidates được sắp xếp theo:

1. `rrf_score` giảm dần.
2. `chunk_id` tăng dần nếu `rrf_score` bằng nhau.

Sau đó, implementation trả về final Top-K.

**Retrieval scores**

Output phân biệt các score:

| Field | Meaning |
|---|---|
| `dense_score` | Dense similarity score, được tính từ cosine distance |
| `bm25_score` | BM25 score |
| `rrf_score` | Score sau khi hợp nhất Dense và BM25 rankings |

`dense_rank` và `bm25_rank` được giữ lại khi candidate xuất hiện trong ranking tương ứng. Candidate không xuất hiện trong một retriever sẽ không có rank hoặc score tương ứng.

`rank` trong final output là thứ hạng sau RRF fusion.

Không sử dụng cosine similarity hoặc BM25 score thay thế cho `rrf_score` khi đánh giá final ranking.

#### 3.3.4. Authorization và Document Eligibility

Mỗi retrieval operation phải bảo đảm các điều kiện truy cập.

Trước khi BM25 truy xuất corpus:

- Kiểm tra collection tồn tại và thuộc quyền sở hữu của user.
- Chỉ load chunks thuộc collection được yêu cầu.
- Chỉ load documents có `Document.status = READY`.

Dense Retrieval cũng áp dụng điều kiện ownership và eligibility:

- `Document.collection_id = collection_id`
- `Document.owner_id = owner_id`
- `Collection.owner_id = owner_id`
- `Document.status = ready`

Các điều kiện trên phải được áp dụng cho cả hai retrieval paths trước khi hợp nhất kết quả.

#### 3.3.5. Retrieval Output

Hybrid retrieval output giữ lại metadata phục vụ citation và downstream Research Pipeline:

- `rank`
- `chunk_id`
- `document_id`
- `filename`
- `ordinal`
- `text`
- `page`
- `section`
- `dense_rank` (khi có)
- `dense_score` (khi có)
- `bm25_rank` (khi có)
- `bm25_score` (khi có)
- `rrf_score`

Trong Research Pipeline, retrieval results được chuyển thành `Evidence` objects, bao gồm:

- `sub_question`
- `chunk_id`
- `document_id`
- `filename`
- `text`
- `page`
- `section`
- `rrf_score`

Các Evidence objects được dùng cho bước viết report và kiểm tra citations.

### 3.4. Sprint 2 Scope

Sprint 2 tập trung vào Walking Skeleton với luồng end-to-end:

`Upload → Ingestion → Chunking → Embedding → Storage → Hybrid Retrieval → Answer with Citations → Frontend`

Research Pipeline hiện sử dụng ba bước mặc định:

1. **Retrieve:** Gọi `retrieve_hybrid()` để truy xuất evidence cho từng sub-question.
2. **Write:** Dùng retrieved evidence để tạo report; nếu không có evidence thì sử dụng canonical no-evidence report và không gọi LLM.
3. **Verify citations:** Kiểm tra citation markers có tham chiếu đến các nguồn hợp lệ hay không.

Trong Walking Skeleton hiện tại, câu hỏi gốc được đưa trực tiếp vào `sub_questions` với một phần tử duy nhất. Do đó, pipeline thực hiện một lượt Hybrid Retrieval với câu hỏi gốc.

Plan và Extract hiện vẫn là placeholders (`NotImplementedError`) và chưa thuộc phạm vi Walking Skeleton Sprint 2. Chúng được giữ trong pipeline để phục vụ multi-step research workflow trong Sprint 3.

Các kỹ thuật chưa thuộc baseline hoặc chưa được tích hợp đầy đủ có thể được xem xét trong backlog:

- Semantic Chunking.
- Query Decomposition.
- Cross-Encoder Reranking.
- ANN Indexing (HNSW hoặc IVFFlat).
- Persistent BM25 index.
- Các chiến lược retrieval fusion nâng cao.

LLM provider/model không được quyết định trong ADR này. Trong khi ADR-0003 chưa được phê duyệt, LLM default phải là `mock`; model thật được chọn thông qua `.env`.

## 4. Consequences

### Benefits

- Hybrid Retrieval kết hợp semantic matching và lexical matching.
- BM25 hỗ trợ các trường hợp truy vấn chứa keyword, identifier và technical terms.
- RRF hợp nhất ranking mà không yêu cầu hai retrievers có cùng score scale.
- Exact KNN cung cấp Dense Retrieval results không có sai số do ANN approximation.
- Deterministic tie-breaking giúp kết quả ổn định hơn khi scores bằng nhau.
- Source metadata được giữ lại để phục vụ citation.
- Có thể dùng cùng evaluation dataset và corpus để so sánh các cải tiến sau này.

### Trade-offs

- Hybrid Retrieval có độ phức tạp cao hơn Dense-only hoặc BM25-only.
- BM25 cần load và tokenize toàn bộ authorized corpus cho mỗi query.
- BM25 index hiện được xây dựng lại ở mỗi retrieval request, gây thêm chi phí computation.
- Dense Retrieval phụ thuộc embedding model và dimensionality theo ADR-0004.
- Exact KNN có thể giảm hiệu năng khi corpus tăng lớn.
- Chất lượng Hybrid Retrieval phụ thuộc candidate retrieval, chunking và RRF configuration.
- Plan và Extract chưa được triển khai trong Walking Skeleton hiện tại.
- Source Hit@5 không chứng minh citation correctness hoặc answer coverage.

### Baseline Evaluation

Metric chính: **Source-document Hit@5**.

Một câu hỏi được tính là hit khi ít nhất một tài liệu trong danh sách `source_documents` xuất hiện trong Top-5 retrieval results.

\[
SourceHit@5 =
\frac{
\text{Number of questions with at least one expected source in Top-5}
}{
\text{Total evaluated questions}
}
\times 100\%
\]

**Basic RAG evaluation và Hybrid Research Pipeline evaluation**

Basic RAG evaluation hiện sử dụng `retrieve_top_k()`, tức là Dense-only retrieval. Đây là baseline experiment riêng để đo lường Dense Retrieval và không đại diện cho retrieval method của Research Pipeline.

Research Pipeline sử dụng `retrieve_hybrid()`, do đó Hybrid Retrieval cần được đánh giá bằng một evaluation run riêng.

Có thể sử dụng cùng evaluation dataset và corpus để so sánh:

1. Dense-only (Basic RAG).
2. BM25-only.
3. Hybrid (Dense + BM25 + RRF).

Kết quả benchmark cần được bổ sung từ evaluation run thực tế:

| Evaluation Information | Result |
|---|---|
| Evaluation dataset | v0 |
| Number of questions | Pending measurement |
| Corpus version / hash | Pending recording |
| Default embedding provider | `intfloat/multilingual-e5-small` (team decision, ADR-0004) |
| Experimental embedding provider | `gemini-embedding-2` |
| Embedding dimension | 384 |
| Chunk strategy | `advanced` (current Settings default) |
| Chunk size / overlap | 1,000 / 150 characters |
| Basic RAG retrieval method | Dense + Cosine distance |
| Research Pipeline retrieval method | Dense + BM25 + RRF |
| Dense indexing strategy | Exact KNN (no ANN index in current Alembic migrations) |
| BM25 implementation | BM25Okapi |
| Candidate limit per retriever | 20 |
| RRF constant | 60 |
| Final Top-K | 5 |
| Basic RAG Dense-only Source Hit@5 | Pending measurement |
| BM25-only Source Hit@5 | Pending measurement |
| Hybrid Source Hit@5 | Pending measurement |
| Retrieval latency | Pending measurement |
| Evaluation commit SHA | Pending recording |

Mỗi evaluation run cần ghi nhận embedding provider, chunk strategy, corpus version, candidate limit, RRF constant và final Top-K để kết quả có thể tái lập.

Không sử dụng Source Hit@5 để kết luận trực tiếp rằng hệ thống đạt:

- **NFR-01:** Citation correctness ≥90% trên ít nhất 50 citations.
- **NFR-02:** Answer coverage ≥70% trên 30 câu hỏi.
- **NFR-03:** p95 Research Job Latency ≤180 giây.

Các NFR trên phải được đánh giá bằng các evaluation procedures tương ứng.

**Decision Status:** Proposed — Hybrid Retrieval is implemented in the Sprint 2 Walking Skeleton; baseline evaluation and team/mentor approval are pending.

## References

1. [pgvector – Official Documentation](https://github.com/pgvector/pgvector)
2. [rank_bm25 – BM25Okapi](https://github.com/dorianbrown/rank_bm25)
3. [LangChain Recursive Character Text Splitter](https://python.langchain.com/docs/how_to/recursive_text_splitter/)
4. Requirement Specification v1.0.
5. PRD.md.
6. Design Doc v0.
7. ADR-0003 – Lựa chọn LLM Provider.
8. ADR-0004 – Lựa chọn Embedding Model và Dimensionality.
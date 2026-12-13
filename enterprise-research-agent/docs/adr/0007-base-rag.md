# ADR-0007: Lựa chọn RAG Baseline cho Research Pipeline

**Status:** Accepted — Partially superseded by [ADR-0011](0011-cross-encoder-reranker.md) (tầng Cross-Encoder Reranking sau RRF — Accepted 12/12/2026)
**Date:** 23/11/2026
**Last Updated:** 12/12/2026
**Owner:** R2 – Data & Retrieval
**Deciders:** Nhóm SE-AI-02
**Related Documents:** Requirement Specification v1.0, PRD.md, Design Doc v0, ADR-0003, ADR-0004, ADR-0011

## 1. Context

Enterprise Research Agent cần một retrieval mechanism để tìm kiếm các đoạn nội dung liên quan trong tài liệu thuộc collection. Kết quả retrieval được chuyển đến Research Pipeline để tạo câu trả lời có citations.

Nhóm cần lựa chọn một RAG baseline có thể tái lập và đánh giá được, phục vụ Walking Skeleton trong Sprint 2 và làm cơ sở so sánh với các cải tiến sau này.

Implementation hiện tại đã hỗ trợ:
- PDF parsing và lưu giữ source metadata.
- Configurable Chunking với Fixed-size Chunking và Recursive Chunking.
- Embedding generation theo ADR-0004.
- Vector storage trên PostgreSQL với pgvector.
- Dense Retrieval, BM25 và Hybrid Retrieval.
- Research Pipeline sử dụng Hybrid Retrieval trong Walking Skeleton.

Các quyết định liên quan đến embedding model và dimensionality được quản lý riêng trong ADR-0004. ADR này tập trung vào chiến lược chunking và retrieval cho Research Pipeline.

## 2. Options Considered

| Phương án | Mô tả | Ưu điểm | Hạn chế |
|---|---|---|---|
| A. Dense + Exact KNN | Embedding và tìm kiếm vector bằng cosine similarity | Tìm kiếm theo ngữ nghĩa, đơn giản, kết quả chính xác theo distance metric | Có thể bỏ sót keyword hoặc identifier; hiệu năng có thể giảm khi corpus lớn |
| B. Sparse Retrieval | Tìm kiếm từ khóa bằng BM25 | Hiệu quả với keyword, identifier và technical terms | Không trực tiếp biểu diễn semantic similarity |
| C. Hybrid Retrieval | Kết hợp Dense Retrieval và BM25 bằng RRF | Kết hợp semantic matching và lexical matching; hợp nhất ranking mà không cần so sánh trực tiếp hai loại score | Tăng độ phức tạp và cần đánh giá chất lượng candidate retrieval |
| D. Dense + ANN | Sử dụng HNSW hoặc IVFFlat cho vector search | Có thể cải thiện tốc độ khi corpus lớn | Có trade-off giữa latency và recall; cần benchmark và tuning |

## 3. Decision

**Proposed decision: Chọn Option C – Configurable Chunking kết hợp Hybrid Retrieval (Dense + BM25 + Reciprocal Rank Fusion) làm RAG Baseline cho Research Pipeline.**

Quyết định này dựa trên các yếu tố:

**Chunking**

- Hỗ trợ nhiều chunking strategies thông qua configuration.
- Recursive Chunking được chọn làm strategy mặc định vì ưu tiên giữ cấu trúc văn bản.
- Fixed-size Chunking được duy trì để phục vụ baseline comparison và evaluation.

**Embedding và Vector Storage**

- Sử dụng PostgreSQL với pgvector để lưu trữ vector embeddings.
- Embedding provider và dimensionality tuân theo ADR-0004.
- `intfloat/multilingual-e5-small` là provider mặc định; `gemini-embedding-2` được duy trì như provider thử nghiệm.
- Database schema hiện tại sử dụng `vector(384)`.
- Document embeddings và query embeddings phải thuộc cùng embedding space.

**Retrieval**

Hybrid Retrieval kết hợp hai phương pháp bổ trợ:

- **Dense Retrieval:** Tìm kiếm các nội dung có ý nghĩa ngữ nghĩa tương đồng, kể cả khi câu hỏi và tài liệu không sử dụng cùng từ ngữ.
- **BM25:** Tìm kiếm nội dung có keyword, identifier hoặc technical terms trùng khớp.
- **Reciprocal Rank Fusion (RRF):** Hợp nhất hai danh sách kết quả dựa trên thứ hạng, không cộng trực tiếp các score có thang đo khác nhau.

Các tham số mặc định của baseline:

| Parameter | Setting | Default |
|---|---|---:|
| Candidate limit per retriever | `retrieval_candidate_k` | 20 |
| RRF constant | `retrieval_rrf_k` | 60 |
| Final result count | `retrieval_top_k` | 5 |

Candidate limit được áp dụng riêng cho Dense và BM25. Vì vậy, trước bước fusion, tổng số candidates có thể đạt tối đa 40 chunks.

**Indexing Strategy**

Dense Retrieval hiện sử dụng Exact KNN trên pgvector. Các migrations hiện tại chưa tạo HNSW hoặc IVFFlat index cho embedding vectors.

ANN indexing chưa được chọn làm một phần của baseline. Nhóm sẽ xem xét HNSW hoặc IVFFlat khi có benchmark cho thấy nhu cầu tối ưu hiệu năng.

**Authorization và Source Metadata**

Cả Dense và BM25 retrieval phải tuân thủ collection ownership, user authorization và document eligibility.

Các kết quả retrieval phải giữ lại source metadata cần thiết để Research Pipeline sử dụng trong quá trình tạo report và kiểm tra citations.

### 3.1. Sprint 2 Scope

RAG baseline được sử dụng trong Walking Skeleton với luồng:

`Upload → Ingestion → Chunking → Embedding → Storage → Hybrid Retrieval → Answer with Citations → Frontend`

Research Pipeline hiện sử dụng ba bước:

1. **Retrieve:** Gọi Hybrid Retrieval để lấy evidence.
2. **Write:** Sử dụng retrieved evidence để tạo report; trường hợp không có evidence sử dụng canonical no-evidence report.
3. **Verify citations:** Kiểm tra citation markers có tham chiếu đến các nguồn hợp lệ hay không.

Trong Walking Skeleton hiện tại, câu hỏi gốc được sử dụng trực tiếp làm một sub-question. Các bước Plan và Extract chưa thuộc phạm vi Sprint 2, được dành cho multi-step research workflow trong Sprint 3.

Các thông số chunking, cách tokenization BM25, công thức RRF, database queries, retrieval output schema và chi tiết Research Pipeline được mô tả trong Design Doc.

## 4. Consequences

### Benefits

- Hybrid Retrieval kết hợp semantic matching và lexical matching.
- BM25 hỗ trợ các truy vấn chứa keyword, identifier và technical terms.
- RRF hợp nhất ranking mà không yêu cầu hai retrievers có cùng score scale.
- Exact KNN cung cấp kết quả Dense Retrieval mà không có sai số do ANN approximation.
- Configurable Chunking hỗ trợ thử nghiệm và so sánh các chiến lược chunking.
- Source metadata được giữ lại để phục vụ citation.
- Baseline có thể được đánh giá và so sánh với các cải tiến sau này trên cùng corpus và evaluation dataset.

### Trade-offs

- Hybrid Retrieval phức tạp hơn Dense-only hoặc BM25-only.
- BM25 hiện tải authorized corpus và xây dựng index trong memory cho mỗi retrieval request, làm tăng computation và memory consumption.
- Exact KNN có thể giảm hiệu năng khi corpus tăng lớn.
- Chất lượng retrieval phụ thuộc vào embedding model, chunking strategy, candidate retrieval và RRF configuration.
- ANN indexing, persistent BM25 index và các kỹ thuật reranking chưa thuộc baseline.
- Plan và Extract chưa được triển khai trong Walking Skeleton hiện tại.

### Baseline Evaluation

Metric chính để đánh giá retrieval baseline là **Source-document Hit@5**.

Một câu hỏi được tính là hit khi ít nhất một tài liệu nguồn kỳ vọng xuất hiện trong Top-5 retrieval results.

Nhóm cần thực hiện evaluation trên cùng corpus và evaluation dataset để so sánh:

1. Dense-only.
2. BM25-only.
3. Hybrid (Dense + BM25 + RRF).

Cần phân biệt hai evaluation workflows:

- **Basic RAG:** Hiện sử dụng Dense-only retrieval thông qua `retrieve_top_k()`. Đây là baseline experiment riêng, không đại diện cho retrieval method của Research Pipeline.
- **Research Pipeline:** Sử dụng Hybrid Retrieval thông qua `retrieve_hybrid()`.

Kết quả evaluation hiện chưa được xác nhận và cần được bổ sung từ các lần chạy thực tế.

| Evaluation Information | Result |
|---|---|
| Evaluation dataset | v0 |
| Corpus version / hash | Pending recording |
| Default embedding provider | `intfloat/multilingual-e5-small` (ADR-0004) |
| Embedding dimension | 384 |
| Chunk strategy | `advanced` (current Settings default) |
| Basic RAG retrieval method | Dense + Cosine distance |
| Research Pipeline retrieval method | Dense + BM25 + RRF |
| Dense indexing strategy | Exact KNN |
| Candidate limit per retriever | 20 |
| RRF constant | 60 |
| Final Top-K | 5 |
| Dense-only Source Hit@5 | Pending measurement |
| BM25-only Source Hit@5 | Pending measurement |
| Hybrid Source Hit@5 | Pending measurement |
| Retrieval latency | Pending measurement |
| Evaluation commit SHA | Pending recording |

Mỗi evaluation run cần ghi nhận embedding provider, chunk strategy, corpus version và retrieval configuration để bảo đảm khả năng tái lập.

Source Hit@5 chỉ đánh giá retrieval quality, không thay thế các đánh giá NFR tương ứng:

- **NFR-01:** Citation correctness ≥90% trên ít nhất 50 citations.
- **NFR-02:** Answer coverage ≥70% trên 30 câu hỏi.
- **NFR-03:** p95 Research Job Latency ≤180 giây.

Các NFR này phải được đánh giá bằng những evaluation procedures riêng.

**Decision Status:** Accepted — Hybrid Retrieval đã được triển khai trong Sprint 2 Walking Skeleton; baseline evaluation và phê duyệt của nhóm/mentor vẫn đang chờ hoàn tất.

## References

1. [pgvector – Official Documentation](https://github.com/pgvector/pgvector)
2. [rank_bm25 – BM25Okapi](https://github.com/dorianbrown/rank_bm25)
3. [LangChain Recursive Character Text Splitter](https://python.langchain.com/docs/how_to/recursive_text_splitter/)
4. Requirement Specification v1.0.
5. PRD.md.
6. Design Doc v0.
7. ADR-0003 – Lựa chọn LLM Provider.
8. ADR-0004 – Lựa chọn Embedding Model và Dimensionality.
9. [ADR-0011 – Bổ sung Cross-Encoder Reranker cho Research Retrieval Pipeline](0011-cross-encoder-reranker.md).
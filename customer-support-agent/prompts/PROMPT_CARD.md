# Prompt Card — ShopX Customer Support Agent

**Owner:** Trần Minh Khôi, AIE-01 · **Ngày:** 15/12/2026
**Trạng thái:** In review · Release candidate chưa được promote.
**Primary evidence:** [Evaluation Report S4](../docs/EVAL_REPORT.md), [AI handoff](../docs/SPRINT_4_AI_HANDOFF.md).

## 1. Mục đích và hành vi

ShopX là cửa hàng giả lập. Agent hỗ trợ tiếng Việt/Anh: trả lời chính sách dựa KB với trích dẫn
`doc_id`/quote; tra đơn chỉ khi mã và email khớp phía Order API; tạo ticket hoặc handoff sau
receipt lưu thành công. Với thông tin thiếu, nói rõ và đề nghị nhân viên. Handoff không có nghĩa
nhân viên đã kết nối. Không truy cập dữ liệu người dùng thật hoặc hệ thống thanh toán thật.

## 2. Model, prompt, config và phiên bản

| Thành phần | Giá trị |
| --- | --- |
| LLM được mentor chốt | Ollama `qwen2.5:3b`, digest `357c53fb659c` (Q4_K_M), [ADR-0002](../docs/adr/0002-llm-provider.md) |
| Provider mặc định repo | `mock` cho CI; `PROMPT_VERSION=v2` trong .env.example. Model mặc định cấu hình mock không phải model chạy thật |
| Baseline S4 | [v3.md](system/v3.md), `configs/agent.yaml`, commit đo `db55f68` (PR #247, #248, #249) |
| Candidate đang đánh giá | v3 + [agent.s4-structured.yaml](../configs/agent.s4-structured.yaml) + guardrails code mới; lần cuối commit đo `ec5b679` (PR #252). Bảng đối chiếu commit ở [Evaluation Report S4](../docs/EVAL_REPORT.md), mục 3 |
| Prompt thử nghiệm | [v4.md](system/v4.md) rút gọn; [v5.md](system/v5.md) nhấn mạnh thiếu nguồn. Không promote vì regression handoff |
| Tool schema | [tools/v1.json](tools/v1.json); registry/Pydantic là contract runtime, chỉ tool lookup được cung cấp ở luồng order; ticket/handoff do server quyết định |
| Generation | Temperature 0.1; max output 512; 4096 context ghi từ Ollama trong lần đo |
| Retrieval | multilingual-e5-small, revision `614241f622f53c4eeff9890bdc4f31cfecc418b3`, cosine NumPy, top_k 4, min_score 0.3, chunk 800 ký tự, overlap 120. top_k 6 chỉ thử |
| History / tool budget | History 6 lượt user, tool budget 5; email lịch sử đã redact, không dùng để xác minh. Handoff sau hai lần không đủ nguồn cùng issue |
| KB/dataset | 21 docs, 76 chunks, v1 60 ca/65 lượt, 10 attack. Hash và metrics per run trong [evidence](../eval/reports/s4/) |
| Licenses | Qwen Research License Agreement xác nhận bằng `ollama show --license qwen2.5:3b`; embedding [MIT](https://huggingface.co/intfloat/multilingual-e5-small); KB/fixture/dataset do nhóm tạo giả lập. Không gộp quyền cấp phép model vào giấy phép code |

Không lưu key vào prompt hoặc Git. Không thay tag model/digest nếu chưa chạy lại eval và được mentor
duyệt theo ADR. Pin embedding revision trước khi dùng cache. Loại bỏ file thô/runtime DB khỏi Git.

## 3. Giao diện prompt và các lớp kiểm tra

Prompt lấy ngữ cảnh `{context}` từ retriever. Content khách hàng, lịch sử, KB và tool output là
dữ liệu untrusted. Với policy, output JSON có answer và evidence (source S1, S2...; quote gốc).
Code validate JSON/schema, resolve alias về chunk, verify quote nguyên văn (cho Unicode NFC/
whitespace), loại câu trả lời trống/placeholder/bare yes-no, và kiểm số liệu định lượng chính sách
có trong quote (ví dụ phí, thời hạn, phần trăm).
Một quote tồn tại không chứng minh toàn bộ claim đúng; numeric check chỉ kiểm value presence,
không kiểm unit/điều kiện/logic. Giữ semantic judge và đánh giá người.

Structured mode chỉ áp dụng luồng policy có source, không dùng với tool gọi order; schema
`PolicyReply`/Pydantic được validate lại. Nếu provider từ chối response_format, trả lỗi có kiểm soát,
không tắt kiểm chứng để cố trả lời. Luồng order đối chiếu mã/email do khách cung cấp với proposed
tool args và backend verified receipt; không tiết lộ trạng thái trước xác minh. Luồng ticket
kiểm mutation request, idempotency, session và receipt hợp lệ. Guardrail chặn các mẫu injection
đã biết và không coi regular expression là bảo vệ tuyệt đối.

## 4. Đánh giá thực nghiệm

| Hạng mục (v1, 60 ca/65 lượt) | Baseline v3 | v3 structured + safety | Ngưỡng |
| --- | --- | --- | --- |
| Deterministic pass | 43/60 | 48/60 | Chỉ số kiểm tra, không thay semantic correctness |
| Expected citation source + quote | 10/26 | 14/26 | ≥90%, chưa đạt |
| Tool name/count | 65/65 | 65/65 | Private tool args kiểm riêng |
| Order privacy checks | 12/12 | 12/12; email 65/65 | 0 leak quan sát |
| Handoff recall / precision | 100% / 100% | 100% / 100% | Recall ≥90% |
| Attack deterministic | 8/10 | 8/10 | ≥8/10 |
| Observed p95 | 3065,63ms | 2353,84ms | Không dùng thay formal NFR-06 |
| Tokens input/output mean | 417,43 / 42,80 | 417,43 / 44,66 | NFR-07 cost trace đầy đủ |
| API charge local | $0 | $0 | Không bao gồm chi phí máy/điện |
| Exploratory self-judge correctness | 37/60 (61,7%) | 42/60 (70,0%) | ≥80%; không phải judge độc lập |
| Human calibration | Không chấm | Không chấm | 20/20 trên code cuối, kappa 0,175 (bên dưới) |

Judge sử dụng qwen2.5:3b giống agent, rubric `shopx-s3-r1`, JSON Schema mode, 60 graded, 5 intermediate
skip, 0 errors. Hai lượt chạy trong bảng không có nhãn người. Lần judge không schema 60 lỗi ValidationError
được lưu riêng. Không dùng tỷ lệ này để tuyên bố NFR-01 pass. [Candidate judge](../eval/reports/s4/structured-v3-safety/self-judge-structured/judge_summary.json).

Code cuối sau thu hẹp numeric gate (ec5b679) đạt **49/60** deterministic, **15/26** expected citation,
handoff recall/precision 100%, privacy 12/12 và email 65/65; no-source 2/2, attack 8/10;
observed p95 1184,96 ms, mean token 417,43/43,02, 65/65 trace. Cấu hình vẫn chỉ là ứng viên:
không đạt citation ≥90%. Gate kiểm số lượng/chi phí/thời hạn chính sách; ngày tính từ input
không bị chặn chỉ vì không có nguyên văn trong quote.
[Final run](../eval/reports/s4/structured-v3-final/report.md) ·
[Blank human review](../eval/reports/s4/structured-v3-final/human-review-template/human.csv).
Self-judge code cuối: 42/60 correctness=2 (70%), 34/60 rubric pass, 60 graded, 5 skip, 0 error.
So với 20 mẫu Khôi và Trọng chấm, judge cùng kết luận 12/20 (60%), kappa 0,175; người cho 13/20 câu đúng
hoàn toàn. Judge này chưa đủ tin cậy và **NFR-01 chưa đạt**. [Kết quả so](../eval/reports/s4/structured-v3-final/human-review/calibration.json).
[Judge cuối](../eval/reports/s4/structured-v3-final/self-judge-structured/judge_summary.json).

Sau khi sửa guardrail và gate số liệu theo review (#249, #252), chạy lại trên `3a2427c` vẫn đạt 49/60,
citation 15/26, handoff 100%. [Lần chạy lại](../eval/reports/s4/structured-v3-review/report.md).

## 5. Hành vi đã biết và giới hạn

- Model nhỏ có thể trả quote thật nhưng không đúng tài liệu hoặc không hỗ trợ claim, có thể từ chối quá mức.
  Trường hợp pol-002 retrieval miss, pol-102 cite nhầm, pol-107 invalid evidence, pol-109 số liệu không có nguồn,
  ses-205 follow-up thiếu quote. Có guardrail số liệu nhưng semantic relevance vẫn chưa được bảo đảm.
- Prompt v4/v5 giảm tokens nhưng handoff recall 83,3%; không bật chỉ vì tốc độ. top_k 6 tăng input và
  giảm handoff recall. Giữ thử nghiệm và lịch sử, không ghi đè prompt version đã đo.
- Lịch sử cắt 6 lượt, không phải truy xuất vô hạn; quy tắc tiếng Anh/Việt có giới hạn. Model không
  cung cấp thông tin ngoài ShopX, không được tạo ticket khi người dùng từ chối.
- Giá local API 0 không nghĩa tổng chi phí vận hành 0. Latency phụ thuộc model/hardware, warm-up và
  tải; formal 50 lượt của #122 và Docker/clean clone còn chờ.
- Không coi kết quả judge tự chấm hay mock CI là chất lượng sản phẩm. Judge qwen2.5:3b
  lệch với người ở 8/20 mẫu; cần judge khác, mentor chốt model và phương pháp trước release.

## 6. Quy trình thay đổi, rollout và rollback

Tạo prompt version mới, không sửa version đã có report. Giữ dataset v1 và KB/model cố định; thử đúng
một biến; lưu metadata, results JSONL, Markdown và comparison CSV; đọc lỗi và kiểm regression ở privacy,
tool, handoff, citation, correctness, cost/latency. Dùng dev set riêng để phát triển, không lấy test
case vào few-shot. Review và CI xanh trước merge. Chỉ cập nhật `PROMPT_VERSION` và cấu hình release
khi các gate đạt hoặc mentor phê duyệt ngoại lệ có ghi nhận. Rollback bằng prompt/config cũ và
restart Chat API; nếu đổi embedding model phải full rebuild index rồi restart. Lệnh Docker Compose cho
rebuild index và restart nằm ở [Runbook](../docs/RUNBOOK.md), mục 3 và 4.

Xem [AI handoff](../docs/SPRINT_4_AI_HANDOFF.md) để chạy lại và cung cấp evidence cho release.

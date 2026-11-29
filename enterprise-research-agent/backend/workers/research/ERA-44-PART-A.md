# ERA-44 Part A — AI Pipeline & Citations

Sprint 2 chạy `retrieve → write → verify_citations`, dùng lại hybrid retrieval của
R2 và adapter ERA-43. Chưa triển khai queue/job lifecycle, Research API hoặc Reconciler.

```python
from workers.research.pipeline import (
    WALKING_SKELETON_STEPS,
    make_walking_skeleton_state,
    run_pipeline,
)

# collection_id và owner_id là UUID; retrieval kiểm tra quyền sở hữu trong DB.
state = make_walking_skeleton_state(question, collection_id, owner_id)
run_pipeline(state, on_progress, steps=WALKING_SKELETON_STEPS)
# state.report_markdown và state.citations sẵn sàng để Part B lưu.
```

Không truyền `steps` (hoặc truyền `None`) cũng chạy đúng ba bước walking skeleton.
`STEPS` năm bước chỉ dành cho hướng mở rộng: `plan`/`extract` chưa triển khai nên
không dùng làm mặc định Sprint 2. Caller vẫn có thể truyền danh sách steps riêng,
kể cả danh sách rỗng.

Evidence được khử trùng theo chunk ID, giữ thứ tự xuất hiện đầu tiên. Cùng danh sách
đó được gửi cho model và dùng để map `[n]`. Citation lấy ID/filename/page/section từ
nguồn, validate bằng `CitationOut`, serialize JSON trước khi trả kết quả.

Báo cáo dùng tiếng Việt, đủ ba mục Tóm tắt / Các phát hiện / Kết luận. Không có
evidence thì không gọi LLM. Sentinel `NO_EVIDENCE` giữ nguyên; code chuyển sentinel
thành template từ chối cố định ba mục, với citations rỗng. Các chuỗi nằm tập trung
trong `workers/llm/prompts.py` để đổi ngôn ngữ sau này.

Parser dùng CommonMark (`markdown-it-py` trong extra `.[llm]`), bỏ qua code, link
và dấu ngoặc đã escape. Hỗ trợ `[n]`, `[1, 2]`; kiểm tra marker trong khoảng 1..K.
Nhóm `[1, 2]` được chuẩn hóa thành `[1], [2]`, tránh ghép thành reference link.
Nếu marker trùng nhãn định nghĩa reference Markdown như `[2]: ...`, đầu ngoặc của
marker sinh ra được escape thành `\[2]` để render thành chữ `[2]` thay vì link.
Metadata vẫn lưu `marker="[2]"`; các link có sẵn trong báo cáo được giữ nguyên.
Nếu có cả marker đúng/sai, phần sai được thay bằng `[trích dẫn không hợp lệ]` và
log warning. Không còn citation hợp lệ, cú pháp số không hỗ trợ hoặc thiếu cấu trúc
báo cáo thì ném `ReportContractError`. Kiểm tra này chỉ xác minh tham chiếu,
không chấm mức độ nguồn hỗ trợ từng nhận định.

`run_pipeline()` có thể return state chưa hoàn tất khi bị hủy. Part B phải kiểm
tra trạng thái/attempt trước khi lưu thành công. Phần này không ghi ResearchJob
hay thay đổi các quy tắc retry của RQ.

## Kiểm thử tự động — chuyển sang ERA-45

Bộ unit/integration tests của Part A được tách sang task ERA-45. Hai file dưới đây
đã được gỡ khỏi phạm vi PR Part A và sẽ được đưa trở lại trong PR kiểm thử:

- `backend/tests/unit/test_citations.py`
- `backend/tests/integration/test_research_pipeline.py`

**Chỉ chạy các lệnh sau khi hai file test đã được khôi phục ở ERA-45.** Tại
`backend/`, sau khi cài `.[dev,ingest,llm]`:

```bash
python -m pytest -q tests/unit/test_citations.py
python -m pytest -q tests/integration/test_research_pipeline.py
```

Integration test này yêu cầu `APP_ENV=test`, `DATABASE_URL` trỏ tới PostgreSQL/pgvector
test đang chạy và user có quyền tạo DB. Fixture ERA-32 tạo DB ngẫu nhiên, chạy
Alembic rồi xóa đúng DB tạm khi xong. Không dùng DB dev/production để thử migration.

Bộ test đã viết dùng PostgreSQL thật và hybrid retrieval thật. Query embedding
được mock **tại `workers.research.retrieve.embed_query`** bằng vector cố định khác
zero, 384 chiều; model dùng MockAdapter. Các case gồm: thành công với metadata
citation, corpus rỗng và collection của người khác; tài liệu chưa ready/của người
khác không lọt vào báo cáo. Lượt chạy không cần API key, Gemini thật, model E5 hay Redis.

Trước khi tách test, đã ghi nhận **30 unit tests citation và 3 integration tests
Part A pass**. Đây là kết quả kiểm chứng trước đó, không có nghĩa PR Part A hiện
còn chứa hoặc CI đang chạy hai file test này. ERA-45 cần khôi phục và chạy lại
chúng cùng bộ test mở rộng.

Đây là integration test từ câu hỏi tới báo cáo/citation, chưa phải luồng web/API/RQ
xuyên suốt. Luồng đó cần Part B và ERA-34; phục hồi crash cần ERA-55.

## Chạy thật với Gemini và E5 local

Luồng dưới đây tái hiện smoke test đã chạy: PDF NIST thật → parse/chunk → E5 thật
→ PostgreSQL/pgvector → hybrid retrieval → Gemini thật → validate citations.
Không cần Redis, Research API hay ResearchJob. Lượt gọi Gemini sử dụng quota API.

### 1. Chuẩn bị Python và cấu hình

Chạy các lệnh **từ thư mục project `enterprise-research-agent`**, không phải `backend/`,
để settings đọc đúng `.env` ở root project. Ví dụ dưới đây dùng **Windows CMD**.

```cmd
.venv\Scripts\activate
python -m pip install -e "backend[dev,ingest,llm,embeddings]"
```

Trong `.env`, đặt key thật ở máy local, không commit hoặc in key:

```dotenv
LLM_PROVIDER=gemini
GEMINI_API_KEY=YOUR_LOCAL_KEY
LLM_MODEL=gemini-3.5-flash-lite
EMBEDDING_PROVIDER=local
LOCAL_EMBEDDING_MODEL=intfloat/multilingual-e5-small
EMBEDDING_DIM=384
```

Model sinh câu trả lời phải được nhóm duyệt và project Google của bạn có quyền sử
dụng. E5 tải model lần đầu nếu chưa có cache; các lần sau dùng cache trên máy.
Nếu model báo `temperature will be ignored`, đó là cảnh báo dùng sampling cố định,
không phải lỗi gọi API.

Chuẩn bị hai file đã dùng trong corpus v0:

- `eval/datasets/v0/corpus/NIST-SP-800-207.pdf` — PDF tải local, không commit.
- `eval/datasets/v0/questions.jsonl` — câu q01 hỏi về PDP/PEP.

### 2. Khởi động PostgreSQL test riêng

Mở Docker Desktop, đợi Engine chạy. Container dưới đây dùng cổng **55444** và DB
riêng, không dùng DB dev trên cổng 5432. Nếu tên/cổng đã được dùng, kiểm tra trước
khi chạy, không xóa container khác để lấy chỗ.

```cmd
docker run --rm -d --name era44a-gemini-test -e POSTGRES_USER=era -e POSTGRES_PASSWORD=era -e POSTGRES_DB=era_live_test -p 127.0.0.1:55444:5432 pgvector/pgvector:pg16
docker exec era44a-gemini-test pg_isready -U era -d era_live_test
```

Đợi `pg_isready` báo `accepting connections`, rồi đặt biến môi trường cho CMD này:

```cmd
set APP_ENV=test
set DATABASE_URL=postgresql+psycopg://era:era@127.0.0.1:55444/era_live_test
set LLM_PROVIDER=gemini
set EMBEDDING_PROVIDER=local
set PYTHONPATH=backend
```

Nếu E5 đã được tải đầy đủ và muốn bắt buộc dùng cache, có thể thêm
`set HF_HUB_OFFLINE=1`. Không đặt biến này khi cần tải model lần đầu.

### 3. Chạy PDF → câu trả lời có citation

Tạo file local `eval/results/run_era44a_live.py` với nội dung sau. Lưu file bằng
UTF-8 và chạy từ root project. File test và kết quả nằm trong thư mục results
được Git ignore, không cần đưa vào PR.

```python
import hashlib
import json
import time
from pathlib import Path
from uuid import uuid4

from alembic import command
from alembic.config import Config
from sqlalchemy import select
from sqlalchemy.engine import make_url

from app.core.config import get_settings
from app.db.session import get_engine, get_sessionmaker
from app.models import Chunk, Collection, Document, DocumentStatus, User
from workers.ingestion.tasks import process_document
from workers.research.pipeline import (
    WALKING_SKELETON_STEPS,
    make_walking_skeleton_state,
    run_pipeline,
)

root = Path.cwd()
settings = get_settings()
url = make_url(settings.database_url)

# Chặn ghi nhầm vào DB dev: chỉ chạy ví dụ này trên DB/cổng test ở bước 2.
assert settings.app_env == "test"
assert url.host in {"localhost", "127.0.0.1"}
assert url.database == "era_live_test" and url.port == 55444
assert settings.llm_provider == "gemini"
assert settings.embedding_provider == "local"

pdf = root / "eval/datasets/v0/corpus/NIST-SP-800-207.pdf"
dataset = root / "eval/datasets/v0/questions.jsonl"
question = json.loads(dataset.read_text(encoding="utf-8-sig").splitlines()[0])["question"]

# Dùng migration ERA-32, không tạo schema bằng Base.metadata.create_all.
cfg = Config(str(root / "backend/alembic.ini"))
cfg.set_main_option("script_location", str(root / "backend/migrations"))
cfg.attributes["configure_logger"] = False
with get_engine().begin() as connection:
    cfg.attributes["connection"] = connection
    command.upgrade(cfg, "head")

# Seed user/collection/document mới chỉ trong DB tạm; không cần đăng nhập API.
with get_sessionmaker()() as db:
    owner = User(
        email=f"live-{uuid4().hex}@example.test",
        password_hash=hashlib.sha256(uuid4().bytes).hexdigest(),
    )
    collection = Collection(owner=owner, name="ERA-44 Part A live test")
    document = Document(
        owner=owner,
        collection=collection,
        filename=pdf.name,
        content_type="application/pdf",
        size_bytes=pdf.stat().st_size,
        sha256=hashlib.sha256(pdf.read_bytes()).hexdigest(),
        storage_path=str(pdf),
        status=DocumentStatus.QUEUED,
    )
    db.add(document)
    db.commit()
    owner_id, collection_id, document_id = owner.id, collection.id, document.id

# Gọi ingestion trực tiếp: parse/chunk/embed thật, không qua queue.
print("Đang ingest PDF bằng E5...", flush=True)
process_document(str(document_id))
with get_sessionmaker()() as db:
    assert db.get(Document, document_id).status == DocumentStatus.READY
    chunk_count = len(db.scalars(select(Chunk.id).where(Chunk.document_id == document_id)).all())
print(f"Document ready: {chunk_count} chunks", flush=True)

state = make_walking_skeleton_state(question, collection_id, owner_id)
started = time.perf_counter()
run_pipeline(
    state,
    on_progress=lambda name, status, ms: print(name, status, ms, flush=True),
    steps=WALKING_SKELETON_STEPS,
)
assert state.evidence, "Retrieval không tìm được evidence"
assert state.citations, "Không có citation: kiểm tra báo cáo hoặc abstention"
result = {
    "question": question,
    "model": settings.llm_model,
    "pipeline_seconds": round(time.perf_counter() - started, 2),
    "report_markdown": state.report_markdown,
    "citations": state.citations,
}
output = root / "eval/results/era44a-live-result.json"
output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
print(state.report_markdown)
print("Citations:", state.citations)
print("Kết quả:", output)
```

Chạy bằng một tiến trình Python mới thay vì dán cả đoạn vào REPL:

```cmd
python eval/results/run_era44a_live.py
```

Kỳ vọng thấy `retrieve done`, `write done`, `verify_citations done`, báo cáo ba mục
tiếng Việt và citation có document/chunk ID, filename, page, section. Nếu không đủ
evidence, pipeline có thể trả báo cáo từ chối chuẩn với citations rỗng; đó không
phải bằng chứng Gemini đã được gọi. Các assert ở ví dụ này yêu cầu smoke test có
câu trả lời kèm citation để xác nhận đã đi qua nhánh generation.

### 4. Dọn môi trường test

Chỉ dừng container đã tạo ở bước 2. Vì dùng `--rm`, Docker tự dọn container và
volume ẩn danh của nó; không xóa các volume dev đang có.

```cmd
docker stop era44a-gemini-test
set APP_ENV=
set DATABASE_URL=
set LLM_PROVIDER=
set EMBEDDING_PROVIDER=
set PYTHONPATH=
set HF_HUB_OFFLINE=
```

Các file JSON/Markdown trong `eval/results/` vẫn giữ trên máy. UUID trong kết quả
thuộc DB tạm đã dọn, không dùng lại để truy vấn DB dev.

### Kết quả smoke test đã ghi nhận

Một lượt chạy q01 với `NIST-SP-800-207.pdf`, local E5 và Gemini 3.5 Flash-Lite:

| Hạng mục | Kết quả |
|---|---|
| Ingestion | 198 chunks, khoảng 41,64 giây |
| Retrieval | 5 evidence |
| Citation | 3 citation khớp metadata nguồn, trang PDF 14/18/19 |
| Pipeline retrieve → write → verify | Khoảng 4,08 giây |

Đây là kết quả quan sát của một lượt test, không phải ngưỡng đảm bảo hiệu năng hay
bằng chứng đáp ứng toàn bộ NFR về chất lượng. Thời gian/số citation có thể thay đổi
theo cấu hình chunking, phần cứng, model và phản hồi API. Artifact local của lượt
test đã chạy: `eval/results/era44a-gemini-live.json` và `.md` (không commit).

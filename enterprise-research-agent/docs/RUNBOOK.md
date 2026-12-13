# Runbook — Enterprise Research Agent (ERA-84)

Cập nhật 13/12/2026. 

Mục 2–5 đã được thực thi kiểm chứng trên stack Docker local ngày 13/12/2026 (xem Mục 8). Nghiệm thu external fresh-clone ≤15 phút vẫn tách riêng ở Mục 7.

Phạm vi: stack Docker CPU, PostgreSQL/pgvector, Redis, API, hai worker và frontend.
Các lệnh PowerShell chạy tại `enterprise-research-agent/`, trừ bước clone.
Chạy từng lệnh và dừng nếu lệnh thất bại. Không áp dụng lệnh phục hồi lên DB đang phục vụ người dùng.

## 1. Chuẩn bị và cấu hình

- Git; Docker Engine/Desktop đang chạy Linux containers; Docker Compose v2.24+.
- Có mạng để tải image, dependency và model E5 ở lần đầu. Worker cần dung lượng cho PyTorch/model.
- Cổng mặc định: PostgreSQL 5432, Redis 6379, API 8000, frontend 5173; kiểm tra không bị chiếm.
- Chạy Docker không cần cài Node/Python trên host. Dev local dùng Node 22 và Python 3.11.

```powershell
git clone https://github.com/mliotlab/task_grp_intern261.git
Set-Location task_grp_intern261/enterprise-research-agent
if (!(Test-Path -LiteralPath .env)) { Copy-Item .env.example .env }
docker version
docker compose version
```

Không ghi đè `.env` đã cấu hình. Chỉ dùng tài liệu public/synthetic; không commit `.env`, backup hay key.

| Biến | Ý nghĩa / kiểm tra |
|---|---|
| `LLM_PROVIDER=mock` | Khởi động không cần key; kiểm thử luồng, không đánh giá chất lượng |
| `LLM_PROVIDER=gemini`, `GEMINI_API_KEY`, `LLM_MODEL` | Chỉ bật sau khi kiểm tra model/quota của tài khoản; key nằm trong `.env` |
| `EMBEDDING_PROVIDER=local`, `LOCAL_EMBEDDING_MODEL` | Mặc định `intfloat/multilingual-e5-small`, 384 chiều; đổi embedding phải ingest lại |
| `JWT_SECRET` | Đặt chuỗi ngẫu nhiên riêng ≥32 ký tự khi có người khác truy cập; không dùng secret dev mẫu để phát hành |
| `MAX_UPLOAD_MB=20` | API và build frontend dùng cùng giới hạn |
| `API_PORT`, `FRONTEND_PORT` | Mặc định 8000/5173; đổi API port cần build lại frontend |
| `VITE_API_URL` | URL API mà trình duyệt truy cập được, ví dụ `http://localhost:8000`; không dùng hostname Docker `api` |
| `CORS_ORIGINS` | JSON array origin frontend, mặc định `["http://localhost:5173"]`; đổi domain/port phải sửa tương ứng |
| `POSTGRES_PORT`, `REDIS_PORT` | Chỉ đổi cổng host; Compose dùng `postgres:5432`, `redis:6379` trong container |

`DATABASE_URL`/`REDIS_URL` trong `.env.example` dành cho dev host. Compose ghi đè host/DB URL;
đổi `.env` riêng hai biến này không chuyển được DB của container. Dùng Compose override khi cần target khác.

## 2. Khởi động, xác nhận và dừng

```powershell
docker compose up -d --build --wait --wait-timeout 600
docker compose ps
Invoke-RestMethod http://localhost:8000/health
docker compose exec -T api alembic current
docker compose exec -T api python scripts/smoke_stack.py --base-url http://api:8000
```

Điều chỉnh URL health nếu đổi `API_PORT`. Mở `http://localhost:5173`, tạo tài khoản, tạo collection,
upload PDF text, chờ Ready, hỏi một câu và mở citation; đăng nhập B để kiểm tra không đọc được dữ liệu A.
Smoke phải in `SMOKE PASS`; smoke dùng tài khoản/dữ liệu tổng hợp, không thay kiểm thử trình duyệt.
Model có thể tải ở lần ingest đầu tiên. Có thể warm trước khi demo:

```powershell
docker compose exec -T worker-ingestion python -c "import os; from sentence_transformers import SentenceTransformer; SentenceTransformer(os.environ['LOCAL_EMBEDDING_MODEL'])"
docker compose exec -T worker-research python -c "import os; from sentence_transformers import SentenceTransformer; SentenceTransformer(os.environ['LOCAL_EMBEDDING_MODEL'])"
docker compose logs --tail=100 api worker-ingestion worker-research
docker compose stop
```

`stop` giữ dữ liệu; `docker compose up -d --wait` chạy lại. Tránh `down -v`: lệnh đó xóa cả DB,
uploads, Redis và cache model. Thay `.env` thì dùng `up -d --force-recreate` cho API/worker;
thay API URL/giới hạn upload của frontend thì dùng `up -d --build frontend`.

## 3. Alembic migration / nâng cấp

Image API tự chạy `alembic upgrade head` trước Uvicorn. Backup DB/uploads trước nâng cấp;
đọc migration ở `backend/migrations/versions/`, không downgrade mù khi có dữ liệu.

```powershell
docker compose exec -T api alembic current
docker compose exec -T api alembic heads
docker compose stop api worker-ingestion worker-research
docker compose run --rm --no-deps api alembic upgrade head
if ($LASTEXITCODE -ne 0) { throw "Migration failed; keep API/workers stopped." }
docker compose up -d --wait api worker-ingestion worker-research frontend
docker compose exec -T api alembic current
```

API/worker phải dùng cùng revision. Nếu migration lỗi, giữ worker dừng, lấy log và khôi phục từ backup
vào môi trường recovery; không sửa trực tiếp `alembic_version` để vượt lỗi.

## 4. Backup PostgreSQL và uploads

DB chứa metadata/chunk/report nhưng file gốc nằm ở volume uploads; cần cả hai để phục hồi đầy đủ.
Lên lịch maintenance, ngừng ghi rồi lưu hai snapshot cùng thời điểm. Ví dụ tài khoản DB dev `era`:
Trước khi ngừng ghi, chạy smoke và tạo một collection/PDF/research hoàn tất qua UI; kiểm tra DB
có document, chunk và job thực tế để lần restore rehearsal không chỉ kiểm một DB rỗng.

```powershell
$backupStamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$backupDirectory = "backups/$backupStamp"
$backupContainer = "era-backup-$backupStamp"
New-Item -ItemType Directory -Force -Path $backupDirectory | Out-Null
docker compose stop api worker-ingestion worker-research
$countSql = "SELECT 'users',count(*) FROM users UNION ALL SELECT 'collections',count(*) FROM collections UNION ALL SELECT 'documents',count(*) FROM documents UNION ALL SELECT 'chunks',count(*) FROM chunks UNION ALL SELECT 'research_jobs',count(*) FROM research_jobs"
docker compose exec -T postgres psql -U era -d era -At -c $countSql | Set-Content -Encoding utf8 "$backupDirectory/row-counts.txt"
if ($LASTEXITCODE -ne 0) { throw "Could not record source row counts." }
docker compose exec -T postgres pg_dump -U era -d era -Fc -f /tmp/era.dump
if ($LASTEXITCODE -ne 0) { throw "Database backup failed; keep writers stopped." }
docker compose cp postgres:/tmp/era.dump "$backupDirectory/era.dump"
if ($LASTEXITCODE -ne 0) { throw "Could not copy database backup." }
docker compose run --no-deps --name $backupContainer api tar -czf /tmp/uploads.tar.gz -C /app/var/uploads .
if ($LASTEXITCODE -ne 0) { throw "Uploads backup failed; inspect the backup container." }
docker cp "${backupContainer}:/tmp/uploads.tar.gz" "$backupDirectory/uploads.tar.gz"
if ($LASTEXITCODE -ne 0) { throw "Could not copy uploads backup; do not remove the backup container." }
docker rm $backupContainer
Get-FileHash "$backupDirectory/era.dump","$backupDirectory/uploads.tar.gz" -Algorithm SHA256
docker compose exec -T postgres pg_restore --list /tmp/era.dump
docker compose up -d --wait api worker-ingestion worker-research frontend
```

Ghi SHA code, Alembic revision, timestamp, checksums và cấu hình provider không chứa key cạnh backup.
Lưu bản sao ngoài máy, giới hạn quyền đọc. Cất `.env` riêng trong kho secret. Cache E5 có thể tải lại;
Redis có AOF nhưng không dùng Redis thay backup DB. Không pipe binary dump qua `>` ở Windows PowerShell 5.

## 5. Kiểm tra restore / phục hồi

Thử trên PostgreSQL 16/pgvector ở môi trường recovery riêng trước. Dừng API/worker ở target;
xác nhận đúng Compose project/DB và đã backup target. Đặt `era.dump`, `uploads.tar.gz` và `row-counts.txt` của cùng backup vào `backups/restore/`.

```powershell
docker compose cp backups/restore/era.dump postgres:/tmp/era-restore.dump
docker compose exec -T postgres createdb -U era era_restore_check
if ($LASTEXITCODE -ne 0) { throw "Use a fresh restore-check database; stop here." }
docker compose exec -T postgres pg_restore -U era -d era_restore_check --exit-on-error /tmp/era-restore.dump
if ($LASTEXITCODE -ne 0) { throw "Restore rehearsal failed; do not cut over." }
docker compose exec -T postgres psql -U era -d era_restore_check -c "SELECT * FROM alembic_version;"
$countSql = "SELECT 'users',count(*) FROM users UNION ALL SELECT 'collections',count(*) FROM collections UNION ALL SELECT 'documents',count(*) FROM documents UNION ALL SELECT 'chunks',count(*) FROM chunks UNION ALL SELECT 'research_jobs',count(*) FROM research_jobs"
$restoredCounts = @(docker compose exec -T postgres psql -U era -d era_restore_check -At -c $countSql)
if ($LASTEXITCODE -ne 0) { throw "Could not read restored row counts." }
$expectedCounts = @(Get-Content -LiteralPath backups/restore/row-counts.txt)
if (@(Compare-Object $expectedCounts $restoredCounts).Count -gt 0) { throw "Restore row counts do not match the backup." }
Write-Output "RESTORE CHECK: row counts match the recorded backup."
```

DB `era_restore_check` phải là tên mới; so sánh số user/collection/document/chunk/job với nguồn.
Đây là kiểm chứng restore, chưa chuyển ứng dụng sang DB kiểm tra.
Trong target recovery đã xác nhận, lệnh dưới **thay thế các object của DB `era`**; không chạy trên production đang phục vụ:

```powershell
docker compose stop api worker-ingestion worker-research
docker compose exec -T postgres pg_restore -U era -d era --clean --if-exists --exit-on-error /tmp/era-restore.dump
if ($LASTEXITCODE -ne 0) { throw "Database restore failed; keep writers stopped." }
docker compose run --rm --no-deps -v "${PWD}/backups/restore:/backup:ro" api tar -xzf /backup/uploads.tar.gz -C /app/var/uploads .
if ($LASTEXITCODE -ne 0) { throw "Uploads restore failed; keep writers stopped." }
docker compose run --rm --no-deps api alembic upgrade head
if ($LASTEXITCODE -ne 0) { throw "Migration failed; keep API/workers stopped." }
docker compose up -d --wait api worker-ingestion worker-research frontend
```

Uploads target phải rỗng/sạch theo kế hoạch recovery; không trộn file cũ. Sau restore kiểm tra health,
login, nguồn tài liệu và report đã lưu. Chờ reconciler khôi phục job chưa kết thúc; tránh bật worker cũ và mới cùng lúc.

## 6. Sự cố thường gặp

| Dấu hiệu | Kiểm tra và xử lý |
|---|---|
| API/frontend chưa healthy | `docker compose ps`; xem log API/migration, cổng host và DB/Redis health; không xóa volume để chữa lỗi |
| Browser network/CORS | Kiểm URL API từ browser, `VITE_API_URL` build-time và `CORS_ORIGINS`; build lại frontend khi đổi URL |
| 401 | Đăng nhập lại; kiểm token hết hạn/JWT secret đồng nhất; đổi secret sẽ vô hiệu token cũ |
| 404 citation/job của B | Đây là cách ẩn tài nguyên không thuộc sở hữu; kiểm đúng tài khoản, không bypass auth |
| Upload không Ready | Kiểm PDF có text, đúng định dạng/≤20MB; xem worker-ingestion và download E5; không đổi embedding giữa ingest/retrieve |
| Research queued lâu | Kiểm worker-research, Redis và scheduler; job có thể chờ retry 10/30s hoặc download model |
| Redis/worker restart | `docker compose restart redis worker-ingestion worker-research`; Redis dùng volume AOF, DB giữ trạng thái; quan sát reconciler |
| Hết quota/model không được cấp | Kiểm provider/model/quota trong dashboard; 401/403 và quota ngày là lỗi cần sửa cấu hình/chờ quota, không spam Retry |
| 429/timeout/5xx tạm thời | Adapter/RQ có retry giới hạn; xem loại lỗi và thời gian chờ; chỉ Retry thủ công job đã failed khi nguyên nhân đã hết |
| Cancel chưa dừng ngay | Worker kiểm cancel giữa các bước; lời gọi model đang chạy có thể phải chờ kết thúc/timeout |
| Export PDF | Chọn Save as PDF trong hộp thoại in; dùng report succeeded, kiểm tiếng Việt và Sources; không phải API xuất PDF |

Reconciler chạy theo maintenance worker mỗi 300s. Nó xét queued cũ hơn 5 phút, running cũ hơn 700s,
chỉ enqueue lại khi không còn execution RQ sống và còn ngân sách attempts (mặc định 3 lượt gồm 2 retry).
Không hứa mọi restart hồi phục ngay. Sau kiểm tra worker/Redis, có thể yêu cầu reconcile theo cùng quy tắc:

```powershell
docker compose exec -T worker-research rq info --url redis://redis:6379/0
docker compose exec -T worker-research python -c "from workers.reconciler import reconcile; print(reconcile(['ingestion', 'research']))"
docker compose logs --since=15m api worker-ingestion worker-research
```

Không sửa status SQL, flush Redis hoặc enqueue job mới theo phỏng đoán. Nếu vẫn kẹt, lưu job/document ID,
request_id, timestamps, attempts, status, log đã loại secret và SHA để backend owner điều tra.

## 7. Nghiệm thu clone mới ≤15 phút

**Chưa nghiệm thu:** máy soạn tài liệu không có Docker; người soạn không thay người ngoài nhóm.
Trước merge, người ngoài nhóm clone ref `ERA-84` đã push để kiểm đúng README mới; sau merge dùng main/final SHA.
Ghi ref/SHA thực tế, không dùng bản main cũ để nghiệm thu README chỉ có trong PR. Bắt đầu đồng hồ trước clone, kết thúc sau
stack healthy và luồng web upload → report → citation thành công. Ghi cả thời gian tải image/model lạnh,
phần cứng/RAM, OS/Docker versions, mạng, SHA, provider/model, pass/fail và mọi hỗ trợ đã cần.

PowerShell: dùng `Start-Transcript` với file nằm ngoài repo, `$timer = [Diagnostics.Stopwatch]::StartNew()`
trước clone; sau luồng web gọi `$timer.Stop(); $timer.Elapsed.TotalMinutes; Stop-Transcript`.
Đính kèm transcript đã loại secret, `docker compose ps`, ảnh web/citation và kết luận ≤15 phút vào PR ERA-84.
Nếu vượt 15 phút, ghi Fail và nguyên nhân, không bỏ thời gian download khỏi kết quả để làm đẹp số.
Chạy warm-cache có thể ghi thêm nhưng phải tách khỏi cold-clone acceptance.

Tiến độ 13/12: hardening/rate limit #226/#227 đã merge. Auth mặc định 10 request/phút/IP;
nhóm upload/create research/retry dùng chung 60 request/phút/user. Khi 429 `rate_limited`, xem
`Retry-After`; không nhầm với 429 quota LLM. Tracing/metrics #219/#221/#228 và reranker #223/#224
chưa merge; đối chiếu cấu hình/OpenAPI theo đúng bản đang chạy.

Xem [Test Plan](TEST_PLAN.md), [E2E](../e2e/README.md) và [licenses](../README.md#licenses).

## 8. Kết quả vận hành / điều kiện approve PR #230

Đã thực thi kiểm chứng thực tế Mục 2–5 trên stack Docker local (tất cả lệnh trả exit code `0`, không cần sửa lệnh):

- **Ngày chạy:** 13/12/2026 (16:02–16:07 GMT+7) · **Người chạy:** Nguyễn Hoàng Nhân (R3)
- **Ref / SHA:** nhánh `ERA-84` tại commit `34f035f` (baseline `main` `19ed09a`)
- **Môi trường:** Windows 11 (`Microsoft Windows NT 10.0.26300.0`), PowerShell 5.1, Docker Client/Server `28.4.0`, Docker Compose `v2.39.2-desktop.1`
- **Mục 2 (Khởi động, health, migration, smoke):** khởi động 6/6 service (`api`, `frontend`, `postgres`, `redis`, `worker-ingestion`, `worker-research`) với `--no-build --wait` trên image local sẵn có → cả 6 container `healthy`; `GET http://localhost:8000/health` trả `{"status":"ok","version":"0.1.0"}`; `alembic current` = `0003 (head)`; `scripts/smoke_stack.py --base-url http://api:8000` trả `SMOKE PASS: doc=83fdd360-f97c-4a56-9fe8-c01998be27b7 job=9a7114b7-f498-48e7-9c70-8af6005629e5 citations=1 steps=5`.
- **Mục 3 (Alembic migration):** `alembic current` và `alembic heads` đều là `0003 (head)`; dừng writers → `alembic upgrade head` (exit `0`) → khởi động lại 6/6 service `healthy`.
- **Mục 4 (Backup PostgreSQL & uploads):** tạo `era.dump` (`SHA-256: 127C4FA3...2969744`, `pg_restore --list` gồm `52` mục) và `uploads.tar.gz` (`SHA-256: 388665FA...F83647`) thành công.
- **Mục 5 (Restore rehearsal vào `era_restore_check` — không ghi đè DB `era`):** `createdb era_restore_check` → `pg_restore --exit-on-error` (exit `0`) → `alembic_version = 0003` → `Compare-Object` trả `0` khác biệt (`RESTORE CHECK: row counts match the recorded backup.`); đã dọn DB tạm `era_restore_check`, `/tmp/*.dump` và thư mục `backups/` local sau kiểm chứng.

| Bảng | Source (`era`) | Restored (`era_restore_check`) | Kết quả |
|---|---:|---:|---|
| `users` | `6` | `6` | Khớp |
| `collections` | `7` | `7` | Khớp |
| `documents` | `86` | `86` | Khớp |
| `chunks` | `25,502` | `25,502` | Khớp |
| `research_jobs` | `155` | `155` | Khớp |

# Milestone 3: File Upload API

## 1. What we built (in simple words)

Users can now send a log file to LogLens over HTTP. The server saves it safely on disk, measures it, records it in the database, and answers with a small JSON description. It can also list uploads and fetch one by id. Nothing reads the *contents* of the file yet. That is M4.

## 2. The API

| Method and path | What it does | Success |
|---|---|---|
| `POST /api/v1/uploads` | Upload a file (form fields: `file`, optional `source_timezone`, default `UTC`) | `201` new upload, or `200` if the same file and timezone were uploaded before |
| `GET /api/v1/uploads/{id}` | One upload record | `200` |
| `GET /api/v1/uploads` | Uploads, newest first (`limit` 1-200, `offset`) | `200` |

Response fields: `id`, `filename`, `size_bytes`, `sha256`, `format` (empty until M4), `source_timezone`, `status` (`stored`), `created_at`. The server's file path is **not** returned.

Errors use the same uniform JSON format as everything else (`{"error": {"code", "message", "details", "request_id"}}`):

| Code | HTTP status | When |
|---|---|---|
| `FILE_TOO_LARGE` | 413 | The file is over the limit (default 100 MB, setting `LOGLENS_MAX_UPLOAD_SIZE_MB`, 1-2048) |
| `EMPTY_FILE` | 422 | The file has no content |
| `INVALID_TIMEZONE` | 422 | `source_timezone` is not a real timezone name |
| `UPLOAD_NOT_FOUND` | 404 | No upload with that id |
| `VALIDATION_ERROR` | 422 | A required field is missing or a parameter is out of range |

## 3. How an upload flows

1. **Early size check (middleware).** If the request's `Content-Length` header is clearly over the limit, answer `413` right away without reading the body.
2. **Timezone check.** A bad `source_timezone` is rejected before anything is written.
3. **Safe save (storage service).** The file is copied in 1 MB chunks into `data/uploads/` under a random name. While copying, we count bytes (stop at the limit) and compute the SHA-256. On any failure the partial file is deleted.
4. **Duplicate check.** If an upload with the same SHA-256 and the same timezone already exists, the new copy is deleted and the existing record is returned with `200`.
5. **Database row.** A new `uploads` row is saved. If saving fails, the file is deleted so nothing is orphaned.

## 4. Technologies and why

| Technology | Why |
|---|---|
| **FastAPI routers and `Depends`** | Endpoints are grouped by topic, and shared things (database session, settings) are *asked for* instead of created inside each endpoint. Tests can swap them. |
| **python-multipart** | Needed by FastAPI to read file uploads (multipart forms). |
| **tzdata** | Windows has no timezone database. Python's `zoneinfo` needs this package to know `Asia/Kolkata`. We need it again for parsing in M4. |
| **Pydantic response model** | Decides exactly which fields leave the API. This is how `stored_path` stays private. |
| **`hashlib` (SHA-256)** | A fingerprint of the file's bytes, computed during the same pass that saves it. |

New dependencies: `python-multipart`, `tzdata`.

## 5. Key design decisions and the reason for each

- **Never trust the client's filename.** `../../x` or `C:\Windows\x` could write outside our folder (path traversal). Files are stored under a random name. The cleaned original name is kept only as a label in the database.
- **Stream in chunks.** A file can be up to 2 GB and the machine has 8 GB RAM. We never hold the whole file in memory.
- **Two layers for the size limit.** The early check uses `Content-Length`. It is cheap but the header can be missing or wrong. The byte count while saving is the final guard. Each covers the other's gap.
- **A storage service with no web code in it.** It takes a file-like object and returns a result, so it is tested without a server, and the background worker can reuse it. The web layer only translates its errors into HTTP errors.
- **Check the cheap things first, undo on failure.** Timezone, then save, then database. If any step fails, the earlier steps' files are removed. A failed request leaves nothing behind.
- **Idempotent uploads.** Retrying or double-clicking does not create two copies and does not later parse everything twice. "Same" means same bytes **and** same timezone, because the same file with another timezone is parsed differently.
- **`relative_path` in the database.** If the project folder moves, records still work.
- **Plain `def` endpoints, not `async def`.** They do blocking file and database work, so FastAPI runs them in a worker thread and the server stays responsive.
- **The content type and extension are not trusted.** The file format will be detected from the content in M4.
- **Middleware order matters.** The size-check middleware is added *above* the request-ID one, so the request-ID wraps it and early rejections still carry a `request_id`. A test proves this.

## 6. Files added or changed in M3

- `backend/app/services/storage.py` (safe saving, filename cleaning, errors)
- `backend/app/api/deps.py` (database session dependency)
- `backend/app/api/uploads.py` (the three endpoints, upload-specific errors, response model)
- `backend/app/api/size_limit.py` (early size check middleware)
- `backend/app/main.py` (router and middleware added)
- `backend/pyproject.toml` (two new dependencies)
- Tests: `test_storage.py` (15), `test_uploads_api.py` (14)

Test count growth: 47 -> 62 (storage) -> 73 (endpoints) -> 76 (hardening).

## 7. Problems we faced and how we solved them

| Problem | Cause | Fix |
|---|---|---|
| `NameError: name 'app' is not defined` in `main.py` | Instructions assumed the variable inside `create_app()` was named `app`, and it had a different name | Use the same variable name as the neighbouring `include_router` and `add_middleware` lines |
| Ruff `I001` import order in `main.py` | A new import was added at the end of the import block | `ruff check --fix .` |
| `No module named 'fastapi'` and `ruff` not recognized, with `(.venv)` showing | VS Code had activated a stray `.venv` in the parent folder, not the project's `backend\.venv` | Activate `backend\.venv`, open the repo folder (not its parent) in VS Code, and delete the stray environment |
| `test_oversized_request...` failed with no `x-request-id` header | The size middleware was added *below* the request-ID middleware, so it ran outside it | Swap the two lines. The test exists to catch exactly this. |
| Swagger shows `200` as "Undocumented" | `200` is set at runtime for duplicates, and only `201` is declared on the endpoint | Cosmetic, left as is. It can be documented with `responses=` later. |
| An old test that uploaded identical content three times broke | Duplicate detection (correctly) treated them as one upload | The test now uploads different content per file |

## 8. Limitations (honest)

- **A client that sends no `Content-Length`** (chunked transfer) skips the early check. It is still stopped by the byte count, but only after the server has received the data into a temporary file.
- **Two identical uploads at the same instant** could both be stored. It is harmless (disk space only), and a unique index would fix it if it ever matters.
- **There is no index on `uploads.sha256`.** The duplicate lookup scans the table. It is fine at our size, and an index with a migration comes if measurements show a need.
- **No authentication.** Anyone who can reach the server can upload. That is acceptable for a local tool and must be stated clearly in the README.
- **`format` stays empty** until M4 detects it from the content.
- **The 64 KB overhead allowance** in the early check means a request up to 64 KB over the limit passes the early check and is then caught by the byte count.

## 9. How to verify M3 yourself

```powershell
cd backend
pytest -v
ruff check .
uvicorn app.main:app --reload
```

Expected: `76 passed`, `All checks passed!`. Then open `http://127.0.0.1:8000/docs` and upload the same file twice: `201`, then `200` with the same `id`.

## 10. Interview notes

**30-second explanation**
"I built the upload API for a log-analysis platform. It streams files to disk in chunks under random names, enforces a size limit in two layers, computes a SHA-256 while saving, and is idempotent, so re-uploading the same file returns the existing record. All of it is covered by automated tests."

**Questions you should be ready for**

1. **How do you prevent path traversal?**
   The client's filename is never used as a path. The file is stored under a random name inside our uploads folder, and the cleaned original name is only a database label. A test uploads `../../evil.log` and checks that the file stayed inside the folder.

2. **How do you handle large files?**
   We read and write 1 MB at a time, so memory use does not depend on file size. The limit is configurable up to 2 GB.

3. **Why two size checks?**
   The `Content-Length` header lets us reject early without reading the body, but it can be missing or false. Counting bytes while saving is the real guard. Defense in depth: each layer covers the other's gap.

4. **What does idempotent mean here, and why does it matter?**
   Doing the operation twice has the same result as once. Without it, a retry or double click would store two copies and later produce duplicate analysis. We identify "the same" by SHA-256 plus timezone.

5. **Why is the timezone part of the duplicate key?**
   Timestamps without a timezone are interpreted using `source_timezone`. The same bytes with a different timezone produce different events, so they are different uploads.

6. **Why a separate storage service?**
   The saving logic does not depend on the web framework, so it is tested without a server and reused by the background worker. The endpoint only converts its errors into HTTP errors.

7. **What is dependency injection, and how did you use it?**
   An endpoint declares what it needs (a database session, settings) and FastAPI supplies it. In tests we replace those with a temporary database and temporary folder, so tests never touch real data.

8. **Why does middleware order matter? Did you hit this?**
   In Starlette the middleware added last runs first. Our early size rejection must be inside the request-ID middleware so it still carries a request id. I wrote a test for it, and it failed when I put the lines in the wrong order, which is how I found the mistake.

9. **What are the weaknesses?**
   No authentication, chunked uploads skip the early check, and the duplicate lookup has no index. I know about each, documented them, and know what the fix would be.

## 11. What comes next (M4)

Parsing and normalizing: detect the file format (JSONL, JSON array, CSV, plain text) from the content, turn each line into a normalized `log_entries` row (UTC timestamp, level, service, message), redact secrets before saving, and store lines we cannot parse in `parse_errors`. We start with format detection.
# Security, privacy, governance và vận hành

**Phiên bản:** Master Design Package 3.0 / draft 1 · **Ngày:** 27/11/2026 · **Trạng thái:** đặc tả greenfield đề xuất, chưa triển khai.

**Căn cứ:** V3 §18; S3 §11.4; S4 A37–A39,A45–A46,A65–A66,A88–A89. ID S1–S5 và V3 xem `SOURCE_REGISTER.md` (trong docs).

## 18. Security, dữ liệu, license và hạ tầng

### 18.1 Threat model

| Threat | Control |
|---|---|
| Prompt injection trong PDF/Word/URL/query | Nội dung là dữ liệu, whitelist tool schema, no tool policy from docs, query guard |
| Malicious PDF/archive/macro/XXE | MIME thật, page/file/expansion/entry limits, safe parsers, isolated workers, no macros/external links |
| SSRF/redirect/DNS rebinding | HTTP(S), resolve+connect bound IP, chặn reserved/private/metadata IPv4/6, kiểm redirect, time/body caps, no auth forwarding |
| Cross-tenant evidence/cache/crop | Composite tenant keys + ACL trên mọi read/write, tombstone purge, tests IDOR |
| Data exfiltration qua model/telemetry | Network deny worker, permit-only adapters, no raw logs, canary network capture |
| Model/dependency supply-chain | Pin hashes + SBOM + license review + trusted source, no arbitrary remote model code, offline runtime artifacts |
| Resource exhaustion | Quotas, bounded DPI/pixels, queue/concurrency, per-worker timeout/kill, cancellation |
| Tamper số liệu và review | Append-only revisions, expected_revision, audit, verify output hash, backups |
| Spreadsheet injection | Text escaping, controlled formulas, preserve canonical numeric strings |
| Policy bypass | Registry gate, startup validation, permission ctx server, architecture AST/import tests |

### 18.2 Data governance

Hồ sơ D-DATA-USE-20261106 cho phép xét scope nghiên cứu/thử nghiệm/huấn luyện nội bộ phi thương mại trên tập hash đã review; không mặc định là quyền thương mại, phân phối, public classification, API ngoài hoặc nguồn mới. Báo cáo này ghi nhận quyết định cũ, không phải ý kiến pháp lý cập nhật. Khi thay nguồn, mục đích hoặc thương mại, phải đánh giá lại quyền và điều khoản bằng nguồn chính thống/chuyên gia. Không gửi PDF/crop/dataset ngoài; không private training mặc định. Dataset card ghi source, acquisition date, hash, rights scope, access restrictions, permitted uses, approval refs, retention và deletion rights. A89 thời hạn lưu pháp định còn chưa xác minh; không đồng nhất với 30 ngày private operational artifacts A46.

Phân biệt code license, model weights, training dataset, third-party runtime/dependency, export/distribution terms. Duyệt từng pinned artifact, không coi toàn stack permissive vì repo code MIT/Apache. Giữ NOTICE/SBOM, build lock và vulnerability review. PyMuPDF bị loại mặc định theo S4 A65–A66, chỉ thay khi review license/ADR. MinerU/Surya/local VLM optional vì cần kiểm terms/model license và footprint. Không tự cài global, hook, plugin, không thay Git global config/quyền hệ thống; virtualenv/container repo-local.

### 18.3 Stack và profiles

| Thành phần | Baseline |
|---|---|
| Python / validation | Python 3.11+ theo nguồn, Pydantic v2, Protocol/ABC, extra=forbid; pin sau compatibility smoke test |
| API/CLI | FastAPI + CLI, OpenAPI schema, structured errors |
| Storage | PostgreSQL + pgvector; local BM25; local blob dev, object store port về sau |
| Queue | Memory dev/test; Redis + DB checkpoint/outbox khi production/concurrent |
| Native/vision | PDFium/Pillow, pdfplumber, optional OpenCV, PaddleOCR/Tesseract adapters |
| Office | openpyxl/python-docx, cached formulas provenance, no execution |
| Analytics | Decimal/integer, safe DSL, no LLM arithmetic |
| Agent | Local state machine + typed registry, no heavy framework bắt buộc |
| Observability | Structured logs/traces, local metrics, no raw report/prompt in logs |
| Eval/CI | pytest unit/property/contract/integration/security, pinned manifests, resource profiles |

Không thêm OpenSearch/Qdrant/Celery mặc định (A37). Linux/Windows support cần chạy thật; không báo Linux verified từ fixtures Windows. Production profile phải có TLS, encryption at rest, scanner nếu policy yêu cầu, secret management, backups/restore test, data retention/purge, readiness checks, atomic quotas và isolation. Nếu thiếu → not ready, không gắn production label. A38 baseline file 50MiB/300 trang, URL 20MiB/3 redirects/15s, archive expansion ratio100/200MiB là giới hạn cũ đã duyệt cơ sở; rà soát khi gặp nguồn thật, không silently truncate. OCR memory/pixel/timeout caps xác định theo máy dev. Source data, crops, embeddings, caches, traces, exports và backups có ACL/retention/purge plan; audit metadata cần lưu theo policy hợp lệ.

---

## S. Chính sách áp dụng theo tầng và quyền

Tier không phải mode. `public`, `private`, `strict_private` phân loại nguồn; `strict`, `useful` điều khiển hiển thị và eligibility; hardware profile không được nới hai chính sách này. Mặc định private nếu chưa có bằng chứng public. Effective tier là nghiêm nhất giữa request và mọi nguồn/derivative. Policy hierarchy system → tenant → principal/key → request: cấp con chỉ thu hẹp; policy snapshot pin immutable/hash mỗi job/run. `ExecutionContext` chỉ từ auth, không nhận tenant hoặc ACL do model gợi ý. Permissions minh họa: document:read/write/recover, statement:read, review:read/resolve, agent:run/read, export:create, admin:config. Mapping cụ thể review ở M0, deny default.

| Operation | Control |
|---|---|
| Upload / URL | rights review metadata, limits, MIME, quarantine, SSRF safety before fetch |
| OCR | worker no outbound, no secrets, source ACL, artifact license/hash |
| Source crop / review | same tenant/tier, role permission, expected revision, audit |
| LLM external | only intent/compose typed whitelist, permit; strict_private forbidden |
| Export | verified receipt tied to output and authorization; official strict |
| Delete / tier change | admin or scoped right, reason, derivative/cache/index invalidation, audit |
| Telemetry | local sanitized refs/counters only; no document/answer/raw query |

### S.1 Biên tài nguyên kế thừa, cần xác minh M0/M6

A38 đề xuất 50 MiB/file, 300 pages, URL body 20 MiB, 3 redirects, 15s fetch, archive expansion ratio100 và 200 MiB; A64 10.000 archive entries, raster max100M pixels, 90s helper call (không phải job deadline). Chỉ là giới hạn an toàn khởi điểm, không đảm bảo performance. Reject typed issue nếu vượt; không truncate, không tăng trần ngầm. No execution macros/formulas, external links, XXE; scanner unavailable ghi rõ và production policy required → fail readiness. PDF encryption/corruption không tự bypass. Windows/Linux native parser/license verified before choose.

### S.2 Quyền dữ liệu và model artifacts

Scope dự án nội bộ phi thương mại theo quyết định nguồn. Hồ sơ review từng hash cũ không có trong repo mới và không tự cấp quyền cho file mới. Mỗi acquisition phải lưu origin/date/hash, permitted use, restrictions, evidence/approval, tier và retention. Không thu thập tự động ngoài danh sách/authorization. Không phân phối PDF/crop/dataset hoặc mở API công khai theo quyền nghiên cứu. Thương mại hóa cần review độc lập mới. Không đưa private reports vào training mặc định; opt-in, legal review, isolation, deletion plan nếu sau này mở. A89 thời hạn hồ sơ pháp lý chưa xác minh, không suy từ retention vận hành private 30 ngày A46. 30 ngày là cơ sở config cho derivative vận hành, không provider bound và không luật.

Model manifest tối thiểu: source URL, version/commit, artifact SHA256, code license, weights license, third-party components, purpose restrictions, SBOM reference, review status/date, backend/device, lineage_group; unknown license/hash → disabled. Không tải artifact ngầm lúc runtime. Offline inference worker sandbox/no arbitrary remote model code. Dev model bundles không đặt trong Git. Keys runtime/dev tách, env/secret manager, no `.env` commit; egress permit và network deny (không chỉ Python guard).

### S.3 Checklist production (M9)

Threat model reviewed; file scanner policy; TLS and encryption at rest verified, ACL and tenant composite FKs, dependency lock+SBOM/license/vulnerability check, worker limits and network capture canaries, durable jobs/outbox/replay, restore test, deletion/tombstone and backup expiry runbook, incident response/key revoke, no raw logs, verified receipts every sink. Any critical bypass/incorrect silent numeric output in mandatory suite blocks release. Development localhost/memory store không được gọi production. Chưa có môi trường, dữ liệu, keys hoặc legal review mới trong package.

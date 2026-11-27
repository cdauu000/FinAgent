# Security, privacy, governance và vận hành

**Phiên bản:** Master Design Package 3.0 / standalone draft · **Ngày:** 27/11/2026 · **Trạng thái:** đặc tả khởi tạo đề xuất, chưa triển khai.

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

Mỗi tài liệu và model artifact phải được review quyền sử dụng trước acquisition, training, benchmark hoặc phân phối. Không mặc định nguồn công khai cho phép mọi mục đích. Dataset card ghi origin, hash, quyền, hạn chế, approval, tier, retention và deletion rights. Private training mặc định tắt; không gửi PDF/crop/dataset ra API ngoài. Thời hạn lưu pháp lý cần xác minh riêng.

Phân biệt code license, model weights, training dataset, third-party runtime/dependency, export/distribution terms. Duyệt từng pinned artifact, không coi toàn stack permissive vì repo code MIT/Apache. Giữ NOTICE/SBOM, build lock và vulnerability review. PDFium/pdfplumber là ứng viên mặc định; parser khác chỉ được chọn sau license review và phép đo. MinerU/Surya/local VLM optional vì cần kiểm terms/model license và footprint. Không tự cài global, hook, plugin, không thay Git global config/quyền hệ thống; virtualenv/container repo-local.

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

Không thêm OpenSearch/Qdrant/Celery mặc định. Linux/Windows support cần chạy thật; không báo Linux verified từ fixtures Windows. Production profile phải có TLS, encryption at rest, scanner nếu policy yêu cầu, secret management, backups/restore test, data retention/purge, readiness checks, atomic quotas và isolation. Nếu thiếu → not ready, không gắn production label. Giới hạn đề xuất: file 50MiB/300 trang, URL 20MiB/3 redirects/15s, archive expansion ratio100/200MiB là giới hạn ứng viên; rà soát khi gặp nguồn thật, không silently truncate. OCR memory/pixel/timeout caps xác định theo máy dev. Source data, crops, embeddings, caches, traces, exports và backups có ACL/retention/purge plan; audit metadata cần lưu theo policy hợp lệ.

---

## S. Chính sách áp dụng theo tầng và quyền

Tier không phải mode. `public`, `private`, `strict_private` phân loại nguồn; `strict`, `useful` điều khiển coverage/caveat; không mở C/D thành financial claims; hardware profile không được nới hai chính sách này. Mặc định private nếu chưa có bằng chứng public. Effective tier là nghiêm nhất giữa request và mọi nguồn/derivative. Policy hierarchy system → tenant → principal/key → request: cấp con chỉ thu hẹp; policy snapshot pin immutable/hash mỗi job/run. `ExecutionContext` chỉ từ auth, không nhận tenant hoặc ACL do model gợi ý. Permissions minh họa: document:read/write/recover, statement:read, review:read/resolve, agent:run/read, export:create, admin:config. Mapping cụ thể review ở M0, deny default.

| Operation | Control |
|---|---|
| Upload / URL | rights review metadata, limits, MIME, quarantine, SSRF safety before fetch |
| OCR | worker no outbound, no secrets, source ACL, artifact license/hash |
| Source crop / review | same tenant/tier, role permission, expected revision, audit |
| LLM external | only intent/compose typed whitelist, permit; strict_private forbidden |
| Export | verified receipt tied to output and authorization; official strict |
| Delete / tier change | admin or scoped right, reason, derivative/cache/index invalidation, audit |
| Telemetry | local sanitized refs/counters only; no document/answer/raw query |

### S.1 Biên tài nguyên đề xuất, cần xác minh M0/M6

Đề xuất 50 MiB/file, 300 pages, URL body 20 MiB, 3 redirects, 15s fetch, archive expansion ratio100 và 200 MiB; giới hạn 10.000 archive entries, raster max100M pixels, 90s helper call (không phải job deadline). Chỉ là giới hạn an toàn khởi điểm, không đảm bảo performance. Reject typed issue nếu vượt; không truncate, không tăng trần ngầm. No execution macros/formulas, external links, XXE; scanner unavailable ghi rõ và production policy required → fail readiness. PDF encryption/corruption không tự bypass. Windows/Linux native parser/license verified before choose.

### S.2 Quyền dữ liệu và model artifacts

Giai đoạn phát triển mặc định nội bộ; quyền thương mại/phân phối chưa được xác nhận. Mỗi acquisition lưu origin/date/hash, permitted use, restrictions, evidence/approval, tier và retention. Không tự thu thập ngoài phạm vi được phép. Không phân phối PDF/crop/dataset nếu thiếu quyền; thương mại hóa cần review. Private training mặc định tắt. Retention 30 ngày cho operational artifacts là đề xuất, không phải giới hạn provider hoặc pháp lý.

Model manifest tối thiểu: source URL, version/commit, artifact SHA256, code license, weights license, third-party components, purpose restrictions, SBOM reference, review status/date, backend/device, lineage_group; unknown license/hash → disabled. Không tải artifact ngầm lúc runtime. Offline inference worker sandbox/no arbitrary remote model code. Dev model bundles không đặt trong Git. Keys runtime/dev tách, env/secret manager, no `.env` commit; egress permit và network deny (không chỉ Python guard).

### S.3 Checklist production (M9)

Threat model reviewed; file scanner policy; TLS and encryption at rest verified, ACL and tenant composite FKs, dependency lock+SBOM/license/vulnerability check, worker limits and network capture canaries, durable jobs/outbox/replay, restore test, deletion/tombstone and backup expiry runbook, incident response/key revoke, no raw logs, verified receipts every sink. Any critical bypass/incorrect silent numeric output in mandatory suite blocks release. Development localhost/memory store không được gọi production. Chưa có môi trường, dữ liệu, keys hoặc legal review mới trong package.

### S.4 Current authorization tách calculation policy

`PolicySnapshot` pin formula/template/rule/numeric/selection semantics để tái lập; **không pin quyền đã hết hiệu lực**. ExecutionContext lưu principal/tenant và authorization ref, không coi cached permissions là quyền vĩnh viễn. Server authorizer đánh giá current principal/key validity, tenant/resource permission, effective source/derivative tier, egress/retention restrictions và tombstone tại read/retrieval/cache-hit, tool execution, lease dispatch/resume, canonical commit, provider permit dispatch và final delivery/export/download/SSE replay. Check ở transaction/dispatch boundary phải chống revoke/delete race, không chỉ startup check.

Current policy chỉ có thể thu hẹp quyền. Nếu calculation policy cũ trái safety policy hiện hành, refuse delivery hoặc chạy run mới với approved policy mới; không silently thay semantics manifest cũ, không dùng stale receipt để vượt deny. Receipt chứng minh artifact từng verify, không tự cấp access hiện tại. Direct analytics/CLI/UI/export đi cùng claims→Gate→renderer→Verifier và current authorization, nguồn chính AGENT A.4. C chỉ source viewer/review theo quyền, C/D không official financial claims mọi mode; raw review endpoint có envelope/permission khác, không disguised financial endpoint.

### S.5 OS worker isolation requirements

Trước khi M1/M2 xử lý untrusted PDF/image/Office thật, profile theo OS phải chứng minh: restricted identity, least-privilege filesystem (source/model read-only, job-owned bounded temp, không global/user home), sanitized environment không secrets/tokens, no inherited handles nhạy cảm, **OS-enforced outbound deny**, child-process-tree CPU/memory/process/thread/disk/time limits, cancellable kill-tree và fenced IPC results. Python monkeypatch/AST/import test không chứng minh sandbox.

Windows candidate profile: restricted token/appropriate isolated identity + Job Object cho process tree/resource/kill + explicit filesystem ACL và network isolation control có phép. Job Object **không tự chặn network**. Linux profile tương đương khi được chọn: unprivileged identity, filesystem/network namespace hoặc sandbox tương đương, cgroup/rlimit, syscall restrictions theo compatibility. Không bắt buộc thêm container/framework mặc định, không tự sửa firewall/ACL hệ thống trong M0. Profile chưa enforce/canary được thì untrusted-input readiness=NOT_READY; vẫn có thể code/test pure DTO và synthetic offline cases.

Acceptance trên OS thực: network child/native socket canary denied, read/write ngoài job scope denied, secret/env/handle không leak, malformed/expansion/oversized source bounded, fork/child-tree limit và timeout/cancel kill, lease stale output denied. Resource cap cụ thể chọn sau inventory/measurement, không gọi design là đã enforce. Threat requirements M0.04 phải có trước dependency acquisition/freeze liên quan; runtime proof trước parser/OCR readiness M1/M2, harden M7/M9.

### S.6 Inert source content và Development Reference rights

Source PDF/text/HTML/XML/formula/citation là dữ liệu không tin cậy. Renderer escape text/control characters, cấm raw HTML/active Markdown, remote image/automatic link fetch, javascript/data/file URI execution và user-controlled citation targets. Citation là server-owned source ref với ACL, click mở authorized inert viewer; không biến URL trong báo cáo thành tool/network quyền mới. XLSX text injection defense giữ nguyên numeric strings/code semantics; actual controlled formulas chỉ exporter tạo từ verified calculations.

Reference trong proof/ theo DEVELOPMENT_PLAN P.3 và proposed manifest là dev/reference, không Gold, không independent holdout; giữ exact bytes/hash và derivatives kế thừa source protection. Không hard-code entity/page offset/bbox/value vào production. User cho local design/development reference không tự chứng minh third-party training/redistribution/publication rights; mỗi purpose cần evidence tương ứng trước dùng. External document/page/crop/value egress chưa được cấp. Artifacts khảo sát là lịch sử quan sát, không sửa để cập nhật quyền hoặc approval mới; future rights decision có record/version riêng.

Rights workflow M0.04 ghi purpose, owner/authority, origin/hash, code vs runtime vs weights vs data terms, allowed environments/retention/redistribution và decision evidence. Trước M0.02 install phải review package/license dùng thật; trước model acquisition M2, Office/provider M7 và release M9 có gate riêng. Không yêu cầu phê duyệt toàn bộ model/provider tương lai để bắt đầu pure foundation.

### S.7 M0 foundation trust/rights precheck (27/11/2026)

Owner đã giao M0.02–M0.04 và local minimal dependency install; không phê duyệt toàn ADR-0002 hoặc production profiles. Precheck này lập **trước cài package**. Phạm vi xử lý hiện tại là Python contracts + synthetic fixtures, không untrusted document parser/worker/API/financial admission.

| Boundary/class | Allowed M0 behavior | Restriction / later gate |
|---|---|---|
| Source PDF và survey artifacts | Chỉ reference requirements/scenarios, giữ hashes; derivatives kế thừa protection | Không parse/OCR/Gold/egress. Third-party redistribution/training rights vẫn UNVERIFIED |
| Synthetic fixture/oracle | Commit tiny authored data, input/expected/derivation/provenance + split rõ | Không source numbers; expected values độc lập (arithmetic/Fraction/hand-checked geometry), không auto Gold |
| Contracts/config input | Strict immutable DTOs, bounds, declarative JSON, no eval/import/download từ config | Runtime current-authorizer là Protocol; reference không tự chứng minh principal thật |
| Temp/cache/artifacts | Chỉ source code, synthetic test outputs và package artifacts không secrets trong repo | Không real report/cache/runtime store/secrets trong vùng sync |
| Secrets | Foundation không cần keys, không đọc env secrets | Future worker env allowlist; package fetch không nhận project content/token |
| Dependencies | Official PyPI HTTPS metadata/wheels, hashes/versions/licenses reviewed trước install; isolated repo-local venv | Không global install, no OCR/SDK/DB dependencies, no implicit downloads ở startup; preserve licenses/NOTICE trước redistribution |
| Execution/worker | Typed epoch/deadline/resource descriptors và validation pure | Không scheduler/OS enforcement; untrusted-document processing NOT_READY tới M1/M2 proof |

**OneDrive finding — VERIFIED path risk, sync behavior UNVERIFIED:** workspace nằm dưới OneDrive; .gitignore không ngăn OneDrive sync. Không thể suy encryption/exclusion/account sharing từ folder path. M0 chỉ dùng synthetic data; không thêm secrets/runtime storage. Đề xuất future storage root ngoài mọi sync roots, ví dụ dedicated local volume/directory do owner chọn, với explicit access/retention/encryption và inherited derivative protection. Không tạo/di chuyển root ngoài workspace hoặc thay OneDrive/OS settings trong assignment. Repo-local venv/test caches cũng có thể sync; owner có thể chọn workspace/storage location hoặc exclusion khi quyết định OS/storage policy. Không tuyên bố đang offline chỉ vì có .gitignore.

Rights workflow: inventory package origin/version/hash + license expression/license files và intended internal development use; retain attribution obligations, không chọn license cho FinAgent thay owner. Model weights/dictionaries/data/training/release rights là separate reviews trước M2/M8/M9, không suy từ package license. Thiếu rights/dependency compatibility → không install dependency đó; tiếp tục pure work không phụ thuộc. Foundation dev dependencies vẫn cần actual resolved transitive metadata review; M1/M2 compatibility chưa là verified chỉ từ Python version.

Minimum fixture metadata: ID/version, synthetic origin/rights, input và expected hashes, independent oracle method/derivation và known limits, intended test/capability, development/regression split, no Gold/no holdout, no false reviewer approval. Chi tiết protocol và tests tại EVALUATION_DESIGN; metadata không biến author thành independent financial reviewer.

### S.8 Foundation threat-to-test và isolation feasibility

M0 đã kiểm chứng pure code boundaries dưới đây, không đồng nghĩa bảo mật production hoặc đã xử lý untrusted documents. [Execution report](../artifacts/foundation/M0_FOUNDATION_IMPLEMENTATION_REPORT.md) giữ counts/exits và unresolved gates.

| Threat | Control thực / test evidence | Chưa implement/verify |
|---|---|---|
| M0-T1 input coercion/overflow/oversized metadata | Frozen strict DTOs, finite numeric/profile limits; test_numeric/test_edge_contracts | Financial definitions/admission và real document normalization M1/M3/M4 |
| M0-T2 forged context/stale grants | ExecutionContext không permissions pin; current-authorizer gọi mỗi lần, decision bound tenant/principal/resource/op; test_identity_execution | Authentication/key revoke/transactional ACL/tier/delete races ở store/API |
| M0-T3 stale attempt/deadline/resource descriptor | Exact source/item/epoch/lease binding và pure task preflight; test_ocr_registry/test_edge_contracts | Scheduler/current lease authority/atomic fencing/cancel-commit/OS hard caps |
| M0-T4 executable config/unsafe ancestry | Strict JSON byte cap/duplicates/extra fields/hash/refs/cycles, no eval/dynamic import/download; registry tests | Package/model authenticity, real model qualification/resource profile/rights proof |
| M0-T5 cache/weights/human vote inflation | Origin reading + root lineage relation, candidate-bound SupportSet, separate human/native paths | Actual OCR independent performance/common-mode analysis và admission policy |
| M0-T6 path/oracle/holdout misuse | check_fixtures bounds/relative paths/hashes/split/no fake approvals; test_fixture_protocol | Independent reviewer/oracle truth, rights of real sources và M8 cohort |
| M0-T7 implicit network/SDK/global package imports | AST/import DAG allowlist, isolated venv/no heavy runtime packages; child-process Python socket guards; test_architecture_security | **Không OS/native child network deny**, không worker confinement or exfiltration canary proof |
| M0-T8 OneDrive/storage exposure | Risk ghi nhận trước installs; M0 không thêm secrets/private runtime data, chỉ synthetic/cache/public packages | Không xác minh sync exclusions/sharing/encryption/ACL; .gitignore không ngăn sync |

Win11 build26200 có symbols CreateJobObjectW/SetInformationJobObject/AssignProcessToJobObject/TerminateJobObject/CreateRestrictedToken theo read-only probe; **không gọi các API để tạo worker hoặc thay cấu hình**. Feasibility: primitives tồn tại, nhưng restricted identity/FS ACL/temp scope/native child handle/env leakage, Job Object memory/CPU/tree kill và OS outbound deny chưa chứng minh. WMI/CIM bị access-denied không tự chứng minh hoặc bác bỏ sandbox capability. GPU/driver inventory không proof CUDA/OCR support.

**untrusted_document_processing=NOT_READY.** Trước M1 source thật, cần approved storage root ngoài sync boundaries (candidate D:\FinAgentRuntime nếu owner xác nhận không sync), job temp/derivative ACL/encryption/retention và actual Windows worker profile/network-denial/fault tests. Không tạo root ngoài workspace, di chuyển repo, sửa OneDrive/firewall/driver/OS trong M0. Không để gate này chặn pure contracts/synthetic tests đã chạy.

Foundation development package review ghi exact PyPI source/version/hash và installed license-file hashes trong artifacts/foundation/DEPENDENCY_LICENSE_INVENTORY.json; 14 third-party distributions + FinAgent local, isolated .venv. MIT/BSD/Apache/PSF metadata review chỉ phục vụ internal development theo assignment; chưa legal/commercial redistribution approval, chưa vulnerability audit. Project license vẫn do owner quyết định trước release. Future dependencies/models/data có review riêng; không suy từ license của code sang weights/training data.

### S.9 M1.00 preflight — controlled synthetic development

Owner đã cho M1 development/controlled synthetic testing sau M0 targeted checks; M0_ACCEPTANCE.json ghi evidence, không freeze schemas/model/financial policies. Runtime root là dependency/config do server cấp, không hard-code drive. D:\FinAgentRuntime hiện chưa tồn tại; chỉ khảo sát D: ownership/ACL, chưa có path authorization để tạo/use ngoài workspace. M1 dùng cache/m1-runtime hoặc test temp mới trong workspace **chỉ cho authored synthetic fixtures**, biết rõ nằm trong OneDrive. Không copy/parse reference PDF tới khi real-input gates đạt.

File/source/blob/quarantine/raster/native-text/job IPC/exports đều kế thừa tenant/current authorization, exact source identity và storage classification; .gitignore không sync protection. Secrets không cần trong M1 và không truyền child environment. Dependencies chỉ official PyPI reviewed exact packages cho CPU/native work; no OCR/model/provider runtime.

Worker triển khai per-process/job controls trong phạm vi Windows và kiểm bằng synthetic canaries. Mỗi control phải có implementation/evidence riêng; subprocess/Job Object/socket guard không full sandbox. Identity/filesystem/network controls thiếu → untrusted processing NOT_READY, không chặn native renderer/geometry/normalizer synthetic tests. Không firewall/driver/OneDrive/system-policy/global-ACL changes, không root ngoài workspace.

Controlled fixture eligibility phải có trusted server-side catalog + exact bytes hash; caller không tự bật trusted=true để xử lý arbitrary PDF. Auth/current permissions và attempt/source/result fences vẫn kiểm trước dispatch/publish/read. M1 không financial admission hoặc OCR output cho scan; chỉ typed NEEDS_OCR/capability handoff.

### S.10 M1 observed controls và real-input gate

[Windows worker](../src/finagent/windows_worker.py) tạo process suspended, đặt Job Object trước ResumeThread, không inherit handles; env allowlist + Python -I/-B, fresh workspace temp, bounded typed JSON IPC. Exact catalog hash và current authorization được kiểm tại ingest/read/process/publish/result read. JobStore single-coordinator expected revision + attempt fence; cancellation fence trước terminate; kết quả có committed hash, raster read kiểm derivative hash. Source handle Windows deny concurrent write/delete; final handle path kiểm lại trong authorized source root. Traversal/ADS/device/reparse paths bị reject; actual junction canary có test. Đây không filesystem sandbox cho native code bị compromise.

| Control | Evidence / phạm vi |
|---|---|
| Job process/memory limits | Set + query actual WinAPI limits; allocation-denial và child-launch-denial canaries PASS. Active process cap2 gồm venv launcher + interpreter; cumulative accounting có thể gồm denied creation, không là concurrent count |
| CPU | CPU rate hard-cap được set/query, chưa benchmark rate. JOB_TIME là periodic Windows backup, canary đã quan sát overshoot; supervisor kiểm OS cumulative user+kernel time mỗi10ms và TerminateJobObject khi vượt budget. Không gọi supervisor guard là OS hard CPU-time cap |
| Timeout/cancellation/tree cleanup | Actual worker startup, wall timeout/cancel/CPU-limit terminate + query active tree=0; handles đóng, input/request temp xóa; failed/cancelled attempts không publish |
| Restricted identity | Có CreateRestrictedToken/CreateProcessAsUser launch path; actual CreateRestrictedToken trả WinError87 trong môi trường này. Controlled catalog-only fallback dùng inherited identity; restricted identity NOT_PROVEN |
| Filesystem scope | **NOT_ENFORCED**. Canary đọc được authored file ngoài worker cwd; cwd/path checks không confinement. Không private/real input |
| Network deny | **NOT_ENFORCED/NOT_PROVEN**. Không firewall/AppContainer/WFP setup, không external canary call. Python import/socket guard không OS proof |
| Storage/rights/auth | Synthetic root dưới workspace/OneDrive, local current grants do trusted harness cấp; không authentication server/production tenant ACL. Unsynced root/ownership/encryption/retention/derivative ACL/real-source rights còn gate |

Một NativeWorker instance chỉ cấp một slot, busy trả typed error; local JobStore yêu cầu một coordinator/root, không cross-process transactional scheduler. Retry fingerprint giữ intent/source/policy/limits/budget riêng physical attempt/request/deadline; fresh attempt ID/epoch và max_attempts kiểm trước start, không reset budget qua retry. Dev caps (512MB maximum requested RAM, 60s maximum deadline window, CPU slot1, thread hint1, vram0) là bounded controlled profile, không production calibration. Temp quota là supervisor polling + parser output bounds, không OS disk quota; thread hints không OS thread cap. Atomic files không multi-file/power-loss transaction guarantee. Uncommitted attempts không được result reader trả như completed.

**untrusted_document_processing=NOT_READY; reference_pdf_processing=BLOCKED.** D:\FinAgentRuntime chưa được owner cấp path/rights để tạo/use, chưa sync/ACL qualification. Không di chuyển dữ liệu hoặc thay OneDrive/firewall/driver/system policy/global permissions. Owner cần chọn storage và authorize OS isolation implementation riêng trước real input; không bắt chờ các gate đó để review controlled M1. Xem [report](../artifacts/native/M1_IMPLEMENTATION_REPORT.md), [profile](../artifacts/native/RESOURCE_PROFILE.json) và [tests](../tests/test_native_worker.py).

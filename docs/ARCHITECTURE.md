# Kiến trúc hệ thống và hợp đồng backend

**Phiên bản:** Master Design Package 3.0 / standalone draft · **Ngày:** 27/11/2026 · **Trạng thái:** đặc tả khởi tạo đề xuất, chưa triển khai.

## A. Ranh giới greenfield và quyền sở hữu

Đây là đặc tả ranh giới module, luồng dữ liệu, phụ thuộc, API và job; chi tiết OCR, canonical, tài chính, Agent, Gateway, bảo mật, đánh giá do tài liệu chuyên trách sở hữu. Không tạo module rỗng để đạt hình thức. API `/v1` là hợp đồng mục tiêu của sản phẩm mới, chưa triển khai. Python package duy nhất nằm dưới `src/finagent/`; cấu hình khai báo dưới `config/`, benchmark harness dưới `eval/`, model manifests dưới `models/` (không commit weights). Chỉ tạo thư mục ở milestone có việc thực tế.

```mermaid
flowchart TD
  API[API / CLI] --> AUTH[Auth + PolicyResolver]
  AUTH --> ING[Ingestion & Jobs]
  ING --> OCR[Document Router + OCR Orchestrator]
  OCR --> SEM[Statements / Template Registry]
  SEM --> VAL[Validator / CandidateRepair]
  VAL --> REV[Review Service]
  REV --> VAL
  VAL --> STORE[Canonical Repository / Outbox]
  STORE --> IDX[Local Index / Retrieval]
  STORE --> K[Analytics Kernel]
  AUTH --> AG[Single Agent]
  AG --> K
  AG --> IDX
  AG --> REC[Recovery Port / Jobs]
  REC --> OCR
  AG --> GATE[Evidence Gate]
  GATE --> COMP[Typed Composer]
  COMP --> OV[OutputValidator]
  OV --> REN[Local Renderer]
  REN --> VER[Final Verifier]
  VER --> OUT[Verified Result / Export]
  AG --> GW[External Gateway intent only]
  COMP --> GW
  GW --> EG[Egress Guard]
  EG --> P[Eligible Provider]
```

OCR và Agent không import nhau: Recovery Port do job coordinator hiện thực. Agent không truy cập model lifecycle hoặc DB write. Mọi event và sink kiểm tenant/policy. Chỉ `api/bootstrap` ghép adapter thực; domain dùng typed ports. Cạnh runtime không phải cạnh import. Kiểm DAG theo AST/import graph, cấm đường vòng tới SDK/mạng/DB writes.

### A.1 Phân lớp package và phụ thuộc

| Package | Được phụ thuộc | Không phụ thuộc |
|---|---|---|
| contracts | stdlib, Pydantic | services/infra |
| policy | contracts, registry loader ports | agent, analytics implementation |
| ingestion/jobs/router/extraction/ocr | contracts, policy, local model/blob/job ports | agent, ratio kernel, external LLM |
| statements/validation/review | contracts, registry, source evidence ports | external LLM; cross imports giữa review và validator |
| store | contracts, policy, persistence adapters | agent/composer |
| analytics | immutable snapshots/definitions, contracts | OCR, network, write store |
| retrieval | index/evidence ports, ACL | provider API, raw data as facts |
| agent | tool/evidence/recovery ports, policy | direct DB/SDK, raw OCR adapter |
| llm_gateway | typed whitelist, quota/permit ports | AnswerSet, canonical store, tools, dev teacher |
| api | services và adapters qua bootstrap | bypass validation/verification |

### A.2 Quy tắc lỗi và thời gian

`DomainError` có code, localized message key, retryable, missing requirements, correlation ID; không raw traceback hay secret. Thiếu dữ liệu là typed result (không HTTP500). Mọi lệnh mutation dùng expected revision/idempotency; replay không tạo fact trùng. Mọi deadline đơn điệu và budget truyền qua child calls; giới hạn child không vượt parent. Đường job lâu độc lập deadline tương tác, chỉ trả trạng thái/receipt trước khi đủ evidence.


---

## 4. Kiến trúc tổng thể

### 4.1 Kiến trúc logic

```mermaid
flowchart TD
    U[API CLI và UI tương lai] --> SEC[Auth Policy Resolver]
    SEC --> ING[Ingestion Gateway Job Coordinator]
    ING --> INS[Document Inspector và Page Router]
    INS --> N[Native PDF Office Text]
    INS --> O[Adaptive OCR Orchestrator]
    O --> WK[Local OCR Worker Pool]
    WK --> O
    N --> F[Observations và Layout Table Fusion]
    O --> F
    F --> M[Statement Understanding S6 S7]
    M --> V[Validator Reconciliation S8]
    V --> R[Bounded Recovery S9]
    R --> O
    R --> V
    V --> H[Review Service S10]
    H --> V
    V --> A[Canonical Admission]
    A --> C[Canonical Store Snapshots]
    F --> IDX[Local Document Index]
    A --> IDX
    C --> K[Analytics Kernel]
    IDX --> E[Hybrid Retrieval]
    SEC --> AG[Single Agent Core]
    AG --> T[Tool Registry]
    T --> K
    T --> E
    T --> RC[Recovery Controller]
    RC --> O
    AG --> G[Evidence Gate]
    G --> AS[Local AnswerSet]
    AS --> COMP[Template hoặc Value-blind Composer]
    COMP --> OV[OutputValidator]
    OV --> LR[Local Renderer]
    LR --> VER[Final Verifier]
    VER --> OUT[Verified Result Export]
    AG -. intent .-> GW[External LLM Gateway]
    COMP -. value blind .-> GW
    GW --> EG[EgressGuard]
    EG --> P[Allowed Providers]
```

Hai control plane tách biệt: **Agent Orchestrator** chọn mục tiêu nghiệp vụ/tool và quản lý evidence; **OCR Orchestrator** chọn engine, crop, preprocessing và tài nguyên. Agent không tải trực tiếp model, không gọi subprocess tùy ý. Job Coordinator là bên điều phối vòng validation/review/re-OCR và publish; tránh vòng import. Các đường đọc mới trả observations, không chọc thẳng vào canonical store.

### 4.2 Phân lớp và ranh giới

| Lớp | Module | Trách nhiệm |
|---|---|---|
| L0 | policy, security, contracts | ExecutionContext, PolicySnapshot, ACL, schema, EgressGuard, enums |
| L1 | ingestion, jobs, media | Nhận file, hash, kiểm tra an toàn, render, job/checkpoint |
| L2 | router, extraction, ocr | Page/cell routing, native extraction, OCR adapters, table structure, provenance |
| L3 | statements, validation, review | Period/scope/unit, template mapping, rules, candidate repair, human review |
| L4 | store, evidence, retrieval | Immutable facts/revisions, snapshot, local blobs, BM25/vector |
| L5 | analytics | Pure Decimal ratios, Piotroski, trends, assessment |
| L6 | agent, tools, evidence_gate | Goal, plan, tool loop, recovery, Gate, AnswerSet, verify |
| L7 | llm_gateway, local_models | External intent/compose duy nhất; local inference riêng |
| L8 | api, cli, export | Entrypoints, verified output, authorized user actions |
| X | observability, eval, corpus, config | Trace, benchmark, policy registry, offline diagnostics |

**Import direction:** contracts/domain ports → domain services → adapters → bootstrap/composition root theo quan hệ phụ thuộc (services import contracts, adapters implement ports). Analytics không import OCR, provider, HTTP hoặc store implementation. Gateway không import AnswerSet/store/tools/teacher; local OCR và LLM cục bộ không qua external Gateway. Không package orchestration framework đa-agent trong core. Mọi registry từ disk/DB phải đi qua validation gate `registry.bundle` hoặc cổng versioned tương đương có ADR.

### 4.3 Kiến trúc deployment

Ban đầu modular monolith + worker processes có IPC typed, không microservices phân tán. API/CLI và local services ở process ứng dụng; OCR workers biệt lập theo engine hoặc runtime dependencies; DB local dev và PostgreSQL authoritative khi persistence thật; Redis optional ở dev, cần coordination atomic khi đa worker. Local CPU worker ưu tiên, GPU worker khi có. Các artifacts cục bộ có tenant ACL, không đặt trong public static path. Model bundle cài chủ động tại build/setup, không tải ngầm ở runtime.

---

## B. Hợp đồng module (catalog đề xuất)

## 5. Hợp đồng từng module (DATA_MODEL, FINANCIAL_KERNEL_DESIGN, AGENT_CORE_DESIGN)

Các signatures là thiết kế logic; M0.03 chỉ wire subset M1/M2 ở DEVELOPMENT_PLAN P.4.2, future consumers giữ DRAFT theo milestone; `ctx` luôn bắt buộc, batch methods trả per-item outcome thay vì nuốt lỗi. Mỗi dòng cần suite `tests/contract/<module>` kiểm schema, invariant, timeout/error và tenant/tier propagation thích hợp.

| Module / Protocol | Interface chính → output schema | Điều kiện và phụ thuộc |
| --- | --- | --- |
| `ingestion / IngestionGateway` | `submit(FileInput\|UrlInput\|TextInput, ctx) -> IngestionReceipt(document_id,job_id,dedup_hit)` | Auth/limits/MIME/safe archive/URL trước enqueue; idempotency match-body, hash versioned |
| `router / DocumentRouter` | `route(DocumentRef,ctx) -> PagePlan[]` | Mỗi trang text/ocr/hybrid, quality reasons, orientation; không chọn một đường cho cả file |
| `extraction.pdf_text / NativeExtractor` | `extract(PageRef,ctx) -> PageExtraction` | Words+bbox+source offsets, tables candidates; numeric values vẫn phải qua normalization/validation |
| `ocr_layout / ImagePreprocessor` | `prepare(PageRef, RenderPolicy,ctx) -> PreparedPage` | Ảnh gốc/clean/transforms/DPI; CPU default, no outbound |
| `ocr_layout / LayoutEngine` | `detect(PreparedPage,ctx) -> LayoutResult(blocks,regions,table_candidates)` | Page kind, signature/mask evidence, geometry original-mappable |
| `ocr_layout / TableEngine` | `structure(LayoutResult,ctx) -> GridTable[]` | Header/role/merged cell/row anchors, continuation candidates |
| `ocr_layout / OcrEngine` | `read_cells(CellBatch,EngineOptions,ctx) -> CellReading[]` | Typed raw candidates with engine/version/confidence, CPU/GPU capabilities; ≥2 independent readings cho numeric OCR admitted, xem OCR_ARCHITECTURE.md |
| `extraction / NumberNormalizer` | `normalize(RawNumericCell,UnitContext,LocalePolicy) -> NormalizationResult` | Integer amount/explicit_zero/format errors; không LLM, không float, không đổi source cell |
| `office / OfficeExtractor` | `extract(DocumentRef,ctx) -> DocumentExtraction` | Excel sheets/merged/formula+cached value; Word nested tables/images; external links/macros không thực thi; embedded images đi OCR |
| `text_url / TextExtractor` | `extract(TextArtifact,ctx) -> TextDocument` | Sanitized local spans/table candidates/publish date; URL news context-only, official report URL phải phân loại document |
| `statements / StatementExtractor` | `build(DocumentExtraction,TemplateRegistry,ctx) -> DraftStatementBundle` | S6–S7 ghép trang/mapping/period-unit-scope; Unknown/Ambiguous không guess |
| `validation / Validator` | `validate(DraftStatementBundle,RuleSet,ctx) -> ValidatedBundle` | Mọi rule có kết quả, trust/completeness/issues/per-fact eligibility |
| `validation / CandidateRepair` | `propose(ValidatedBundle,ctx) -> RepairProposal[]` | Chỉ candidates quan sát được, nghiệm duy nhất, bounded search; coordinator mới revalidate |
| `review / ReviewService` | `list_cases(filter,ctx)`, `get_case(id,ctx)`, `resolve(ReviewDecision,ctx) -> ReviewResolution` | Review/admin permission; optimistic revision, audit, source conflict giữ nguyên, revalidate publish revision |
| `store / CanonicalRepository, BlobStore` | Canonical publish/read_snapshot và BlobStore theo DATA_MODEL §10.3/D.3 | Immutable, atomic publish, no REJECTED analysis, no tenant leakage |
| `retrieval / Indexer` | `index(ValidatedContentRef,ctx) -> IndexReceipt` | Chunk theo heading/note, loại cover/toc/signature khỏi numeric index, local embedding; rejected data không làm nguồn số |
| `retrieval / HybridRetriever` | `search(EvidenceQuery,ctx) -> EvidenceSet` | Entity/scope/period/tenant/tier filter trước rank; local BM25+vector, reciprocal-rank fusion và local rerank; sources with locations |
| `evidence_gate / EvidenceGate` | `evaluate(EvidenceRequirements,EvidenceSet,AnswerSet,ctx) -> GateVerdict` | Hard predicates + missing/next tools allowed; không LLM decision |
| `analytics.ratios / RatioKernel` | `compute(CanonicalSnapshot,RatioRequest,DefinitionSet,ctx) -> RatioBatch` | Pure Decimal DSL,15core+declared variants; applicability và min-input confidence; không đọc source raw |
| `analytics.piotroski / PiotroskiEngine` | `compute(ComparableSnapshots,PiotroskiPolicy,ctx) -> PiotroskiResult` | 9components, availability, interval, basis/mode, no missing=0 |
| `analytics.trend / TrendEngine` | `compute(RatioSeries,TrendPolicy,ctx) -> TrendResult`; `compare(TwoSnapshots,ctx) -> PeriodComparison` | <3điểm chỉ change, comparable flags, delta ratio/money derived locally; nguyên nhân chỉ có evidence |
| `analytics.industry / IndustryContextService` | `list(ContextQuery,SourceConnector[],ctx) -> IndustryContext` | Sources/title/date/trust/citations, no model summary, no financial facts overwrite |
| `analytics.assessment / AssessmentEngine` | `assess(AnalysisBundle,SectorPack,ScorePolicy,ctx) -> AssessmentResult` | Strict mode, coverage, approved score policy, contributions/caps/confidence separate; policy draft →POLICY_UNAPPROVED |
| `agent / AgentRunner` | `run(AgentRequest,ctx) -> AgentResult`; `events(run_id,cursor,ctx) -> Event[]` | Một strategy single qua RoleRegistry/ToolRegistry; collect typed evidence, bounded calls, Gate mandatory |
| `agent / Composer` | `compose(ValueBlindComposeView,ctx) -> AnswerDraft` | Closed Draft Grammar theo AGENT_CORE_DESIGN A.4; egress view theo LLM_GATEWAY_DESIGN G.5; caller giữ ApprovedAnswerSet cục bộ. Template cũng trả cùng typed draft, không free prose |
| `evidence_gate / OutputVerifier` | `verify(RenderedAnswer,AnswerSet,EvidenceSet,ctx) -> VerifiedOutput\|VerificationFailure` | Sau OutputValidator và renderer; kiểm binding giá trị/khái niệm/kỳ/scope/cờ/ACL, mọi sink cần receipt |
| `llm_gateway / OutputValidator` | `validate(AnswerDraft,ReferenceManifest,ctx) -> ValidatedDraft\|DraftRejected` | Manifest không có giá trị; Closed Draft Grammar (AGENT_CORE A.4), refs và required claims/warnings/status phải đạt trước renderer; dùng chung cho template |
| `agent / LocalRenderer` | `render(ValidatedDraft,ApprovedAnswerSet,LocalIdentityMap,ctx) -> RenderedAnswer` | Chèn nguyên văn formatter values và warning dictionary, gắn claim với nhãn/kỳ/scope; không gọi model |
| `local / LocalModelPort` | `infer(LocalModelRequest,ctx) -> LocalModelResult` | Task/capability typed cho OCR/VLM/embedding/rerank; local process/artifact, không proxy ra ngoài |
| `export / Exporter` | `export(VerifiedRunRef,ExportRequest,ctx) -> ExportArtifact` | JSON/Markdown, Excel kiểm toán được; official strict re-evaluate rồi reverify; công thức/provenance/warnings, chống spreadsheet injection |
| `policy / PolicyResolver` | `resolve(AuthContext,RequestOverrides) -> PolicySnapshot` | Cấp con trong bounds cha; paid/private egress/flags default deny; invalid config fail startup |
| `security / AccessPolicy, EgressGuard` | `authorize(resource,permission,ctx)`; `approve(EgressPayload,ctx) -> EgressPermit\|Denied` | ACL trước read/write; one-use permit binds payload hash, tier/task/provider; không downgrade |
| `jobs / JobStore, JobQueue` | `enqueue`, `claim`, `checkpoint`, `complete`, `retry`, `status`, `events` → `JobReceipt/JobStatus` | Memory/Redis parity, leases, retry budget, per-stage dedup; state machine ở §11.2/§11.6 |
| `observability / TraceSink` | `record(ExecutionEvent,ctx) -> EventRef`; `metrics(MetricBatch)` | Structured traces, correlation,parent span, masked metadata; private local storage, no raw CoT |
| `llm_gateway / LlmGateway` | `parse_intent`, `compose_answer` → `GatewayOutcome` ở LLM_GATEWAY_DESIGN G.1 | Chỉ hai task nhà cung cấp ngoài; mock+4 adapters; local fallback ports được inject và không mang dữ liệu nghiệp vụ vào Gateway |
| `corpus / CorpusRepository, EvaluationRunner` | `register(DatasetEntry,ctx)`, `freeze(SplitManifest,ctx)`, `evaluate(EvalSpec) -> EvalReport` | License/source/tier/gold approval/entity split/hash/version; no private training or benchmark leakage |

---

## 17. API, jobs, CLI và UI

Giữ `/v1` contract ở §23.5; job lifecycle ở §11.2/§11.6. API chỉ gọi services qua auth/policy, không dùng đường tắt cho review/crop/export. `POST /documents` trả receipt 202; job state QUEUED/RUNNING/S0–S10/COMPLETED/PARTIAL/WAITING_REVIEW/FAILED; retry/checkpoint/idempotency. WAITING_REVIEW không tính completed verified. `POST /agent/run` trả run_id, GET result chỉ sau verified; SSE progress events + result_ref, authorization mỗi replay, no raw answer/tool result/token stream. New OCR status fields thêm optional DTO qua compat review; nếu cần endpoint reprocess/recovery thì auth, budget, idempotency và schema version riêng, chưa mở tự do cho model.

CLI backend-first: ingest, job status/watch, review export/import (crop/manifest/hash), analyze ratios/piotroski/trend/assessment, agent run, export, evaluate, config validate. CLI permissions tương đương API; no arbitrary path/expression. CLI dev harness có thể đọc fixture nhưng phải phân biệt dev artifacts với admitted facts. Export JSON/MD/XLSX có formula lineage, warnings, effective mode/tier; spreadsheet injection defense cho text và codes/số lớn không mất precision. HTTP errors 401/403/404/409/422/429/503, typed business ABSTAIN không biến thành 500.

UI sau backend hoặc minimal review workbench khi workflow cần: Upload + document status, page/region viewer, table grid + source crop side-by-side, OCR observations/compare, issues/review queue, Q&A citations, ratio/trend/Piotroski panels, settings profile CPU/GPU và mode, admin. Dễ dùng, không trang trí quá mức. Hiển thị khác nhau “đọc đúng nguồn”, “đã qua validation”, “đã kiểm toán”, “chưa xác minh”. Không hiển thị raw confidence như % đúng. Không có UI action “approve all” không review authority. Không hiển thị Grade nếu POLICY_UNAPPROVED.

---

### 23.5 Hợp đồng HTTP /v1

| Endpoint | Request/response chính và quyền |
| --- | --- |
| `POST /v1/documents` | multipart file+metadata+requested tier/mode;202 IngestionReceipt; document:write; Idempotency-Key |
| `POST /v1/documents/url`, `/text` | URL/text schema typed+metadata;202receipt; URL guard trước network |
| `GET /v1/documents`, `/{id}`, `/{id}/status` | pagination/summary/status; document:read |
| `GET /v1/documents/{id}/statements` | Statement summaries/versions with filters; statement:read |
| `GET /v1/statements/{id}`, `/{id}/validation` | Admitted typed values or validation issues; statement:read |
| `GET /v1/companies/{id}/periods`, `/ratios`, `/trend`, `/piotroski`, `/assessment` | Same schemas/tools, Selection query; assessment force strict |
| `GET /v1/documents/{id}/notes/{number}` | NoteTableView/extractive span refs; no egress |
| `GET /v1/reviews`, `/{id}`, `/{id}/crop` | ReviewCase with original bbox/transform/candidates; review:read; crop stream authenticated |
| `POST /v1/reviews/{id}/resolve` | ReviewDecision+expected_revision+Idempotency-Key; review:resolve/admin;409stale |
| `GET /v1/jobs/{id}`, `/{id}/events` | JobStatus và SSE/replay; job:read scoped tenant |
| `POST /v1/agent/run` | question+optional typed selection,mode,tier upper bound;202run_id; agent:run |
| `GET /v1/agent/runs/{id}`, `/{id}/events` | AgentResult hoàn chỉnh qua GET; SSE chỉ progress và result_ref sau Verifier, không answer chunks; agent:read |
| `GET /v1/agent/runs/{id}/export?format=json` (hoặc md/xlsx), `purpose=...` | Verified export với mode/tier/policy metadata; export:create |
| `GET/POST /v1/admin/keys`, revoke endpoint | Admin only, secret tạo trả một lần, chỉ hash lưu; không tự tạo user credentials trong M0 |
| `GET/PUT /v1/admin/config` | VersionedConfig+optimistic version, allowed flags/limits, admin only, audit; không nhận arbitrary code |
| `PUT /v1/documents/{id}/privacy` | TierChange with reason/public evidence, nâng theo quyền/hạ admin; invalidate derived ACL/cache |
| `DELETE /v1/documents/{id}` | Explicit authorized retention/purge job + PurgeReport; không coi delete một row là xóa hết derivatives/backups |
| `POST /v1/admin/webhook-subscriptions` | Opt-in approved HTTPS target+event types, scope, secret ref; default disabled, minimal id/status payload |
| `GET /health`, `/health/ready`, `/openapi.json` | Liveness không lộ secrets; readiness checks deps/policy/security config; `/v1` được phản ánh trong OpenAPI nghiệp vụ |

Mọi mutating request có idempotency key bind tenant+route+body hash; reuse khác body→409, key expiry configurable. Pagination cursor stable, bounded limit. Auth401/permission403/notfound404/invalid422/conflict409/rate429/dependency503 dùng cùng error schema. i18n key vi/en; effective mode/tier trong responses; public health metadata dùng deployment defaults, không lấy tier do client tự khai làm sự thật.

---


### 11.2 Jobs và events

Job state: `QUEUED→RUNNING(stage S0..S10)→COMPLETED|PARTIAL|WAITING_REVIEW|FAILED`; retry về checkpoint được phép không nhân đôi document/statement/review. `WAITING_REVIEW` không được tính completed VERIFIED. OCR stage lease/heartbeat/retry bounded, cancellation có checkpoint/audit, không bỏ nửa transaction vào canonical.

`EventEnvelope`: event_id,seq,schema_version,type,time_utc,tenant/resource/run/job IDs,trace parent,mode,tier,policy version,typed payload. Events: job.queued/stage_started/stage_completed/review_required/completed/failed; agent.started/tool_completed/gate_decided/answer_verified/completed/failed. SSE hỗ trợ `Last-Event-ID`, heartbeat không mang private data; authorization mỗi lần connect/replay. SSE chỉ stage/status/tool metadata an toàn và result_ref; không answer text, tokens, partial answers, raw snippets, tool results hoặc draft. Client lấy kết quả hoàn chỉnh đã verified qua GET. Webhook có at-least-once delivery, dedup event_id, SSRF/target allowlist, retries finite, signing secret local, no automatic subscription.

### 11.3 CLI và vận hành không UI

CLI có `ingest`, `job status/watch`, `review export/import`, `analyze ratios/piotroski/trend/assessment`, `agent run`, `export`, `evaluate`, `config validate`. Review export là thư mục có crops+manifest(case/revision/hash/candidates); import decisions schema-validated, permissions tương đương HTTP, no arbitrary paths/formulas. CLI dùng service ports hoặc authenticated API, không bypass Gate/security vì “chạy local”. Generated OpenAPI là tài liệu API, không xây UI app.

### 11.4 Controls bắt buộc

API key hashing/compare constant-time, user/admin separation, per-key/tenant rate+resource quotas; database/blob/crop/index/cache/event access tests cross-tenant. File thật MIME, page/file/archive limits, no macro/external workbook formula execution, safe XML/XXE, filename path isolation, malformed/encrypted PDF failure rõ. Upload scanning adapter: unavailable được báo, production policy đòi scanner mà không có →not ready.

URL fetch only HTTP(S), block loopback/private/link-local/metadata/reserved IPv4+IPv6, normalized alternate numeric IP forms; resolve+connect bound to approved IP, verify each redirect, protect DNS rebinding/proxy bypass; timeout/size/content-type bounds, no credentials forwarded. Outbound providers/connector/webhook dùng explicit allowlist, separate capability; processing a document cannot grant HTTP permission.

Storage encryption/TLS phải được deployment profile kiểm, private retention/purge encompass blob+page+crops+chunks+embeddings+cache+trace+exports+backup expiry. Development profile không được báo production-ready nếu dùng đĩa chưa mã hóa/HTTP localhost. Audit authorizer/policy/review/export/tier/delete events append-only, security logs masked. Spreadsheet export neutralizes untrusted `=,+,-,@` text cells, còn finance numeric/formula controlled by exporter. Logs/errors không full question/snippet/API keys.

### 11.5 Quan sát và cache

Trace spans nối request/job/stage/tool/Gate/provider/Verifier/export; durations CPU/GPU/model/index/pipeline versions, counts/trust/issues, effective mode/tier, retry/budget reasons. Không chain-of-thought. Cache extraction theo tenant+tier+document hash+stage/pipeline/engine/template version; analytic cache thêm snapshot+ratio/pack/policy/basis; retrieval cache thêm index version/ACL; review/restatement/purge invalidates by immutable versions/ACL tombstone. Metric artifact ở `eval/` không được nhận private content để gửi remote telemetry.

---

## C. Event và API bổ sung đề xuất

`POST /v1/documents/{id}/recovery-jobs` chỉ khi người dùng có `document:recover`, input gồm issue refs/purpose/expected revision, không cho truyền command, engine path hoặc arbitrary bbox vượt quyền. Return 202/job ref; kết quả được coordinator validate rồi mới publish; mặc định chưa expose cho tới M7. Cancellation endpoint cần auth và versioned schema; cancel chặn publish nếu chưa commit, nếu đã commit trả trạng thái terminal nhất quán, không rollback lịch sử. Không tự thêm enum/API cho đến schema review.

### C.1 Contract test bắt buộc

API/CLI cùng service; OpenAPI sinh từ DTO thực và snapshot; 401/403/404 không lộ tenant; 409 khi idempotency body mismatch/revision stale; SSE replay tenant scope, không nội dung nhạy cảm; malformed 422; job crash và outbox replay không duplicate; tất cả output tài chính (kể cả direct analytics endpoints) phải có server-issued receipt cho cả structured financial response (AGENT_CORE A.4); readiness không báo ready nếu thiếu capability bắt buộc. Xem DEVELOPMENT_PLAN M0/M7 và EVALUATION_DESIGN.

### 11.6 Fenced attempts, cancellation và publication

Nguồn chính của job/attempt transition contract, không wire enum đã freeze. Tách job lifecycle khỏi S0–S10 stage; mỗi attempt có job/stage ID, attempt ID, monotonic epoch, lease owner/expiry, expected source/canonical revision, idempotency fingerprint và parent budget. Chỉ coordinator có quyền claim/renew/cancel/commit. Resource allocations theo OCR O.5.

| Transition | Điều kiện/hiệu ứng |
|---|---|
| QUEUED → RUNNING | Atomic claim tăng epoch, cấp scoped lease; current authorization còn hợp lệ |
| RUNNING → retry checkpoint | Attempt cũ hết lease/crash: fence epoch trước khi replacement chạy; debit cùng parent budget, không reset qua restart |
| RUNNING → WAITING_REVIEW | Persist checkpoint/issues, không báo verified-complete. Resume chỉ sau authorized review tạo revision, revalidate và cấp epoch mới còn budget; hết budget thì kết thúc PARTIAL/FAILED phù hợp |
| RUNNING → COMPLETED/PARTIAL/FAILED | Transaction kiểm active lease + epoch + noncancelled state + expected revision + current authorization; commit publication theo DATA_MODEL D.3 |
| Nonterminal → CANCELLED (đề xuất) | Cancel linearizes bằng atomic fence epoch và state, ngừng cấp work, signal/kill bounded; không nhận output cũ |
| Terminal → new work | Không reopen/mutate terminal result. Recovery/review sau terminal tạo linked job/run mới và authorization/budget mới |

Nếu cancel thắng trước publication commit, final transaction phải fail fence; nếu commit thắng trước cancel, trả committed terminal state + receipt refs, không rollback canonical history. Lease epoch check là điều kiện **cùng transaction** với expected_revision, không check rồi thả lock trước commit. Source/tier/revoke/tombstone hiện hành cũng check ở commit; worker không tự publish. Late output có epoch cũ, wrong source hash, expired lease hoặc closed Agent run → discard/audit, không cache/admit như kết quả mới; immutable raw diagnostic chỉ giữ theo authorized retention riêng.

At-least-once delivery dùng idempotency key + body fingerprint; same key khác body → conflict. DB transaction ghi facts/provenance/issues/revision/outbox; worker chết trước commit không publish, chết sau commit trước ack thì replay trả committed result, không duplicate side effects. Outbox/index consumer idempotent + tombstone/epoch checks; không hứa exactly-once queue. Local M1/M2 có state/epoch authority tối thiểu; M3 **phải** atomic publish/outbox trước M7 durable queue hardening. M5 local OutputValidator/renderer/Verifier không chờ Gateway provider M7.

Acceptance: two concurrent owners/expired lease, stale attempt same revision, cancel-before/after commit, kill-before/after commit+ack, review resume budget, terminal Agent + late OCR, idempotent outbox + delete race. M1/M2 fault isolation, M3 publication tests, M5/M7 integration; tất cả NOT_RUN tại design baseline.

### A.3 Canonical contract ownership và dependency constraint

ARCHITECTURE §5 chỉ là port catalog, không sao chép wire definitions. DATA_MODEL sở hữu primitive/ContextBinding/SupportSet/manifest; FINANCIAL F.6 sở hữu admission/rule propagation; OCR O.4–O.5 sở hữu render/model/resource policies; AGENT A.4–A.5 sở hữu claims/draft/receipt/run budget; SECURITY S.4–S.6 sở hữu current authorization/isolation/rights; Gateway G.5 sở hữu external quota/permit semantics. Concrete adapters chỉ được inject từ composition root; domain ports không import implementation hoặc ngược từ shared contracts tới module registries. Vòng recovery runtime được coordinator giới hạn, không yêu cầu import vòng. Actual import graph chưa tồn tại/chưa được kiểm; M0.03 chỉ test source thật trong scope triển khai.

### A.4 Office formula/cache policy (deferred M7)

Excel literal cells là source observations theo normal admission; formula cell giữ exact source hash/sheet/cell/formula + cached value/presence, calculation mode/metadata nếu có và external-link refs. Cached value có thể missing/stale; workbook calc flags/calcChain hay two parsers đọc cùng cache **không chứng minh freshness/independent calculation**. Mặc định cached formula value chỉ viewer/review, không admit/Kernel. Missing/stale/unknown freshness → UNVERIFIED/UNAVAILABLE, không đoán0 hoặc đọc formula text thành value.

Không execute workbook/macros/external formulas/links để lấy số. Chỉ mở formula admission path sau M7 approved OfficePolicy và độc lập current-value evidence qua admission/review policy, giữ source cache khác local deterministic calculation; unsupported formulas tiếp tục blocked. Controlled XLSX export ghi verified values và formula lineage từ kernel, không dựa vào client recalc hay stale cached formula để chứng minh output; exact artifact verify theo AGENT A.4. Office gate không chặn PDF/DTO/M0–M5.

### A.5 Actual M1 local dependency graph và composition

M0/M1 import DAG đã được AST tests kiểm trên source hiện tại. Shared contracts + registry/normalizer không import I/O adapters/PDF/OCR/LLM SDKs. [NativeService](../src/finagent/native_service.py) compose BlobStore/JobStore và NativeWorker; private worker entry gọi native PDF adapter. PDFium/Pillow load lazy khi explicit processing, không startup/download. Single coordinator/root và one active worker slot/profile; không distributed scheduler/production authentication/resource manager.

Flow thực: configured relative local source → authorized catalog-bound ingestion → exact immutable tenant blob → expected-revision job/attempt → suspended bounded Windows worker → typed result + PNG hash validation → current-authorized attempt-fenced manifest publish → authorized result/raster reader. Cancel fence trước terminate; late result không commit. Scan/hybrid/unsupported regions trả typed OCR requirements theo DATA_MODEL D.10/OCR O.6; không admission hoặc OCR runtime.

Canonical security limits và missing controls theo SECURITY S.9–S.10; thực hiện M1 không làm mất gate cho source thật, M2 models hoặc financial admission. Không thêm import vòng để mô phỏng recovery runtime.

# Development roadmap — milestones và Definition of Done

**Phiên bản:** Master Design Package 3.0 / standalone draft · **Ngày:** 28/11/2026 · **Trạng thái:** M0 accepted theo điều kiện owner; M1 condition MET cho controlled M2; M2 partial/full exit BLOCKED; future milestones chưa thực hiện.

## 20. Lộ trình xây dựng FinAgent

### 20.1 Nguyên tắc triển khai theo vertical slice

Không viết toàn bộ module rồi mới nối. Tạo đường chạy tối thiểu từ một PDF đến một fact có evidence, một ratio và một câu trả lời local verified. Mở rộng từng lớp với contract tests. Agent phải chạy ngay trên fixture canonical có oracle trước khi OCR hoàn thiện để hai phần phát triển không chặn nhau. OCR observations và financial validation có test độc lập. Không mock kết quả cuối để báo hoàn thành. Gate build khác gate benchmark/production. Thời gian thực hiện phụ thuộc đội ngũ/máy.

### 20.2 Milestones đề xuất và gate

| Milestone | Nội dung và deliverables | Exit gate (dev, không phải KPI tổng quát) |
|---|---|---|
| M0 Project Foundation | M0.01 design resolution; M0.02 environment; M0.03 minimal executable contracts; M0.04 threat/rights/fixture protocol | Owner nghiệm thu scope thực; offline contract/registry/import checks, reproducible lock, no data loss; AST chỉ khi có actual consumer, future schemas draft |
| M1 Vertical slice native | Safe ingestion, local blob, document/page route, PDFium/Pillow, number normalization, simple table/metadata, template fixture, provenance/crop | Native sample + synthetic edge cases round-trip, errors typed; scan route recognized not pretended OCR |
| M2 OCR-on-OCR MVP | Paddle mobile, Tesseract adapters, OCR registry/lineage, cell batching, geometry, worker isolation, baseline resource profiler | Real offline smoke per adapter, independent numeric reading tests, conflict/dash/sign handling, no raw egress; no full benchmark claim |
| M3 Financial understanding | Atomic publish/outbox bắt buộc tại M3; B01/B02/B03 mappings, period/unit/scope, S8 rules, repair candidates, review API/CLI, append-only store/publish, snapshot | Fixture/real dev checked cases, mutations and missing/block semantics, store atomic; review trace; no auto-gold |
| M4 Analytics + retrieval | 15 ratio, variants, Piotroski/trend, applicability, BM25/structured retrieval, local evidence, B09 support incrementally | Exact manual/fixture oracles, kernel pure, scope/period filters, provenance; Assessment gated |
| M5 Agent core | Pure offline OutputValidator + closed draft grammar ngay M5; single local planner/ToolRegistry, evidence requirements, recovery orchestration, Gate, template composer, renderer/Verifier, structured output | End-to-end PDF→fact→ratio→answer; unanswerable tests; no external APIs needed; all sinks verified |
| M6 Adaptive optimization | Structural engine on demand, cache/worker warm pool, lease scheduler, adaptive crop/DPI, fault recovery; Docling/advanced as justified | Dev ablation resource + accuracy/coverage, tests no trust downgrade; optional features disabled if no benefit |
| M7 Gateway + API hardening | Mock then provider adapters subject to keys, value-blind, egress, quota, fairness, local fallback, /v1 job/events, export, Office/URL/text, minimal review UI if needed | Contract/security suite, live tests separately NOT_RUN when no keys; no raw egress; restart/retry; feature scopes explicit |
| M8 Independent benchmark | Freeze rights-reviewed holdout, independent labels/questions, run selected pipeline and ablation, report metrics and CI | KPI evidence and owner acceptance; report failures honestly; no tuning holdout; evaluate Assessment separately |
| M9 Release & extensions | Production readiness/security/retention, accepted supported templates/hardware, documented limitations, UI professional, sector packs later | No critical security/data issues, release approval; internal research use remains until commercial rights review |

M1–M5 can develop partly in parallel by using ports and fixtures. M2 chỉ tích hợp sau M0 duyệt baseline và model artifact review; M8 benchmark is mandatory before verified product claims, not before first code. Use a tiny checked dev set from rights-cleared reports as soon as available, not zero labels. M6 optimization from measured bottlenecks; do not integrate eight models at once. M7 optional providers need not block core local, but report provider functionality unverified. M9 deployment release not automatic from benchmark score.

### 20.3 Suggested repository structure

```text
finagent/
  contracts/             # shared immutable DTOs, IDs, policy context, ports
  policy/                # loaders/resolver có consumer thực, không registry tổng cạnh tranh
  security/              # auth, ACL, egress, limits, safe fetch
  ingestion/             # upload, source metadata, file safety
  jobs/                  # coordinator, leases, checkpoint, outbox ports
  router/                # document/page classification
  extraction/
    media/               # PDFium/Pillow, transforms/crop
    pdf_text/            # native words/glyphs
    office/              # Excel/Word later
    ocr_layout/          # image preprocessing, layout, table fusion
    numbers/             # raw → typed candidate
  ocr/
    contracts/           # chỉ OCR-specific; primitives tái sử dụng shared contracts
    adapters/            # paddle_mobile, tesseract, structure, optional adapters
    registry/            # pinned local artifacts and capabilities
    routing/             # plan/escalation rules
    workers/             # process isolation, engine lifecycle
    resources/           # lease, scheduler, profiler
    cache/               # immutable observation cache
  statements/            # templates, period/scope/unit, semantic mapping
  validation/            # typed rule DSL, graph, repair proposals
  review/                # human workflow/authorization
  store/                 # canonical, blob, snapshots, PostgreSQL adapters
  retrieval/             # structured query, BM25, local vectors
  analytics/             # ratio, piotroski, trend, industry, assessment
  agent/                 # planner, single strategy, recovery controller, tools
  evidence_gate/         # evidence requirements, Gate, output verifier
  llm_gateway/           # external intent/compose ONLY
  local_models/          # local model port and local inference
  sector_packs/          # generic@1 baseline
  api/                   # composition root, FastAPI, CLI
  export/                # verified output JSON/MD/XLSX
  observability/         # structured trace, metrics, profiler
  corpus/                # manifests/rights/labels (dev tooling isolated)
config/                  # policy, templates, rules, ratios, local OCR profile
schemas/                 # versions/frozen or proposed snapshots, manifest
models/                  # manifest only in git; controlled artifact location
tests/                  # unit/property/contract/integration/security/golden
eval/                   # benchmark harness + frozen cohort manifests
docs/                   # ADR, architecture, contracts, runbook, progress
data/                   # gitignored, ACL protected, no public static
```

Tên thư mục là đề xuất; không tạo implementation trùng lặp của registry/ports. Use composition root to inject adapters. Separate model bundle optional installs from application dependencies; reproducible locks, no secrets in repo.

### 20.4 Work item template for coding Agent (Claude Code or other)

Mỗi tác vụ phải ghi: ID/milestone, mục tiêu, tham chiếu nguồn và giả định, phạm vi được phép/bị cấm, hợp đồng input/output, file được sửa, quyền dữ liệu, bộ test, tiêu chí nghiệm thu, xử lý lỗi, phụ thuộc và artifact evidence. Before code: read current baseline/ADR/schema/registry and inspect repo; report conflicts. Implement smallest coherent slice, run targeted and regression tests, report commands/exits and changed files. No modifying gold/expected results to pass. No changing financial semantics or frozen schema without ADR. No installing global packages or sending files outside. If missing permission/key/model/data, mark NOT_RUN/BLOCKED, not PASS. Update `PROGRESS.md`, test plan and docs; include known limitations, unresolved cases and next dependent work. Only owner can approve baseline, gold, gate, policy, data usage and release.

**Definition of Done per module:** typed contract + implementation + error paths + unit/property/contract tests + integration where dependent + resource/security checks as applicable + trace/metrics + versioned config + docs + evidence of actual execution. Mock-only != module complete. **Definition of Done per milestone:** all mandatory items done or explicit accepted scope exception with reason; no unresolved critical data/security errors; regression passes; artifact manifest and owner gate decision. Mark test `PASS/FAIL/NOT_RUN/BLOCKED` separately from module/milestone status.

---

## P. Work breakdown có thứ tự (không phải ước tính thời gian)

| ID | Work item | Depends on | Deliverable/verification |
|---|---|---|---|
| M0.01 | Resolve baseline từ review/profile + ADR | existing AR/RF/RDP + owner directions | Design deliverables hoàn thành 27/11/2026; RESOLUTION_MATRIX, ADR/status; chưa nghiệm thu M0 |
| M0.02 | Local dev environment/CI, dependency+hardware inventory | .01 | pinned compatible versions, no global install, offline smoke |
| M0.03 | Core contracts and registry/schema review | .01 | DTO/error/context, schema snapshots and negative tests |
| M0.04 | Threat model, rights and fixture/dev protocol | .01 | auth boundary, source rights, synthetic oracle plan |
| M1.01 | Safe upload/BlobStore/JobStore | M0 | real local ingestion, limits, idempotent receipts |
| M1.02 | PDF native/renderer/page routing/coordinates | M1.01 | actual parser/render smoke, rotated/scan/hybrid cases |
| M1.03 | Number parser and simple table/metadata | M1.02 | sign/dash/unit/period tests, source crop roundtrip |
| M2.01 | Local OCR registry/primary adapter | M1 | license/hash/lineage, offline OCR real smoke |
| M2.02 | Tesseract independent adapter & cell batch | M2.01 | disagreement/independence tests, no same-weight vote |
| M2.03 | Worker lease/budget/failure/profiler | M2.01–02 | kill timeout, OOM/retry, cold/warm baseline |
| M3.01 | Template/Rule DSL and statements | M1–2 | B01/B02/B03 mapping, scope/period/unit, memo/continuation |
| M3.02 | Validation/repair/review | M3.01 | observed-only candidates, mutation/review evidence |
| M3.03 | Canonical transaction/snapshot and outbox | M3.02 | append-only, partial eligibility, revision/ACL tests |
| M4.01 | Ratio Registry/kernel, applicability | M3 contracts | 15+variants, Decimal oracle, no raw data |
| M4.02 | Piotroski/Trend/Assessment gates | M4.01 | status/coverage, unapproved score blocked |
| M4.03 | Evidence index/BM25 and local retrieval | M3.03 | exact citations, ACL and structured filters; B09 incrementally |
| M5.01 | Intent/local planner/tool registry | M0, M4 contracts | typed intents/selection, allowed tools and budgets |
| M5.02 | Recovery controller/evidence gate | M3, M4, M5.01 | bounded feedback loop, no write bypass |
| M5.03 | Local compose/render/Verifier | M5.02 | receipt and end-to-end actual path, no provider needed |
| M6.01 | Structural adapters justified by dev data | M2–5 | PP-Structure/Docling optional measured parity |
| M6.02 | Adaptive resource optimization | M2–5 | B3/B4 comparison, crop/cache/lazy/pooling, no trust downgrade |
| M6.03 | Advanced OCR/local VLM only if justified | M6.01–02 | ADR, license, resource/quality gains or disabled |
| M7.01 | External Gateway mock and approved providers | M5 | value-blind egress, quota/fairness/fallback; live separate |
| M7.02 | Durable jobs/API/CLI/export | M3–5 | /v1 contracts, restart/replay/receipt, Office/URL/text supported subsets |
| M7.03 | Security/load/readiness | M6/M7.01–02 | fault and canary tests, no external raw data |
| M8.01 | Independent protocol and label/census lock | before M8 run | owner-approved holdout, no dev leakage |
| M8.02 | Run ablations, E2E and resource benchmark | M7, M8.01 | metrics numerator/denominator/CI, failure report |
| M8.03 | Release claims review + Assessment review | M8.02 | owner decision, unsupported claims prohibited |
| M9.01 | Product UI / deployment hardening | M7 stable/M8 | UI contract, usability, TLS/storage/restore/retention |
| M9.02 | Extension plans | M9.01 | approved sector packs after core, separate ADR and tests |

Parallel development allowed against contracts (M4/M5 fixtures) but integration cannot be marked done without real dependency path. A minimal local vertical slice is more valuable than scaffolding all packages. M8 not a precondition for M1–M7; gold/truth protocol required before M8 results, not before first code. No mandatory count of 150 at M0. Every milestone status and owner approval recorded; no self-approval by coding agent.

### P.1 Progress template (create only when M0 begins)

```text
Work item / milestone:
Scope and design sections:
Approved assumptions / unresolved decisions:
Files changed / dependency versions:
Actual commands, exits, test counts and artifacts:
Real versus mocked evidence:
Security/data/resource checks:
PASS / FAIL / NOT_RUN / BLOCKED per check:
Known defects, decisions requiring owner, next dependency:
Owner acceptance reference (or pending):
```

### P.2 Initial actions for Claude Code

M0.01 design resolution đã bàn giao; đọc README, CLAUDE, applicable ADR/canonical contracts và P.4 theo work item. Dùng RESOLUTION_MATRIX hiện có, không mở lại Master Review khi không có thay đổi kiến trúc trọng yếu. Do not install packages or generate implementation until owner authorizes that work item. A request to "build from scratch" does not authorize sending reports, activating paid providers, downloading all OCRs or silently approving financial bands. Every milestone changes only in-scope files; update docs when contract changes via ADR, run regression and report untested items. No time promises before actual project sizing.

### P.3 Development Reference Document trong proof/ (bổ sung M0.01)

Theo yêu cầu chủ dự án ngày 27/11/2026, tài liệu PDF do người dùng cung cấp trong `proof/` thuộc nhóm **Development Reference Document**. Dùng nội bộ cho khảo sát thiết kế và các công việc phát triển/kiểm thử được giao; không phải independent holdout, nhãn vàng hoặc bằng chứng KPI. PDF gốc giữ nguyên byte/hash. Quyền phân phối, huấn luyện, công bố lại và quyền bên thứ ba chưa mặc định được xác nhận; không gửi PDF/crop/số liệu đến external APIs. Không hard-code tên/ticker, trang, bbox, mã hoặc giá trị của tài liệu này vào production logic.

| Milestone | Kế hoạch sử dụng tài liệu tham chiếu | Evidence/gate cần giữ |
|---|---|---|
| M0.01 (phạm vi hiện tại) | Read-only metadata/text-layer/geometry và visual survey toàn tài liệu; page inventory, OCR requirements, refinement proposals và test scenarios | SHA-256, exact source pages, observed vs inferred vs NOT_RUN; không code OCR, install, model download hoặc Gold labels |
| M1 | Native triage, rendering, page/region routing, transforms và source crops; kiểm signature-only text không bị coi là native financial content | Ca scan không giả native; cần fixture native sạch riêng để kiểm positive native path, không yêu cầu Gold lớn |
| M2 | Primary + independent OCR, item-ID/lineage, Orchestrator và worker fault/resource smoke | Actual approved adapters/artifacts; không tính cùng weights thành independent vote; observations chưa tự thành facts |
| M3 | Statement/note mapping, period/unit/scope/measure, validation, review, admission và snapshots | Giữ source marks/code/no-code; source conflicts không sửa bằng residual; expected cases được review trước dùng oracle |
| M4 | 15 ratios/variants theo input đủ điều kiện; structured/text evidence retrieval và comparable periods | Definition/basis/lineage; thiếu kỳ → unavailable; không tính từ raw hoặc summary rounded thay nguồn chính |
| M5 | Agent tools, retrieval, self-verification, scoped recovery, Gate/render/Verifier | Source-backed answers, bounded re-read, no unauthorized write/review, refusal khi thiếu essential |
| M6 | Dev ablation native/page/region routing, DPI, batching, cache, lazy/pool/unload, threads/RAM/VRAM và bounded recovery | Cùng admission policy; measured cold/warm/resources và coverage/silent errors; chưa đo ghi NOT_RUN |
| M7 | Integration, authorized review/export, ACL/egress/cache/jobs/restart/cancel và hardening | Chỉ local document/crop; synthetic provider canaries riêng khi được phép, không dùng số liệu thật làm payload external |
| M8 | **Không dùng tài liệu này làm independent holdout**; holdout theo protocol được duyệt và entity/group split | Cấu hình đã tune trên mẫu này đánh giá lại trên báo cáo độc lập; không công bố KPI từ một mẫu |

Báo cáo khảo sát: `artifacts/document-analysis/REFERENCE_DOCUMENT_PROFILE.md`; đề xuất thay đổi: `artifacts/document-analysis/ARCHITECTURE_REFINEMENT_REPORT.md`; metadata manifest đề xuất trong cùng thư mục. Artifacts là evidence phục vụ review, không tự freeze schema/approve policy hoặc thay oracle. Chỉ triển khai milestone tiếp theo khi được giao; mọi thay đổi kiến trúc/công thức/admission/quyền vẫn theo ASSUMPTIONS và tài liệu chuyên trách. Xem OCR_ARCHITECTURE §5–9/O, DATA_MODEL §10/D, FINANCIAL_KERNEL_DESIGN §11–12/F và EVALUATION_DESIGN §19/E.

### P.4 Execution scope M0.02–M0.04 sau M0.01

M0.01 kết thúc phần thiết kế được giao bằng cập nhật canonical docs, consolidated matrix và ADR; không phải runtime PASS, không tự nghiệm thu M0. Phạm vi dưới đây đã được owner giao trong “M0 FOUNDATION IMPLEMENTATION” ngày 27/11/2026; implementation/evidence hiện tại ở PROGRESS và foundation report, nghiệm thu M0 còn pending. DEVELOPMENT_PLAN P.3 giữ nguyên như evidence kế hoạch reference.

#### P.4.1 Thứ tự và deliverables thực thi

| Step | Input/dependency | Công việc và output cụ thể | Acceptance / gate |
|---|---|---|---|
| M0.04-A precheck | Owner directions/SECURITY S.4–S.6, reference manifest | Threat boundary cho source/temp/worker/authority/egress; package/data rights checklist theo purpose; fixture/oracle metadata minimum; chọn người có thẩm quyền | Constraints có trước install M0.02 hoặc contract freeze liên quan; chưa claim sandbox enforced, không legal approval giả |
| M0.02-A inventory | M0.01; read-only hardware/OS không cần model | OS/arch/build, CPU/RAM/disk/GPU nếu có, Python availability/compatibility candidates, repo/tooling hiện có; không driver/global config changes | Inventory commands/versions thực; Python phù hợp native/OCR candidates kiểm riêng theo OS, không suy newest compatible |
| M0.02-B environment | .04-A + scope cài repo-local được giao + approved package use | Chọn exact Python + minimal validation/test/build dependencies (Pydantic v2/pytest candidates); pyproject + một lockfile + ignored .venv; license/version inventory | Recreate từ lock, import smoke và test command thực offline; không PDF/OCR/API/DB/Redis/embedding dependencies nếu chưa cần |
| M0.03 executable subset | .01 + .02 runner + .04 constraints | DTO/ports/validators trong P.4.2, schema snapshots cho subset thực, actual registry refs/negative validation, tests độc lập | No float coercion/data loss/unknown fields/ref cycles; semantic/compatibility snapshot reviewed, owner chỉ freeze subset đủ evidence |
| M0.04-B close protocol | .02 feasibility + .03 concrete boundary | Final threat cases→milestone tests, OS worker isolation profile và capability gaps, rights workflow, tiny fixture/oracle protocol, dev/holdout split | Untrusted parsing chưa ready nếu chưa OS proof; synthetic foundation tiếp tục; reference không Gold/holdout |
| M0 handoff | Actual commands/exits/diff + above outputs | PROGRESS + scope manifest/known limitations, owner review nghiệm thu M0 | Không module mock-only complete; mandatory scope checks chạy thật; deferred features disabled có gate rõ |

CI chọn theo repository hosting và quyền trong assignment, không mặc định kết nối dịch vụ. Offline runner là bắt buộc trước hosted CI; CI không model/dataset/provider download hoặc credentials, không Codex lifecycle hook. Minimal checks gồm collect>0, actual contract/negative/round-trip tests và import/dependency boundaries của source có thật; ghi pass/fail/skip/NOT_RUN, không invent command trước pyproject.

#### P.4.2 Common contracts có thể triển khai tại M0.03

Chỉ tạo `src/finagent/contracts` và loader/validator có consumer thật; không scaffold toàn cây §20.3. Tên/file/wire versions bên dưới đề xuất, owner freeze sau compatibility tests.

| Subset/owner | Input → output | Minimum invariants và acceptance |
|---|---|---|
| Identity/ref/error (DATA_MODEL D) | server source IDs/hash/revision + safe errors → immutable typed refs/DomainError | tenant/source/task/item identity không từ LLM, safe bounds, no secret/raw error echo, duplicate/no-code không mất ID |
| Execution/budget primitive (SECURITY S.4, ARCHITECTURE §11.6) | authenticated context ref, pinned semantic policy ref, parent deadline/caps → scoped immutable task context | Quyền hiện hành là current-authorizer port ref do server cấp, không cached permanent grant; monotonic attempt/epoch/resource lease token, no network implementation |
| Numeric/source marks (DATA_MODEL D.6) | bounded raw token + explicit synthetic/approved profile + measure/locale → typed candidate or error | no float/bool/exponent/nonfinite, integer/Decimal round-trip/overflow, sign/mark/presence khác nhau; chưa là admission engine |
| Page/geometry/render refs (D.2, OCR O.4) | exact page/source box/transform + actual raster dims/coverage → validated geometry/RenderProvenance DTO | Physical/printed/raw rotation/display riêng, finite coordinates/invertibility/clip state; image planes không độc lập; renderer implementation M1 |
| ContextBinding subset (D.5) | source-sourced hierarchy/row/column metadata → resolved/ambiguous typed context | Document/statement/table/subtable/header/row/column evidence refs, period/scope/unit/measure/basis/precision; unresolved không default; resolver/mapping full M3 |
| OCR observation/task port (OCR O/O.5, D.5) | source region item batch + options/artifact/attempt refs → per-item immutable readings/candidates/status | Origin reading/ancestry/cache lineage; selected support set representable, no fact write; registry validator unknown/unqualified artifact rejects ready state |
| Bounded profile/registry loader subset (OCR O.5, SECURITY) | explicit declarative profile + refs/hash/status → validated runtime eligibility metadata | Required fields/limits/ref integrity, extra=forbid, candidate != qualified, no executable config/auto-download; no full financial AST/Gateway registry implementation |

Tests: valid/invalid DTOs, property/round-trip là nơi có ích, malformed/max-length/overflow, version compatibility, missing refs, no forbidden transitive imports/network at foundation startup. Fixture expected không sinh bằng chính validator đang test; synthetic source/hash/ref rõ. Resource numbers chỉ profile inputs cho test, không tuyên bố measured optimal. Cơ chế authorizer/worker/render/native/OCR thực implement và integration test tại M1/M2; schema test không chứng minh OS enforcement.

**Giữ DRAFT, không implement/freeze trong M0.03:** full admission/rule graph/repair DSL M3; multi-period selection/publish transactions M3/M4; ratio/Piotroski/Trend definitions M4; SemanticClaims/phrase registry/AnswerDraft/receipt encoding M5; provider/quota/live/Office/API/export future payloads M7; Assessment/benchmark schema/scorer M8. Các contract này đã có semantics ở canonical docs để chỉ hướng, không là prerequisite thêm packages/future implementations M0.

#### P.4.3 Files, acceptance và Definition of Done

Files dự kiến cho assignment implementation: `pyproject.toml`, một lockfile được chọn, minimal `src/finagent/` contracts/validator files, `tests/` thực và tiny synthetic fixtures, subset schema/version manifest; `config/` chỉ khi có consumer. Không tạo model bundles/data corpus/production DB hoặc toàn module rỗng. Mọi doc/status update theo actual diff, không thêm decision register thứ hai.

M0 DoD: M0.02 environment/lock tái lập + exact commands; M0.03 actual subset validators/tests/snapshots reviewed và current auth boundaries; M0.04 threat/rights/fixture protocol có scope/evidence và OS feasibility; mandatory foundation checks chạy và quan sát, known limitations/deferred gates rõ; owner nghiệm thu M0 riêng. Chưa cần Assessment approved, provider live, independent benchmark, toàn future schemas hoặc Gold lớn để code M1. Owner đã cho M0.02–M0.04 source/install theo assignment riêng; không tự chuyển M1 hoặc nghiệm thu M0.

#### P.4.4 Handoff implementation status

M0.04-A precheck được ghi trước install tại SECURITY S.7; M0.02-A inventory thực ở artifacts/foundation/HARDWARE_ENVIRONMENT_INVENTORY.json (CIM bị deny, có WinAPI/vendor fallback). M0.02-B dùng CPython3.12.10 x64 và pinned uv.lock với 14 third-party packages + FinAgent editable, .venv không system site packages; recreate offline ở cache/repro-venv đã thực hiện. Không hosted CI/OCR/model/database/provider dependency.

M0.03 có executable DTO/validators/registry và34 schemas IMPLEMENTED_UNREVIEWED, tests/synthetic oracle thực; DATA_MODEL D.9 mô tả scope/limits, không freeze toàn schema. M0.04-B threat-to-test/OS feasibility ở SECURITY S.8 và fixture/oracle protocol EVALUATION E.5. Current authorizer/qualification chỉ Protocol + binding predicate, lease chỉ metadata/preflight; không authentication server/OS sandbox/transactional scheduler.

M0 handoff report: [M0_FOUNDATION_IMPLEMENTATION_REPORT](../artifacts/foundation/M0_FOUNDATION_IMPLEMENTATION_REPORT.md). Owner acceptance M0 và schema review vẫn pending. Untrusted-document processing M1 NOT_READY tới storage/rights/worker/network/resource enforcement evidence; pure synthetic foundation đã có test execution, không bị future Assessment/provider/benchmark gates chặn.

### P.5 M1 implementation handoff (28/11/2026)

Owner “M0 ACCEPTANCE & M1 NATIVE DOCUMENT INTELLIGENCE IMPLEMENTATION” cho conditional M0 acceptance và controlled M1; targeted checks đã đạt trước M1, xem [acceptance evidence](../artifacts/native/M0_ACCEPTANCE.json). Không mở lại Master Review và không require future contracts. M1.00 là technical preflight, không milestone governance mới.

| Work item | Deliverable thực / giới hạn |
|---|---|
| M1.00 | Runtime root configurable, workspace synthetic only; Windows Job controls/env/IPC/canaries/profiling thực; real storage/restricted identity/FS/network gate chưa đạt |
| M1.01 | Local ingestion signature/type/size/path/reparse/auth/quarantine, SHA source identity/dedup/atomic BlobStore; durable local JobStore states/idempotency/expected revision/attempt/cancel/result hash; NativeService consumer |
| M1.02 | PDFium inspection/native glyphs/fonts/words/lines, document/page/region routes, composed rendering/actual source transforms/crop; unsupported/conflicts giữ typed reason/capability requirements |
| M1.03 | Explicit locale/role normalizer, geometry simple tables/duplicate/no-code IDs, ContextBinding và metadata candidates unresolved; chưa Mapping/admission |
| M1→M2 | Typed composed-raster OCR requirements NEEDS_OCR, engine unavailable, no fake adapter/observations; M2 chưa được triển khai |

[Implementation report](../artifacts/native/M1_IMPLEMENTATION_REPORT.md), [gate](../artifacts/native/QUALITY_GATE.json), [resource profile](../artifacts/native/RESOURCE_PROFILE.json), [schema manifest](../schemas/manifest.json) và PROGRESS ghi observed evidence. Handoff đề xuất owner review controlled M1, không tự nghiệm thu; M0 acceptance không approve toàn schemas/ADR-0002/model/policy/production.

Real input NO_GO tới approved unsynced storage + rights/current auth/derivative controls + actual restricted identity/FS/network enforcement. M2 execution NO_GO trong assignment này; bước sau chỉ khi owner giao, review native handoff subset và model/dependency/engine rights/qualification. Không tự tải models hoặc chuyển milestone.

### P.6 Controlled M1 acceptance và M2 assignment (28/11/2026)

Owner đã giao “CONTROLLED M1 ACCEPTANCE & M2 OCR-ON-OCR MVP IMPLEMENTATION”, thay scope hạn chế M2 của historical P.5. [Preflight](../artifacts/ocr/M1_CONDITION.json) xác nhận HEAD baseline,236 PASS/0 fail/error/skip, source/artifact/fixture integrity và mandatory handoff checks. M1 condition **MET trong controlled synthetic scope theo chính conditional authority của owner**; không agent tự phê duyệt full M1/schemas/ADR-0002. M0/M1 artifacts được snapshot và bảo toàn; rerun M2 ghi artifacts/ocr.

| Work item | Scope được giao / handoff hiện tại |
|---|---|
| M2.01 | Committed native→fresh bound OCR task, registry candidate và actual Paddle adapter source; SDK inference BLOCKED do execution/installation chưa approve, dictionary tiếng Việt chưa đủ qualification |
| M2.02 | Tesseract vie/eng adapter source, typed cell batch/lexical/support conflicts; actual bundled runtime version/inference NOT_RUN, no fake readings hoặc independent eligibility |
| M2.03 | Single local sequential budget/lease ledger, Windows worker/fence/timeout/cancel/bounded allocation/cleanup và profiler; model cold/warm và aggregate resource calibration BLOCKED |

Acceptance dùng existing regressions + M2 tampered bytes/source/geometry/parent/rights/deadline/IDs/lineage/resource/fault tests. Quality gate không auto-install, không hạ fail_under80 hoặc thay oracle để xanh. [20 OCR inputs](../tests/fixtures/ocr/manifest.json) là10 authored image/PDF pairs với literal oracle riêng, gồm Việt/sign/code/mark/noise/partial, không Gold/holdout và chưa chạy engine. Existing16 native PDFs giữ nguyên; hidden-no-image ambiguous thêm bằng temporary independent fixture, explicit review hợp lệ.

Owner reply chỉ **acquisition-only direct artifacts trong proposal, chưa cài/chạy**. License/weights/dictionary/transitive dependency review không được suy thành execution rights. Candidate controlled qualification smoke dùng exact reviewed assets + explicit current owner permit trên bounded synthetic worker; không cần tự gán production qualified để chạy smoke. Production dispatcher vẫn cần QualificationVerifier và approved record. Thiếu gate chỉ chặn phần phụ thuộc; independent source/tests/profile vẫn làm trong scope.

Exit §20.2/M2.01 vẫn cần **actual offline engine smoke mỗi adapter**, không thay bằng payload test hoặc unavailable worker. Full M2 exit hiện **BLOCKED**, không controlled exception tự động; owner quyết định riêng nếu chấp nhận partial scope. Real/untrusted smoke nếu cần vẫn BLOCKED theo SECURITY S.5/S.10. Không M3, mapping/validation/admission, DB transactions, Kernel/Agent/benchmark/Office hoặc advanced models trong M2; M0–M9 không đổi. [Report](../artifacts/ocr/M2_IMPLEMENTATION_REPORT.md) có từng gate và quyết định tiếp theo.

#### P.6.1 Capability routing - PROPOSED acceptance adjustment, pending owner

Owner authorized capability-scoped experiments and exact bundle conditional execution, not a full M2 scope exception. Actual Paddle/Tesseract inference, same-cell comparisons, bounded PSM10 recovery, aggregate accounting and offline recreation are recorded in the existing M2 report. P.6's no-inference table above is historical acquisition handoff. Current fixtures:30 inputs/15 image-PDF pairs; original20 bytes/10 literal oracles are preserved; tiny authored extensions are not Gold/holdout.

Proposal: qualify primary Paddle by tested numeric/code/detection capability; Vietnamese semantics may use native/Tesseract observations with unresolved context retained. Full Vietnamese primary criterion and real-report smoke require explicit owner scope exceptions if accepting a controlled exit. Section20.2/full DoD is unchanged: Paddle zero/dash failures, missing en-dash repertoire, partial RSS/security/qualification gates remain BLOCKED/PARTIAL. Agreement is not admission and does not relax F.6. Model qualification, schema review and owner milestone acceptance are separate; no M3.

### M3 controlled implementation handoff (28/11/2026)

Owner đã duyệt ngoại lệ phát triển sau đề xuất M2 ở trên và giao riêng M3.01–M3.03. Dòng thực thi synthetic kết thúc tại snapshot/outbox có revision pin. Full DoD M3 vẫn yêu cầu real-dev checked cases ở §20. Quyết định và giới hạn nguồn thật nằm trong [ASSUMPTIONS §7.4](ASSUMPTIONS.md). [Bằng chứng theo work item](../artifacts/m3/M3_IMPLEMENTATION_REPORT.md)

### M4 controlled implementation handoff (28/11/2026)

Owner đã nghiệm thu M3 synthetic và giao M4.01–M4.03 theo ASSUMPTIONS §7.5. M4 dùng manifest ghim snapshot, Ratio Kernel thuần, partial Piotroski và Trend, Assessment gate và outbox projection cho local retrieval. [Bằng chứng theo work item](../artifacts/m4/M4_IMPLEMENTATION_REPORT.md)

### M5 controlled implementation handoff (29/11/2026)

Owner đã nghiệm thu M4 synthetic và giao M5.01–M5.03 theo ASSUMPTIONS §7.6. Local Agent nhận typed selection, gọi các M3/M4 tools được cấp quyền và ghi receipt sau verify. [Bằng chứng theo work item](../artifacts/m5/M5_IMPLEMENTATION_REPORT.md)

### M6 controlled implementation handoff (29/11/2026)

Owner đã nghiệm thu M5 controlled synthetic. M5 §20.2 MET trong local Agent Core scope qua kiểm sink JSON và receipt delivery. M6 giữ paired B3/B4, measured resource accounting và scoped recovery ở synthetic scope. M6.03 optional model vẫn disabled. [Báo cáo M6](../artifacts/m6/M6_IMPLEMENTATION_REPORT.md)

### Public development sequence

[Owner §7.15](ASSUMPTIONS.md#715-owner-decision--public-development-trước-private-production-03122026) ưu tiên phát triển trên public data có quyền phù hợp. Lộ trình theo thứ tự: native reports → hybrid → scanned → adaptive OCR recovery → financial reasoning và analytics → autonomous tool selection và evidence verification → tối ưu tài nguyên theo defect đã đo → independent M8 benchmark. Giữ scope synthetic đã được giao cho các kiểm thử độc lập hiện có. Gold corpus lớn đợi Core đủ năng lực. Giữ M0–M9, DoD và private production requirements trong roadmap.

#### Pilot public native-only đề xuất

1. **Chọn một nguồn.** Giữ ứng viên Owner đã chọn ở §7.14: BCTC hợp nhất HPG 2025 sau kiểm toán, đúng mục công bố issuer **27/03/2026**, một PDF/revision. Scope đề xuất là B01/B02, hai cột in, `debt_ratio` và `gross_margin`, OCR budget 0, local-only. Điều khoản issuer giới hạn việc xem/trích xuất/tải/chia sẻ theo mục đích cá nhân và phi thương mại và yêu cầu attribution. Gate A còn `PENDING` cho mục đích và người sử dụng của FinAgent, cùng các derivative. Cần căn cứ quyền rõ hoặc phép bằng văn bản cho phạm vi chưa được bao phủ. [Danh mục HPG](https://www.hoaphat.com.vn/quan-he-co-dong/bao-cao-tai-chinh) · [Điều khoản HPG](https://www.hoaphat.com.vn/trang/dieu-khoan-su-dung.html)
2. **Ứng viên thay thế nếu không xác lập được quyền HPG.** Sàng lọc báo cáo tài chính hợp nhất VAS đã kiểm toán của Vinamilk cho năm kết thúc 31/12/2024. Đây là ứng viên doanh nghiệp Việt Nam để xem xét các bảng cân đối và kết quả kinh doanh tương ứng; quyền FinAgent, bản issuer đầy đủ, exact revision/SHA và native eligibility vẫn cần xác minh trước mọi xử lý. UKEF là tham chiếu FReM đã từng đề xuất. Pilot này vẫn theo scope doanh nghiệp Việt Nam đến khi Owner và expert quyết định khác. [Công bố VAS của Vinamilk](https://www.vinamilk.com.vn/bao-cao-thuong-nien/bao-cao/2024/doc/en/bctc-vas.pdf#page=1)
3. **Thu nhận có kiểm soát sau grant riêng.** Chốt căn cứ quyền và một approved local unsynced quarantine ở Gate A/B trước khi nhận. Broker/operator được chỉ định thu đúng attachment từ nguồn issuer chính thức, ghi disclosure URI, final URL/redirect, revision, tên file, length, thời điểm, SHA-256, rights/attribution/retention và allowed derivatives. Hash trước mọi dispatch; khác hash hoặc revision thì dừng và review. Lượt quyết định hiện tại chỉ xem metadata/terms. Original bytes, SHA-256 và native eligibility của hai ứng viên chưa xác minh.
4. **Qualification kỹ thuật sau Gate C.** Chỉ khi có evidence isolation của native worker/descendant và grant inspection đúng hash/revision, xác minh native coverage, provenance, page/region, unit/scope/period và các dấu hiệu hybrid/scan. Bất kỳ `HYBRID`, `SCANNED`, `AMBIGUOUS` hoặc thiếu coverage đều đi typed unavailable/review, không bật OCR fallback trong pilot đầu. Technical inspection không cấp admission, publish hoặc verified delivery.
5. **Full pilot sau A–F và G.** Expert duyệt template, numeric profile và exact dependency closure cho hai metric nếu applicable, rồi reviewer độc lập khóa dev oracle có source hash và page/region. Chỉ mở native-only financial pilot sau approval riêng Gate G cho exact source/revision/policy, bounds, người dùng, phép xử lý và sinks. Chạy một đường qua cùng F.6 → store → Kernel/Retrieval → Agent/Final Verifier. Điều kiện thiếu bằng chứng, quyền bị thu hồi hoặc invariant không đạt phải dừng hoặc trả verified abstention. Nguồn dev, revisions, bản trùng gần và derivatives bị loại khỏi M8 holdout. [S.15](SECURITY_POLICY.md#s15-execution-profiles-và-phạm-vi-áp-dụng-gate) · [Oracle và holdout](EVALUATION_DESIGN.md)

#### Capability-first slice và phần triển khai thật còn chờ

Slice hiện tại thực thi qua policy server-side `public-development-fixture-v1`, một authored synthetic source và cùng native→F.6→store→Kernel/Retrieval→Agent/Verifier. Giữ `SnapshotRef.namespace=controlled-synthetic-m3` cho fixture; pin policy trong snapshot và receipt để cô lập grant. 63 schema snapshots và wire behavior synthetic được giữ. Native-only với OCR budget 0 và local verified JSON là scope duy nhất. Các công việc mở workload thật dưới đây cần assignment riêng.

- Default deny và giữ synthetic baseline. Dùng ports/config hiện có ở bootstrap để cấp exact source/hash/revision, approved runtime, root, authorization, route và quotas. Chỉ thay synthetic fence ở đúng call path của pilot. [Catalog](../src/finagent/local_store.py#L130) · [Native worker](../src/finagent/windows_worker.py)
- Trong cùng store, ràng buộc approved root, tenant/source/revision, operation và expiry. Review compatibility delta cho namespace đang literal synthetic trước real publication. Giữ atomic publication/outbox, current authorization trong mọi read/sink và synthetic snapshot format/history. [Store](../src/finagent/financial_store.py#L61) · [SnapshotRef](../src/finagent/contracts/publication.py#L8)
- Bind exact approved template/rules/metric manifest vào Kernel và LocalAgent hiện có. Reuse toàn bộ F.6, numeric/dependency checks, Retrieval, Verifier và receipt. Targeted tests cho wrong hash/revision, stale grants, deny network/FS thật, route không đủ coverage, dependency missing, verified abstain và receipt replay. Không thêm model/dependency khi chưa có defect đã đo và quyền tương ứng. [Kernel](../src/finagent/financial_kernel.py#L96) · [Agent](../src/finagent/agent_core.py#L237) · [F.6](FINANCIAL_KERNEL_DESIGN.md)

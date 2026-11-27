# Development roadmap — milestones và Definition of Done

**Phiên bản:** Master Design Package 3.0 / draft 1 · **Ngày:** 27/11/2026 · **Trạng thái:** đặc tả greenfield đề xuất, chưa triển khai.

**Căn cứ:** V3 §20; S3 contracts; S4 historical decisions (not old gates). ID S1–S5 và V3 xem `SOURCE_REGISTER.md` (trong docs).

## 20. Lộ trình xây dựng lại FinAgent

### 20.1 Nguyên tắc triển khai theo vertical slice

Không viết toàn bộ module rồi mới nối. Tạo đường chạy tối thiểu từ một PDF đến một fact có evidence, một ratio và một câu trả lời local verified. Mở rộng từng lớp với contract tests. Agent phải chạy ngay trên fixture canonical có oracle trước khi OCR hoàn thiện để hai phần phát triển không chặn nhau. OCR observations và financial validation có test độc lập. Không mock kết quả cuối để báo hoàn thành. Gate build khác gate benchmark/production. Thời gian thực hiện phụ thuộc đội ngũ/máy; báo cáo cũ S1 §15 ước tính 30 tuần nhóm 3–4 người, không dùng làm cam kết mới.

### 20.2 Milestones đề xuất và gate

| Milestone | Nội dung và deliverables | Exit gate (dev, không phải KPI tổng quát) |
|---|---|---|
| M0 Rebaseline | Repo mới, source references/hashes, ADR R01–R05, scope, contracts, CI, hardware/license inventory, small fixture datasets, configuration, threat model | Owner approve baseline/gate; schema/registry/AST/import tests; no data loss; source paths/version manifest; no fake GO0 pass |
| M1 Vertical slice native | Safe ingestion, local blob, document/page route, PDFium/pdfplumber, number normalization, simple table/metadata, template fixture, provenance/crop | Native sample + synthetic edge cases round-trip, errors typed; scan route recognized not pretended OCR |
| M2 OCR-on-OCR MVP | Paddle mobile, Tesseract adapters, OCR registry/lineage, cell batching, geometry, worker isolation, baseline resource profiler | Real offline smoke per adapter, independent numeric reading tests, conflict/dash/sign handling, no raw egress; no full benchmark claim |
| M3 Financial understanding | B01/B02/B03 mappings, period/unit/scope, S8 rules, repair candidates, review API/CLI, append-only store/publish, snapshot | Fixture/real dev checked cases, mutations and missing/block semantics, store atomic; review trace; no auto-gold |
| M4 Analytics + retrieval | 15 ratio, variants, Piotroski/trend, applicability, BM25/structured retrieval, local evidence, B09 support incrementally | Exact manual/fixture oracles, kernel pure, scope/period filters, provenance; Assessment gated |
| M5 Agent core | Single local planner/ToolRegistry, evidence requirements, recovery orchestration, Gate, template composer, renderer/Verifier, structured output | End-to-end PDF→fact→ratio→answer; unanswerable tests; no external APIs needed; all sinks verified |
| M6 Adaptive optimization | Structural engine on demand, cache/worker warm pool, lease scheduler, adaptive crop/DPI, fault recovery; Docling/advanced as justified | Dev ablation resource + accuracy/coverage, tests no trust downgrade; optional features disabled if no benefit |
| M7 Gateway + API hardening | Mock then provider adapters subject to keys, value-blind, egress, quota, fairness, local fallback, /v1 job/events, export, Office/URL/text, minimal review UI if needed | Contract/security suite, live tests separately NOT_RUN when no keys; no raw egress; restart/retry; feature scopes explicit |
| M8 Independent benchmark | Freeze rights-reviewed holdout, independent labels/questions, run selected pipeline and ablation, report metrics and CI | KPI evidence and owner acceptance; report failures honestly; no tuning holdout; evaluate Assessment separately |
| M9 Release & extensions | Production readiness/security/retention, accepted supported templates/hardware, documented limitations, UI professional, sector packs later | No critical security/data issues, release approval; internal research use remains until commercial rights review |

M1–M5 can develop partly in parallel by using ports and fixtures. M2 chỉ tích hợp sau M0 duyệt baseline và model artifact review; M8 benchmark is mandatory before verified product claims, not before first code. Use a tiny checked dev set from rights-cleared reports as soon as available, not zero labels. M6 optimization from measured bottlenecks; do not integrate eight models at once. M7 optional providers need not block core local, but report provider functionality unverified. M9 deployment release not automatic from benchmark score.

### 20.3 Suggested repository structure

```text
finagent/
  contracts/             # shared immutable DTOs, IDs, policy context, ports
  policy/                # versioned registry.bundle and PolicyResolver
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
    contracts/           # proposed local OCR DTOs, lineage, task specs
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

Tên thư mục là đề xuất; không tạo implementation trùng lặp của registry/ports. Use composition root to inject adapters. Không chuyển hoặc tái sử dụng mã nguồn cũ; chỉ tham khảo đặc tả và bài học thiết kế. Keep old artifacts immutable outside new runtime data. Separate model bundle optional installs from application dependencies; reproducible locks, no secrets in repo.

### 20.4 Work item template for coding Agent (Claude Code or other)

Mỗi tác vụ phải ghi: ID/milestone, mục tiêu, tham chiếu nguồn và giả định, phạm vi được phép/bị cấm, hợp đồng input/output, file được sửa, quyền dữ liệu, bộ test, tiêu chí nghiệm thu, xử lý lỗi, phụ thuộc và artifact evidence. Before code: read current baseline/ADR/schema/registry and inspect repo; report conflicts. Implement smallest coherent slice, run targeted and regression tests, report commands/exits and changed files. No modifying gold/expected results to pass. No changing financial semantics or frozen schema without ADR. No installing global packages or sending files outside. If missing permission/key/model/data, mark NOT_RUN/BLOCKED, not PASS. Update `PROGRESS.md`, test plan and docs; include known limitations, unresolved cases and next dependent work. Only owner can approve baseline, gold, gate, policy, data usage and release.

**Definition of Done per module:** typed contract + implementation + error paths + unit/property/contract tests + integration where dependent + resource/security checks as applicable + trace/metrics + versioned config + docs + evidence of actual execution. Mock-only != module complete. **Definition of Done per milestone:** all mandatory items done or explicit accepted scope exception with reason; no unresolved critical data/security errors; regression passes; artifact manifest and owner gate decision. Mark test `PASS/FAIL/NOT_RUN/BLOCKED` separately from module/milestone status.

---

## P. Work breakdown có thứ tự (không phải ước tính thời gian)

| ID | Work item | Depends on | Deliverable/verification |
|---|---|---|---|
| M0.01 | Baseline review + ADR R01–R05 | design docs | owner scope, decisions, no old repo code or gate |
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

Read README, CLAUDE, PRE_PROJECT_REPORT and all domain designs; inventory only the new folder; report contradiction IDs, missing decisions and proposed M0.01–.04 acceptance. Do not install packages or generate implementation until owner authorizes that work item. A request to "build from scratch" does not authorize sending reports, activating paid providers, downloading all OCRs or silently approving financial bands. Every milestone changes only in-scope files; update docs when contract changes via ADR, run regression and report untested items. No time promises before actual project sizing.

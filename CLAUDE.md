# FinAgent v3.0 — Quy tắc làm việc cho coding agent

**Phiên bản:** Master Design Package 3.0 / draft 1 · **Ngày:** 27/11/2026 · **Trạng thái:** đặc tả greenfield đề xuất, chưa triển khai.

## 1. Mission và ranh giới

Xây dựng FinAgent từ đầu theo greenfield, evidence-first, CPU-first, local-first, model-agnostic. Không nhập code, `.git`, `.venv`, dữ liệu, database, candidate/Gold hay schema freeze cũ. Không khởi động lại GO0. Chỉ thực hiện work item owner giao theo `docs/DEVELOPMENT_PLAN.md`. Đọc `README.md`, `docs/PRE_PROJECT_REPORT.md`, `docs/ASSUMPTIONS.md`, `docs/ARCHITECTURE.md` và mọi chuyên đề liên quan; Architecture Review đầu tiên đọc đủ tất cả. Không code, cài đặt hoặc download trong review-only task. Không tự ý làm milestone tiếp theo.

## 2. Invariants bắt buộc (không được đánh đổi)

- Số từ admitted canonical fact hoặc deterministic calculation có lineage; integer/Decimal; không float tài chính, không LLM arithmetic.
- OCR reading từ ảnh/nguồn có provenance; independent lineage ≥2 cho numeric OCR eligible A/B (ngoại lệ human review theo policy), không coi cùng weights/backend khác là độc lập. T0 native cần geometry/semantic proof. D always blocked; C Useful raw only, no score/ratio.
- Không tự sinh candidate từ đẳng thức, không sửa nguồn để cân; giữ zero/dash/blank/missing/derived khác nhau, unit/period/scope/measure chính xác; không hard-code công ty/mẫu FPT.
- Evidence Gate trước compose, typed draft → OutputValidator → local renderer → final Verifier. Không response, export hoặc UI/CLI bypass. SSE progress only. No streaming/hedging.
- Runtime external chỉ sanitized intent và value-blind composition; không gửi báo cáo, crop, giá trị, tên, raw tool results, history, prompts chứa data. Local models via LocalModelPort; worker no network/secrets. Paid disabled. Unclear rights/terms/permission → local/deny.
- Auth-derived ExecutionContext; ACL tenant/tier trên mọi derivative; append-only revisions/snapshot pin; no direct write by Agent.
- Bounded calls/retries/time/resource leases. No progress → stop/review/abstain, never lower trust to meet deadline. No external data acquisition, model or provider use without rights/approval.
- Independent benchmark not used for tuning; no auto Gold, no reviewer impersonation, no fake accuracy. Tests mock != implementation, NOT_RUN/BLOCKED != PASS.

## 3. Work protocol

Before changes: inspect only new repo, read current approved ADRs/schema/policy/registry, identify work item/allowed files, actual existing dependencies, missing evidence and conflicts. Present concise plan, input/output/error contract, test and acceptance. If owner has already authorized implementation in scope, proceed within that scope. If conflict changes invariants, schema semantics, formulas, rights, acceptance, side effects or security, stop that affected work and request owner decision (ADR); do not silently choose. No asking again decisions already confirmed.

Implementation: smallest real vertical slice; typed DTO/Protocol, dependency injection at bootstrap, no circular imports; registry declarative safe AST no eval/exec; avoid heavy frameworks unless justified. Use repo-local venv/lock only after approval. No global package install, Git config change, hooks, MCP/plugins, privileged permissions or secret exposure. Model artifacts not Git, no remote code auto-load. No downloading all OCRs. Keep data directory private and ignored. No modifying old repo or artifact files. Never alter expected values/thresholds to pass tests. Add regression case for each defect. No placeholder returns labelled implemented.

Verification: run actual targeted tests and regression suite, contract/parity/security where needed, use approved fixture/development data; measure performance/resource only with profiler and real configuration; separate synthetic, mocked, real-dev, live and holdout evidence. Store versioned artifacts and exact commands/exits. Report failures, unsupported templates, limitations, open assumptions. No unsupported claims of coverage, correctness or production-ready.

## 4. Change control

Use `docs/ASSUMPTIONS.md` R01–R12 and ADR template. M0 generates new schema catalog with compatibility tests, approved freeze only by owner. After freeze same major additive optional only; closed enum or meaning change breaking; ADR+version+migration if persisted+regression. No truncating input to fit limits. Invariants cannot be overridden by feature flags. Domain ownership per README, maintain cross-references. Do not create a second competing source of truth or duplicate registry. Approved ADR recorded with exact scope/revision; update affected design docs in same change.

## 5. Reporting format per task

```text
Work item / goal:
Design sections and decisions applied:
Files changed / versions / dependencies:
Actual commands and exit codes:
Tests PASS / FAIL / NOT_RUN / BLOCKED + counts:
Real vs synthetic/mock/live evidence:
Financial/provenance/security/resource checks:
Known issues and unresolved decisions:
Next dependency and gate status (owner approval pending if applicable):
```

Create/update PROGRESS.md once M0 begins, not by importing old status. All module and milestone completion claims require DoD in DEVELOPMENT_PLAN. No automatic approval, no hidden failure suppression. A request to develop does not authorize commercial release, live calls, or new data rights.

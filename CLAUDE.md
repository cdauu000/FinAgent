# FinAgent v3.0 — Quy tắc làm việc cho coding agent

**Phiên bản:** Master Design Package 3.0 / standalone draft · **Ngày:** 28/11/2026 · **Trạng thái:** M0 accepted theo conditional owner scope; M1 controlled implementation chờ review, future designs draft; real-input gate BLOCKED.

## 1. Mission và ranh giới

Xây dựng FinAgent từ đầu theo greenfield, evidence-first, CPU-first, local-first, model-agnostic. Chỉ thực hiện work item owner giao theo `docs/DEVELOPMENT_PLAN.md`. Đọc `README.md`, `docs/PRE_PROJECT_REPORT.md`, `docs/ASSUMPTIONS.md`, `docs/ARCHITECTURE.md` và mọi chuyên đề liên quan; Architecture Review đầu tiên đọc đủ tất cả. Không code, cài đặt hoặc download trong review-only task. Không tự ý làm milestone tiếp theo.

## 2. Invariants bắt buộc (không được đánh đổi)

- Số từ admitted canonical fact hoặc deterministic calculation có lineage; integer/Decimal; không float tài chính, không LLM arithmetic.
- OCR reading từ ảnh/nguồn có provenance; independent lineage ≥2 cho numeric OCR eligible A/B (ngoại lệ human review theo policy), không coi cùng weights/backend khác là độc lập. T0 native cần geometry/semantic proof. C chỉ source viewer/review có quyền; C/D không Kernel/financial claims trong mọi mode, kể cả Useful. Predicate FINANCIAL F.6.
- Không tự sinh candidate từ đẳng thức, không sửa nguồn để cân; giữ zero/dash/blank/missing/derived khác nhau, unit/period/scope/measure chính xác; không hard-code theo doanh nghiệp hoặc một mẫu biểu.
- Evidence Gate trước compose, Closed Draft Grammar không free prose (AGENT A.4) → offline OutputValidator → local renderer → final Verifier. Không response, export hoặc UI/CLI bypass. SSE progress only. No streaming/hedging.
- Runtime external chỉ sanitized intent và value-blind composition; không gửi báo cáo, crop, giá trị, tên, raw tool results, history, prompts chứa data. Local models via LocalModelPort; worker no network/secrets. Paid disabled. Unclear rights/terms/permission → local/deny.
- Auth-derived ExecutionContext; current authorization kiểm lại dù calculation policy pinned (SECURITY S.4); ACL mọi derivative; multi-period manifest/revision append-only (DATA_MODEL D.7); no direct write by Agent.
- Bounded calls/retries/time/resource leases. No progress → stop/review/abstain, never lower trust to meet deadline. No external data acquisition, model or provider use without rights/approval.
- Independent benchmark not used for tuning; no auto Gold, no reviewer impersonation, no fake accuracy. Tests mock != implementation, NOT_RUN/BLOCKED != PASS.

## 3. Work protocol

Before changes: inspect the project workspace, read current approved ADRs/schema/policy/registry, identify work item/allowed files, actual existing dependencies, missing evidence and conflicts. Present concise plan, input/output/error contract, test and acceptance. If owner has already authorized implementation in scope, proceed within that scope. If conflict changes invariants, schema semantics, formulas, rights, acceptance, side effects or security, stop that affected work and request owner decision (ADR); do not silently choose. No asking again decisions already confirmed.

Implementation: smallest real vertical slice; typed DTO/Protocol, dependency injection at bootstrap, no circular imports; registry declarative safe AST no eval/exec; avoid heavy frameworks unless justified. Use repo-local venv/lock only after approval. No global package install, Git config change, hooks, MCP/plugins, privileged permissions or secret exposure. Model artifacts not Git, no remote code auto-load. No downloading all OCRs. Keep data directory private and ignored. Never alter expected values/thresholds to pass tests. Add regression case for each defect. No placeholder returns labelled implemented.

Verification: run actual targeted tests and regression suite, contract/parity/security where needed, use approved fixture/development data; measure performance/resource only with profiler and real configuration; separate synthetic, mocked, real-dev, live and holdout evidence. Store versioned artifacts and exact commands/exits. Report failures, unsupported templates, limitations, open assumptions. No unsupported claims of coverage, correctness or production-ready.

## 4. Change control

Use `docs/ASSUMPTIONS.md` R01–R12 và docs/adr records. M0.01 design resolution đã bàn giao; dùng RESOLUTION_MATRIX, không review toàn bộ lại khi chưa có thay đổi trọng yếu. M0.03 chỉ implement/freeze subset cần M1/M2 theo DEVELOPMENT_PLAN P.4.2; future contracts draft, compatibility tests và freeze theo owner scope. After freeze same major additive optional only; closed enum or meaning change breaking; ADR+version+migration if persisted+regression. No truncating input to fit limits. Invariants cannot be overridden by feature flags. Domain ownership per README, maintain cross-references. Do not create a second competing source of truth or duplicate registry. Approved ADR recorded with exact scope/revision; update affected design docs in same change.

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

Create/update PROGRESS.md once M0 begins. All module and milestone completion claims require DoD in DEVELOPMENT_PLAN. No automatic approval, no hidden failure suppression. A request to develop does not authorize commercial release, live calls, or new data rights.

### FinAgent — Core-First Development Philosophy

Trong giai đoạn hiện tại, FinAgent tập trung xây dựng nền tảng cốt lõi có kiến trúc khoa học, dữ liệu đáng tin cậy, năng lực phân tích tài chính chuyên sâu và khả năng tự chủ sử dụng công cụ.

Dự án ưu tiên chiều sâu thay vì chiều rộng, chất lượng thay vì số lượng tính năng, năng lực thực tế thay vì các chỉ số thành tích hình thức.

Agent phải có khả năng tự hiểu nhiệm vụ, lập kế hoạch, lựa chọn công cụ, truy xuất dữ liệu, kiểm chứng thông tin, phát hiện sai sót, thực hiện phân tích tài chính và đưa ra kết luận có bằng chứng.

LLM không thay thế công cụ tính toán, hệ thống kiểm chứng hay nguồn dữ liệu chính thức.

Mọi thành phần cốt lõi phải có hợp đồng rõ ràng, có khả năng kiểm thử độc lập, truy xuất nguồn gốc, xử lý lỗi, kiểm soát quyền hạn và mở rộng có kiểm soát.

Việc gán nhãn quy mô lớn và benchmark diện rộng có thể được thực hiện ở giai đoạn phù hợp sau khi hệ thống đủ năng lực, nhưng không được loại bỏ các yêu cầu về kiểm thử, tính chính xác và độ tin cậy trong quá trình phát triển.

Chỉ xem xét mở rộng nghiệp vụ khi nền tảng cốt lõi đã được kiểm chứng bằng dữ liệu thực tế và benchmark độc lập.

**Build the Core. Strengthen the Core. Verify the Core. Then Expand.**

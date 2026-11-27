# FinAgent v3.0 — Master Design Package

**Phiên bản:** Master Design Package 3.0 / draft 1 · **Ngày:** 27/11/2026 · **Trạng thái:** đặc tả greenfield đề xuất, chưa triển khai.

**Evidence-first Autonomous Financial Intelligence Agent powered by Adaptive Multi-tier OCR.**

Bộ thiết kế cho repository mới hoàn toàn: chỉ có Markdown và `.gitignore`, không source code, database, virtualenv, model weights, corpus, nhãn vàng, Git history hay schema freeze từ phiên bản cũ. Đây là baseline đề xuất, không phải phần mềm hoạt động. Định hướng greenfield và OCR-on-OCR đã được chọn; M0 review kỹ thuật trước khi code.

## 1. Bắt đầu từ đây

1. Giải nén các file trong folder gói vào một folder/repository mới, tách khỏi dự án cũ. Không merge với source code cũ.
2. Mở folder mới bằng Claude Code, yêu cầu đọc README, CLAUDE và toàn bộ `docs/` theo thứ tự dưới đây.
3. Thực hiện Architecture Review, thống nhất R01–R05/M0.01 và lập kế hoạch M0; chỉ bắt đầu implementation khi được giao việc. Chưa cần OCR download, API keys hay corpus lớn.
4. Triển khai M0–M9 theo `DEVELOPMENT_PLAN.md`. Benchmark độc lập ở M8; build vẫn dùng fixture và sample dev nhỏ đã kiểm. Không tự tuyên bố PASS.

## 2. Tài liệu và quyền sở hữu đặc tả

| File | Phạm vi có thẩm quyền | Đọc khi |
|---|---|---|
| [PRE_PROJECT_REPORT](docs/PRE_PROJECT_REPORT.md) | Tổng hợp định hướng, yêu cầu, rationale, catalog tham khảo | tất cả |
| [ARCHITECTURE](docs/ARCHITECTURE.md) | Module DAG, interfaces, API, job/events, composition | M0–M9 |
| [OCR_ARCHITECTURE](docs/OCR_ARCHITECTURE.md) | T0–T4, S0–S10, adapter, quality/lineage/recovery/resources | M1–M3, M6 |
| [DATA_MODEL](docs/DATA_MODEL.md) | DTO, source/canonical/revision, units/periods, persistence | M0–M5 |
| [FINANCIAL_KERNEL_DESIGN](docs/FINANCIAL_KERNEL_DESIGN.md) | Templates/rules, formulas/variants/assessment | M3–M4 |
| [AGENT_CORE_DESIGN](docs/AGENT_CORE_DESIGN.md) | Planner/tools/retrieval, recovery, Gate, Verifier | M4–M5 |
| [LLM_GATEWAY_DESIGN](docs/LLM_GATEWAY_DESIGN.md) | external intent/compose, typed payload, quota/terms/fallback | M7 |
| [SECURITY_POLICY](docs/SECURITY_POLICY.md) | ACL, tiers, egress, artifact rights, security limits, release | tất cả |
| [EVALUATION_DESIGN](docs/EVALUATION_DESIGN.md) | Test and benchmark protocol/metrics | M0–M8 |
| [DEVELOPMENT_PLAN](docs/DEVELOPMENT_PLAN.md) | Milestones, work items, DoD and acceptance | tất cả |
| [ASSUMPTIONS](docs/ASSUMPTIONS.md) | Decisions/status, ADR, pending parameters | tất cả |
| [EXTENSION_DESIGN](docs/EXTENSION_DESIGN.md) | Sector packs, industry, multi-agent and extensions | M9+ |
| [UI_UX_DESIGN](docs/UI_UX_DESIGN.md) | UI workflow and state presentation | M7 optional/M9 |
| [SOURCE_REGISTER](docs/SOURCE_REGISTER.md) | Source hashes and traceability (historical evidence) | architecture review |
| [CLAUDE](CLAUDE.md) | Coding agent work rules | every work item |

Precedence: latest explicit owner decisions and approved ADRs → invariants/privacy/financial integrity → domain-specific design files above → master report narrative and historical source catalogs. `ASSUMPTIONS` records statuses; no file can override a hard invariant without approved ADR. If a conflict exists, flag it; do not choose silently or use historical text to bypass policy. Source IDs S1–S5 and A-IDs refer to materials archived outside this repo, not missing code files. New specs are logical proposals; schema names/ports/enum examples are not generated or frozen. No old GO0 or Phase0–6 gate applies to this repo. M0–M9 is the active roadmap.

## 3. Initial repository

```text
FinAgent/
  README.md
  CLAUDE.md
  .gitignore
  docs/
    PRE_PROJECT_REPORT.md
    ARCHITECTURE.md
    OCR_ARCHITECTURE.md
    DATA_MODEL.md
    FINANCIAL_KERNEL_DESIGN.md
    AGENT_CORE_DESIGN.md
    LLM_GATEWAY_DESIGN.md
    SECURITY_POLICY.md
    EVALUATION_DESIGN.md
    DEVELOPMENT_PLAN.md
    ASSUMPTIONS.md
    EXTENSION_DESIGN.md
    UI_UX_DESIGN.md
    SOURCE_REGISTER.md
```

Create `src/finagent/`, `config/`, `schemas/`, `models/` (manifest only), `tests/`, `eval/` and operational artifacts as needed at corresponding milestone. No scaffold now. Python 3.11+ candidate, version pins after M0 verification. CPU-first/GPU-optional; provider disabled offline until M7 review. Core corporate Vietnam B01/B02/B03/B09 supported templates only, 15 ratios + reference variants, Piotroski, Trend, assessment gated, local retrieval, bounded single Agent. No bank/IFRS/full SME/multi-agent/market prices/recommendations in core. No OCR training from scratch.

## 4. Prompt mở đầu (Architecture Review only)

```text
Đọc README.md, CLAUDE.md và toàn bộ docs/*.md của FinAgent v3.0.
Đây là repo greenfield, không đọc/chép source code cũ, không cài dependency,
không gọi API, không tải OCR/data và chưa viết code. Hãy đối chiếu invariants,
module contracts, OCR-on-OCR lineage/resource/admission, data/financial rules,
Agent recovery/Gate/Verifier, privacy và M0–M9. Liệt kê conflict có file/section,
assumptions cần xác minh, dependency graph và đề xuất kế hoạch M0.01–M0.04,
tiêu chí nghiệm thu và file cần tạo. Không tự phê duyệt ADR hay đánh dấu PASS.
Đợi chủ dự án quyết định phạm vi M0 trước khi triển khai.
```

## 5. Trạng thái

Thiết kế được soạn, chưa có code/test/benchmark/hardware probe. Các engine là ứng viên, không kết luận độ chính xác, tốc độ hoặc RAM. Model/data rights và provider account cần review riêng. Gói không kèm `.git` hoặc thông tin bí mật. Chỉ phát hành sản phẩm sau benchmark độc lập, security/readiness và owner approval.

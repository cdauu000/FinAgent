# FinAgent — Controlled M7 Gateway, Jobs and Security

**Evidence-first Autonomous Financial Intelligence Agent powered by Adaptive Multi-tier OCR-on-OCR T0–T5.**

Owner đã nghiệm thu M7 controlled synthetic và giao P0 readiness closure. M7 có Gateway mock value-blind, SQLite jobs, API `/v1` in-process, CLI synthetic và verified JSON export. Real-input processing vẫn BLOCKED. [Báo cáo M7](artifacts/m7/M7_IMPLEMENTATION_REPORT.md) · [Quyết định owner §7.9](docs/ASSUMPTIONS.md#79-owner-decision--m7-controlled-acceptance-and-p0-prototype-29112026)

Hướng phát triển hiện hành ưu tiên tài liệu public có quyền phù hợp để hoàn thiện và kiểm chứng Core trước private production. Pilot nhận PDF thật vẫn cần các gate theo workload và quyền thực thi riêng. [Quyết định Owner §7.15](docs/ASSUMPTIONS.md#715-owner-decision--public-development-trước-private-production-03122026) · [Scope pilot](docs/DEVELOPMENT_PLAN.md#public-development-sequence)

## 1. Chạy nền tảng hiện tại

Môi trường đã kiểm: Windows11 AMD64, CPython3.12.10 x64, uv0.13.7. Runtime Pydantic2.14.4, pypdfium2 5.15.2/PDFium và Pillow13.0.0; dev pytest/coverage/setuptools pin trong uv.lock. Tổng16 third-party distributions + FinAgent; [dependency inventory](artifacts/native/DEPENDENCY_INVENTORY.json). Không global site packages, OCR/provider/DB stack.

```powershell
.venv\Scripts\python.exe tools\quality_gate.py
```

Manual offline gate kiểm lock/dependencies, fixture manifests, draft schema snapshots và regression M0–M7. Lệnh `.venv\Scripts\python.exe tools\quality_gate.py --m7-targeted` chạy các ca liên quan M7. Mỗi run lưu riêng trong `artifacts/m7/runs`. CLI synthetic dùng `.venv\Scripts\python.exe tools\m7_app.py --help`. [Run commands và evidence](artifacts/m7/RUN_INDEX.json)

Tái tạo offline cần package cache đã có: dùng interpreter3.12.10 hiện có, uv venv trong workspace, đặt UV_PROJECT_ENVIRONMENT cho process hiện tại rồi uv --cache-dir cache/uv sync --locked --offline --link-mode copy. Môi trường sạch cache/m1-repro-copy đã được kiểm; commands/checks và lỗi truy cập file của lần sync/default-link trước được ghi trong [M1 report](artifacts/native/M1_IMPLEMENTATION_REPORT.md). Gate không tự tải khi thiếu cache. Không hosted CI/Codex lifecycle hooks/global tool configuration.

Profiling thủ công: `.venv\Scripts\python.exe tools\profile_native.py` chỉ dùng catalog synthetic trong tests/fixtures/native; không nhận arbitrary real PDF. [Resource profile](artifacts/native/RESOURCE_PROFILE.json) tách fresh worker/same-process samples; không tuyên bố OS cache cold hoặc OCR benchmark.

### Phiên kiểm thử tương tác cho Owner

Chạy trong PowerShell tại thư mục FinAgent. `init` tạo một snapshot từ fixture `analysis`, có báo cáo hai kỳ, thuyết minh và các dòng cầu nối lợi nhuận sang CFO. Chọn `--fixture basic` nếu muốn mẫu nhỏ hơn. Workspace giữ snapshot đã tạo để có thể mở lại shell.

```powershell
$dev = 'm7-' + [guid]::NewGuid().ToString('N').Substring(0,12)
.venv\Scripts\python.exe -B tools\m7_app.py $dev init --fixture analysis
if ($LASTEXITCODE -eq 0) { .venv\Scripts\python.exe -B tools\m7_app.py $dev shell }
```

Nhập câu hỏi tiếng Việt hoặc tiếng Anh. `/periods` hiển thị kỳ từ snapshot. `/use current`, `/use flow` và `/use stock` chọn kỳ cho câu tiếp theo. Dùng `/reason` trước câu so sánh nhiều chỉ tiêu hoặc yêu cầu tính cầu nối, và `/why` trước câu hỏi vì sao một chỉ tiêu tăng hoặc giảm. Câu hỏi ngoài phạm vi hoặc thiếu căn cứ có thể trả `CLARIFICATION` hoặc `ABSTAIN`.

`/evidence` mở trace và trích dẫn của câu vừa trả lời. `/verify` đọc lại receipt gần nhất theo kỳ của câu hỏi đó. Ở `/why`, `FINANCIAL_MOVEMENT` là phạm vi receipt định lượng. Thuyết minh đi kèm có bằng chứng riêng. `/help` liệt kê lệnh và `/quit` thoát.

Shell hiện cấp quyền cho `AUTHORED_DEV`. `--source-mode historical` và `--source-mode actual` trả `UNAVAILABLE`. Có thể ghim snapshot bằng cách truyền SHA-256 sau `shell`. Chạy trong terminal để xem tóm tắt, hoặc chuyển đầu vào UTF-8 qua stdin để nhận JSON từng dòng. [CLI](tools/m7_app.py)

## 2. Quyền sở hữu đặc tả

| Nguồn | Có thẩm quyền về |
|---|---|
| [ARCHITECTURE](docs/ARCHITECTURE.md) | Module boundaries/ports, API/job/events; §11.6 fencing/cancel |
| [DATA_MODEL](docs/DATA_MODEL.md) | Shared DTOs, geometry/ContextBinding/SupportSet/numeric/snapshot/source authority; D.9 implemented M0 subset |
| [OCR_ARCHITECTURE](docs/OCR_ARCHITECTURE.md) | T0–T5/S0–S10, adapters/lineage/qualification/render/resource policies |
| [FINANCIAL_KERNEL_DESIGN](docs/FINANCIAL_KERNEL_DESIGN.md) | Admission predicate/rule impact, templates/definitions/variants, Piotroski/Trend/Assessment gates |
| [AGENT_CORE_DESIGN](docs/AGENT_CORE_DESIGN.md) | Planner/tools/retrieval/recovery/Gate, semantic claims/closed grammar/receipt |
| [LLM_GATEWAY_DESIGN](docs/LLM_GATEWAY_DESIGN.md) | External whitelist/permits, shared account quota/terms/fallback |
| [SECURITY_POLICY](docs/SECURITY_POLICY.md) | Current auth/rights/isolation/storage; S.7–S.8 M0 precheck/threat-to-test |
| [EVALUATION_DESIGN](docs/EVALUATION_DESIGN.md) | Build/dev/holdout/truth/metrics; E.5 synthetic fixture/oracle protocol |
| [DEVELOPMENT_PLAN](docs/DEVELOPMENT_PLAN.md) | M0–M9 work items/DoD; P.3 reference use-plan giữ nguyên; P.4 implemented scope |
| [ASSUMPTIONS](docs/ASSUMPTIONS.md) | Decision/status register R01–R12 và remaining approvals |
| [EXTENSION_DESIGN](docs/EXTENSION_DESIGN.md), [UI_UX_DESIGN](docs/UI_UX_DESIGN.md) | Future extensions/packs/UI; không foundation dependencies |
| [PRE_PROJECT_REPORT](docs/PRE_PROJECT_REPORT.md) | Product/rationale tổng quan, dẫn canonical owners |
| [RESOLUTION_MATRIX](docs/RESOLUTION_MATRIX.md) | AR/RF dispositions và RDP scenarios; partial foundation evidence riêng full runtime |
| [ADRs](docs/adr/README.md) | ADR-0001 confirmed direction; ADR-0002 PROPOSED details, chưa approve toàn bộ |
| [CLAUDE](CLAUDE.md), [PROGRESS](PROGRESS.md) | Work protocol và observed execution status |

Thứ tự: latest owner decisions/approved ADR → hard financial/security invariants → canonical specialist docs → tổng quan. [schemas/manifest.json](schemas/manifest.json) phản ánh subset thực hiện, **IMPLEMENTED_UNREVIEWED version0.1.0**, không owner approval/freeze. Thay schema meaning sau review phải compatibility/version/migration theo applicable scope. Không duplicate registry hoặc master design.

## 3. Repository thực tế

```text
src/finagent/
  contracts/                 # M0 shared + consumed M1 transport
  registry.py                # bounded strict JSON/ref/hash/ancestry validation
  local_store.py             # controlled ingestion, immutable blobs, local jobs/auth grants
  native_numbers.py          # explicit locale + semantic role normalization
  native_pdf.py              # PDFium inspect/extract/route/render/crop/simple tables
  windows_worker.py          # actual Job Object + supervisor; not full sandbox
  native_worker_main.py      # bounded typed private IPC entry
  native_service.py          # actual store/job/worker/publish consumer
  ocr_coordinator.py         # committed native → fresh bound task, immutable checkpoints
  ocr_resources.py           # one sequential slot, shared parent budget/reclaim fence
  ocr_adapters.py            # gated actual Paddle/Tesseract synthetic calls; candidate only
  ocr_worker.py, ocr_worker_main.py # fixed private IPC and Windows supervisor
  financial_inputs.py        # verified committed checkpoint and crop reader
  statements.py              # synthetic layout, context resolution and signed-sum DSL
  financial_validation.py    # F.6 candidate and dependency evaluation
  financial_store.py         # publish, inspect/review, pinned read and outbox
  manifest.py                # availability and snapshot selection with cutoff
  financial_kernel.py        # synthetic ratio catalog and exact dependency evaluation
  financial_analysis.py      # Piotroski components, Trend and Assessment gate
  evidence_retrieval.py      # SQLite projection, structured filters and local BM25
  agent_tools.py             # local intent and typed allowlisted tools
  agent_core.py              # planner, shared budget, repin and evidence gate
  agent_output.py            # closed draft, canonical JSON, verifier and receipt
  gateway.py                 # typed value-blind local mock and shared quotas
  agent_jobs.py              # SQLite lease, events and verified result delivery
  local_api.py               # in-process /v1 boundary, server-owned context
config/foundation.synthetic.json
config/ocr.candidates.json   # exact artifact candidates; none production-qualified
schemas/manifest.json, draft/
tests/                       # regressions + M2 guards/faults and authored image/PDF oracles
tools/
  quality_gate.py
  schema_catalog.py          # --check read-only; --write chỉ regenerate unreviewed drafts
  check_fixtures.py
  check_native_fixtures.py
  profile_native.py
  profile_ocr.py             # manual unavailable-worker/fault profile, no SDK execution
  check_ocr_fixtures.py
  acquire_approved_ocr.py    # manual, exact acquisition authority only; not called by gate
pyproject.toml, uv.lock, .python-version
docs/                        # canonical design + ADR
PROGRESS.md
```

.venv/cache/artifacts được ignore. M3 lưu database synthetic trong cache/test-temp. Contract subset được triển khai có status trong schema manifest.

## 4. Security và readiness

Repository nằm trong OneDrive: .gitignore không chặn sync. M0/M1 chỉ dùng authored synthetic data/public dependency cache; không real/private runtime data mới. Real source/temp/crops/cache cần approved unsynced storage + rights/ACL/encryption/retention policy. D:\FinAgentRuntime chưa được authorize tạo/use; chưa di chuyển repo/thay OneDrive/OS settings.

**Untrusted-document processing NOT_READY:** Job memory/process limits, environment isolation và supervisor timeout/cancel/fencing đã có actual synthetic tests. Restricted identity chưa đạt; filesystem/network confinement NOT_ENFORCED. Chưa parse/render reference PDF trong M1/M2. Chi tiết tại [SECURITY S.10/S.11](docs/SECURITY_POLICY.md). Không model qualification hoặc financial admission từ native candidates/NEEDS_OCR.

## 5. Handoff và việc tiếp theo

[M1 Implementation Report](artifacts/native/M1_IMPLEMENTATION_REPORT.md) có changes/commands/tests/resource/limits và GO/NO_GO; [M0 acceptance](artifacts/native/M0_ACCEPTANCE.json) giữ targeted handoff evidence. [PROGRESS](PROGRESS.md) ghi trạng thái hiện tại; foundation report cũ là lịch sử.

Full M2 exit NO_GO, full M3/M4 DoD BLOCKED và full M6 DoD PENDING. Gate real-development A–G và đề xuất Windows isolation P0 ở [gói quyết định M7](artifacts/m7/REAL_DEVELOPMENT_DECISIONS.md).

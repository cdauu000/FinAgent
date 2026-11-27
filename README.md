# FinAgent — M1 Native Document Intelligence

**Evidence-first Autonomous Financial Intelligence Agent powered by Adaptive Multi-tier OCR-on-OCR T0–T5.**

FinAgent là dự án độc lập xây từ đầu, CPU-first/GPU-optional/local-first/model-agnostic. M0 Project Foundation đã đạt conditional owner acceptance sau targeted checks. Repository có **M0 foundation và M1 ingestion/stores/worker/native PDF/render/geometry/number/table/OCR-handoff source và tests thực** trong controlled synthetic scope. M1 chờ owner review; real-input gate BLOCKED, chưa OCR runtime, financial admission/Kernel/Agent.

## 1. Chạy nền tảng hiện tại

Môi trường đã kiểm: Windows11 AMD64, CPython3.12.10 x64, uv0.13.7. Runtime Pydantic2.14.4, pypdfium2 5.15.2/PDFium và Pillow13.0.0; dev pytest/coverage/setuptools pin trong uv.lock. Tổng16 third-party distributions + FinAgent; [dependency inventory](artifacts/native/DEPENDENCY_INVENTORY.json). Không global site packages, OCR/provider/DB stack.

```powershell
.venv\Scripts\python.exe tools\quality_gate.py
```

Manual offline gate kiểm lock/dependencies, M0/M1 fixture/oracle manifests,51 unreviewed schema snapshots và toàn bộ M0 regression + M1 tests thực. Test collection rỗng hoặc failure trả nonzero; không tự install/download/network call. Commands/JUnit/coverage ở [artifacts/native](artifacts/native/QUALITY_GATE.json); M0 acceptance evidence được giữ riêng. **Code coverage không là OCR accuracy hoặc benchmark.**

Tái tạo offline cần package cache đã có: dùng interpreter3.12.10 hiện có, uv venv trong workspace, đặt UV_PROJECT_ENVIRONMENT cho process hiện tại rồi uv --cache-dir cache/uv sync --locked --offline --link-mode copy. Môi trường sạch cache/m1-repro-copy đã được kiểm; commands/checks và lỗi truy cập file của lần sync/default-link trước được ghi trong [M1 report](artifacts/native/M1_IMPLEMENTATION_REPORT.md). Gate không tự tải khi thiếu cache. Không hosted CI/Codex lifecycle hooks/global tool configuration.

Profiling thủ công: `.venv\Scripts\python.exe tools\profile_native.py` chỉ dùng catalog synthetic trong tests/fixtures/native; không nhận arbitrary real PDF. [Resource profile](artifacts/native/RESOURCE_PROFILE.json) tách fresh worker/same-process samples; không tuyên bố OS cache cold hoặc OCR benchmark.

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
config/foundation.synthetic.json
schemas/manifest.json, draft/
tests/                       # M0/M1 tests + independent tiny authored PDF writer/oracles
tools/
  quality_gate.py
  schema_catalog.py          # --check read-only; --write chỉ regenerate unreviewed drafts
  check_fixtures.py
  check_native_fixtures.py
  profile_native.py
pyproject.toml, uv.lock, .python-version
docs/                        # canonical design + ADR
PROGRESS.md
```

.venv/cache/artifacts được ignore, không là public runtime storage. Reference PDF/survey artifacts giữ nguyên, không source selectors/Gold/holdout. Chỉ tạo module có implementation/consumer/test; M3–M9 business schemas vẫn DRAFT.

## 4. Security và readiness

Repository nằm trong OneDrive: .gitignore không chặn sync. M0/M1 chỉ dùng authored synthetic data/public dependency cache; không real/private runtime data mới. Real source/temp/crops/cache cần approved unsynced storage + rights/ACL/encryption/retention policy. D:\FinAgentRuntime chưa được authorize tạo/use; chưa di chuyển repo/thay OneDrive/OS settings.

**Untrusted-document processing NOT_READY:** Job memory/process limits, environment isolation và supervisor timeout/cancel/fencing đã có actual synthetic tests. Restricted identity chưa đạt; filesystem/network confinement NOT_ENFORCED. Chưa parse/render reference PDF trong M1. Chi tiết control-by-control tại [SECURITY S.10](docs/SECURITY_POLICY.md). Không model qualification hoặc financial admission từ native candidates/NEEDS_OCR.

## 5. Handoff và việc tiếp theo

[M1 Implementation Report](artifacts/native/M1_IMPLEMENTATION_REPORT.md) có changes/commands/tests/resource/limits và GO/NO_GO; [M0 acceptance](artifacts/native/M0_ACCEPTANCE.json) giữ targeted handoff evidence. [PROGRESS](PROGRESS.md) ghi trạng thái hiện tại; foundation report cũ là lịch sử.

Đề xuất GO để owner review controlled M1; **không tự nghiệm thu M1**,51 draft schemas chưa freeze. NO_GO real/untrusted input và M2 execution trong assignment hiện tại. Source PDF/historical artifacts giữ nguyên, không OCR/models/APIs/Gold/benchmark/commit/push. Bước sau cần owner giao và các gate tương ứng, không tự chuyển M2.

# FinAgent — tiến độ công việc được giao

Ngày cập nhật: 28/11/2026. Status của deliverables, tests và owner acceptance tách riêng; tài liệu này không là decision register hoặc approval thay chủ dự án.

## Hiện tại — M0 accepted theo điều kiện owner; M1 controlled implementation chờ review

Ngày28/11/2026, owner giao “M0 ACCEPTANCE & M1 NATIVE DOCUMENT INTELLIGENCE IMPLEMENTATION”. Targeted gate xác nhận điều kiện M0 acceptance:164 PASS/34 draft schemas/source integrity; [evidence](artifacts/native/M0_ACCEPTANCE.json). Không freeze schema hoặc approve toàn ADR-0002/financial/model/production.

| M1 work item | Observed implementation / evidence |
|---|---|
| M1.00 | Configurable workspace synthetic storage; Windows Job controls/env/typed IPC/canaries thực. Restricted identity chưa proven, filesystem/network NOT_ENFORCED; D:\FinAgentRuntime chưa authorize tạo/use |
| M1.01 | Authorized signature/type/size/path/reparse-safe ingestion, immutable tenant SHA blobs/dedup/quarantine; atomic local jobs/idempotency/revision/attempt/cancel/result hash và NativeService consumer |
| M1.02 | PDFium inspection/extraction/page/document/region routes, composed mask/clip rendering, actual dimensions/DPI/affine/inverse/source crop; malformed/password/unsupported paths |
| M1.03 | Explicit locale/role exact number normalization, geometry simple tables/duplicate/no-code IDs; ContextBinding/metadata unresolved, chưa Mapping/admission |
| M1→M2 | NEEDS_OCR typed composed-raster handoff/source/context/attempt/budget/reasons; engine_available=false, không fake OCR/fact |
| Verification | **236 PASS,0 FAIL/ERROR/SKIP**,14 test modules; combined coverage93,37%,51 draft schemas;16 authored synthetic PDFs, không Gold/holdout |
| Repro/profile | .venv và clean cache/m1-repro-copy cùng lock/17 distributions/236 PASS;8 actual profile samples; [repro](artifacts/native/REPRODUCIBILITY.json), [profile](artifacts/native/RESOURCE_PROFILE.json) |
| Handoff | [M1 IMPLEMENTATION REPORT](artifacts/native/M1_IMPLEMENTATION_REPORT.md), [gate](artifacts/native/QUALITY_GATE.json), [source/integrity](artifacts/native/HANDOFF_CHECKS.json) |

Manual gate: .venv\Scripts\python.exe tools\quality_gate.py (exit0); artifacts hiện ở artifacts/native, M0 acceptance/history riêng giữ nguyên. Parent coverage không instrument child -I; actual child integration tests vẫn chạy. Failed permission/default-link/CPU-periodic canary attempts giữ trong history; final copy-mode recreation và supervisor CPU guard đã kiểm lại. Không hạ coverage/assertion hoặc đổi financial oracle để đạt PASS.

**GO trình owner review controlled M1; NO_GO real/untrusted input và M2 execution trong assignment này.** Real PDF chưa parse/render, source và35 historical artifacts không đổi hash. Không models/OCR/provider APIs/financial admission/Kernel/Agent/Gold/benchmark/OS changes/commit/push. Owner còn cần nghiệm thu M1, selective schema review, storage/rights/actual OS isolation và separate M2 assignment. Không tự chuyển milestone.

## M0.02–M0.04 — lịch sử handoff trước owner acceptance

Owner đã chấp thuận M0.01 deliverables làm baseline và giao “M0 FOUNDATION IMPLEMENTATION” ngày27/11/2026. Đã thực thi liên tục M0.04-A → M0.02-A/B → M0.03 → M0.04-B → handoff, không mở Master Review mới hoặc chuyển M1.

| Work item | Observed status / evidence |
|---|---|
| M0.04-A precheck | Hoàn thành trước install: [SECURITY S.7/S.8](docs/SECURITY_POLICY.md), OneDrive/trust/rights/fixture/dependency boundaries |
| M0.02-A inventory | Hardware/OS/Python/tools thực ở [inventory](artifacts/foundation/HARDWARE_ENVIRONMENT_INVENTORY.json); CIM denied được giữ log và bổ sung WinAPI/nvidia-smi |
| M0.02-B environment | CPython3.12.10 x64, .venv không global packages, uv.lock với14 third-party packages + FinAgent; [license/version inventory](artifacts/foundation/DEPENDENCY_LICENSE_INVENTORY.json) |
| M0.03 contracts | 10 product Python files + strict validators/registry,34 schemas v0.1.0 IMPLEMENTED_UNREVIEWED; [schema manifest](schemas/manifest.json), [DATA_MODEL D.9](docs/DATA_MODEL.md) |
| M0.04-B security/evaluation | [Threat-to-test/isolation feasibility](docs/SECURITY_POLICY.md), [fixture/oracle protocol E.5](docs/EVALUATION_DESIGN.md); pure predicates có tests, OS controls chưa implement |
| Local verification | **164 PASS,0 FAIL/ERROR/SKIP**,8 test modules; combined coverage97,93% (code coverage); [gate/history/JUnit](artifacts/foundation/QUALITY_GATE.json) |
| Reproducibility | Môi trường thứ hai cache/repro-venv tái tạo offline từ uv.lock, same versions/lock hash và164 tests PASS; [repro evidence](artifacts/foundation/REPRODUCIBILITY.json) |
| Handoff | [M0 FOUNDATION IMPLEMENTATION REPORT](artifacts/foundation/M0_FOUNDATION_IMPLEMENTATION_REPORT.md), [source hashes](artifacts/foundation/SOURCE_MANIFEST.json), [integrity checks](artifacts/foundation/HANDOFF_CHECKS.json) |

Command thường dùng: `.venv\Scripts\python.exe tools\quality_gate.py` — observed exit0. Gate không install/download/hosted CI, gồm offline lock/pip/fixture/schema checks và pytest. Commands/exits/stdout/stderr thực được lưu; test collection không rỗng. Test failures trong TDD và lỗi temp/negative-zero/ambient Decimal đã sửa code/runner, không sửa expected oracle hoặc giảm assertions.

Readiness: **GO trình owner nghiệm thu pure foundation M0; chưa self-acceptance/freeze. NO_GO M1 untrusted-document processing** tới storage/rights/actual Windows worker filesystem/network/resource enforcement và owner gate. Current authorizer/qualification là Protocol + pure checks, không auth server; task/lease preflight không transactional scheduler; Python socket guards không OS sandbox proof.

OneDrive risk đã ghi nhận; không di chuyển repo, sửa OneDrive/firewall/driver/OS hoặc tạo storage ngoài workspace. Chỉ thêm synthetic fixtures/public package cache, không private runtime data/secrets mới. M0 source/config/fixtures không có PDF values/ticker/page/bbox selectors.

Không OCR/model download/training, DB/Redis/vector/provider SDK/agent framework, LLM calls, Gold labels hoặc benchmark. PDF và historical survey artifacts giữ nguyên; P.3 giữ nguyên nội dung; 26 RDP full scenarios vẫn NOT_RUN. ADR-0002 và future financial policies không tự approved. CLAUDE Core-First Philosophy thay đổi bên ngoài patch được đọc và giữ nguyên. Existing .gitignore/SOURCE_REGISTER deletion không sửa; chưa stage/commit/push.

Owner còn cần: nghiệm thu M0, review schema subset trước freeze, chọn storage/OneDrive/worker profile trước M1; không đợi Assessment/provider live/benchmark/full future schemas để review foundation.

## M0.01 — lịch sử bàn giao design resolution

Theo yêu cầu “COMPLETE M0.01 AND RESOLVE ARCHITECTURE BASELINE”, đã dùng review/profile hiện có để cập nhật Markdown trực tiếp, không mở vòng Master Architecture Review mới. Đã đọc README, CLAUDE, PROGRESS, toàn bộ docs và bốn artifacts đầu vào bắt buộc. Không code sản phẩm, cài dependency, tải model, gọi external API/web, tạo Gold, benchmark hoặc commit/push.

| Deliverable | Kết quả / giới hạn |
|---|---|
| Master Design Package | Cập nhật canonical admission, ContextBinding/support, finite numeric domain, multi-period manifests, typed semantic output/receipt, current auth, resource/worker/quotas và feature gates; PRE tổng quan dẫn canonical docs thay bảng trùng |
| [Resolution Matrix](docs/RESOLUTION_MATRIX.md) | Đủ 27 AR + 12 RF mapped roots + 26 RDP scenarios; mỗi row disposition/owner/contract/scope/acceptance/milestone/runtime; không 65 defects, không runtime closure |
| [ADR-0001](docs/adr/0001-confirmed-direction.md) | ACCEPTED chỉ direction/safety constraints owner đã xác nhận; không license/provider/formula/threshold/schema approval |
| [ADR-0002](docs/adr/0002-proposed-execution-contracts.md) | PROPOSED execution choices và alternatives; approval theo consumer milestone, future wire schemas DRAFT |
| [ASSUMPTIONS §3](docs/ASSUMPTIONS.md) | Decision register giữ R01–R12; pending decisions theo gate; không hỏi lại direction |
| [DEVELOPMENT_PLAN P.4](docs/DEVELOPMENT_PLAN.md) | M0.02–04 scope/dependencies/deliverables/acceptance/DoD cụ thể; P.4.2 chỉ common contracts M1/M2; P.3 giữ nguyên |
| README / CLAUDE | Current M0.01 status, ownership, no repeated full review, selective schema freeze và invariants thống nhất |

Các hợp đồng đã cụ thể hóa ở mức **thiết kế**; numeric/resource profiles, template authority, A/B/human policy, ratios/Piotroski basis, phrase/receipt byte encoding, actual OS enforcement, model qualification, provider/Office và Assessment/benchmark đều có decision/runtime gate riêng. M0.01 deliverables hoàn tất không có nghĩa findings runtime closed hoặc owner đã nghiệm thu M0.

## Reference và artifacts lịch sử

[Master Architecture Review](artifacts/architecture-review/FINAGENT_MASTER_ARCHITECTURE_REVIEW_2026-11-27.md), [Reference Profile](artifacts/document-analysis/REFERENCE_DOCUMENT_PROFILE.md), [Refinement Report](artifacts/document-analysis/ARCHITECTURE_REFINEMENT_REPORT.md) và [proposed manifest](artifacts/document-analysis/REFERENCE_DOCUMENT_MANIFEST.proposed.json) giữ nguyên. Các phát biểu “chưa cập nhật đặc tả” trong artifacts là trạng thái tại thời điểm khảo sát; disposition hiện tại nằm trong Resolution Matrix, không sửa lịch sử để hợp baseline mới.

PDF source: `proof/20260424_-_FPT_-_BCTC_rieng_Quy_1_nam_2026_1777344035.pdf`, 1.705.483 bytes, 28 trang, SHA-256 `11c9709914cdc5f1561f47045283598c359f7466f94e5ffbc21893e28b0315fa`. Không render lại hoặc sửa PDF/artifacts trong task này. Development Reference không Gold/holdout; rights bên thứ ba, signature cryptographic validity và financial source anomalies chưa được independently verified.

Phiên khảo sát trước đã dùng công cụ có sẵn PowerShell/Python3.12.10/PyMuPDF2.1 theo distribution metadata, render28 trang144DPI + cropP06 và rotation/derotation diagnostic0/270; không chọn dependency production từ kết quả đó. Probe python -c ban đầu lỗi quoting/NameError exit1, đã đổi stdin và probe lại exit0. Các observations/transcriptions trong profile không admitted facts hoặc nhãn vàng.

## Verification của task tài liệu

Các kiểm tra tài liệu/integrity đã quan sát:

- PowerShell here-string → `python -` (ad hoc, Python standard library, không tạo source file): exit0; 20 Markdown files, 116 relative link targets tồn tại, code fences/table widths hợp lệ; đủ 65 IDs đúng thứ tự/unique và đủ 9 cột/row, runtime tất cả NOT_RUN.
- Cùng script đối chiếu 36 files trong proof/ và artifacts/ với SHA-256 đầu task: không đổi nội dung/file set. DEVELOPMENT_PLAN P.3 giữ nguyên nội dung, chỉ có separator trước P.4 mới.
- `python -` source-vs-manifest hash/byte-length check: exit0; source SHA-256 và 1.705.483 bytes khớp proposed manifest, không cần render lại.
- `git diff --check`: exit0 sau sửa trailing whitespace trong dòng PRE status. Git báo cấu hình LF→CRLF hiện có; không thay Git config.
- Functions comparison trước/sau: toàn bộ 15 formula rows và 16 tool catalog rows giữ nguyên. File changes được đối chiếu với baseline dirty đầu task; .gitignore hash không đổi, SOURCE_REGISTER vẫn là deletion có sẵn.

Đây chỉ là kiểm tài liệu, không chứng minh correctness/runtime/security hoặc nghiệm thu M0.

Product unit/integration/security/resource tests, 26 RDP scenarios, OCR adapters/independence, Financial Kernel/Gate/Agent/receipt runtime, OS isolation, provider live và benchmark: **NOT_RUN** (chưa implementation/runner và không thuộc scope thực thi). Không KPI/module/milestone PASS; không self-approval schema/model/financial policy.

## Gate tại bàn giao M0.01 — lịch sử

Đề xuất giao M0.02–M0.04 đúng [P.4](docs/DEVELOPMENT_PLAN.md): M0.04-A threat/rights precheck trước installs/freeze → M0.02 inventory + repo-local minimal environment/lock/offline runner/CI → M0.03 primitives/ports/validators thực cần M1/M2 → M0.04-B chốt OS feasibility/fixture-oracle/independent benchmark separation. Không implementation trong task M0.01 này.

Tại bàn giao M0.01: M0.02–04 và M1–M9 chưa triển khai; trạng thái này đã được cập nhật bởi mục hiện tại ở đầu file. **M0 owner acceptance vẫn pending**. Các quyết định cần ngay chỉ thuộc môi trường/rights/OS và subset contracts sắp dùng; Assessment/provider live/benchmark/full future schemas không chặn foundation. Existing dirty working-tree changes được bảo toàn; .gitignore và deletion SOURCE_REGISTER có sẵn không được sửa/khôi phục. Chưa commit/publish.

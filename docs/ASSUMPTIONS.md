# Decision register và giả định cần xác minh

**Phiên bản:** Master Design Package 3.0 / standalone draft · **Trạng thái:** thiết kế khởi tạo, chưa triển khai.

## 1. Quy tắc trạng thái

`DIRECTION_CONFIRMED` là định hướng đã chọn; `PROPOSED` là phương án chờ review; `OPEN` là thiếu thông tin; `NOT_RUN` là chưa thực thi. `APPROVED` chỉ khi chủ dự án xác nhận đúng phạm vi và phiên bản; `PASS` chỉ khi có chứng cứ kiểm thử. Không tự suy diễn phê duyệt từ đề xuất.

| ID | Quyết định | Trạng thái | Xác minh |
|---|---|---|---|
| R01 | Phát triển từ đầu, capability-first; benchmark độc lập trước công bố | DIRECTION_CONFIRMED | M0 phạm vi, M8 nghiệm thu |
| R02 | Typed contracts và selective freeze | M0 subset IMPLEMENTED_UNREVIEWED; không schema APPROVED/FROZEN | 34 schemas tại schemas/manifest.json; actual tests; future schemas DRAFT |
| R03 | Adaptive OCR-on-OCR; native-first, primary và independent verification | DIRECTION_CONFIRMED về kiến trúc; PROPOSED về engine | M2 smoke, M6 ablation, M8 holdout |
| R04 | Agent/OCR orchestrator riêng, modular monolith + isolated workers, local-first | DIRECTION_CONFIRMED; execution/receipt/wire details PROPOSED | ADR-0001; M1–M5 runtime; external M7 gate |
| R05 | CPU-first, GPU-optional, model-agnostic | DIRECTION_CONFIRMED; caps/leases/profile implementation PROPOSED | ADR-0001; inventory M0.02, measurement M2/M6 |
| R06 | Local VLM tùy chọn, mặc định tắt, không sole numeric authority | PROPOSED | M6 license, capability, benefit |
| R07 | Independent benchmark chứng minh năng lực, không prerequisite bắt đầu build | DIRECTION_CONFIRMED; cohort/truth/scorer/targets PROPOSED | M8 signoff; no large corpus/Gold gate M0 |
| R08 | Corporate templates versioned theo nguồn chính thống và ngày hiệu lực | OPEN | Trước M3 activation template; không chặn pure foundation |
| R09 | Generic assessment chờ review chuyên gia và kết quả thực nghiệm | PROPOSED | M8; POLICY_UNAPPROVED |
| R10 | Quyền dữ liệu và model kiểm theo từng artifact, mục đích sử dụng | OPEN | Security review trước acquisition/release |
| R11 | Backend-first, review workbench tối thiểu khi cần, UI sau core | PROPOSED | M7/M9 user testing |
| R12 | Foundation Python3.12.10 x64/Pydantic2.14.4/pytest9.2.0 + uv0.13.7; stack tương lai vẫn candidates | Foundation environment VERIFIED bằng tests/recreate, không architecture approval toàn stack | uv.lock + artifacts/foundation; FastAPI/DB/Redis/OCR chưa cài/qualified |

## 2. Tham số chưa đo

| Parameter | Đề xuất khởi điểm, chưa duyệt | Gate |
|---|---|---|
| Native triage, confidence | Hiệu chỉnh trên dev; không dùng confidence raw như xác suất đúng | M1/M6 |
| OCR DPI và geometry | 300–400 DPI ứng viên; adaptive crops và caps | M2/M6 |
| Worker concurrency, RAM/VRAM, cache TTL, batch | Inventory thực đã có: i5-12500H,12cores/16threads,16GB-class RAM,RTX3060Laptop6GiB; caps chưa measured | M2/M6 resource profile; M0 budget DTO không scheduler |
| Escalation | Hai lượt độc lập ban đầu cho numeric OCR eligible; 1–2 rereads, 1 structural retry ứng viên | M2/M6 |
| Agent budget | Max 8 calls/run, 2/tool, 15s interaction, 2 transient retries | M5/M7 |
| File/URL limits | Theo SECURITY_POLICY; kiểm load và malicious inputs | M0/M7 |
| AST / number wire | Depth32/nodes1024/width100 và Decimal precision38 là proposals; finite domain D.6; safe JSON int boundary theo draft wire | Numeric primitive M0.03; AST M3/M4 |
| Ratio policies | Theo FINANCIAL_KERNEL_DESIGN; ca tính độc lập và chuyên gia | M4 |
| Generic bands / coverage | Provisional; không grade trước approval | M8 |
| Provider route/terms/quota/cost | Groq/Gemini ứng viên, paid tắt; account chưa xác minh | M7 |
| Provider timeouts/circuit | 5s/8s, 2/1 retries; 5 failures/60s/30s đề xuất | M7 |
| Retention | 30 ngày operational artifacts là cấu hình ứng viên; legal/provider bounds riêng | M0/M9 |
| Holdout size, coverage, K19/K20 | Chốt trước run, báo sample size và CI | M8 |

## 3. Quyết định còn cần owner theo thời điểm

Định hướng và safety semantics được owner giao cụ thể ngày 27/11/2026 đã được tích hợp, không hỏi lại direction hoặc kéo dài M0.01. [ADR-0001](adr/0001-confirmed-direction.md) chỉ ghi phần đã xác nhận; [ADR-0002](adr/0002-proposed-execution-contracts.md) giữ các lựa chọn chi tiết PROPOSED. [Resolution Matrix](RESOLUTION_MATRIX.md) phân disposition cho 65 IDs; full OCR/admission/Agent/RDP runtime vẫn NOT_RUN; foundation tests có scoped evidence tại PROGRESS/report.

| Khi cần | Decision còn thực sự mở | Feature gate nếu chưa duyệt |
|---|---|---|
| M0.02 development use | Owner đã giao M0.02–04; Win11/CPython3.12.10, official PyPI metadata+license review, repo-local .venv/uv.lock/offline gate đã thực thi | Không hosted CI/global install; M1/M2 compatibility và redistribution/vulnerability review riêng |
| M0.03 trước primitive freeze | ID/hash/wire conventions, finite numeric profile limits, geometry tolerance, bounded raw text/batch/errors, actual M1/M2 port schema subset; ADR-0002 phần chạm subset đó | Chưa freeze phần chưa chốt; future contracts tiếp tục DRAFT |
| M0.04/M1 trước untrusted parser | Rights purpose/retention + isolated worker OS enforcement khả thi, threat/fixture oracle owners và permitted local reference use | Untrusted-input NOT_READY; pure DTO/synthetic tests tiếp tục |
| M2 trước model use | Exact code/weights/dictionary/ancestry+license, qualified OS/backend/profile và resource caps sau đo | Engine candidate disabled tới qualification; không download tất cả engines |
| M3 trước admission | Template authority/effective period, mapping/rule impact table/tolerances; native/OCR/human admission policy và A/B assignment | Unsupported template/path không admit; không đòi hoàn thiện M8 scoring |
| M4 trước từng definition | Ratio/variant denominator/basis/rounding/oracles; Piotroski F1/F3/F5/F7 selection semantics | Disable affected definition/component; Ratio/Trend/Agent khác không bị chặn |
| M5 trước financial delivery | Closed phrase registry/proof predicates, exact receipt byte encoding/hash/store authority, shared run budget profile | Chưa verified-output readiness; không cần external provider |
| M7 trước từng optional feature | Account quota/terms/retention/price/current opt-in; Office formula policy; durable authority and verified artifact encodings | External/Office unsupported paths off; local core vẫn hoạt động |
| M8/M9 trước score/claim/release | Assessment membership/coverage/renormalization/bands/caps+evaluation; holdout protocol/targets/CI; release/redistribution/privacy rights | POLICY_UNAPPROVED/no capability/release claim; không là M0/M1 prerequisite |

Owner/expert quyết định theo gate tương ứng, không yêu cầu phê duyệt cả danh mục cùng lúc. Approval phải gắn exact scope/version/evidence; task này chỉ hoàn thành design resolution, không thay owner nghiệm thu M0.

## 4. ADR template

```text
ADR-ID / date / status / owner approval reference
Problem and impacted requirements/contracts
Current evidence and constraints
Options and selected option with rationale
Financial integrity, security, compatibility and resource implications
Tests, metrics, rollout and rollback
Open questions, affected files, follow-up owner
```

Thay đổi bất biến, privacy, financial formula, admission, benchmark protocol, schema meaning hoặc public API cần review trước implementation. Cấu hình thử nghiệm đo trên dev; không tự tuyên bố approved. Cập nhật các đặc tả liên quan cùng ADR.

## 22. Rủi ro, ADR cần chốt và kết luận

### 22.1 Risk register

| Risk | Impact | Mitigation / release blocker |
|---|---|---|
| Correlated OCR errors | False consensus | Lineage groups, geometry checks, independent engine and benchmark; silent errors measured |
| Accounting equalities cancel errors | False verified | Multi-constraint + source evidence; mutation tests; no equation-as-truth |
| Wrong column/period/scope/unit | Financial answer wrong despite correct digits | Typed bindings, hard gates, template coverage |
| Heavy OCR stalls system | Slow/OOM | Lazy bundles, worker limits, region routing, profiler and fallback partial |
| Schema drift | Incompatible facts or results | Preserve contracts, frozen manifests, ADR/version/migration/snapshot tests |
| No gold early | False confidence, regression blind | Small checked dev fixtures, distinct holdout later, no KPI claims early |
| Holdout leakage | Inflated results | Entity split, freeze before selection/eval, no tune, cohort hash |
| Wrong source/legal use | Rights/privacy risk | Scoped source records, legal review, no distribution, model license SBOM |
| LLM hallucinates or leaks | Wrong output/data loss | Value blind, typed draft, local renderer, gate/Verifier, permit-only |
| Review workload high | Human bottleneck | Prioritize affected facts, quality UI, measure effort; don't auto approve |
| Source template changes | Invalid mapping | Registry/version/effective date, unknown→review, verified fixtures |
| Free API quota instability | Service degraded | Local fallback, account quota budget, no fixed free quotas |
| Unverified financial thresholds | Misleading ratings | POLICY_UNAPPROVED, no score until expert/owner corpus review |

## 5. M0 implementation handoff (27/11/2026)

Owner chấp thuận M0.01 deliverables làm baseline và giao M0.02–M0.04 trong yêu cầu “M0 FOUNDATION IMPLEMENTATION”. Việc chọn exact minimal package versions/internal install, source files và test cases là technical work trong assignment; không suy approval toàn ADR-0002, source/model rights, financial policy hoặc schemas.

[Foundation report](../artifacts/foundation/M0_FOUNDATION_IMPLEMENTATION_REPORT.md) ghi environment/commands/rights/threat/test evidence. 34 schema records IMPLEMENTED_UNREVIEWED version0.1.0; xem DATA_MODEL D.9. Numeric/resource values chỉ explicit synthetic profile/transport bounds. Production numeric profile, template authority/financial formulas, provider/live/model qualification/Assessment/holdout chưa được phê duyệt.

Pending owner cho handoff: nghiệm thu M0 trong pure foundation scope; review schema subset/semantics trước freeze; chọn storage/OneDrive handling và Windows worker authority/network-isolation plan trước M1 real documents; FinAgent distribution license trước release. Không lặp direction decision đã xác nhận và không yêu cầu complete M3–M9 để nghiệm thu source/contracts M0. M1 chưa được giao.

## 6. M0 acceptance và M1 delegated scope (28/11/2026)

Owner đã giao “M0 ACCEPTANCE & M1 NATIVE DOCUMENT INTELLIGENCE IMPLEMENTATION”. Điều kiện M0 acceptance đã được targeted current-tree gate xác nhận:164 tests/34 draft schemas và integrity sources/artifacts; [M0_ACCEPTANCE.json](../artifacts/native/M0_ACCEPTANCE.json). Đây là acceptance của Project Foundation trong scope đã giao, không full schema/ADR-0002/financial policy/model/production approval. Phát biểu pending/M1 chưa được giao ở §5 là lịch sử handoff27/11; status hiện tại theo mục này và PROGRESS.

Technical selection trong M1 được owner cho phép: pypdfium2==5.15.2 + Pillow==13.0.0, exact hash/license/version inventory và actual controlled Windows3.12 tests. pdfplumber/pdfminer được đánh giá nhưng chưa cài vì trùng extraction path/tăng dependency surface. Chưa legal redistribution approval hoặc production qualification.

Pending owner: nghiệm thu controlled M1; review subset source/page/raster/context/number/execution và M1 transport trước freeze; chọn/authorize runtime root ngoài sync và derivative policy; authorize/verify actual OS identity/FS/network profile trước tài liệu thật; real-source/model rights và engine qualification trước M2 use. D:\FinAgentRuntime vẫn candidate chưa được cấp quyền tạo/use. Financial policies, template/Assessment/holdout/provider/release gates R01–R12 giữ nguyên. Không tự thông qua các quyết định này bằng implementation.

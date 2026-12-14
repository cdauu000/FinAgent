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

## 7. Controlled M1 condition và M2 authority delta (28/11/2026)

Latest owner assignment cho M2.01–M2.03 trong controlled synthetic scope sau mandatory M1 checks. [Observed preflight](../artifacts/ocr/M1_CONDITION.json) đạt236 PASS và integrity; conditional M1 authority có hiệu lực đúng scope đó, không agent tự nghiệm thu rộng hơn. §6 pending controlled M1 là historical pre-assignment; selective schemas/production/financial gates vẫn pending. Consolidation file do owner cung cấp không canonical authority thứ hai.

Owner đã trả lời **“Cho phép acquisition-only các direct artifacts trong proposal; chưa cài/chạy”**. [Authority record](../artifacts/ocr/ACQUISITION_AUTHORITY.json) pin proposal SHA; [inventory](../artifacts/ocr/ACQUISITION_ONLY_INVENTORY.json) giữ downloads/hash/license inspections và thất bại thật. Không approve code/weights/dictionary execution rights, SDK installation, runtime smoke, arbitrary transitive acquisition, full ADR-0002 hoặc model qualification.

Pending cụ thể: xác minh dictionary/language phù hợp tiếng Việt (pinned Latin container thiếu một số precomposed dấu trong literal inspection); chốt exact transitive lock/rights/Windows runtime trước isolated repo-local worker install và controlled smoke. PaddleX ocr-core yêu cầu OpenCV transitively, không được cài ngầm hoặc sửa main M1 lock. Tesserocr wheel có bundled Tesseract nhưng exact runtime string chưa chạy xác minh; không suy runtime version từ tên DLL. Model-footprint/cold-warm/aggregate caps chưa measured. [Bundle review](../artifacts/ocr/BUNDLE_REVIEW.md) ghi proposal và next decision, không tự chọn engine thứ ba.

Full M2 exit BLOCKED tới actual adapter inference và resource/rights gates; controlled partial implementation trình owner review không full PASS. Real storage/isolation/rights, schema freeze, financial policies/R01–R12, release và M3 chưa được cấp mới.

### 7.1 Explicit acquisition-only approval và kết quả follow-up

Owner “APPROVED — M2 CONTROLLED ACQUISITION ONLY” cho đúng direct artifacts trong proposal, official-source/hash/license checks và dependency resolution/lock/manifest; vẫn không installation/import/execution, replacement model/engine, transitive acquisition tùy ý hoặc M2 acceptance. Original approved proposal được snapshot/pin trong authority; owner yêu cầu cập nhật current BUNDLE_PROPOSAL thành factual report.

17/17 actual files verified; existing uv resolve65-package Windows CPython3.12.10 closure/109 edges và metadata-cache offline replay cùng exact lock. Chưa tải61 transitive wheels hoặc cài/import OCR.40 license/notice files có nội dung, loại35 directory entries đã tính trong historical75 entries. LGPL declarations và missing actual transitive notices, absent Vietnamese dictionary glyph, ABI/runtime profile/rights vẫn pending. [Current proposal](../artifacts/ocr/BUNDLE_PROPOSAL.md) có exact filenames/SHA/official URLs, license evidence, full closure/lock và next decisions. Metadata resolution không tự qualify runtime hoặc authorize missing wheels.

### 7.2 Conditional completion authority và current blockers

Owner mới cho exact61 transitive acquisitions và conditional isolated offline install/synthetic execution nếu đủ gates, gồm independent Tesseract subset; không hỏi lại các thao tác đã đạt điều kiện.61 wheels đã acquire/hash-verify, complete65-package wheelhouse và8-package Tesseract subset. Main M1 environment/lock không đổi; chưa chạy OCR SDK. Actual bundled Microsoft UCRT/VC terms có acceptance-by-use và LGPL/native notices riêng: owner terms decision đang pending theo §9, không agent tự nhận quyền đồng ý terms. [Evidence](../artifacts/ocr/NATIVE_RIGHTS_REVIEW.json).

Nguồn Paddle dictionaries đã inspect không qua repertoire; community Vphuc PP-OCRv5 Mobile Vietnamese model có gated access yêu cầu account information/terms, chưa immutable commit/hash/pair proof. Không dùng account/secrets hoặc chấp nhận gate, không replacement acquisition. Có thể tiếp tục Tesseract sau native rights decision và subset gates; không suy blocker Paddle thành dừng mọi phần độc lập. Full M2 exit chưa đạt; actual model/runtime profiles/qualification vẫn BLOCKED/NOT_RUN. [Latest M2 report](../artifacts/ocr/M2_IMPLEMENTATION_REPORT.md) giữ chi tiết và lịch sử.

Owner đã trả lời cho phép đúng internal synthetic native-terms scope, không phân phối. Tesseract subset installation và20 actual inference đã chạy, fresh offline recreation subset PASS; không runtime permission cho toàn Paddle bundle hoặc production. Empty-text-on-ink phải UNREADABLE, dash failure/partial crop không bị oracle rewrite. Main M1 environment/lock giữ nguyên; current remaining blockers là Paddle gated/verified-pair rights và model coverage, dash exactness, aggregate resource/warm/full two-engine gates. Các pending-rights/no-execution statements trước reply giữ như lịch sử; không phải yêu cầu xin lại quyền đã được cấp.

### 7.3 Owner capability-scoped direction and bounded authority

Quyết định hiện hành sau §7.3 được ghi ở §7.4.

**Quyết định chủ dự án, 28/11/2026.** Theo assignment “M2 FINAL CONTROLLED ACCEPTANCE REVIEW”, chủ dự án đã duyệt hướng routing: PDFium native-first, Paddle detection và các capability số/mã đã kiểm thử, Tesseract cho observations tiếng Việt và lần đọc số độc lập. Hai đường đọc dùng chung geometry/ContextBinding và ngân sách recovery. Bản ghi này thay trạng thái “proposed” của *hướng routing* ở P.6.1. Ngoại lệ nghiệm thu controlled M2 và việc giao M3 vẫn chờ quyết định riêng. Bảng quyết định A–F ở đầu [báo cáo M2](../artifacts/ocr/M2_IMPLEMENTATION_REPORT.md).

Owner authorized exact acquired Paddle Mobile detector/Latin recognizer numeric/code/source-mark qualification plus Tesseract vie/eng observations. This does not approve full Vietnamese qualification or full M2 acceptance. Vphuc stays disabled, no login/account sharing; targeted PP-OCRv6 Small dictionary review is complete without weights acquisition or upgrade.

Owner explicitly approved aggregate512,000,000 bytes with child Job cap384,000,000 unchanged, coordinator reserve128,000,000, CPU sequential synthetic only (CAPABILITY_RESOURCE_AUTHORITY.json). Owner also approved exactly C:/Users/ADMIN/AppData/Local/FinAgent/M2Synthetic as synthetic runtime/temp root; original code/env/locks/weights remain in repo (CAPABILITY_STORAGE_AUTHORITY.json). No real-data, D:/FinAgentRuntime, OS/ACL/firewall/OneDrive authority is implied. WinError5 failures are retained; their root cause is not proven to be OneDrive.

Actual Paddle zero->O, dash UNREADABLE and Vietnamese accent loss remain capability failures. Numeric/code/sign/percent/noise fixture successes are bounded dev evidence, not general qualification/accuracy. Tesseract PSM10 dash recovery succeeds; forced blank PSM10 hallucination is retained as UNREADABLE, so mode10 is not unconditional routing. ContextBinding stays UNKNOWN and admitted=false; production registry entries remain candidate. The M2 report contains a proposed acceptance adjustment pending owner; no M3.

### 7.4 Owner decision — controlled M2 baseline for M3 (28/11/2026)

Chủ dự án đã duyệt ngoại lệ phát triển và giao riêng M3.01–M3.03 trên dữ liệu synthetic có quyền. M1 condition MET trong controlled scope. Hồ sơ M2 ghi 96 targeted PASS, 290 regression PASS, coverage 87,98%, 252 hash khớp, hai engine chạy thật trên cùng native parent và replay worker offline. M2.01/02/03 giữ PARTIAL, full exit BLOCKED/NO_GO. Nguồn quyết định và hash ở [M3 preflight](../artifacts/m3/PREFLIGHT.json).

Owner hoãn full-Vietnamese primary, real-report smoke, hoàn thiện đo process-tree RSS và production qualification. RSS buffer có hai PID slots trong khi Job trả ba PID; backlog là cấp buffer theo số PID được báo và kiểm lại sampling coverage. Zero recovery tắt đến khi có negative control cùng cấu hình; dash/marks chưa đủ chứng cứ giữ unresolved. Quyền dùng M2Synthetic chỉ áp cho thao tác OCR synthetic đã giao. SQLite M3 nằm dưới cache/test-temp trong repo. F.6 tiếp tục điều khiển admission; quyền real-source, financial/human policy thực tế, schema freeze và M3 acceptance vẫn chờ quyết định tương ứng.

### 7.5 Owner decision — M3 controlled acceptance and M4 assignment (28/11/2026)

Owner đã nghiệm thu M3.01–M3.03 trong phạm vi controlled synthetic và giao M4.01–M4.03. Hồ sơ được nghiệm thu ghi 26 targeted PASS, 316 full PASS, coverage 86,45% và 252 hash lịch sử khớp. Báo cáo native khớp 38 giá trị core và có 40 fact synthetic trong PARTIAL snapshot. OCR replay giữ hai support set UNKNOWN và 0 admitted fact. [Xác minh M4 preflight](../artifacts/m4/PREFLIGHT.json)

Full M3 DoD giữ BLOCKED và full M2 exit giữ NO_GO. Quyền xử lý báo cáo thật, production model qualification, schema freeze và financial policy thực tế chờ gate tương ứng. M4 chỉ dùng authorized synthetic snapshots và fixture độc lập.

### 7.6 Owner decision — M4 controlled acceptance and M5 assignment (29/11/2026)

Owner đã nghiệm thu M4.01–M4.03 trong controlled synthetic scope và giao M5.01–M5.03. Hồ sơ M4 đã nghiệm thu ghi 358 full PASS, 47 targeted PASS, coverage 86,83%, 316 ca baseline được bảo toàn, kernel 15 chỉ số và 9 biến thể, local SQLite outbox/retrieval, exact citations và replay checkpoint OCR với 0 numeric hits. Assessment và Piotroski chưa đủ policy giữ unavailable. [Hồ sơ M4](../artifacts/m4/M4_IMPLEMENTATION_REPORT.md)

Full M4 và M3 DoD giữ BLOCKED. Full M2 exit giữ NO_GO. M5 chạy offline trên synthetic scope này. Quyền thực thi real-source, production model qualification, financial policy và schema freeze chờ quyết định tương ứng.

### 7.7 Owner decision — M5 controlled acceptance and M6 assignment (29/11/2026)

Owner đã nghiệm thu M5.01–M5.03 trong controlled synthetic scope và giao riêng M6.01–M6.03. Hồ sơ M5 ghi 386 full PASS, 33 targeted PASS, coverage 87,20%, 267 hash baseline khớp và 60 draft schemas. Điều kiện §20.2 được đối chiếu với sink tài chính đang bật. Đường JSON local đi qua Evidence Gate, Closed Draft, Validator, Renderer, final Verifier và SQLite receipt delivery. Các test kiểm quyền hiện hành, revision, tombstone và exact source bytes. Kết quả §20.2 MET trong local Agent Core scope theo điều kiện owner đã phê duyệt. [Hồ sơ nghiệm thu M5](../artifacts/m5/RUN_INDEX_FINAL.json) · [Đối chiếu M6](../artifacts/m6/M6_IMPLEMENTATION_REPORT.md)

Full M4/M3 DoD giữ BLOCKED và full M2 exit NO_GO. M6 chỉ dùng authored synthetic, existing OCR installation và root đã cấp quyền. Approval real-source, production qualification, policy tài chính thực tế, OS isolation và schema freeze ở các gate riêng.

### 7.8 Owner decision — M6 controlled acceptance and M7 assignment (29/11/2026)

Owner nghiệm thu M6 trong controlled synthetic scope theo 397 full PASS, 79 targeted PASS, coverage 86,28%, 281 hash baseline và 60 draft snapshot nguyên byte. M5 §20.2 MET trong Local Agent Core scope. Full M6 DoD PENDING, full M4/M3 DoD BLOCKED và full M2 exit NO_GO. Số liệu publication chỉ áp dụng cho ablation đã đo. RSS là sampled. Scan/hybrid positive admission chưa được xác nhận. [Hồ sơ M6](../artifacts/m6/M6_IMPLEMENTATION_REPORT.md)

Owner giao M7.01–M7.03 trong phạm vi code/tests/fixtures synthetic, Gateway mock, local app và Windows canaries trên quyền đang có. Quyền OS/storage mới, real/FPT processing, financial policies, live provider và Office dependencies cần quyết định riêng. Đề xuất AppContainer và gate A–G mang trạng thái proposal. [Gói quyết định M7](../artifacts/m7/REAL_DEVELOPMENT_DECISIONS.md)

### 7.9 Owner decision — M7 controlled acceptance and P0 prototype (29/11/2026)

Owner nghiệm thu M7.01–M7.03 trong phạm vi controlled synthetic đã kiểm, dựa trên 412 full PASS, 59 targeted PASS, coverage 86,25%, 397 ca giữ lại, 295 historical hashes và 63 draft schema. Full M7 DoD BLOCKED, full M6 PENDING, full M4/M3 BLOCKED, full M2 exit NO_GO. M5 §20.2 MET trong Local Agent Core scope. [M7 accepted run](../artifacts/m7/RUN_INDEX.json)

Owner cấp riêng prototype AppContainer synthetic tại `D:\FinAgentRuntime\M7-Canary`, profile per-attempt, ACL tối thiểu trên subtree mới, staging exact offline và rollback. Owner cấp bounded implementation cho authored B02 hybrid hai ô Gross code 20. F.6 yêu cầu grade authority phù hợp. Gate A–G vẫn áp dụng cho workload thật. [Authority và preflight P0](../artifacts/m7/runs/20261129T011347Z-08d3b8ea5c82497f98e25d859f75da80/P0_PREFLIGHT.json)

### 7.10 Owner decision · P0 targeted closure và Grade B synthetic (30/11/2026)

Owner chấp thuận kết quả P0 synthetic dựa trên 416 full PASS, 24 targeted PASS, coverage 86,18%, 295 hash lịch sử và 63 draft schema. M7 controlled giữ `OWNER_ACCEPTED_SYNTHETIC`. Full M7 `BLOCKED`, full M6 `PENDING`, full M4/M3 `BLOCKED`, full M2 `NO_GO`. Gate C `BLOCKED` và real-development `NO_GO`. [Baseline đã duyệt](../artifacts/m7/runs/20261130T054827Z-0aa3455ac69045eba8fae626bb3d1740/P0_RUN_INDEX.json) · [Owner decision và follow-up preflight](../artifacts/m7/runs/20261130T074640Z-b5fbcd26b6c44f698d9a9f1e6e858c03/FOLLOWUP_BASELINE.json)

`p0-b02-synthetic-grade-b-1` chỉ mở eligibility trong một lượt xác minh fixture `ccd4f8f68c8a4e23bffbfa9702e2358e3ad8a8e6eb37cfbcc8d656e9f9357437`. Scope gồm hai ô Gross code 20, Current 2025 và Comparative 2024, separate, VND ×1, role amount, basis book, profile `synthetic-numeric-v1`. Quyền bị giới hạn theo source revision, scope proof, hai recognizer và exact installation. Admission phụ thuộc F.6 và B004 theo từng kỳ. Owner cũng duyệt cách kiểm synthetic non-loopback. Chạy thực tế chờ exact IPv4:port và xác nhận quyền listener. [Policy scope](../src/finagent/p0_grade_b.py)

### 7.11 Owner decision · Một lượt xác minh F.6 synthetic (30/11/2026)

Owner ghi nhận 421 full PASS, 34 targeted PASS và sự cố hai cửa sổ quyền ở P0 targeted trước. Quyết định trước vẫn `CONSUMED`. Owner cấp đúng một lượt mới với decision SHA-256 `72f32ef19ef620bfacf56c9efd298a49d74239b6e33652147bf8207f6f71aec3`, dùng nguyên scope, policy và các pin ở §7.10. Chỉ dùng committed checkpoints synthetic còn tồn tại và đã xác minh. Claim atomically trước khi mở quyền, giữ consumed sau crash hoặc lỗi. M7 controlled giữ `OWNER_ACCEPTED_SYNTHETIC`. Full M7 `BLOCKED`, M6 `PENDING`, M4/M3 `BLOCKED`, M2 `NO_GO`. Gate C vẫn `BLOCKED` và real-development `NO_GO`. [Bản ghi lượt trước](../artifacts/m7/runs/20261130T074640Z-b5fbcd26b6c44f698d9a9f1e6e858c03/P0_TARGETED_CLOSURE.md) · [Broker tách riêng](../tools/p0_f6_verify.py)

### 7.12 Owner decision · Final synthetic downstream verification (30/11/2026)

Owner ghi nhận canonical publication `PARTIAL` của §7.11 với 8 native facts, 2 OCR facts và bốn B004 PASS trong đúng scope authored B02. Owner cấp quyền chọn một đường downstream theo quyết định SHA-256 `5bae6e740594363ba24fa4236a89082719cb3eed5eb596884fd176db0545533b`. Path A chỉ dùng snapshot cũ nếu authorization hiện hành cho phép. Path B chỉ dùng sau khi xác minh A bị chặn và preflight đạt, với đúng một claim, một publication cycle và các checkpoint đã pin từ §7.11. Review chỉ được cấp cho thao tác inspection có kiểm soát. Quyết định cũ giữ `CONSUMED`. Các trạng thái milestone, Gate A–G và real-development giữ theo §7.11. [Bằng chứng canonical trước](../artifacts/m7/runs/20261130T115836Z-9af0064693254ee9b336f13b630c4cd6/F6_COMMIT_METADATA.json)

### 7.13 Owner acceptance · Synthetic core và real-development readiness (30/11/2026)

Owner nghiệm thu OCR-to-verified-answer trong đúng fixture authored B02 synthetic theo quyết định SHA-256 `4012cceb2d3066328484c5770aaf8145920f3e511eb4947bed725e212698f093`. Đã kiểm Path A deny và một Path B publication, 8 native facts, 2 OCR facts, B004 PASS cho hai kỳ, một acknowledgment, hai receipt và exact-byte delivery. Owner đóng P0 về hybrid admission và downstream verification. Baseline controlled là 426 full PASS, 42 targeted PASS, coverage 85,83% với ngưỡng 80%. Ba Grade B decision records giữ trạng thái consumed, cùng lịch sử lỗi, receipts và hai canonical database hashes. [Nghiệm thu và evidence](../artifacts/m7/runs/20261130T122235Z-4369bbd5e2db4bdab4c8c5bc217b9174/F6_FINAL_HANDOFF_INDEX.json)

M5 §20.2 `MET_LOCAL`. Full M2 `NO_GO`, M3/M4 `BLOCKED`, M6 `PENDING`, M7 controlled `OWNER_ACCEPTED_SYNTHETIC`, full M7 `BLOCKED`. Gate C `BLOCKED`, real-development `NO_GO`, M8/M9 chưa mở. Owner giao chuẩn bị một gói quyết định native-only cho B01/B02, ưu tiên `debt_ratio` và `gross_margin`. A/E/F/G `PENDING` và B/C/D `BLOCKED`. Gate G cần quyết định thực thi riêng sau khi A–F đạt trong đúng workload. [Gói quyết định A–G](../artifacts/m7/REAL_DEVELOPMENT_DECISIONS.md)

### 7.14 Owner decision · Chuẩn bị native-only pilot HPG (30/11/2026)

Owner chọn BCTC hợp nhất HPG 2025 sau kiểm toán công bố 27/03/2026. Scope chuẩn bị gồm một PDF/revision, consolidated, B01/B02, hai cột in, `debt_ratio`, `gross_margin`, native-only và OCR budget 0. Owner duyệt phương án thiết kế `D:\FinAgentRuntime\RealDev`. Exact broker/operator, bounded ACL authority, sync và encryption proof vẫn chờ. Quyết định SHA-256 `4ba39b31721b535e5105b7cbf5856ae7ffc46afc8ba39e0989d72fbc0ff4f039` cấp quyền chuẩn bị, đọc metadata và quan sát read-only. A/E/F `PENDING`, B/C/D `BLOCKED`, G `NOT_AUTHORIZED`, real-development `NO_GO`. [Báo cáo chuẩn bị](../artifacts/m7/runs/20261130T133655Z-9c0a74e6f29743bb97f23c3378dfe973/FIRST_REALDEV_PREPARATION.md)

### 7.15 Owner decision · Public development trước private production (03/12/2026)

Owner quyết định phát triển và tối ưu Core trên nguồn public được cấp quyền, rồi kiểm chứng độc lập trước khi triển khai private production. Đề xuất hai policy profiles `PUBLIC_DEVELOPMENT` và `PRIVATE_PRODUCTION` dùng chung OCR Orchestrator, Financial Understanding, F.6 admission, canonical store, Financial Kernel, Retrieval, Agent Core và Final Verifier. Phạm vi execution, source rights và security equivalence tiếp tục review theo workload. Quyết định SHA-256 `e07b62d5b063ffa45ae4d0cd4039d7d764772cf2f9d82f92aebea5b69b5f9218` xác lập thứ tự phát triển, giữ nguyên grants hiện hành và yêu cầu approval riêng cho thu nhận, parser/worker thật, kích hoạt policy, OS/storage changes và production. [Gate applicability](SECURITY_POLICY.md#s15-execution-profiles-và-phạm-vi-áp-dụng-gate) · [Pilot và backlog](DEVELOPMENT_PLAN.md#public-development-sequence)

Baseline nghiệm thu §7.13 giữ 426 full PASS, 42 targeted PASS, coverage 85,83%, 63 draft schemas và positive OCR-to-verified-answer trong exact authored B02 synthetic. P0 hybrid/downstream đã đóng, ba Grade B decisions vẫn consumed. Owner evidence sau đó xác nhận recovery kỹ thuật của candidate bootstrap lịch sử. Gói bootstrap mới giữ `FINAL_BOOTSTRAP_PACKAGE_PENDING_OWNER_REVIEW`. Đây là tiến triển local, chưa có quyền real-data storage hoặc protected deployment mới. A/E/F `PENDING`, B/C/D `BLOCKED`, G `NOT_AUTHORIZED`, real-development `NO_GO`; M8/M9 giữ trạng thái hiện hành. [Baseline evidence](../artifacts/m7/runs/20261130T122235Z-4369bbd5e2db4bdab4c8c5bc217b9174/F6_FINAL_HANDOFF_INDEX.json) · [Recovery và gói mới](../artifacts/m7/runs/20261203-final-bootstrap-execution/FINAL_BOOTSTRAP_PACKAGE_REVIEW.md)

Quyết định còn thiếu gồm exact source và purpose/rights cho original cùng derivatives, operator/reviewer và local storage/retention, exact isolation probes và quyền đọc OS evidence, worker/runtime scope, financial expert và oracle độc lập, rồi từng authorization qua Gate G. Mọi đề xuất thay security baseline, kể cả ngoại lệ mã hóa public-only, cần threat model, residual risk và compensating controls được Owner xét riêng. Private production tiếp tục giữ các yêu cầu ở S.15 và roadmap M9.

Assignment SHA-256 `062b30cbbce2cd439ef014e4bf41f42048024091c2a604065c4f9ca395cadc21` cấp quyền triển khai policy support giới hạn bằng authored synthetic fixtures trong Core hiện có. Duy trì các gate và grant thật nói trên. HPG hợp nhất 2025 sau kiểm toán vẫn là ứng viên ưu tiên. Nếu cần nguồn thay, sàng lọc báo cáo doanh nghiệp có ngữ nghĩa tài chính tương đương và căn cứ quyền phù hợp trước khi trình Owner. [Scope và thứ tự pilot](DEVELOPMENT_PLAN.md#public-development-sequence)

### 7.16 Owner acceptance · Public-development fixture slice (04/12/2026)

Owner nghiệm thu đúng authored synthetic, native-only, shared Core. Baseline controlled mới là **432 full PASS, 0 FAIL/ERROR/SKIP, coverage 86,00% với ngưỡng 80%**. Giữ 426 ca trước đó, thêm 6 ca public-development, giữ nguyên 63 draft snapshot và xác minh 295 hash lịch sử. Receipt xác minh gross margin 40%, debt ratio 70% và quyền hiện hành. Owner nghiệm thu cả kiểm thu hồi quyền và bản sửa retry Windows I/O có giới hạn. [Full gate](../artifacts/m7/runs/20261203T173637Z-be4e69d38d4a4ab8b05519f1e683839c/QUALITY_GATE.json) · [Receipt](../artifacts/m7/runs/20261203T173637Z-be4e69d38d4a4ab8b05519f1e683839c/PUBLIC_DEVELOPMENT_SLICE.json)

Owner giao phát triển recovery trong phạm vi fixture, engine, runtime và grant synthetic hiện hành. Recovery tạo observations hoặc candidates. F.6 giữ quyền admission duy nhất. Các vòng P0 Grade B đã đóng, mọi quyết định consumed và receipt revoked giữ trạng thái cũ. Source readiness tiếp tục theo S.15, với A/E/F `PENDING`, B/C/D `BLOCKED`, G `NOT_AUTHORIZED` và real-development `NO_GO`. [S.15](SECURITY_POLICY.md#s15-execution-profiles-và-phạm-vi-áp-dụng-gate)

### 7.17 Owner acceptance · Autonomous native recovery (04/12/2026)

Owner nghiệm thu luồng native recovery trong đúng fixture synthetic. Baseline controlled mới là **439 PASS, 0 FAIL/ERROR/SKIP, coverage 86,18% với ngưỡng 80%**. Giữ 432 ca trước, thêm 7 ca, đối chiếu 63 draft schema và 295 hash lịch sử. F.6 đã công bố 40 fact, gồm hai toán hạng có native support. Final Verifier xác minh debt ratio 70% và abstention cho current ratio thiếu CurrentLiabilities. [Full gate](../artifacts/m7/runs/20261204T053019Z-ec17374ee6c94465ae0b00323a6cca09/QUALITY_GATE.json) · [Trace và receipt](../artifacts/m7/runs/20261204T053019Z-ec17374ee6c94465ae0b00323a6cca09/NATIVE_RECOVERY.json)

Owner giao chuẩn bị một preflight OCR hybrid B02, kiểm permit lifecycle và trình manifest. Fresh OCR inference và Grade B admission cần quyết định riêng cho đúng manifest. Source readiness tiếp tục theo S.15.

### 7.18 Owner acceptance · OCR permit lifecycle và blocked preflight (04/12/2026)

Owner nghiệm thu trong phạm vi synthetic đã kiểm. Baseline controlled mới là **441 full PASS**, 38 targeted PASS, 0 FAIL/ERROR/SKIP và coverage 85,58% với ngưỡng 80%. Đối chiếu giữ đủ 439 ca trước, 63 draft schema, 295 hash evidence lịch sử và 17 permit lịch sử. Trace authorization-denied kết thúc bằng verified `ABSTAIN`, 0 model dispatch, 0 Grade B window và 0 fact OCR mới. [Full gate](../artifacts/m7/runs/20261204T085054Z-ea5faf9010c643e688d6fd84a3c30da4/QUALITY_GATE.json)

Owner cho phép dựng lại wheel FinAgent trong môi trường synthetic offline riêng và hoàn tất luồng hai engine qua F.6. Quyền chạy đúng một cycle, phát hành fresh permit và mở Grade B cần quyết định riêng cho SHA-256 của manifest cuối. Public native pilot tiếp tục theo quyền nguồn và các gate áp dụng tại S.15.

### 7.19 Owner acceptance · Dual-engine implementation và quyền có điều kiện

Owner nghiệm thu implementation và worker offline trong phạm vi synthetic theo baseline mới **446 full PASS**, 43 targeted PASS, 0 FAIL/ERROR/SKIP và coverage 85,09% với ngưỡng 80%. Phạm vi nghiệm thu gồm 63 schema snapshot, 295 hash lịch sử, 17 permit lịch sử và worker đã đối chiếu 66 distribution cùng 43 module FinAgent. [Full gate](../artifacts/m7/runs/20261204T103348Z-663252b5e650422ab599ef8d5850a489/QUALITY_GATE.json)

Owner cấp quyền có điều kiện đúng một cycle cho manifest SHA-256 `29430d31300dfed5352f79d2eb41c3d1a562185cf2b9f8af9df694c8145f6536`. Runner phải dừng nếu precondition bất kỳ thất bại. [Manifest](../artifacts/m7/runs/20261204T103533Z-a2865a76e77b414db8ad7da30a0429a6/FINAL_OCR_EXECUTION_MANIFEST.json)

### 7.20 Owner acceptance · ReceiptPermit và nguồn public-development

Owner nghiệm thu bản sửa `ReceiptPermit` với **448 full PASS**, 45 targeted PASS, coverage 85,09%, 63 schema snapshot và 295 hash lịch sử. **448 PASS** là baseline controlled mới. Owner cấp quyền có điều kiện đúng một cycle synthetic cho manifest SHA-256 `0df6a84c93600c6fb7f29d2bb8dab78f15ad320c578b92fbc43decaba7e3c867`. Quyết định §7.19 giữ `CONSUMED`. [Full gate](../artifacts/m7/runs/20261204T110420Z-ec198675297248829cee2ce26381968b/QUALITY_GATE.json) · [Manifest được duyệt](../artifacts/m7/runs/20261204T110516Z-9652bfd75566491f92755733b4093910/FINAL_OCR_EXECUTION_MANIFEST.json)

Owner chấp thuận **Network Rail Limited Annual Report and Accounts 2025** làm nguồn public-development đầu tiên trong phạm vi nội dung OGL v3.0. Quyền thu nhận và xử lý phụ thuộc storage, parser isolation, runtime và execution authority theo S.15. Provenance, attribution, revision và SHA-256 gắn với artifact thực thu nhận. Phạm vi financial pilot theo chuẩn và cách trình bày của nguồn. [Bản công bố và thông báo quyền](https://www.networkrail.co.uk/wp-content/uploads/2025/07/Network-Rail-Limited-ARA-2025.pdf#page=2) · [S.15](SECURITY_POLICY.md#s15-execution-profiles-và-phạm-vi-áp-dụng-gate)

### 7.21 Owner acceptance · OCR latency profile và ngoại lệ lưu trữ Network Rail

Owner nghiệm thu **451 full PASS**, 48 targeted PASS, coverage 84,80%, 63 schema snapshots và 295 hash lịch sử. Owner cấp đúng một cycle synthetic theo SHA-256 `6da0dcb19c29432791c512ab02e890bd4d09e05346a9622142c56c78d1237d89` với profile `dual-b02-1.1.0`. Claim đã `CONSUMED` sau khi runner hoàn thành cycle. [Full gate](../artifacts/m7/runs/20261204T124050Z-c0e42e9a8a874a0f8504b564bd6bc251/QUALITY_GATE.json) · [Execution và receipt](../artifacts/m7/runs/20261204T125344Z-5462338aa12e4dbb97b6b0d535775f18/OCR_EXECUTION.json)

Owner chấp thuận có điều kiện quarantine `D:\FinAgentRuntime\RealDev\Public\NetworkRailFY2025` và ngoại lệ plaintext cho đúng pilot public, non-sensitive, trong phạm vi giấy phép. Điều kiện gồm local ngoài sync và backup tự động, effective least-privilege ACL, giữ source và derivatives tối đa 7 ngày, kiểm cleanup/purge/rollback, loại private data và secrets, chặn raw-data egress. Ngoại lệ này áp dụng cho đúng quarantine và derivatives của pilot trong storage được duyệt.

Residual risks gồm đọc trực tiếp ổ đĩa khi mất host, quyền quản trị local, bản sao ngoài quyền kiểm soát nếu lịch sync/backup đổi, và spill qua temp/profile/pagefile hoặc dump. Controls trước thực thi gồm chứng minh ranh giới sync/backup, bảo vệ DACL ngay từ lúc tạo, kiểm effective ACL và đường dẫn/volume, giới hạn temp, phòng ngừa bản sao ngoài storage, xác minh purge và thu hồi grant sau pilot. Dừng khi phân loại nguồn, quyền, ACL, sync/backup hoặc cô lập thay đổi. Acquisition, native-only inspection và financial pilot giữ các điều kiện riêng của S.15. [S.15](SECURITY_POLICY.md#s15-execution-profiles-và-phạm-vi-áp-dụng-gate)

### 7.22 Owner acceptance · Đóng synthetic B02 autonomous recovery

Owner nghiệm thu cycle synthetic `dual-b02-1.1.0` trong đúng phạm vi fixture B02 và baseline **451 PASS**. Paddle Mobile và Tesseract mỗi engine đọc đúng 2/2 ô theo oracle, F.6 publish revision 2, B004 đạt 4/4, Final Verifier xác minh gross margin `DECREASED`. Agent wall 13,43 giây. Claim `CONSUMED`, cleanup và thu hồi quyền đã xác minh. Chỉ mở lại assignment khi có regression thực tế. [Cycle đã nghiệm thu](../artifacts/m7/runs/20261204T125344Z-5462338aa12e4dbb97b6b0d535775f18/OCR_EXECUTION.json)

### 7.23 Owner decision · Capability-first với báo cáo public trong danh mục cung cấp

Owner xác nhận quyền của bộ dữ liệu public cung cấp trong `data/` và cấp quyền đọc, render, OCR, tạo derivatives, phân tích, lập chỉ mục và thử nghiệm development trong phạm vi đã xác minh. Tách DEV và HOLDOUT theo danh mục. Hoãn chứng minh OS network deny, WFP, Event 5157 và LAN probes cho phạm vi development này. Gate C vẫn `BLOCKED`. Giữ parser isolation, ACL, các giới hạn tài nguyên, quyền hiện hành và no raw-data egress.

Quyết định phát triển giữ F.6, ContextBinding, Canonical Store, provenance, Financial Kernel và Final Verifier làm các ranh giới hiện hành. Thay đổi trọng yếu về financial policy, security controls, quyền hệ điều hành, chi phí, egress hoặc giấy phép nằm ngoài quyền tự quyết của coding agent. Synthetic B02 tiếp tục CLOSED với baseline **451 PASS**. Không mở private production hoặc dùng HOLDOUT để tối ưu.

### 7.24 Owner decision · Standing authorization M1–M7 cho Public Development

Owner nghiệm thu baseline **452 PASS**, 0 FAIL/ERROR/SKIP, coverage 84,83%, đủ 451 ca trước đó, 63 draft schema snapshots và 295 hash lịch sử. Synthetic B02 tiếp tục CLOSED và các claim đã CONSUMED giữ nguyên.

Owner cấp ủy quyền liên tục để triển khai, tích hợp, thử và cải thiện M1–M7 trong Public Development. Ưu tiên PDF local đã xác minh trong `data/` và giữ HOLDOUT độc lập. Quyền dùng nội bộ offline cho các binary, model, dictionary và traineddata OCR đã ghim được mở sang Public DEV trong phạm vi giấy phép, giữ notices và cấm phân phối lại. Permit mới vẫn do trusted host cấp, kiểm pin, expiry và revocation. [Quyền và pin runtime OCR](../artifacts/ocr/PUBLIC_DEV_RUNTIME_AUTHORITY.json)

Gate C vẫn `BLOCKED` theo ngoại lệ ở §7.23. Giữ AppContainer, Windows Job, ACL, giới hạn tài nguyên và no raw-data egress. F.6 tiếp tục là quyền admission duy nhất với policy phù hợp. Thay đổi security policy, điều kiện bên thứ ba, egress, chi phí và financial policy trọng yếu cần quyết định riêng. Private production nằm ngoài ủy quyền này.

### 7.25 Owner acceptance · Baseline OCR public 455 PASS

Owner nghiệm thu **455 PASS** và coverage **84,81%** làm baseline controlled development. Phạm vi ủy quyền §7.24 tiếp tục áp dụng cho dựng bảng, đối chiếu theo ô và kiểm chứng local LLM trên dữ kiện đã admission. Synthetic B02 tiếp tục CLOSED. HOLDOUT và `Data_Test` tách khỏi execution.

### 7.26 Owner acceptance · Baseline 459 PASS và phạm vi Core

Owner nghiệm thu **459 PASS**, 0 FAIL/ERROR/SKIP, coverage **84,58%**. Áp dụng ủy quyền liên tục M1–M7 cho Core Public Development trên PDF local trong `data/`. Gate C được đóng băng ở trạng thái hiện hành và nằm ngoài công việc phát triển. Private Development và Private Production ngoài phạm vi. Synthetic B02 tiếp tục CLOSED. Bảo toàn dữ liệu gốc, 63 schema snapshots, 295 hash lịch sử, `Data_Test` và HOLDOUT.

### 7.27 Owner acceptance · Baseline 460 PASS và phạm vi B01 FPT

Owner nghiệm thu **460 PASS**, 0 FAIL/ERROR/SKIP, coverage **84,68%**. Tiếp tục standing authorization M1–M7. Gate C giữ nguyên. Synthetic B02 đã đóng, `Data_Test`, HOLDOUT và private production ngoài phạm vi. [Bằng chứng baseline](../artifacts/m7/runs/20261205T043003Z-92c7f0c1a1d64010bb49dc8a0e0f583e/QUALITY_GATE.json)

Owner ủy quyền có điều kiện cho B01 FPT FY2024 hợp nhất, SHA-256 `9faa0caa29c71548b776756182172cdb9cb03eaeaa2fdedcba66690e310a0abe`, revision `rev-bbd7544cb25f5cf9bc8f0945c3663537`. Admission yêu cầu đúng định danh, ContextBinding có bằng chứng từng trường, oracle độc lập, closure quan sát được cho B003 và tất cả điều kiện F.6. Phạm vi bao gồm áp dụng các quy tắc tài chính đã duyệt. Thay đổi quy tắc, công thức, tolerance hoặc admission criteria cần quyết định riêng.

### 7.28 Owner acceptance · Baseline 463 PASS và đối chứng B01 một phần

Owner nghiệm thu **463 PASS**, 0 FAIL/ERROR/SKIP và coverage **84,75%**. Standing authorization M1–M7 tiếp tục cho dữ liệu DEV công khai đã xác minh. Gate C `BLOCKED`, synthetic B02 `CLOSED`. `Data_Test`, HOLDOUT và private environments ngoài phạm vi. [Full gate baseline](../artifacts/m7/runs/20261205T095241Z-1b4cd7b6bb064f9097b6e2eccdb26ad7/QUALITY_GATE.json)

Owner xác nhận đối chứng trực tiếp mẫu B 01 – DN/HN hợp nhất, cột trái 31/12/2024, cột phải 31/12/2023, VND và dấu chấm phân nhóm hàng nghìn. Local oracle có 8/12 giá trị, mã in tổng tài sản `270`, hai đối chiếu phần tài sản sai lệch 0 VND. Oracle chỉ dùng để chấm đối chứng. Điều kiện F.6 tại §7.27 vẫn áp dụng cho B01 FPT.

### 7.29 Owner acceptance · Baseline 466 PASS

Owner nghiệm thu **466 PASS**, 0 FAIL/ERROR/SKIP, coverage **84,36%**, tiếp tục standing authorization M1–M7 cho PDF local DEV. Gate C `BLOCKED`, synthetic B02 `CLOSED`. HOLDOUT và môi trường private ngoài phạm vi. Mã in `270` tiếp tục dùng trong template B01-DN/HN hiện hành, template synthetic giữ mã `280`. Đối chứng `400/440` sẽ được bổ sung khi Owner cung cấp. [Full gate baseline](../artifacts/m7/runs/20261205T153319Z-9dcd3ab7e04b422ea948a65f546bf773/QUALITY_GATE.json)

### 7.30 Owner acceptance · Baseline 470 PASS

Owner nghiệm thu **470 PASS**, 0 FAIL/ERROR/SKIP, coverage **84,34%**. Tiếp tục standing authorization M1–M7. Gate C `BLOCKED`, synthetic B02 `CLOSED`. Owner cung cấp thêm hai PNG gốc FPT trang vật lý 12 cho mã `400/440`. Vai trò của ảnh là chấm đối chứng độc lập. Điều kiện F.6 tại §7.27 tiếp tục áp dụng. [Full gate baseline](../artifacts/m7/runs/20261206T022815Z-8186c90405ff4e81a658b3e00730a61f/QUALITY_GATE.json) · [Đối chiếu PNG](../artifacts/m7/runs/20261206T082727Z-e9c40664abe9421682b53feb3f9f2a69/B01_ORACLE_COMPLETION.json)

### 7.31 Owner acceptance · Baseline 476 PASS

Owner nghiệm thu **476 PASS**, 0 FAIL/ERROR/SKIP, coverage **85,11%**, 65 schema draft gồm 63 snapshot trước và 295 hash lịch sử. Tiếp tục M1–M7. Gate C `BLOCKED` và đóng băng. Synthetic B02 `CLOSED`. Oracle FPT đã khóa đủ 12 ô; điều kiện F.6 tại §7.27 tiếp tục áp dụng theo đúng source/revision. [Full gate baseline](../artifacts/m7/runs/20261206T083101Z-437f4ec8b25e42c0b99bb353cab5ecfd/QUALITY_GATE.json)

### 7.32 Owner acceptance · Baseline 478 PASS và Qwen 1.5B

Owner nghiệm thu **478 PASS**, 0 FAIL/ERROR/SKIP, coverage **85,50%**, 65 schema draft và 295 hash lịch sử. Tiếp tục M1–M7. Gate C `BLOCKED` và đóng băng, synthetic B02 `CLOSED`. Owner duyệt acquisition và thử offline có điều kiện đúng `Qwen/Qwen2.5-1.5B-Instruct-GGUF`, `qwen2.5-1.5b-instruct-q4_k_m.gguf`, revision `dd26da440ef0330c47919d1ecae0966d24022222`, 1.117.320.736 bytes, SHA-256 `6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e`, Apache-2.0. Phạm vi dùng runtime đã ghim và các caps hiện hành. [Full gate baseline](../artifacts/m7/runs/20261206T092857Z-a6e79c96cbe54e86a7d7c7a1c912ae57/QUALITY_GATE.json) · [Pointer chính thức](https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/raw/dd26da440ef0330c47919d1ecae0966d24022222/qwen2.5-1.5b-instruct-q4_k_m.gguf)

Owner duyệt hướng mapping B01 VAS `100/200/270/300/400/440`, với `200` là `NoncurrentAssets` và `300` là tổng nợ phải trả theo định nghĩa `Debt` của Debt Ratio. Numeric profile, rule fingerprint và publication F.6 cần quyền đúng source/revision. [Định nghĩa Debt Ratio](FINANCIAL_KERNEL_DESIGN.md)

### 7.33 Owner acceptance · Baseline 482 PASS và As-Reported Public DEV

Owner nghiệm thu **482 PASS**, 0 FAIL/ERROR/SKIP, coverage **85,48%**, 65 schema draft và 295 hash lịch sử. Owner duyệt định hướng As-Reported có version riêng và cấp quyền có điều kiện cho FPT B01 hợp nhất kỳ `2023-12-31`, `public-dev-vn`, VAS, VND, multiplier 1 khi bằng chứng nguồn được kiểm lại. Source SHA-256 `9faa0caa29c71548b776756182172cdb9cb03eaeaa2fdedcba66690e310a0abe`, revision `rev-bbd7544cb25f5cf9bc8f0945c3663537`. Exact grant vẫn cần scope hiện hành, policy pins và checkpoint đã commit. Gate C `BLOCKED` và đóng băng, synthetic B02 `CLOSED`. [Full gate đã nghiệm thu](../artifacts/m7/runs/20261206T134234Z-921eee4cc660493cbf9b20d9be8fcda0/QUALITY_GATE.json) · [Kiểm tra trước admission](../artifacts/m7/runs/20261206T140719Z-673951c29ddc436a8432eca85e793a7d/B01_2023_ADMISSION_PREFLIGHT.json)

### 7.34 Owner acceptance · Baseline 490 PASS và quyền có điều kiện theo exact policy

Owner nghiệm thu **490 PASS**, 0 FAIL/ERROR/SKIP, coverage **85,53%**, 65 schema draft, 295 hash lịch sử và As-Reported B01 trong phạm vi fixture. Owner duyệt có điều kiện bốn pin template, rules, numeric profile và definitions trong handoff SHA-256 `9c7706c4cf883c07e687b4747cec480b6a91a2151e9f8051565532d2a516bd6d` cho đúng source, revision, kỳ, tenant và basis ở §7.33. Trusted broker có quyền cấp grant hữu hạn sau khi kiểm đủ điều kiện về quyền nguồn, runtime, dispatch, phạm vi và F.6. Gate C `BLOCKED` và synthetic B02 `CLOSED`. [Full gate đã nghiệm thu](../artifacts/m7/runs/20261206T141959Z-c5a90ec07cad453280acc7a2b33876d9/QUALITY_GATE.json) · [Exact pins](../artifacts/m7/runs/20261206T145807Z-a0b4e4786f0f43af8ee1d95ec4608893/B01_EXECUTION_EVIDENCE.json)

### 7.35 Owner acceptance · Baseline 493 PASS và Native Window Commit trên fixture

Owner nghiệm thu **493 PASS**, 0 FAIL/ERROR/SKIP, coverage **85,38%**, 65 schema draft và 295 hash lịch sử. Native Window Commit được nghiệm thu trong exact synthetic fixture đã kiểm chứng. Quyền hiện hành ở §7.24–§7.34 áp dụng theo đúng phạm vi, gồm bốn pin tài chính FPT đã khớp. Gate C `BLOCKED` và synthetic B02 `CLOSED`. [Full gate](../artifacts/m7/runs/20261206T192834Z-113ea8ead5124177a9a454b620e51bae/QUALITY_GATE.json) · [Native window fixture](../artifacts/m7/runs/20261206T192739Z-4a5379fb14834dad97ab3137eece3e9a/NATIVE_WINDOW_EXECUTION.json)

### 7.36 Owner acceptance · Baseline 495 PASS và checkpoint FPT

Owner nghiệm thu **495 PASS**, 0 FAIL/ERROR/SKIP, coverage **85,21%**, 65 schema draft và 295 hash lịch sử. Nghiệm thu Native Window và hai checkpoint OCR thực trong phạm vi FPT đã kiểm chứng. Quyền development hiện hành và bốn pin chính sách tài chính FPT tiếp tục áp dụng. Gate C `BLOCKED` và đóng băng, synthetic B02 `CLOSED`. [Full gate](../artifacts/m7/runs/20261206T200557Z-d56bff20939d4e11959e1d47490fa9c6/QUALITY_GATE.json) · [Native checkpoint](../artifacts/m7/runs/20261206T194447Z-1c36ec0919fc4bd28ef847da39251355/FPT_NATIVE_WINDOW_EXECUTION.json) · [OCR checkpoints](../artifacts/m7/runs/20261206T195342Z-69301599f0f24c059f79f48d500510b5/FPT_ADMISSION_EXECUTION.json)

### 7.37 Owner acceptance · Baseline 504 PASS và receipt FPT As-Reported

Owner nghiệm thu **504 PASS**, 0 FAIL/ERROR/SKIP, coverage **84,73%** cùng receipt thực và Agent-initiated OCR recovery của FPT B01 tại **31/12/2023**. Debt ratio **50,3457%**, B003 **3/3 PASS**, SourcePrecision `unknown` và receipt `CAVEATS`. Canonical Store, Retrieval, repin và Final Verifier đã chạy trong scope này. Oracle chỉ dùng ngoài runtime. Quyền và policy F.6 tại §7.33–§7.34 giữ nguyên. Gate C `BLOCKED` và đóng băng, synthetic B02 `CLOSED`. [Full gate](../artifacts/m7/runs/20261207T053427Z-a5827f5fddf242f59605b91c0da8d5e7/QUALITY_GATE.json) · [Receipt FPT](../artifacts/m7/runs/20261207T052344Z-4ed43f70ad6e4e65a13fdc9ee0377161/FPT_ADMISSION_EXECUTION.json)

### 7.38 Owner acceptance · Baseline 510 PASS và provenance VNM

Owner nghiệm thu **510 PASS**, 0 FAIL/ERROR/SKIP và coverage **84,74%** trong controlled development. Phạm vi gồm nhận diện B01/B02/B03 nhiều trang, crop recovery do hệ thống đề xuất trên VNM và kiểm chứng nguồn của literal được chọn. Tiếp tục standing authorization theo scope hiện hành. Receipt FPT B01 kỳ 2023 đã nghiệm thu tại §7.37. Gate C `BLOCKED` và đóng băng, synthetic B02 `CLOSED`. [Full gate](../artifacts/m7/runs/20261207T114546Z-c7ef96edc516462183b8bb7c655f61b7/QUALITY_GATE.json)

### 7.39 Owner acceptance · Baseline 513 PASS và runtime reuse trong phiên broker

Owner nghiệm thu **513 PASS**, 0 FAIL/ERROR/SKIP, coverage **84,74%** trong controlled development. Phạm vi gồm runtime reuse trong phiên broker đã kiểm chứng, Qwen và Agent recovery trên FPT B01 kỳ 2023 qua F.6 và Final Verifier, `FlowPeriod` candidate VNM có bằng chứng, cùng narrative quote verification trên fixture. Tiếp tục standing authorization trong scope hiện hành. Các policy B02/B03 mới cần phê duyệt exact pins trước admission. Gate C `BLOCKED` và đóng băng, synthetic B02 `CLOSED`. [Full gate](../artifacts/m7/runs/20261207T125425Z-6ee234ce69c04bee8722025cb5e569c8/QUALITY_GATE.json)

### 7.40 Owner acceptance · Baseline 517 PASS và context có kiểm chứng

Owner nghiệm thu **517 PASS**, 0 FAIL/ERROR/SKIP, coverage **84,53%**, cùng Verified Document Metadata trên VNM và FPT, checkpoint expansion, FlowPeriod recovery và deduplication trong phạm vi đã chạy. Standing authorization tiếp tục áp dụng trong Public DEV. Gate C `BLOCKED` và đóng băng. Synthetic B02 `CLOSED`. Financial admission B02/B03 vẫn cần exact policy pins và grant hiện hành qua F.6. [Full gate](../artifacts/m7/runs/20261207T192116Z-f7c0eab0808c424b90a5a47caad6ee7a/QUALITY_GATE.json)

Owner duyệt hướng thiết kế VAS B02/B03 và thử E5 offline trong Public DEV. Wheel ONNX Runtime 1.23.2 có điều khoản Intel MKL bổ sung và được giữ ở mức acquisition theo quyết định Owner. Phạm vi evaluation dùng OpenVINO CPU và ghi nhận chính xác kết quả đo trước khi xem xét runtime khác. [Lượt AppContainer](../artifacts/m7/runs/20261208T003819Z-9baadf6143794193a19b929333dbd70f/E5_RETRIEVAL_EXECUTION.json)

### 7.41 Owner acceptance · Baseline 524 PASS và kích hoạt VNM B02

Owner nghiệm thu **524 PASS**, 0 FAIL/ERROR/SKIP, coverage **84,64%**, 65 schema draft, 295 hash lịch sử và pre-F.6 cho năm ô B02 đã đối chiếu. Owner duyệt policy `vas-flow-public-dev-0.2.1` theo manifest SHA-256 `d2c664d96382a7db290f1eeb60647305f8cd652e89fba11102729411e6c74b5f` và checkpoint `3f88a008b3af554cfa2006f2f2c895331c7c24f07fdfc641690b225380e483ba`. Phạm vi là VNM hợp nhất FY2025, tenant `public-dev-vn`, revision `rev-4f109eb2077b58b484b16a6ac293bc07`, kỳ so sánh 2024, VAS, VND ×1 và đúng Sales, Returns, Revenue, Cost, Gross. Trusted broker được cấp quyền cho lượt F.6 và verified delivery trong phạm vi đã ghim. SourcePrecision giữ `unknown`, F.6 quyết định admission, Gate C `BLOCKED` và synthetic B02 `CLOSED`. [Manifest được duyệt](../artifacts/m7/runs/20261210T121205Z-68226d96c7f7468e93eb84b6caffe3b1/VAS_FLOW_EXECUTABLE_POLICY.json) · [Baseline](../artifacts/m7/runs/20261210T121341Z-50651a80de5145e2b91abc6c03e44625/QUALITY_GATE.json)

### 7.42 Owner acceptance · Baseline 533 PASS và VNM B02 kỳ so sánh 2024

Owner nghiệm thu **533 PASS**, 0 FAIL/ERROR/SKIP, coverage **84,64%**, 65 schema draft và 295 hash lịch sử. Nghiệm thu lượt VNM B02 kỳ so sánh 2024 theo đúng revision đã ghim, với 5 facts, B004 2/2, 5 receipt xác minh và biên lợi nhuận gộp 41,4197%. SourcePrecision `unknown` và kiểm thu hồi quyền đã được xác nhận. B02 kỳ 2025 và biến thể B03 tiếp tục ở phạm vi candidate chờ quyết định. Gate C `BLOCKED` và đóng băng. Synthetic B02 `CLOSED`. [Baseline](../artifacts/m7/runs/20261210T171028Z-c55da929944448f39beb7481489bdd1c/QUALITY_GATE.json) · [Lượt đã nghiệm thu](../artifacts/m7/runs/20261210T130028Z-1fa6771dd57c48788bb680a5b86b1b61/VAS_B02_EXECUTION.json)

### 7.43 Owner acceptance · Baseline 548 PASS và kích hoạt có điều kiện VNM B02 FY2025

Owner nghiệm thu **548 PASS**, 0 FAIL/ERROR/SKIP, coverage **84,73%**, 65 schema draft và 295 hash lịch sử. Phạm vi DEV gồm tách mục tiêu, kiểm coverage của intent, Qwen 0.5B trên bộ câu đã đo, truy nguồn thuyết minh Angkormilk, dispatch native/OCR trực tiếp và regression về B004 cùng provenance của flow policy. Gate C tiếp tục `BLOCKED` và đóng băng. Synthetic B02 tiếp tục `CLOSED`, HOLDOUT tách riêng và private production hoãn. [Full gate](../artifacts/m7/runs/20261210T175046Z-691c19acb7d54ee0b61d46f3da06e40c/QUALITY_GATE.json)

Owner kích hoạt có điều kiện manifest `0277446f70801329bd062694aa43ee0e221635cd54f7eac1f8590977610b4001` và policy `df2b6df37a13f218ec347e83dbb5d4d7a12092fd5b044f80c490f3a9be9b45f6`. Phạm vi gồm năm ô B02 VNM FY2025 trên trang vật lý 10, source `ee996ffcb87f0699a59c20b102082666f6716fcf9be8ee314ad2de055f79c940`, revision `rev-4f109eb2077b58b484b16a6ac293bc07`, hợp nhất, VAS, VND ×1, as-reported và precision unknown. F.6 yêu cầu fresh committed independent pair khớp literal ở cả năm ô, chung crop cho Gross và B004.revenue/B004.gross có tolerance 0. Kỳ so sánh 2024 cần quyền đọc còn hiệu lực nếu thực hiện so sánh. [Manifest](../artifacts/m7/runs/20261210T175134Z-363bed7f36b04b8e96a0403bca98d3c7/VAS_B02_2025_ACTIVATION_CANDIDATE.json)

### 7.44 Owner acceptance · Baseline 550 PASS và static dense Public DEV

Owner nghiệm thu **550 PASS**, 0 FAIL/ERROR/SKIP, coverage **84,77%**, đủ 548 test ID đã nghiệm thu, 65 schema draft và 295 hash lịch sử. Nghiệm thu lượt static dense embedding nội bộ trên corpus Public DEV đã kiểm chứng tại revision `f777a93cd958b280b6c7fad5aaac3cd59d676822`. Admission VNM B02 FY2025 và B03, thực thi tài chính trên PDF mới và khái quát hóa LLM tiếp tục cần bằng chứng riêng. Activation có điều kiện ở §7.43 tiếp tục áp dụng đúng phạm vi đã ghim. Gate C `BLOCKED` và đóng băng, Synthetic B02 `CLOSED`, private production hoãn. [Full gate](../artifacts/m7/runs/20261211T002459Z-ad0c80a589a640ff89aeccb1a8f4805a/QUALITY_GATE.json) · [Static dense DEV](../artifacts/m7/runs/20261211T001832Z-8065c932dc714a3792ce9375d2241383/STATIC_RETRIEVAL_DEV_METRICS.json)

### 7.45 Owner acceptance · Baseline 552 PASS và phát triển bằng chứng ký tự

Owner nghiệm thu **552 PASS**, 0 FAIL/ERROR/SKIP, coverage **84,34%**, đủ 550 ca trước, 65 schema draft và 295 hash lịch sử. Agentic RAG BM25, dense và hybrid được nghiệm thu trong scope Public DEV đã đo. Tái dựng ký tự và xác định quyền sở hữu glyph được nghiệm thu ở mức candidate. Gate C giữ `BLOCKED` và đóng băng, Synthetic B02 giữ `CLOSED`. [Full gate](../artifacts/m7/runs/20261211T014457Z-6866973dcbcf442d9f2a2356b78172a7/QUALITY_GATE.json)

Owner cho triển khai và kiểm thử bằng chứng ký tự dạng riêng cho VNM hợp nhất FY2025, revision `rev-4f109eb2077b58b484b16a6ac293bc07`, B02 trang vật lý 10, ô `b02-20-0`. Hash crop `d10ffadebdb13254f880f6c1ab248bde7d0499312b0150ce045ecd456c1cf821`. Quyết định ghim candidate `7e65675a7e409df7635f985d4944741608cc48cec56fa5c3d61bd5a395f96fd0`. Activation và manifest §7.43 tiếp tục là ranh giới. Admission qua đường bằng chứng mới cần duyệt exact implementation pins, policy và grant hiện hành. [Candidate đã duyệt phát triển](../artifacts/m7/runs/20261211T011800Z-dc4a30f280c147cf960cb3b8a2c20c24/VAS_B02_GROSS_SYMBOL_DECISION_CANDIDATE.json)

### 7.46 Owner acceptance · Baseline 563 PASS và kích hoạt có điều kiện proof Gross

Owner nghiệm thu **563 PASS**, 0 FAIL/ERROR/SKIP, coverage **84,38%**, giữ 552 test ID trước, 65 schema draft và 295 hash lịch sử. Scope Public DEV gồm symbol preflight, MWG Cost 2/2, B03 candidate 14/16, RAG đa nguồn và replay planner với 0 kết luận ngoài mục tiêu. Gate C tiếp tục `BLOCKED` và đóng băng. Synthetic B02 vẫn `CLOSED`. [Full gate nghiệm thu](../artifacts/m7/runs/20261211T085927Z-e9f2afdb88c545e99f2bdaf558e8e57a/QUALITY_GATE.json)

Owner kích hoạt có điều kiện cho đúng ô `b02-20-0` của §7.45, với thuật toán `tesseract-grouped-integer-1`, gói SHA-256 `8060152b91afbcd8ebf6b5a9cd2a0f792a0ab5162cc67fe0138b501c1179482f` và diff F.6 SHA-256 `b3e717cdaf16ef1a2f034e4b5fe6e53bfe3d61847b3c41b6052ed0728ee512f9`. Điều kiện thực thi gồm exact pins, proof được nối vào canonical publication và Final Verifier, cặp admission checkpoint mới, quyền hiện hành và toàn bộ điều kiện §7.43. Kiểm trước thay đổi khớp package và 11 code pin. Gói ghim hiện chỉ chứa preflight. Chưa phát sinh lượt admission dưới activation này. [Gói Owner ghim](../artifacts/m7/runs/20261211T083705Z-2c563c2ac2f94287b1ca6ce9c54596e0/VNM_GROSS_SYMBOL_IMPLEMENTATION_REVIEW.json)

### 7.47 Owner acceptance · Baseline 566 PASS và tích hợp vòng thực thi tài chính

Owner nghiệm thu **566 PASS**, 0 FAIL/ERROR/SKIP, coverage **84,47%**, giữ 563 ca trước, 65 schema draft và 295 hash lịch sử. Nghiệm thu điều hướng từ PDF VNM FY2024 và mười ô ở mức ứng viên, revenue growth trên fixture đã admission, đối chiếu niên độ hai revision và so sánh offline Qwen. VNM B02 FY2025 giữ `BLOCKED` và gói cũ giữ nguyên. Tiếp tục phát triển proof đến F.6 và Final Verifier trên fixture, giới hạn mục tiêu real ở đúng `b02-20-0`. Real admission cần activation khớp gói mới và authorization hiện hành. Gate C giữ `BLOCKED` và đóng băng. Synthetic B02 đã nghiệm thu trước đây giữ `CLOSED`. [Full gate nghiệm thu](../artifacts/m7/runs/20261211T101624Z-72b6ef041d534c53b392400ea20cd96a/QUALITY_GATE.json)

### 7.48 Owner acceptance · Baseline 574 PASS và entrypoint admission có điều kiện

Owner nghiệm thu **574 PASS**, 0 FAIL/ERROR/SKIP, coverage **84,77%**, giữ 566 test ID, 65 schema draft và 295 hash lịch sử. Phạm vi gồm điều hướng và 10/10 candidate pairs VNM FY2024, 4/4 B004 candidate replay, context từ đúng revision và committed symbol proof trên authored fixture. Lượt OCR đã đọc đủ kết thúc với `ValidationError` sau inference. Replay là bằng chứng ứng viên. [Full gate nghiệm thu](../artifacts/m7/runs/20261211T113915Z-1e389a97e1a845bca091782e1d71cf6b/QUALITY_GATE.json)

Owner cho phát triển entrypoint cho đúng gói review `464827bea6ea9588b038443e544ad550cd07753955f2c5cad7611f9efd738576`, đúng source FY2025, policy, năm khoản mục và symbol crop của `b02-20-0`. Real execution cần authority còn hiệu lực gắn với exact executable scope. Delta phải được ghi và ghim lại. PDF gốc FY2024 cần package riêng. Gate C giữ `BLOCKED` và đóng băng. Synthetic B02 giữ `CLOSED`. [Gói review](../artifacts/m7/runs/20261211T114833Z-ed939c6bc77144c4bf5cfdfbf9736d0e/VNM_GROSS_COMMITTED_SYMBOL_REVIEW.json)

### 7.49 Owner acceptance · Baseline 575 PASS và activation VNM B02

Owner nghiệm thu **575 PASS**, 0 FAIL/ERROR/SKIP, coverage **84,74%**, 574 test ID trước, 65 schema draft và 295 hash lịch sử. Nghiệm thu hai lượt điều hướng fresh từ PDF VNM FY2024, mỗi lượt **10/10** cặp OCR và **4/4** kiểm tra B004 ở mức ứng viên, context cùng revision, runtime đã seal trong finite lease và hồi quy exact executable grant. [Full gate nghiệm thu](../artifacts/m7/runs/20261211T125515Z-8b8297e99121481b84fab2cb2858e2d6/QUALITY_GATE.json)

Quyết định SHA-256 `213bb1560d69a2ca35f6fbabb3eec0bf6e2e531b9864a19a0b27603c8417a82a` cấp quyền `vas-b02-execute` hữu hạn cho đúng gói `afde9632da120ce27bff1c1743dcbf091e5e6f0b076813200a0735fd7b9c2443`, VNM FY2025 hợp nhất, trang vật lý 10, năm ô B004. Bằng chứng ký tự chỉ áp dụng cho `b02-20-0` với thuật toán `tesseract-grouped-integer-1`. Người vận hành xác minh pin và quyền hiện hành trước khi chạy. [Executable FY2025](../artifacts/m7/runs/20261211T124934Z-2d47e3ad9b7f4060bd07347198a1861e/VNM_FY2025_B02_SYMBOL_EXECUTABLE.json)

Owner duyệt phạm vi ứng viên FY2024 theo SHA-256 `1c2c6f42a0c98458b342d55504a20a85bc988b29d80510d2d2fdd8a2fdfa2d4a`, đúng năm ô của cột FY2024 hợp nhất, `as-reported`, VAS, VND ×1, precision `unknown`. Admission cần executable grant riêng và đối chiếu delta. FY2023 và B03 nằm ngoài phạm vi activation này. Gate C tiếp tục `BLOCKED` và đóng băng, synthetic B02 `CLOSED`. [Ứng viên FY2024](../artifacts/m7/runs/20261211T125338Z-359fa4a866474e1fa514e98cedc51fcc/VNM_FY2024_B02_ACTIVATION_CANDIDATE.json)

### 7.50 Owner acceptance · Baseline 576 PASS và thực thi hai manifest B02

Owner nghiệm thu **576 PASS**, coverage **84,74%**, giữ **575** test ID trước, **65** schema draft và **295** hash lịch sử. Phạm vi gồm nguyên nhân timeout tách khỏi lỗi cập nhật job, thứ tự Tesseract trước Paddle, xác minh discovery và exact grant cho FY2024. Full gate đầu có một lỗi `worker_ready`; runtime stability cần bằng chứng thực thi riêng. [Full gate cuối](../artifacts/m7/runs/20261211T150804Z-0bcb6e2d46fb47f1bcdaeb8bf0190a8e/QUALITY_GATE.json) · [Full gate đầu](../artifacts/m7/runs/20261211T144939Z-d66d13ab01374f3eb4e7a0b4cee110ae/QUALITY_GATE.json)

Quyết định SHA-256 `32ce61779e6cdf79f4cfb087c437658cd05090da229992a401382c333ff377f3` cấp quyền hữu hạn cho hai manifest Public DEV. FY2024 ưu tiên trước, operation `vas-b02-autonomous-execute`, SHA-256 `83ffe71395a8b5187c7614f249b79d382c8df5a8f6619e433ade687f4f6c53d1`, năm ô B02 kỳ hiện tại FY2024, hợp nhất, VAS, VND ×1, `as-reported`, precision `unknown`. FY2025 dùng `vas-b02-execute`, SHA-256 `ae2c8834b4dbfcf4b45ee8bf09f79bbbdc6f0b20bc35d4ba991bf074d768900e`, năm ô đã duyệt và symbol proof dành riêng `b02-20-0`. Scope theo đúng pin đã duyệt và retry bằng 0. [FY2024](../artifacts/m7/runs/20261211T145111Z-23f86019eda64de9b565b95a7bf6bcc5/VNM_FY2024_B02_AUTONOMOUS_EXECUTABLE.json) · [FY2025](../artifacts/m7/runs/20261211T145111Z-23f86019eda64de9b565b95a7bf6bcc5/VNM_FY2025_B02_REVISED_SYMBOL_EXECUTABLE.json)

Owner cho tiếp tục inspection Public DEV trên FPT quý III/2026 nếu FY2024 timeout hoặc bị chặn admission. Source SHA-256 `e32a7edba4e40fd08af58587abaf8b95c9c7b70cd120c14e5f33b6153b1c9e14`. FPT financial admission và policy B03 cần phạm vi quyền riêng. Gate C `BLOCKED`. Synthetic B02 `CLOSED`. [Nguồn FPT](../artifacts/m7/runs/20261211T135454Z-dcda8491086643f391e4d21922cba6db/NEXT_PUBLIC_DEV_SOURCE.json)

### 7.51 Owner acceptance · Baseline 579 PASS và thực thi checkpoint B02

Owner nghiệm thu **579 PASS**, coverage **84,73%**, đủ **576** test ID trước, **65** schema draft và **295** hash lịch sử. Phạm vi gồm kiểm quyền đọc checkpoint đã commit dưới deadline cha, deadline con cho dispatch/inference/commit, serialization response gốc, sidecar integrity, lease, expiry và revocation. [Full gate](../artifacts/m7/runs/20261211T172748Z-5e9f71d0a30c41e28f6fb07095efe98b/QUALITY_GATE.json)

Quyết định SHA-256 `0ceb94320dd79b0e450f67a6a11cc41c43cfbbd5bc6a078c3f4919179419dfee` kích hoạt hữu hạn hai executable Public DEV. FY2024 dùng `vas-b02-autonomous-execute` và SHA-256 `2e46a1ffb5235806e9d4599fae81ffd332b4ba49a4ece2633222ffe5a78fb4bd`. FY2025 dùng `vas-b02-execute` và SHA-256 `a86c29c03b0ff0d73ebc90c6cefa6a8fd045d45fa3d488f011364cbe3f9196ad`. Giữ nguyên nguồn, scope, financial policy, budgets và artifact pins. [Executable FY2024](../artifacts/m7/runs/20261211T173702Z-d54bab83688540b8a9923029e7fcc897/VNM_FY2024_B02_AUTONOMOUS_EXECUTABLE.json) · [Executable FY2025](../artifacts/m7/runs/20261211T173702Z-d54bab83688540b8a9923029e7fcc897/VNM_FY2025_B02_REVISED_SYMBOL_EXECUTABLE.json)

Owner chấp thuận phát triển policy B03 VNM FY2025 cột hiện tại, hợp nhất, VAS, VND ×1, đề xuất SHA-256 `389dc9462b8b6c2286f6342eae64c3010a6bf0f8545dad34ebc31c404a3d0960`. Mã 62 `CurrencyTranslationDifference` tách khỏi mã 61 `Exchange`. Hai công thức theo toán hạng và dấu in. Financial admission B03 vẫn cần exact activation. Tiếp tục FPT Q3/2026 từ PDF gốc và thử một crop MWG Revenue theo proposal đã ghim. Gate C `BLOCKED` và synthetic B02 `CLOSED`. [Proposal B03](../artifacts/m7/runs/20261211T162232Z-9b83b6b4a9c7496092b981a82a23bd41/VNM_B03_FY2025_EXACT_POLICY_PROPOSAL.json) · [Crop MWG](../artifacts/m7/runs/20261211T162533Z-749478149cc6406e94518c9c774761d7/DETACHED_RULE_CROP_PROPOSAL.json)

### 7.52 Owner acceptance · Baseline 582 PASS và so sánh đa kỳ

Owner nghiệm thu **582 PASS**, 0 FAIL/ERROR/SKIP, coverage **84,70%**, đủ **579** test ID trước, **65** schema draft và **295** hash lịch sử. Hai ca VNM B02 trên báo cáo gốc FY2024 và FY2025 kết thúc với **10 admitted fact**, **4/4 B004**, hai canonical revision 1, outbox và acknowledgment SQLite, receipt xác minh, kiểm quyền sau thu hồi và cleanup. Giữ caveat `AS_REPORTED_PRECISION_UNKNOWN` và `SOURCE_INEXACT`. Hai ca được đóng theo phạm vi này. [Full gate](../artifacts/m7/runs/20261211T184022Z-b0b823f971bf4b0cbb72135f9bbc8b12/QUALITY_GATE.json)

Quyết định SHA-256 `63be2b4ff720ce9a307d89cb4476184cfedd955091c8fa3e5ee3ea8815ead1d9` cho chuẩn bị và thực thi phiên đọc hữu hạn với hai pin canonical `a132ad24efed0ffc06ffa5b57768435b962b910c42325967368290e188e75d4f` và `d51fbd1d15e31bd4e4e4de59e2f8f75276e62cc212261974f9cd0dd85282d4e9`, theo policy được duyệt, quyền hiện hành và activation riêng nếu hợp đồng yêu cầu. Hai kỳ là cột hiện tại trên hai báo cáo gốc. Receipt hay file xuất chỉ phục vụ kiểm provenance và lịch sử thực thi. Recovery và fresh admission tiếp tục theo đúng hợp đồng.

Owner giao tiếp tục B03 FY2025 cùng policy đã ghim, FPT column-context, recovery hình học MWG theo glyph, và thử planning/RAG local trên nguồn DEV đủ quyền. Giữ Qwen2.5 0.5B làm baseline, runtime seal hữu hạn, Gate C `BLOCKED` và synthetic B02 `CLOSED`.

### 7.53 Owner acceptance · Baseline 585 PASS và vòng đời evidence

Owner nghiệm thu **585 PASS**, 0 FAIL/ERROR/SKIP, coverage **84,71%**, đủ **582** test ID trước, **65** schema draft và **295** hash lịch sử. Nghiệm thu 5/5 receipt so sánh hai kỳ trên một PDF synthetic, phép tính Decimal và tích chéo, negative controls context và quyền, dense/hybrid retrieval HPG, detached-rule replay và cấu trúc cột interim. [Full gate đã nghiệm thu](../artifacts/m7/runs/20261212T084718Z-3aa49b8006f849188a32c3ac88addbbe/QUALITY_GATE.json) · [Receipt fixture](../artifacts/m7/runs/20261212T084653Z-0071a07013ef4133b9f2587de814131b/B02_COMPARISON_FIXTURE.json)

Owner giao tách retained evidence khỏi execution cleanup, dùng fresh read authorization và chuẩn bị một gói cho hai báo cáo VNM gốc. Window tối đa bảy ngày là đề xuất cần Owner duyệt cùng exact storage và security controls. Hai activation B02 cũ đã consumed. Admission mới, đọc chung hai nguồn thật, B03 admission và kỳ FPT ở cấp từng cột cần bằng chứng và quyền tương ứng. Gate C `BLOCKED`, synthetic B02 `CLOSED`.

### 7.54 Owner acceptance · Baseline 587 PASS và storage cho hai báo cáo VNM

Owner nghiệm thu **587 PASS**, coverage **84,64%**, đủ **585** test ID trước, **65** schema draft và **295** hash lịch sử. Phạm vi gồm native synthetic retention/restart, hai seal nguồn synthetic độc lập, sáu fact và bốn phép tính khớp oracle, negative controls, hybrid retrieval và verified OCR transcript, stock endpoints B03 và candidate header FPT. Fresh multi-source delivery nằm ngoài phạm vi nghiệm thu này. [Full gate](../artifacts/m7/runs/20261212T093956Z-22bda8b884e042029600b6ac723412fd/QUALITY_GATE.json)

Owner chấp thuận phạm vi retention Public DEV tối đa **86.400 giây** tại `D:\FinAgentRuntime\RealDev\Public\Retained\VNM-B02`, chỉ cho hai PDF VNM gốc với SHA-256 `a70f448abc8aa61f0b6d25a281a1af4bf0d46d7309083d18556129cc53620450` và `ee996ffcb87f0699a59c20b102082666f6716fcf9be8ee314ad2de055f79c940`. Giữ local unsynced, loại trừ backup trái phép, least-privilege ACL, quyền lưu phái sinh, quyền ghi/đọc/purge riêng, expiry không gia hạn và purge có bằng chứng. Gate C `BLOCKED`, synthetic B02 `CLOSED`. Combined executable cần một exact activation riêng sau khi kiểm boundary lưu trữ, common runtime và joint policy. [Phạm vi và nguồn đã ghim](../artifacts/m7/runs/20261212T094101Z-784d7a4b4747461c9366371031032a61/VNM_B02_COMBINED_EXECUTION_PACKAGE.json)

### 7.55 Owner acceptance · Baseline 589 PASS và provisioning VNM

Owner nghiệm thu **589 PASS**, 0 FAIL/ERROR/SKIP, coverage **84,58%**, giữ đủ **587** test ID, **65** schema draft và **295** hash lịch sử. Phạm vi gồm fresh synthetic multi-source delivery, SQLite WAL đã commit, restart verification, trích dẫn hai nguồn và trình bày tỷ lệ/điểm phần trăm. Nhánh phát triển synthetic multi-source đã đóng và regression được giữ. [Full gate đã nghiệm thu](../artifacts/m7/runs/20261212T105907Z-a831d49740af4239b888a2187fc6bf62/QUALITY_GATE.json)

Owner cho phép provision đúng chuỗi thư mục theo §7.54 và thử vòng đời bằng fixture vô hại. Cửa sổ 86.400 giây và hai nguồn gốc đã có quyết định. Phải xác minh boundary trước khi lưu báo cáo hoặc phát hành activation thật. Kết quả trên hai nguồn VNM và việc lưu OCR thật vẫn chờ thực thi. Gate C `BLOCKED`, synthetic B02 `CLOSED`.

### 7.56 Owner acceptance · Causal retrieval và bốn cột FPT

Owner nghiệm thu **589 PASS**, 0 FAIL/ERROR/SKIP, coverage **84,66%**, đủ **589** test ID, **65** schema draft và **295** hash lịch sử. Phạm vi gồm truy xuất nhân quả có mở rộng, prospective cause được nguồn nêu, truy xuất câu ghép và bốn period candidate FPT. Quantitative causal reasoning, admission FPT và thực thi VNM hai nguồn còn chờ điều kiện tương ứng. Giữ Qwen2.5 0.5B làm model nghiên cứu và đo runtime trước khi thử model khác. Phạm vi provisioning và retention tại §7.54–7.55 đã được duyệt. [Full gate được nghiệm thu](../artifacts/m7/runs/20261212T120418Z-05bceb7d1f7e4507b78017064b041f06/QUALITY_GATE.json)

### 7.57 Owner acceptance · Baseline 590 PASS

Owner nghiệm thu **590 PASS**, 0 FAIL/ERROR/SKIP, coverage **84,70%**, giữ **589** test ID trước, **65** schema draft và **295** hash lịch sử. Phạm vi gồm Qwen local generation, nhận diện mục tiêu nhân quả, kế hoạch phụ thuộc định lượng, tìm bằng chứng, phân cột ứng viên FPT, định danh bản HOSE hiện có của VNM B03 và hiểu cấu trúc Ordnance Survey. [Full gate được nghiệm thu](../artifacts/m7/runs/20261212T131907Z-75f4597621ce47e69502d4b9cbebac3e/QUALITY_GATE.json)

Owner giao đánh giá warm Qwen, đối chiếu planner và kiểm chứng định lượng trước khi tìm giải thích. Groq và Gemini ở phạm vi nghiên cứu tài liệu. Việc so sánh hai báo cáo VNM giữ điều kiện về storage, broker và exact activation tại §7.54–7.55. Gate C `BLOCKED`, synthetic B02 `CLOSED`.

### 7.58 Owner acceptance · Baseline 591 PASS và intelligence sprint

Owner nghiệm thu **591 PASS**, 0 FAIL/ERROR/SKIP, coverage **84,69%**, **65** draft schema và **295** hash lịch sử trong phạm vi controlled development. Sprint ưu tiên so sánh chỉ tiêu đã admission, kiểm tiền đề trước khi tìm giải thích, đánh giá planner hai thứ tự trên cùng 12 câu DEV và chọn recovery theo loại lỗi. Groq và Gemini chỉ được chuẩn bị offline cho synthetic payload, chờ exact authorization trước inference. VNM giữ combined candidate hiện có và `BLOCKED_STORAGE_BOUNDARY`, chờ bằng chứng provisioning. Gate C `BLOCKED`, synthetic B02 `CLOSED`. [Full gate được nghiệm thu](../artifacts/m7/runs/20261212T140131Z-f59fa2e5c81c4b848371226553919691/QUALITY_GATE.json)

### 7.59 Owner acceptance · Baseline 592 PASS

Owner nghiệm thu **592 PASS**, **0 FAIL/ERROR/SKIP**, coverage **84,55%**, giữ đủ **591** test ID trước, **65** draft schema và **295** hash lịch sử. Phạm vi DEV đã chứng minh gồm sáu receipt suy luận tài chính, thành phần toán học qua Kernel và Final Verifier, giải thích được nguồn nêu gắn với biến động, xử lý tiền đề trái bằng chứng và năm lượt sửa của hybrid thuộc bốn câu. Một câu cải thiện ở cả hai thứ tự menu. [Full gate được nghiệm thu](../artifacts/m7/runs/20261213T084623Z-41cb004493f5498085906944070e4020/QUALITY_GATE.json) · [Planner đã nghiệm thu](../artifacts/m7/runs/20261213T084624Z-68b13bcf6da2429db62ce7281a259e1f/PLANNER_SPRINT_COMPARISON.json)

Owner giao kiểm chứng từ câu hỏi gốc đến câu trả lời, liên kết bằng chứng định lượng và thuyết minh, thử điều hướng từ tín hiệu trang đến vùng tiêu đề, và đo giá trị của việc gọi model có chọn lọc. Groq chỉ được chuẩn bị để trình phê duyệt riêng với dữ liệu synthetic. VNM combined giữ `BLOCKED_STORAGE_BOUNDARY`, Gate C `BLOCKED`, synthetic B02 `CLOSED`. Các kết quả DEV có phạm vi nghiệm thu riêng với so sánh nhiều nguồn thật và khả năng tổng quát của LLM.

### 7.60 Owner acceptance · Baseline 594 PASS

Owner nghiệm thu **594 PASS**, **0 FAIL/ERROR/SKIP**, coverage **84,49%**, giữ **592** test ID trước, **65** draft schema và **295** hash lịch sử. Phạm vi synthetic DEV gồm ràng buộc câu hỏi với câu trả lời, receipt tổng hợp, trả lời từng phần, yêu cầu làm rõ và abstention đã xác minh. Vòng mới ưu tiên định vị và phục hồi trên PDF thật trong ngân sách đã duyệt. Groq tiếp tục chờ exact authorization và bằng chứng kiểm soát tài khoản, token và chi phí. Gate C `BLOCKED`, VNM combined `BLOCKED_STORAGE_BOUNDARY`, synthetic B02 `CLOSED`. [Full gate đã nghiệm thu](../artifacts/m7/runs/20261213T094239Z-ed3d89c1a68d45a5b3efa11864545cad/QUALITY_GATE.json)

### 7.61 Owner acceptance · Baseline 595 PASS và định vị Public DEV

Owner nghiệm thu **595 PASS**, **0 FAIL/ERROR/SKIP**, coverage **84,46%**, giữ **594** test ID trước, **65** draft schema và **295** hash lịch sử. Nghiệm thu định vị tự động trên đúng PDF HPG Q3/2026 và VNM FY2024 trong scope Public DEV đã chạy. Vòng mới ưu tiên gắn kỳ/cột B03 interim, kiểm bất nhất OCR cấp ô bằng hai reader và thực thi qua F.6 khi đủ quyền. VNM combined giữ `BLOCKED_STORAGE_BOUNDARY`; exact candidate cũ cần đối chiếu lại code pins sau provisioning. Groq giữ nguyên gói đã ghim và chờ quyền riêng. Gate C `BLOCKED`, synthetic B02 `CLOSED`. [Full gate đã nghiệm thu](../artifacts/m7/runs/20261213T104035Z-383a428ccd9d4ce794eeacf65d51c679/QUALITY_GATE.json)

### 7.62 Owner acceptance · Baseline 596 PASS và kiểm chứng interim

Owner nghiệm thu **596 PASS**, **0 FAIL/ERROR/SKIP**, coverage **83,96%**, giữ **595** test ID trước, **65** draft schema và **295** hash lịch sử. Phạm vi gồm HPG B03 gắn kỳ/cột ở mức candidate, tiếp trang, VNM độc lập **10/10** và B004 candidate **4/4**. Chuẩn hóa khoảng trắng đầu/cuối giữ raw evidence và giá trị chuẩn hóa. [Full gate đã nghiệm thu](../artifacts/m7/runs/20261213T114831Z-2e37775bf964450b8cf79a84aba3e56f/QUALITY_GATE.json)

Owner chấp thuận định hướng kiểm HPG trên exact revision bằng tối đa bốn OCR dispatch, coordinator 60 giây, child commit 384.000.000 byte, aggregate commit 512.000.000 byte, một CPU slot, concurrency 1 và retry 0. Exact execution grant và policy F.6 interim vẫn cần quyết định riêng. VNM combined giữ `BLOCKED_STORAGE_BOUNDARY` và workload FY2024/FY2023 cùng revision cần closure riêng. Groq chờ quyền và account controls hiện hành. Gate C `BLOCKED`, synthetic B02 `CLOSED`.

### 7.63 Owner acceptance · Baseline 598 PASS và triển khai continuation B03

Owner nghiệm thu **598 PASS**, **0 FAIL/ERROR/SKIP**, coverage **84,01%**, **596** test ID trước, **65** draft schema và **295** hash lịch sử. Phạm vi gồm sửa ownership bằng chứng kỳ, tiếp trang, phát hiện literal lỗi và nhận diện tiền đề nhân quả. Việc đọc OCR mới trên HPG và công bố fact thật cần exact authority và các điều kiện nguồn, isolation, oracle và policy. Budget HPG tại §7.62 tiếp tục áp dụng. [Full gate đã nghiệm thu](../artifacts/m7/runs/20261213T125431Z-fe439d98304e4a7d9702f0ece3e13714/QUALITY_GATE.json)

### 7.64 Owner acceptance · Baseline 602 PASS và ưu tiên thực thi

Owner nghiệm thu **602 PASS**, **0 FAIL/ERROR/SKIP**, coverage **84,02%**, **598** test ID trước, **65** draft schema và **295** hash lịch sử trong phạm vi synthetic DEV. Phạm vi gồm B03 continuation qua crop, dispatch và checkpoint có sẵn, đọc batch độc lập và giữ conflict, từ chối theo dependency B008.net, so sánh Operating YTD qua F.6, Kernel và Final Verifier, xử lý tiền đề trái bằng chứng và thumbnail navigation vượt 64 trang metadata đầu. [Full gate đã nghiệm thu](../artifacts/m7/runs/20261214T085804Z-24da6c889f9e417f89c5f5a8bd098806/QUALITY_GATE.json)

Owner giao xử lý lỗi AppContainer trong đúng security context, kiểm profile trước staging và ưu tiên thực thi trên báo cáo thật khi đủ quyền và bằng chứng. HPG cần exact observation grant, oracle độc lập và runtime để đọc hai ô lỗi. Admission dùng F.6 với context, phạm vi thực thi và dependency đã xác minh. VNM FY2024/FY2023 giữ **10/10** support và **4/4** B004 ở mức candidate trong khi xác minh cơ sở cột so sánh. Gate C `BLOCKED`, synthetic B02 `CLOSED`, VNM combined `BLOCKED_STORAGE_BOUNDARY`.

### 7.65 Owner acceptance · Baseline 604 PASS và ưu tiên hiểu nguồn công khai

Owner nghiệm thu **604 PASS**, **0 FAIL/ERROR/SKIP**, coverage **84,02%**, giữ đủ **602** test ID, **65** draft schema và **295** hash lịch sử. Phạm vi nghiệm thu gồm kiểm AppContainer trước staging, trạng thái `RUNTIME_UNAVAILABLE` và bảo toàn execution claim khi lỗi xảy ra trước dispatch. [Full gate nghiệm thu](../artifacts/m7/runs/20261214T100555Z-1ac4e00a1d42495cb85b9e94ea3af4a0/QUALITY_GATE.json)

Owner giao ưu tiên CMA Trust Statement hoặc nguồn HTML/native đủ quyền để kiểm concept grounding, truy xuất đúng scope và giải thích định lượng dựa trên reconciliation. Khi policy và quyền chưa đủ, kết quả giữ ở mức ứng viên gắn nguồn. Tạm dừng chẩn đoán AppContainer cho đến khi execution context đổi. Giữ Gate C `BLOCKED`, synthetic B02 `CLOSED`, VNM combined `BLOCKED_STORAGE_BOUNDARY` và VNM FY2024/FY2023 `COMPARATIVE_BASIS_UNRESOLVED`.

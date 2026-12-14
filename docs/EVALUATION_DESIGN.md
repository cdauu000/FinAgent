# Evaluation, kiểm thử và benchmark độc lập

**Phiên bản:** Master Design Package 3.0 / standalone draft · **Ngày:** 27/11/2026 · **Trạng thái:** đặc tả khởi tạo đề xuất, chưa triển khai.

## 19. Kiểm thử và benchmark độc lập

### 19.1 Tách build, dev calibration và final evaluation

**Build set**: synthetic fixtures có đáp án tự xây, ca mutation, tài liệu thật có quyền dùng và một số kiểm tra tay nhỏ. Mục đích phát triển/test hợp đồng, không tính KPI chính thức. **Dev/calibration**: báo cáo thật đa dạng, có phần ground truth do người kiểm; dùng chọn route, model/backend, preprocessing, thresholds. **Regression**: fixture và mẫu đã kiểm chứng, gồm lỗi đã phát hiện trong quá trình phát triển, không gọi unseen. **Holdout/benchmark**: doanh nghiệp/nhóm doanh nghiệp khác dev và dữ liệu tune, khóa manifest/hash/version, source scope, expected census, question cohort, scoring protocol trước chạy. Không lấy output OCR/LLM làm ground truth, không chọn lại cohort/denominator sau kết quả. Nếu sửa sau holdout, ghi đây là evaluation vòng mới, cần holdout mới hoặc phân biệt regression.

Build/dev dùng fixture và mẫu thật nhỏ có quyền, được kiểm độc lập. Không yêu cầu số lượng corpus cố định trước implementation. M8 khóa cohort, quy mô mẫu, denominator, CI, phạm vi template và tiêu chí nghiệm thu trước khi chạy.

### 19.2 Dataset tiers và truth

Gold A (totals), B (A + detail sample theo seed/pool), C (complete scoped numeric census được duyệt) là tiers của nhãn, không phải trust A–D của runtime. Scope selected-core C không tương đương toàn mọi ô tài liệu; báo đủ included/excluded reason trước đo. Quy trình gán nhãn bảo toàn source marks/EPS/duplicate codes/uncoded rows; không bỏ ô khó để tăng accuracy. Đề xuất hai reviewer độc lập đối với holdout và adjudication cho bất đồng. Nếu chỉ có một reviewer, thực hiện đọc lại một mẫu chọn trước sau khoảng cách thời gian, báo intra-reviewer agreement, không gọi inter-annotator agreement. Chốt quy trình trước khi đo. Mọi approval gắn actual reviewer, source hash, census, timestamp, decision digest. Candidate/silver/fixture/native consensus không tính gold. Không dùng VLM teacher ngoài khi chưa có quyền riêng; runtime không import teacher.

### 19.3 Metric definitions và target

| Metric | Mẫu số / định nghĩa | Target đề xuất |
|---|---|---|
| Numeric cell exact accuracy (native/scan riêng) | #correct typed value + sign/measure/unit/semantic key / expected numeric cells trong scoped gold; missing/wrong/extra báo riêng | S1 target native >=99,5%, scan >=98,5%; không kết luận đạt trước benchmark |
| Cell detection & mapping | TP/FP/FN theo source position và semantic key, missing rows/period/scope errors | Báo precision/recall/F1; target sau baseline |
| Silent error rate | #wrong expected cells được pipeline cho qua không cờ / expected labeled cells; báo thêm #wrong admitted / #admitted | S1 <=0,1% trên bộ vàng, báo cả coverage để tránh lách bằng block hết |
| Admitted coverage | #eligible expected facts / #expected facts | Chưa có ngưỡng đo; pin target trước release |
| Accounting rule coverage | applicable evaluated / expected applicable; pass/fail/not_evaluated | 100% totals applicable có kết quả hoặc flag, pass không = accuracy |
| Flag recall | #wrong cells flagged / #wrong cells | Đề xuất theo dõi, target sau dev |
| False flag rate | #correct cells flagged / #correct cells | Theo dõi chi phí review, không hạ gate để tối ưu |
| Recovery success | #wrong baseline cells sửa đúng có evidence / #wrong baseline cells targeted | Báo regressions (correct→wrong), unresolved và số attempts |
| Calculation outcome accuracy | #correct typed value/status/basis/warnings / all frozen expected calculation requests, gồm AVAILABLE/N_A/MISSING/BLOCKED | Không thay denominator sau run; chi tiết E.4 |
| Numeric value accuracy | #correct value+context / frozen subset expected AVAILABLE; report false abstain/missing riêng | Oracle deterministic; denominator0 → NOT_APPLICABLE, không 100% |
| Numeric answer silent errors | #wrong unsupported/unflagged numeric claims / expected/evaluated claims, gồm binding sai | 0 trên cohort, không tuyên bố zero risk ngoài mẫu |
| Citation correctness | #citations đúng document/revision/page/region/claim / #citations evaluated | >=95% target S1 |
| Abstain recall | #unanswerable claims correctly refused / #unanswerable claims | >=95% target S1 |
| False abstain | #answerable requests bị từ chối không cần / #answerable requests | strict <=15%, useful <=5% target S1 |
| Supported Q claims | #atomic supported assertions / #assertions (assumptions riêng, không che unsupported) | strict >=99%, useful >=95% target |
| Useful coverage | #requests answered/caveats theo protocol / fixed in-domain cohort; báo answerable-only | >=90% target S1 |
| Performance | p50/p95/max wall time, cold/warm, CPU/GPU separately; docs 25 pages, query on ingested data | S1 native <30s; scan <3min; Q&A p95 <15s; chưa đo |
| Resource | peak total process-tree RSS/PSS nếu khả dụng, GPU peak, CPU time, disk model/cache, concurrency/OOM | Chốt theo hardware; không thay Python tracemalloc cho toàn RSS |
| Review effort | #review cells/doc, minutes/doc, %unresolved | Dev baseline rồi tối ưu |
| Security | forbidden egress count, ACL/side-effect bypass, invalid receipt escapes | 0 trong suite và canaries; bất kỳ lỗi nào là release blocker |
| Gateway | intent accuracy, K19/K20, quota/cost/fallback p50/p95 | Đo khi có quyền, threshold pending approval |

Accuracy native/scan/hybrid tách riêng, từng template/family, quality/resolution, language, period column, statement type, totals/details/sign/zero, before/after human review. Numeric KPI dùng Gold C có census đầy đủ; denominator không bỏ blocked/missing để tăng accuracy. Báo confusion matrix trạng thái raw mark, false admissions, unscored extras. Wilson 95% cho proportion và bootstrap theo document/entity khi đủ cụm ; small sample n ghi rõ CI, không gọi “đạt 99,5%” nếu chưa đủ chứng minh. Số đo zero observed errors không đồng nghĩa bảo đảm zero error.

### 19.4 Benchmark ablation để chứng minh giá trị OCR chồng OCR

| Run | Cấu hình | Câu hỏi đánh giá |
|---|---|---|
| B0 | Native-only trên native eligible; primary OCR-only trên scan (observations, không cho admission trái trust policy) | Baseline reading quality/resources |
| B1 | Primary + independent verification | Consensus phát hiện bao nhiêu lỗi, giá resource/coverage |
| B2 | B1 + table structure/geometry fusion | Giảm misalignment, wrong period/code? |
| B3 | B2 + accounting validation + constrained repair | Giảm silent errors, không tăng wrong corrections? |
| B4 | B3 + adaptive route/crop/cache/lazy worker | Cùng policy, latency/RAM/VRAM giảm thế nào? |
| B5 | B4 + optional advanced/local VLM | Có ích đủ để giữ model nặng? |
| A0/A1 | Fixed tool sequence vs adaptive local Agent recovery, cùng admitted rules | Agent có tăng answerability, citation và recovery mà không giảm an toàn? |

B0/B1 là offline observations hoặc shadow runs; không bypass runtime policy để lấy score. Dev set dùng chọn cấu hình; final selected pipeline và frozen comparisons chạy holdout theo plan đã chốt. Cùng files/weights/settings/hardware/concurrency; clear cache cho cold, warm defined; báo load/unload time, resource budgets, route histogram, independent-reading coverage, retries, model calls avoided, false recovery, output errors. Không khẳng định chồng nhiều OCR luôn tốt hơn. Giữ engine mới khi cải thiện metric có ý nghĩa trên dev và không vi phạm accuracy/security/coverage guardrails; nếu không giữ minimal stack.

### 19.5 Test matrix bắt buộc

| Layer | Case tối thiểu |
|---|---|
| Schema/registry | safe integer boundary 2^53, Decimal fraction/scale, closed enums, AST depth/nodes/width, unknown fields/refs, version rollback, no bypass |
| Ingestion/security | MIME mismatch, oversized PDF, zip bomb, malicious XML, encrypted/corrupt PDF, redirect/DNS rebinding, unauthorized docs |
| Geometry/native | 0/90/180/270, skew, CropBox/MediaBox, PDF overlay, Unicode/cid, signature-only, bbox round-trip, native+scan mixed page |
| OCR | sign/dash/blank, missing/extra digits, engine disagreement, shared weights not independent, crop mismatch, cell joins, timeout/OOM/disabled model |
| Table semantics | 2/4 columns, Q/YTD alias, TM roles, continuation, merged header, duplicate/no-code, source unit vs summary unit, template changes |
| Validation | one-digit error, two compensating errors, memo double count, no unique repair, truncated candidate search, source conflict, missing→NOT_EVALUATED |
| Canonical/revision | private/public merge, stale review409, rejected not published, partial fact dependency, restatement conflicts, transaction rollback/retry/purge |
| Ratio | every 15 + variants, zero/missing/negative denominator, period mismatch, rounding, large VND, holding, parent equity, no C/D input |
| Piotroski/Trend/Assessment | UNAVAILABLE not0, wrong comparison year, F7 conflicting source, <3 trend, score policy unapproved, OCF14 no double score |
| Retrieval | entity/scope/period wrong with high similarity, stale index, no cross-tenant, exact citations, raw text not numeric fact |
| Agent | misleading user number, ambiguous period, missing consolidated, tool not allowed, loop budget, recovery no evidence, no unauthorized side effects |
| Output | swap ROE/ROA, period, sign, unit, omitted caveat, fake source, Unicode/word digits, local renderer fault, template fallback, export receipt |
| Gateway | mock matrix, no raw egress, no history, no streaming/hedging, stale terms, quotas atomic, provider off, paid off, token collisions |
| Resource/load | cold/warm, concurrent queue, worker crash/OOM, cancel, partial checkpoint, fairness, measured peak memory, recover lease |

---

## E. Quy trình thực thi đánh giá

1. Build fixtures: synthetic and mutation cases, deterministic oracle độc lập với kernel. Các tài liệu thật nhỏ có quyền dùng và được kiểm bằng tay tạo dev regression; không cần corpus lớn trước khi viết code.
2. Dev calibration: freeze dev manifest trước run, đo từng engine và pipeline, chọn thresholds/route trên dev only; ghi exact model artifact/backend/version/hardware.
3. M8 holdout: trước khi chạy, owner duyệt scope, company-group split, source census, expected numeric/semantic targets, exclusions, answerability labels, scoring script/version, target coverage/CI và policy. Reviewer thật kiểm nguồn; independent re-entry theo thời gian nếu chỉ một reviewer, không gọi inter-annotator. Không lấy candidate làm truth. Sau lock không chỉnh denominator.
4. Run offline baseline B0–B5 và A0/A1 theo plan. Raw observations B0 không publish runtime. Cold/warm/cache/worker profiles tách, cùng files, configs và hardware. Failures/blocked/missing giữ trong denominator nếu target expected; extras FP báo riêng. Không bỏ case khó hoặc OCR timeout.
5. Report per document, stratum, metric and CI. Nếu fail target, báo FAIL/INCONCLUSIVE; tune trên dev, holdout đã thấy chỉ dùng regression, cần holdout mới cho claim tổng quát.

### E.1 Manifest và kết quả yêu cầu (logical schema, chưa sinh file dữ liệu)

| Artifact | Trường bắt buộc |
|---|---|
| dataset manifest | version/hash, source hash/URI, rights, entity/group split, template/scope/date, source tier, inclusion/exclusion, approved reviewer refs |
| cell census | source cell ID/position, bbox, header context, raw mark, expected typed value/presence, unit/period/scope, classification, scorer eligible, reviewer/time |
| question cohort | question ID, intent/selection, expected facts/calculations/assertions, answerable status, expected warnings/citations/reason, reviewer |
| run config | source/manifest/scorer hashes, pipeline/registry/model/weights/backend versions, hardware/OS, budget, cache state, seed |
| metric report | numerator, denominator, sample unit, stratification, raw counts, CI method, failures, before/after review, limits, runtime profile |
| failure log | case/source ref, observed/expected, issue classification, affected component, reproduction, no private egress |

### E.2 Không lách số liệu

Numeric exact accuracy = exact correct expected / all expected scoped numeric cells; wrong/missing/blocked phân loại rõ, extras FP riêng. Nếu raw primary đúng nhưng admission block thì báo raw accuracy và admitted accuracy/coverage tách, không đồng nhất. Silent error denominator all expected và admitted subset, báo false flag/false acceptance. Zero observed events không phải 0 risk; Wilson 95% cho proportions và cluster bootstrap khi đủ nhóm. So threshold trên unrounded metrics. Các mục tiêu 99,5% native, 98,5% scan, ≤0,1% silent cells, 0 silent numeric answers, ≥95% citation/abstain recall, Q strict99/useful95, false abstain strict≤15/useful≤5, useful coverage≥90 là target đề xuất, chưa measured. Target performance 25 pages native<30s, scan<3min, Q&A p95<15s là target đề xuất chưa đo phần cứng. M8 owner duyệt sample size và CI trước đo, không tự hạ target. K19/K20 chưa có threshold approved.

### E.3 Test commands và CI evidence

Khi code được tạo: pytest unit/property/contract/integration/security; separate live/eval/benchmark marker và opt-in. Foundation runner/commands đã có theo E.5; future product/live/benchmark runner chưa triển khai. Artifact per run: actual command, exit code, collected/pass/fail/skip counts, versions, runtime, hash, logs sanitized. `NOT_RUN` và `BLOCKED` không PASS. CI không tải model/dataset ngoài quyền, mock không là real adapter pass. Gate M0–M9 xem DEVELOPMENT_PLAN. Khi phát hiện lỗi thêm regression case không sửa oracle chỉ để xanh test.

### E.4 Matching, status denominators và runtime acceptance

Nguồn chính bổ sung scoring protocol. Scoped census trước chạy có source-cell identity + semantic key/context + raw mark/value + inclusion reason. Match one-to-one: một expected source position chỉ nhận một prediction đủ matching policy; duplicate predictions là extras/FP, không tăng TP. Q1/YTD value bằng nhau vẫn hai source positions, alias không gộp census. Wrong period/unit/scope/basis không correct value; missing/blocked expected target giữ denominator. Spatial tolerance/matching tie-breaks chọn/freeze trước M8, không chọn sau nhìn kết quả.

Calculation outcome accuracy có denominator **toàn fixed request cohort**, kể cả expected unavailable/N_A/BLOCKED; correct cần cả status/reason/basis/warning và value khi có. Numeric value accuracy dùng fixed expected-AVAILABLE subset; hệ thống abstain sai vẫn là missed/wrong ở denominator, không bỏ ra. Report coverage/status confusion/false availability riêng. Denominator0 → NOT_APPLICABLE, thiếu protocol/truth → NOT_RUN hoặc INCONCLUSIVE, không PASS/100%. Q claims là atomic assertions gồm source attribution, không chỉ số câu văn.

Autonomous pre-human và assisted post-human là hai runs/cohorts liên kết riêng; human correction không được tính như OCR autonomous improvement. Holdout split rà entity/company group, report revisions, duplicate/near-duplicate pages/templates và dev derivatives; sample proof/ đã dùng design/tuning chỉ development, không unseen. Khóa oracle, reviewer evidence, scorer/version/denominators trước run. Không yêu cầu full Gold/corpus trước implementation; chỉ cần checked tiny/synthetic cases cho work item đang làm.

| Runtime acceptance group | Canonical contract / bắt buộc negative cases | Milestone |
|---|---|---|
| Source/render/context | OCR O.4, DATA_MODEL D.5/D.8: signature-only, composed planes, clipping/rotations/row+subtable context/rounded source; native-positive fixture riêng | M1–M3 |
| Admission/selection/numeric | FINANCIAL F.6, DATA_MODEL D.6–D.7: chosen candidate lacks support, human != vote, compensating errors, NOT_EVALUATED propagation, cutoff/restatement, overflow | M0.03 primitives; M3–M4 full |
| Job/auth/resources | ARCHITECTURE §11.6, SECURITY S.4–S.5, OCR O.5: cancel/commit race, lease expiry+resident resource, stale output, revoke/delete/cache/egress race, OS native child deny | M1–M3, M5/M7 |
| Claims/all sinks | AGENT A.4–A.5: C Useful cannot claim, fabricated causal relation, free prose/unknown phrase, swapped binding, forged/tampered receipt, direct endpoints/export bypass, user number | M5/M7 |
| Gateway/Office | Gateway G.5, ARCHITECTURE A.4: shared quota across keys/models, concurrent reserve/reconcile, uncertain dispatch, typed whitelist fail local; missing/stale Excel cache | M7 |
| Financial feature gates | FINANCIAL F.7: unsupported definition unavailable, OCF display reference not contribution, one negative not prolonged, score/bands/caps null | M4/M8 |

[RESOLUTION_MATRIX](RESOLUTION_MATRIX.md) là registry thống nhất các AR/RF dispositions và RDP proposed scenarios; expected behavior của RDP giữ profile §9 làm nguồn sample, áp semantics mới của canonical contracts khi có khác biệt. RDP không defect count và không PASS. Capability thiếu ở reference (native positive, /90/180, nonzero crop, explicit0/missing, hostile input, full census) bổ sung **small synthetic/rights-cleared fixtures tại milestone tương ứng**, không thêm model/corpus requirement. Tất cả product scenarios hiện NOT_RUN.

### E.5 M0 executable fixture/oracle và offline gate

Foundation chỉ dùng [synthetic inputs](../tests/fixtures/inputs.json), [independent expected values](../tests/fixtures/expected.json) và [manifest](../tests/fixtures/manifest.json). Expected được viết từ số học tay/Cartesian rotation trước implementation; Fraction và nhiều-point invariant checks là oracle bổ sung độc lập. Không nhập PDF/profile values, Gold hoặc holdout. Fixture authoring không là financial expert approval.

Manifest protocol thực thi bởi [check_fixtures.py](../tools/check_fixtures.py): exact fields/version, synthetic origin/rights, development/regression split, no-Gold/no-holdout, UNREVIEWED và reviewer=null; input/expected files riêng, SHA-256, bounded safe relative paths/file sizes, independent derivation/method, known limits, capability/test refs. Validation chứng minh metadata/hash consistency, **không tự chứng minh oracle đúng hoặc independence của người review**. Thêm fixture thực phải có rights/reviewer workflow ở §19.2, không đổi oracle để làm xanh test.

Local manual command: `.venv\Scripts\python.exe tools\quality_gate.py`. Gate kiểm locked dependencies offline, fixture manifest, read-only schema snapshots và pytest unit/contract/property/architecture/security suites; test collection rỗng fail theo pytest. Các marker chỉ nhóm tests, không thêm hosted CI/Codex hooks. Actual commands/exits/output/JUnit/coverage ở artifacts/foundation; cache temp mới được kiểm path trong workspace vì system pytest temp bị access-denied ở môi trường này. Không private inputs trong temp/cache.

M0 source đã có tests thực; E.3 “chưa có runner” chỉ còn đúng cho future product/benchmark components. Baseline/race/geometry trên PDF thật, OCR engines, actual tenant ACL, worker OS sandbox, financial admission/kernel/Agent/receipt, provider live và26RDP vẫn NOT_RUN. Mocked/synthetic authorizer/qualification ports chỉ kiểm boundary predicate, không proof server/security implementation. Coverage là code coverage của foundation, không OCR accuracy/KPI/benchmark.

Independent benchmark protocol vẫn E/E.4: rights-reviewed company-group + near-duplicate/revision separation, reviewer/census/questions/scorer/denominators/targets/CI locked trước M8. Dev reference và derivatives không holdout; chưa thu thập/label/run cohort trong M0.

Public development dùng small independent dev oracles khóa theo exact source/revision/hash, page/region, expected value hoặc typed abstention, metric dependencies và reviewer/adjudication. Dùng oracle để phát hiện defect và kiểm regression. Giữ source đã dùng cho dev, revisions, near-duplicates và derivatives ngoài independent holdout theo E.4. M8 giữ quy trình độc lập và chỉ qua khi có evidence riêng. [Thứ tự và scope pilot](DEVELOPMENT_PLAN.md#public-development-sequence)

### E.6 M1 controlled synthetic execution evidence

[Native fixtures](../tests/fixtures/native/manifest.json) là tiny authored PDFs từ independent stdlib object/xref writer [native_fixtures.py](../tests/native_fixtures.py): native table, scan/mixed/signature/hidden overlay, four rotations/nonzero CropBox, layered alpha+clip, multi-page, nested Form unsupported, metadata và malformed/truncated/type/size-limit paths. Input và expected JSON có hashes; oracle strings/rows/ISO crop-rotation arithmetic/alpha blend được viết độc lập, không sinh expected bằng product parser. [Checker](../tools/check_native_fixtures.py) chỉ kiểm integrity/provenance, không reviewer approval/Gold/holdout. Signature fixture annotation-object reference bug đã sửa trong writer; không đổi expected route để làm xanh parser.

[Manual quality gate](../tools/quality_gate.py) chạy M0 regression và M1 unit/integration/security/architecture tests offline, ghi exact commands/exits/JUnit/coverage vào artifacts/native; M0 acceptance evidence riêng được giữ ở M0_ACCEPTANCE.json. M1 import graph phân biệt pure contracts/normalizer với I/O adapters, giữ no-cycle/no OCR/LLM/network imports trong shared boundary; isolated startup không load PDF SDK. Windows child -I/env allowlist không inherit coverage instrumentation: child entry body có thể hiện0% ở parent coverage, dù actual child IPC/render tests đã chạy. Không loại source khỏi denominator hay hạ fail_under80 để che điều này.

[Profiler](../tools/profile_native.py) chạy six fresh workers và two same-process samples, ghi open/inspect/native/render/crop/CPU/raster bytes/temp/startup/cleanup và Job committed-memory peak. “Fresh process” không OS cache cold; same-process series chỉ reuse imports, không chứng minh latency distribution hoặc OCR performance. Process memory là committed Job peak, không RSS/VRAM; mỗi sample thực có limits/mode/provenance.

CPU-time canary từng FAIL trong full gate vì periodic Windows JOB_TIME termination không có latency guarantee phù hợp tiny budget; giữ failed gate history, bổ sung supervisor OS-accounting enforcement và kiểm lại cùng termination invariant. No financial accuracy/benchmark/Gold conclusions. Reference PDF parsing/rendering, real authorization/isolation network deny, engine qualification, full26RDP/holdout vẫn BLOCKED/NOT_RUN; synthetic matches không đóng các scenarios thật.

### E.7 Census oracle cho first public native pilot

Expert duyệt template và vai trò của hai cột in trên đúng báo cáo trước khi khóa census. Reviewer có quyền nguồn ghi hai quan sát độc lập cho mỗi dòng bên dưới, đối chiếu trực tiếp chứng từ và giữ ô thiếu, không rõ hoặc không áp dụng cùng expected status. Các slot dự kiến chưa có giá trị hay tọa độ.

| Phạm vi | Concept slots trên mỗi cột in | Expected metric requests |
|---|---|---|
| B01 · thời điểm báo cáo của từng cột | Tài sản ngắn hạn, tài sản dài hạn, tổng tài sản, nợ phải trả, vốn chủ sở hữu, tổng nguồn vốn | 2 `debt_ratio` theo hai thời điểm in, cần B003 closure và policy mẫu số |
| B02 · khoảng kỳ của từng cột | Doanh thu trước giảm trừ, giảm trừ, doanh thu thuần, giá vốn, lợi nhuận gộp | 2 `gross_margin` theo hai khoảng kỳ in, cần B004.revenue và B004.gross closure, policy dấu và mẫu số |

Ghim exact source SHA-256/revision, page/region, label/code, literal/dấu, column role, kỳ, unit/currency, scope, precision và expected admissibility cho từng slot. Reviewer tính bốn kết quả từ chứng từ bằng policy đã duyệt, ghi rule dependencies, expected value hoặc typed abstention, cùng reviewer/adjudication. Chỉ thêm slot khi expert chỉ ra mandatory dependency còn thiếu. Khóa 22 slot dự kiến và bốn requests trước financial execution, dùng riêng cho development. [Gate E/F và quyền reviewer](../artifacts/m7/REAL_DEVELOPMENT_DECISIONS.md#e--gói-expert-tối-thiểu-cho-b01b02) · [F.6](FINANCIAL_KERNEL_DESIGN.md#f6-admission-predicate-và-dependency-aware-validation)

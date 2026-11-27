# Evaluation, kiểm thử và benchmark độc lập

**Phiên bản:** Master Design Package 3.0 / draft 1 · **Ngày:** 27/11/2026 · **Trạng thái:** đặc tả greenfield đề xuất, chưa triển khai.

**Căn cứ:** V3 §19; S1 §§13,19,21; S4 A40–A42, A84/A85/A90 và quyết định một reviewer. ID S1–S5 và V3 xem `SOURCE_REGISTER.md` (trong docs).

## 19. Kiểm thử và benchmark độc lập

### 19.1 Tách build, dev calibration và final evaluation

**Build set**: synthetic fixtures có đáp án tự xây, ca mutation, tài liệu thật có quyền dùng và một số kiểm tra tay nhỏ. Mục đích phát triển/test hợp đồng, không tính KPI chính thức. **Dev/calibration**: báo cáo thật đa dạng, có phần ground truth do người kiểm; dùng chọn route, model/backend, preprocessing, thresholds. **Regression**: FPT đã biết đáp án và các lỗi HPG/HDG/GMD trong hồ sơ, không gọi unseen. **Holdout/benchmark**: doanh nghiệp/nhóm doanh nghiệp khác dev và dữ liệu tune, khóa manifest/hash/version, source scope, expected census, question cohort, scoring protocol trước chạy. Không lấy output OCR/LLM làm ground truth, không chọn lại cohort/denominator sau kết quả. Nếu sửa sau holdout, ghi đây là evaluation vòng mới, cần holdout mới hoặc phân biệt regression.

Tạm hoãn việc thủ công toàn bộ 150 mã và gold quota cũ là đề xuất về **thời điểm**. Không tuyên bố 150 mã là rubric của S3/S4; đây là kế hoạch rộng hơn trong trao đổi dự án. S4 §13 từng quy định >=30 manifests, >=10 B/C gồm >=4 C (>=2 text, >=2 scan), C-only K02/K04/K18 numeric; S4 §20 đã điều chỉnh census selected-core và temporal re-entry một reviewer. Hồ sơ S1 còn target Phase6 >=100 gold trong kế hoạch cũ. Giữ tất cả là baseline lịch sử, không tự sửa/đếm lại. R01 ghi nhận định hướng greenfield đã được chủ dự án chọn; M0 xác nhận baseline mới, không mở hay vượt GO0 cũ. Khi benchmark, mẫu đủ đại diện, quy mô do owner chốt trước, công bố denominator/CI và phạm vi; ưu tiên subset benchmark độc lập có nhãn đủ hơn dataset lớn toàn candidate.

### 19.2 Dataset tiers và truth

Gold A (totals), B (A + detail sample theo seed/pool), C (complete scoped numeric census được duyệt) là tiers của nhãn, không phải trust A–D của runtime. Scope selected-core C không tương đương toàn mọi ô tài liệu; báo đủ included/excluded reason trước đo. Gold/3 tooling bảo toàn source marks/EPS/duplicate codes/uncoded rows; không bỏ ô khó để tăng accuracy. Một reviewer tự gõ lại theo thời gian 10–20% tập B theo quyết định cuối S4 §20, không gọi inter-annotator agreement. Nếu có reviewer thứ hai độc lập ở benchmark v3 thì đó là đề xuất tăng chất lượng, không giả đã có. Mọi approval gắn actual reviewer, source hash, census, timestamp, decision digest. Candidate/silver/fixture/native consensus không tính gold. Không dùng VLM teacher ngoài khi chưa có quyền riêng; runtime không import teacher.

### 19.3 Metric definitions và target

| Metric | Mẫu số / định nghĩa | Target kế thừa hoặc đề xuất |
|---|---|---|
| Numeric cell exact accuracy (native/scan riêng) | #correct typed value + sign/measure/unit/semantic key / expected numeric cells trong scoped gold; missing/wrong/extra báo riêng | S1 target native >=99,5%, scan >=98,5%; không kết luận đạt trước benchmark |
| Cell detection & mapping | TP/FP/FN theo source position và semantic key, missing rows/period/scope errors | Báo precision/recall/F1; target sau baseline |
| Silent error rate | #wrong expected cells được pipeline cho qua không cờ / expected labeled cells; báo thêm #wrong admitted / #admitted | S1 <=0,1% trên bộ vàng, báo cả coverage để tránh lách bằng block hết |
| Admitted coverage | #eligible expected facts / #expected facts | Chưa có ngưỡng đo; pin target trước release |
| Accounting rule coverage | applicable evaluated / expected applicable; pass/fail/not_evaluated | 100% totals applicable có kết quả hoặc flag, pass không = accuracy |
| Flag recall | #wrong cells flagged / #wrong cells | Đề xuất theo dõi, target sau dev |
| False flag rate | #correct cells flagged / #correct cells | Theo dõi chi phí review, không hạ gate để tối ưu |
| Recovery success | #wrong baseline cells sửa đúng có evidence / #wrong baseline cells targeted | Báo regressions (correct→wrong), unresolved và số attempts |
| Ratio/Piotroski correctness | #correct typed calculation results / #expected answerable calculations (missing/NA cũng chấm theo status) | S1/S3 lớp N không sai không cờ; unit/property deterministic 100% oracle cases |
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

Accuracy native/scan/hybrid tách riêng, từng template/family, quality/resolution, language, period column, statement type, totals/details/sign/zero, before/after human review. C-only numeric KPI theo rubric cũ trừ ADR thay cohort; denominator không bỏ blocked/missing để tăng accuracy. Báo confusion matrix trạng thái raw mark, false admissions, unscored extras. Wilson 95% cho proportion và bootstrap theo document/entity khi đủ cụm (S4 A42); small sample n ghi rõ CI, không gọi “đạt 99,5%” nếu chưa đủ chứng minh. Số đo zero observed errors không đồng nghĩa bảo đảm zero error.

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

1. Build fixtures: synthetic and mutation cases, deterministic oracle độc lập với kernel. Các tài liệu thật nhỏ có quyền dùng và được kiểm bằng tay tạo dev regression; không cần hoàn thành gold 150 mã để code.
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

Numeric exact accuracy = exact correct expected / all expected scoped numeric cells; wrong/missing/blocked phân loại rõ, extras FP riêng. Nếu raw primary đúng nhưng admission block thì báo raw accuracy và admitted accuracy/coverage tách, không đồng nhất. Silent error denominator all expected và admitted subset, báo false flag/false acceptance. Zero observed events không phải 0 risk; Wilson 95% cho proportions và cluster bootstrap khi đủ nhóm. So threshold trên unrounded metrics. Các mục tiêu 99,5% native, 98,5% scan, ≤0,1% silent cells, 0 silent numeric answers, ≥95% citation/abstain recall, Q strict99/useful95, false abstain strict≤15/useful≤5, useful coverage≥90 là target kế thừa, chưa measured. Target performance 25 pages native<30s, scan<3min, Q&A p95<15s là target cũ chưa đo phần cứng mới. M8 owner duyệt sample size và CI trước đo, không tự hạ target. K19/K20 chưa có threshold approved.

### E.3 Test commands và CI evidence

Khi code được tạo: pytest unit/property/contract/integration/security; separate live/eval/benchmark marker và opt-in. Không có test runner/code trong package hiện tại. Artifact per run: actual command, exit code, collected/pass/fail/skip counts, versions, runtime, hash, logs sanitized. `NOT_RUN` và `BLOCKED` không PASS. CI không tải model/dataset ngoài quyền, mock không là real adapter pass. Gate M0–M9 xem DEVELOPMENT_PLAN. Khi phát hiện lỗi thêm regression case không sửa oracle chỉ để xanh test.

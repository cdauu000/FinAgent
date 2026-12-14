# Adaptive Multi-tier OCR — kiến trúc, điều phối và kiểm chứng

**Phiên bản:** Master Design Package 3.0 / standalone draft · **Ngày:** 28/11/2026 · **Trạng thái:** M1 native đã có controlled evidence; M2 partial implementation, engine qualification/full exit BLOCKED; future tiers vẫn draft.

## 5. OCR chồng OCR: thiết kế nhiều tầng thích ứng

### 5.1 Tầng theo năng lực, không theo số lần chạy

| Tầng | Mục tiêu | Engine ứng viên | Điều kiện sử dụng |
|---|---|---|---|
| T0 Native | Đọc glyph/text/geometry trực tiếp, không inference | PDFium/Pillow hiện có | Native text có chất lượng và geometry; PDF lai chỉ đọc vùng phù hợp |
| T1 Lightweight primary | Text detection/recognition, đọc ô scan | Một PaddleOCR Mobile candidate; language/dictionary phải qualification | Scan/lai hoặc native không đáng tin; M2 CPU-first |
| T2 Structural intelligence | Xác định lưới, header, column role | Geometry/anchor trước; advanced structure model chỉ xét M6 sau ablation/rights | M3 nối bảng; M2 không thêm PP-Structure/Docling |
| T3 Independent verification | Đọc cùng vùng bằng engine khác lineage | Một Tesseract vie/eng candidate trong M2 | Numeric OCR dự định admission về sau luôn cần independent reading, không chỉ confidence thấp |
| T4 Escalation | Đọc lại crop, DPI/ảnh thay thế; engine mạnh hơn về sau | M2 dùng crop/Raw-Clean hữu hạn; advanced model chỉ M6 sau ablation/rights | Xung đột, chữ nhỏ, nhiễu; trong shared parent budget |
| T5 Financial evidence and review | Định dạng, mapping, rules, candidate selection, human review | FinAgent custom | Mọi fact, native lẫn OCR |

Độc lập là thuộc tính **lineage của mô hình + đường đọc**, không phải tên package. RapidOCR sử dụng lại trọng số Paddle thì thuộc cùng nhóm, không tính thành hai phiếu. PP-Structure/Docling có thể gọi lại cùng recognizer. Preprocessing khác hoặc chạy lại cùng engine là repeatability evidence, không là independent consensus. Tesseract đọc khác kiến trúc nhưng vẫn chia sẻ ảnh và lỗi crop, nên không bảo đảm độc lập thống kê. Kết quả hai engine giống nhau chỉ tăng bằng chứng, không chứng minh đúng tuyệt đối.

### 5.2 Quy trình chồng OCR trên một ô

1. Source cell được xác định bằng page/region/grid và role. Lưu original crop ref + transform.
2. Đọc A từ ảnh gốc hoặc preprocessed image, ghi raw string, confidence, engine/version, bounding region; giữ cả raw trước normalization.
3. Nếu ô là amount/count/per-share cần dùng cho tài chính, đọc B từ cùng vùng nguồn bằng lineage khác. Với native sạch, parser + geometry/metadata check là đường riêng, không bắt mọi native cell chạy OCR; native nghi vấn mới chuyển hybrid.
4. Chuẩn hóa từng observation riêng, kiểm dấu, unit, role, period. So sánh typed candidate và source mark; không so số đã format mất thông tin.
5. Nếu consensus đủ, tiếp tục rules. Nếu khác, phân loại xung đột chữ số/dấu/đơn vị/cột/kỳ/hàng hoặc nguồn. Xung đột cấu trúc thì re-detect header/row/neighbor context trước khi crop nhỏ hơn.
6. Escalate có giới hạn: crop lại từ raster, thay render DPI, thử ảnh gốc không lọc, engine độc lập hoặc parser khác; giữ tất cả candidates và lịch sử.
7. CandidateRepair chỉ xét các ứng viên quan sát được của đúng cell, cùng semantic binding. Nếu đủ chứng cứ và các BLOCK liên quan đạt, ghi lý do; nếu chưa đủ, tạo ReviewCase hoặc PARTIAL/REJECTED. Không tự tạo số bằng tổng trừ.
8. Coordinator chỉ publish theo **FINANCIAL_KERNEL_DESIGN F.6 admission predicate** và DATA_MODEL D.3 transaction; fact bị block giữ quarantine. Support đủ cho candidate được chọn, không suy eligibility từ unique equation fit.

### 5.3 Routing theo trang, vùng, ô và mục tiêu câu hỏi

| Tín hiệu | Route mặc định | Không được làm |
|---|---|---|
| Native glyph đầy đủ, Unicode/geometry/header hợp lệ | T0, kiểm layout và rule | Tin text layer chỉ vì có ký tự |
| OCR overlay lệch ảnh hoặc chữ ký-only | Hybrid hoặc T1 theo vùng | Phân loại cả file là native |
| Scan rõ, bảng đơn giản | T1 + T3 cho numeric cells + T5 | Chấp nhận single OCR rồi tính ratio |
| Header nhiều kỳ, bảng không kẻ, mất mã | T2 + đối chiếu geometry + OCR cần thiết | Lấy cột trái/phải theo thứ tự tùy tiện |
| Hai ứng viên xung đột | T4 trên vùng và context lân cận, sau đó T5 | Lấy majority mù hoặc confidence cao nhất |
| Sai cân đối nhưng không xác định ô | Trace graph tới facts liên quan, re-read có ưu tiên | Bịa residual để khớp tổng |
| Bảng ngoài scope câu hỏi | Có thể trì hoãn xử lý chi tiết; ghi chưa xử lý | Gọi toàn bộ report VERIFIED khi chưa kiểm đầy đủ |
| Không có model/tài nguyên | Worker fallback đủ chuẩn hoặc explicit partial/review | Hạ chuẩn admission để có câu trả lời |

### 5.4 Hai mode xử lý tài liệu

**Full ingestion**: lập inventory và coverage, ưu tiên B01/B02/B03, sau đó B09; phù hợp lưu kho, benchmark. **Targeted extraction** (đề xuất sau MVP): đọc phần cần cho câu hỏi, dependency closure của rules, so sánh và evidence; kết quả gắn `coverage`, không giả rằng đã trích xuất đủ. Background workers trong sản phẩm phải có job thật, checkpoint và cancellation; không phải vòng gọi LLM vô hạn.

### 5.5 Mô hình trạng thái của recovery (nội bộ, đề xuất)

`OBSERVED → STRUCTURE_BOUND → SEMANTIC_BOUND → VALIDATED → ELIGIBLE` hoặc `NEEDS_RECHECK → RECHECKED → VALIDATED` / `NEEDS_REVIEW → REVIEWED → VALIDATED`. `BLOCKED` là trạng thái không cho analytics, `BUDGET_EXHAUSTED` là lý do dừng, không phải grade. Những tên này mô tả internal workflow; không thêm vào finite enum frozen mà không review version. Không tự xác minh bằng self-vote. Tất cả attempt ghi vào lineage; nguồn gốc không thay đổi.

---

## 6. Lựa chọn OCR mã nguồn mở và phương án tích hợp

### 6.1 Stack đề xuất cho bản đầu tiên

| Thành phần | Lựa chọn ban đầu | Ghi chú |
|---|---|---|
| PDF parsing | PDFium qua pypdfium2 hiện có | Không bắt cài pdfplumber/pdfminer nếu chưa có nhu cầu đã chứng minh; không PyMuPDF |
| PDF raster | PDFium/Pillow composed raster | Geometry/dimensions/coverage/affine thật; không bắt thêm application OpenCV |
| OCR chính | Một PaddleOCR Mobile với recognizer/dictionary chứng minh phù hợp tiếng Việt | Exact candidate còn gate; dictionary thiếu ký tự thì không qualification hoặc ép oracle |
| OCR thứ hai | Tesseract `vie`/`eng`, numeric crop profile | Lineage khác; thực nghiệm numeric-only và nhãn tiếng Việt |
| Table baseline | Geometry/anchor rules | Reuse đủ evidence; M3 stitching/typed mapping |
| Parser thay thế | Docling, PP-Structure | Chỉ xem xét M6 khi dev ablation chứng minh cần và có rights |
| CPU alternate | RapidOCR/backend alternatives | M6 ablation; cùng weights không independent vote |
| Vietnamese alternative | VietOCR | M6 ablation/rights; không thêm recognizer thứ ba trong M2 |
| Advanced local OCR | Server OCR, local VLM | M6 ablation/rights; không default install hoặc nguồn số duy nhất |
| Parser thử nghiệm | MinerU, Surya | M6 ablation/rights; không model zoo hoặc nhiều profile riêng trong M2 |

Những capability mô tả ở bảng là candidate hypotheses từ baseline; historical technical links ở PRE_PROJECT_REPORT §23.8 chưa được xác minh lại trong task này. Chưa có actual artifact/license/OS qualification, không xác nhận accuracy tài chính/RAM/capability hiện hành chỉ từ tên engine. Không chốt release/model mới nhất, không mặc định giấy phép code bao phủ weights và transitive data.

### 6.2 Engine selection là quyết định thực nghiệm, không theo marketing

Baseline M2: PDFium/Pillow + một Paddle Mobile + một Tesseract + geometry. Exact artifact phải qua rights/language/runtime gate; tên Latin không chứng minh đọc đủ tiếng Việt. Model nâng cao chỉ thêm ở M6 sau dev ablation và rights. Mỗi engine thêm cần so với baseline trên cùng dev set, cùng input quality, cùng máy, cold/warm, điều kiện acceptance giống nhau. Đo không chỉ CER mà exact numeric cell, mapping period/scope, silent errors, coverage, latency, peak RSS/VRAM và số lần review. Không giữ engine nếu chỉ tăng footprint mà không tăng năng lực/giảm chi phí có ý nghĩa.

### 6.3 Registry cho model cục bộ (đề xuất)

Tách `OcrEngineRegistry` khỏi `model-registry/1` của Gateway để không làm provider model registry gánh runtime OCR. Registry ghi engine_id, adapter_version, architecture/lineage group, model artifact SHA256, task capabilities (det/rec/layout/table), languages, supported device/backend, license/evidence, validated config, cold load profile, measured peak RSS/VRAM, supported OS, status candidate/qualified/disabled, test refs. Các status mới là schema nội bộ đề xuất, chờ schema review. Pin weights trong manifest, cấm remote model code mặc định, no auto-download khi xử lý hồ sơ. Model file không tin cậy cần định dạng an toàn và kiểm hash.

---

## 7. Pipeline đọc tài liệu và bảng tài chính (S0–S10 cập nhật)

S0–S10 là logical stages của end-to-end design; T0–T5 là capability tiers, không sáu inference tuần tự. M2 chỉ thực hiện subset native handoff/OCR/crop/worker/lexical candidates. CT1 (hypothesis trước structure) và CT2 (resolve fact/table/row/column trước financial conversion) là hai thời điểm của cùng ContextBinding; không hai schema/service. Chưa đủ evidence thì giữ unresolved; S6 stitching và typed mapping/validation thuộc M3.

| Stage | Input → Output | Điều kiện hoàn tất/quality checks |
|---|---|---|
| S0 Document triage | DocumentRef → PagePlan[] | File type, page count, native glyph coverage, image fraction, orientation, script, page class; route từng vùng, lý do và unknown |
| S1 Prepare image | PageRef + RenderPolicy → PreparedPage | Raster gốc/clean, DPI thực, cropbox/mediabox, rotation/deskew và affine thuận nghịch; ảnh gốc không mất |
| S2 Layout | PreparedPage/native words → LayoutResult | Vùng table/header/footer/note/signature; không dùng chữ ký làm body; loại hành chính khỏi numeric index |
| S3 Table | Layout + words → GridTable | Header, row/column roles, merged cells, code/note/value, multi-line label, continuation, confidence từng cấu trúc |
| S4 OCR | CellBatch → CellReading[] | Independent support bắt buộc cho numeric OCR dự định admission; raw/input hash/source/attempt, missing/unreadable explicit |
| S5 Normalize | RawNumericCell + explicit Locale/Role → NormalizationResult | M2 lexical integer/Decimal/source marks, không scale/financial-context guessing; financial conversion sau resolved binding ở M3 |
| S6 Assemble | GridTable + metadata → DraftStatementBundle | B01 stock vs B02/B03 flow; nối trang; current/prior, Q/YTD, note linking; completeness |
| S7 Semantic map | Draft + TemplateRegistry → mapped observations | versioned code mapping, aliases, parent, is_memo, measure/dimensions; code trùng/thiếu không đoán |
| S8 Validate | Draft + RuleSet → ValidatedBundle | PASS/FAIL/NOT_EVALUATED/NOT_APPLICABLE theo rule, dependency-aware severity, grade và admission |
| S9 Recover | Issues + source readings → RepairProposal / retry | Re-crop, table context, observed candidates only, budget và no silent overwrite |
| S10 Review | ReviewCase + human decision → revision candidate | Source reading vs source truth, reviewer/expected revision/reason/hash; revalidate trước publish |

### 7.1 Tiền xử lý ảnh thích ứng

- Render theo page geometry; lưu kích thước raster thật, physical index, printed label, coordinate space; không gán bbox pixel theo nominal DPI một cách ngầm. Thử 300–400 DPI như cấu hình dev ứng viên, đo trên phần cứng; DPI cao chỉ khi vùng nhỏ/ký tự cần, raster cap bảo vệ RAM.
- Phát hiện rotation 0/90/180/270, deskew có giới hạn và evidence. Không tự chọn 180° khi thiếu tín hiệu; ghi review. Giữ bản gốc, grayscale/threshold/denoise là biến thể không phá hủy. Tách mực đỏ/xanh hoặc mask chữ ký nếu giảm nhiễu, không xóa dấu/chữ số thật; đối chiếu ảnh gốc khi nghi ngờ.
- Crop ưu tiên row/column context nếu nghi lệch semantic; crop từng ô khi structure đã ổn. Padding ghi lại; tránh crop mất ngoặc âm/dấu đầu/cuối. Cùng source cell có thể có nhiều crop variant, tất cả phải ánh xạ lại vùng nguồn.
- Native PDF: kiểm ToUnicode/cid, glyph ngoài trang, baseline matrix, overlay, font tiếng Việt, số ký tự body; kiểm quality thực, không suy từ tên file. Geometry anchor theo normalized page frame; dùng inverse transform khi hiển thị citation.

### 7.2 Financial Table Understanding

Bảng BCTC có thể không kẻ ô, dùng thụt lề, số dòng nhiều chữ, code có leading zero/hậu tố, note number dạng 4/7, các bảng nhiều trang. Dùng x-clustering, row baseline, header spans và template anchors; model structure là một observation, geometry là kiểm chứng. Column binding gồm header evidence, typed PeriodKey, column role, unit context, scope, table variant. Mỗi mapping phải có reason. Nếu nhiều mapping hợp lý, giữ conflict và không tự chọn cột.

Nối trang bằng statement family/template, tiêu đề tiếp theo, page order, column roles/geometry, mã và subtotal rules; không nối chỉ vì code liên tục. Không bỏ lặp header hay row duplicate nếu chưa phân xử. Dòng “Trong đó” giữ `is_memo=true`, không cộng lại. Q1 quarter và YTD cùng interval/value có thể alias một fact nhưng source positions vẫn độc lập; Q2 flow chỉ derived từ YTD6m trừ Q1 khi đủ lineage và comparable, không tự làm nếu thiếu bridge.

### 7.3 Number normalization và source marks

| Raw | Kết quả minh họa | Lưu ý |
|---|---|---|
| `1.234.567` | 1234567 ở locale vi-VN, scale 1 | Định dạng nhóm 3, lưu raw |
| `(1.234.567)` | -1234567 | Dấu âm là thông tin thiết yếu |
| `0` | explicit_zero | Đúng ô, đúng measure |
| `-` / `—` | source mark DASH, có thể explicit_zero | Chỉ khi template/semantics cho phép; không mặc định mọi dash là số 0 |
| ô trắng | EMPTY hoặc MISSING, value null | Không tự suy 0 |
| `4/7` trong cột TM | note reference | Không parse amount |
| `01` trong cột code | string 01 | Không convert int |
| `12,5` EPS/per-share | Decimal nếu schema/measure cho phép | Nếu chưa supported giữ observation, không ép VND integer |

Mỗi bảng có currency/unit/scale riêng; bảng giải trình triệu đồng khác main report đồng. Chỉ normalize khi có unit evidence; currency khác VND không tự chuyển. Chuẩn hóa value bằng integer/Decimal; không rounding trước validation. Định dạng tiếng Anh hoặc tài liệu song ngữ dùng locale đã xác định, không đoán dấu phân cách theo một số riêng lẻ.

### 7.4 Kịch bản regression cần xây dựng

Tạo fixture và mẫu thực có quyền sử dụng cho: scan xoay, cột kỳ hiện tại/so sánh và quý/lũy kế, mã thuyết minh, đơn vị khác nhau giữa bảng, holding/cổ tức, xung đột vốn góp–số cổ phiếu, sai một chữ số, chênh lệch phân loại, ngày opening khác ngày comparative và basis gross/net. Giữ literal nguồn và chỉ nối fact khi bridge có bằng chứng. Ca thực phải được người duyệt xác nhận trước khi dùng làm oracle; không đưa mẫu dev/regression vào holdout.

## 8. Tối ưu tài nguyên và OCR Orchestrator

### 8.1 Các module điều phối

| Module | Hợp đồng đề xuất | Trách nhiệm |
|---|---|---|
| DocumentInspector | inspect(page,ctx) → PageFeatures | Native quality, image/layout, orientation, document signals |
| OcrRouter | plan(features,requirements,policy) → OcrPlan | Chọn route, lineage tối thiểu, constraints, reasons |
| EngineRegistry | resolve(capability,policy) → EngineSpec[] | Chọn engine đủ quyền, version, device, weights |
| ResourceManager | reserve(ResourceRequest,ctx) → Lease hoặc Denied | Atomic budgets về memory/device/CPU/queue, tenant fairness |
| WorkerPool | execute(OcrTask,Lease,ctx) → AttemptResult | Lazy load, warm pool, isolated workers, timeout/cancel |
| QualityEvaluator | evaluate(observations,context) → QualityVector | Đánh giá format, geometry, consensus, conflicts, rule results |
| EscalationPlanner | next(issues,attempt_history,budget) → RecoveryPlan | Chọn scope/crop/model kế tiếp, không lặp nguyên kế hoạch |
| CacheManager | get/put/invalidate(versioned key) | Cache observations/geometry/crops; không coi cache là truth |
| EvidenceTracker | record(observations,transforms,attempts) → refs | Append-only lineage, provenance source |
| PerformanceMonitor | record(metrics) | Time, peak resources, queue, failures, review rate |

### 8.2 Scheduling và resource admission

**CPU-first:** một worker OCR primary và một worker verify có thể chạy tuần tự trên máy hạn chế. Cấp concurrency theo đo peak memory và cấu hình máy, không theo số core CPU đơn thuần. Tránh oversubscription của BLAS/OpenMP/ONNX/Paddle; pin thread limits từng worker. CPU/GPU profile độc lập. Trên GPU có lease theo device và memory headroom, không để OCR cạnh tranh không kiểm soát với local embedding/LLM. Memory reservation là estimate bảo thủ, không đảm bảo inference không OOM; theo dõi process thực, xử lý fault và rollback.

**Lazy loading + warm pooling:** nạp engine khi job đủ quyền và có lease. Giữ nóng engine primary/verify khi còn nhu cầu và RAM đủ; unload engine hiếm dùng theo idle TTL/LRU và pressure. Native library có thể giữ allocator cache dù Python object đã xóa; nếu cần reclaim chắc chắn thì kết thúc worker process có kiểm soát. Không unload sau mọi cell (cold start sẽ tăng latency). Giữ isolation bằng job context rõ, không giữ private image trong reusable buffers sau tác vụ.

**Bounded processing:** giới hạn file/page/pixel, batch size, number of concurrent workers, attempts per cell/region, escalation levels, elapsed time, queue length và job total. Khi hết lease/deadline, cancel/chốt trạng thái; retry transient trong budget, không retry lỗi schema/ACL/license/unsupported. Kill worker treo theo deadline, thu hồi lease, giữ checkpoint; không publish nửa job. Điều phối OCR recovery tương tác ưu tiên hơn batch, có fairness không bỏ đói batch. Giới hạn worker, CPU affinity và thread count là tham số cần đo.

**Budget đề xuất thử ở dev:** tối đa 2 đường đọc ban đầu cho mỗi nhóm cell, 1–2 biến thể đọc lại có mục đích trên cell/region xung đột, 1 lần đổi structural path trước review; ưu tiên tổng/hàng ảnh hưởng requested claims. Đây là giới hạn thử nghiệm không phải ngưỡng nhận dữ liệu. Không dùng để bỏ qua lượt kiểm tra độc lập; hết budget thì PARTIAL/C/D theo chính sách. Bulk pipeline và interaction có budget riêng. Nếu một job 300 trang không thể hoàn thành trong deadline tương tác, trả status/result thiếu bằng chứng và cho phép job xử lý tài liệu qua API, không tự chờ vô hạn.

### 8.3 Kỹ thuật tối ưu và kiểm soát tác dụng phụ

| Kỹ thuật | Lợi ích | Guardrail |
|---|---|---|
| Native-first + region routing | Giảm inference | Native quality/metadata gate trước khi admission |
| Crop-first re-OCR | Không chạy cả trang lần nữa | Cần context đủ để xác định đúng ô; giữ bbox nguồn |
| Adaptive DPI | Tăng chi tiết nơi cần | Không resize toàn tài liệu vô hạn; pixel cap |
| Batch cell recognition | Giảm overhead | Mapping batch item IDs bất biến, kết quả lỗi theo từng ô |
| Shared preprocessing | Giảm render và copy | Source hash + transform; không trộn ảnh từ tenant khác |
| ONNX/backend tuning | Giảm latency/RAM tùy máy | Parity exact-value và sign/format, không suy độc lập |
| Quantization | Có thể giảm memory/inference | A/B so raw numeric accuracy, calibration dev, pin artifact; không dùng nếu regression |
| Selective escalation | Giảm heavy model usage | Escalation theo hard conflicts/coverage; không threshold confidence đơn độc |
| Early exit | Dừng khi đủ bằng chứng | Chỉ sau minimum verification + rules + semantic binding |
| Worker isolation | Giới hạn lỗi dependency/OOM | IPC có schema, no secrets/no outbound, restart bounded |
| Cache immutable | Tránh OCR lại cùng crop | ACL/version/lineage/retention, không reuse across tenant |
| Lazy feature bundles | Cài tối thiểu | Startup/readiness biết capability thiếu, không download ngầm |

### 8.4 Cache, idempotency và invalidation

Cache key tối thiểu gồm tenant_id, effective tier, document SHA256 + source revision, physical page/region/crop, original geometry + preprocess transform/version, DPI thực, engine/weights hash/adapter/backend/options, pipeline stage version. Artifact chuẩn hóa thêm locale, unit and column binding, template version; validation thêm ruleset; analytics thêm snapshot + ratio definition/policy/pack/options; retrieval thêm index version/ACL. Cache hit vẫn kiểm permission/tier và source revision, không nâng trust. OCR output cache chỉ là observations, không tự động approved facts. LRU/size quota riêng cho raster, model cache, result cache. Giữ raw evidence cần cho provenance, không purge cache nhầm thành xóa tài liệu nguồn. Review/restatement làm invalidation downstream theo refs, giữ run trước đó bất biến. Purge tombstone chặn cả cache stale.

### 8.5 Chế độ triển khai (profile, không phải trust mode)

| Profile | Engine khả dụng | Cách chạy |
|---|---|---|
| CPU minimal | Native, mobile OCR, Tesseract, geometry | Một job hoặc concurrency thấp, batch, local parser/template |
| CPU balanced | Thêm PP-Structure hoặc Docling theo nhu cầu | Warm primary, lazy structural; nhiều RAM nếu đo cho phép |
| GPU enhanced | Thêm server OCR, local VLM nếu duyệt | GPU lease, CPU fallback đủ chuẩn, optional bundle |

Ba profile dùng chung chính sách trust, rule, Ratio Kernel và Verifier. Profile CPU minimal không được tự trả số khi thiếu engine thứ hai. Không có cấu hình máy thực nên không cam kết RAM tối thiểu, VRAM hoặc tốc độ. Bước đầu chạy profiler end-to-end và theo worker, ghi OS, CPU cores/threads, RAM, GPU/driver, disk, model bundle size và tải song song. Model file size không bằng peak runtime RAM.

### 8.6 Pseudocode điều phối (minh họa, không phải source code)

```python
# ctx/policy/snapshot do server cung cấp; mọi output là typed DTO.
for page in inspected_document.pages:
    plan = router.plan(page, requirements, policy)
    observations = execute_bounded(plan, resource_manager, cache, ctx)
    draft = bind_structure_and_semantics(observations, templates, ctx)
    for required_cell in draft.ocr_numeric_cells:
        ensure_independent_evidence_or_mark_unavailable(required_cell, ctx)
    result = validator.validate(draft, rules, ctx)
    while result.has_recoverable_issues and budget.remaining():
        retry = recovery.next(result.issues, attempt_history, budget, ctx)
        if not retry or retry.already_attempted:
            break
        new_obs = execute_bounded(retry, resource_manager, cache, ctx)
        draft = merge_observations_without_overwrite(draft, new_obs, ctx)
        result = validator.validate(draft, rules, ctx)
    checkpoint(result)
# Validate across pages/statements before publishing.
bundle = reconcile_document_and_comparisons(all_checkpoints, ctx)
review.enqueue_unresolved(bundle, ctx)
canonical.publish_only_eligible(bundle, expected_revision, ctx)
```

---

## 9. Kiểm chứng OCR và quản lý sai sót

### 9.1 Quality vector và hạng bằng chứng

Eligibility predicate có một owner tại FINANCIAL_KERNEL_DESIGN F.6; bảng A–D dưới đây chỉ quality summary, không admission algorithm thứ hai. Không cộng một weighted score tùy ý rồi cho pass. QualityVector giữ độc lập: source integrity, geometry/column quality, raw format, unit/period/scope binding, engine confidence theo từng lineage, consensus, applicable rule outcomes, completeness, source conflicts, human review. Confidence của engine là tín hiệu ML, không là xác suất fact đúng. Chưa calibration thì giữ raw scores và reason, không báo “99% chắc chắn”.

| Hạng | Điều kiện đề xuất thận trọng | Eligibility |
|---|---|---|
| A | Native sạch có structure/semantic proof, hoặc OCR có đường độc lập và kiểm chứng kế toán/nguồn mạnh, hoặc review có evidence; mọi BLOCK liên quan đã đạt, không conflict chưa giải quyết | Eligible theo fact + policy; không đồng nghĩa audited |
| B | >=2 đường OCR độc lập khớp typed value/source semantics; format/geometry/metadata đạt, không BLOCK hoặc conflict; có thể chưa có đẳng thức áp dụng | Eligible khi dependency đủ và mode cho phép |
| C | Single source/thiếu corroboration; format có thể hợp lệ nhưng chưa đủ evidence | Chỉ source viewer/review có quyền; mọi mode cấm financial claim/Kernel |
| D | Xung đột chưa phân xử, format/metadata sai, BLOCK, thiếu evidence thiết yếu | Chặn tất cả mode |

Nếu có conflict source đã chứng minh đúng là bất nhất của tài liệu, giữ source values và issue; chỉ cho sử dụng fact ở task không phụ thuộc conflict khi rule/policy cho phép. Không coi human_verified là xác nhận chất lượng kế toán.

### 9.2 Phân loại lỗi và cách recovery

| Lỗi | Ví dụ | Hành vi |
|---|---|---|
| READING | 8 thành 3; mất ngoặc | Crop/context, engine độc lập, observed candidate only |
| GEOMETRY | Dính hai cột; crop mất số cuối | Re-segment row/table, original bbox |
| SEMANTIC | Nhầm mã 24 memo vào tổng; prior thành current | Template/header binding; không sửa số để bù |
| PERIOD/SCOPE/UNIT | Q1 vs YTD6m; riêng vs hợp nhất; triệu vs đồng | Hard block join/normalization; hỏi/đọc nguồn |
| SOURCE | Hai bảng nguồn in mâu thuẫn, restatement | Giữ nguyên số, source conflict/bridge, no auto repair |
| RESOURCE | OOM, timeout, missing model | Bounded retry/fallback hoặc review/partial |
| POLICY/SECURITY | Không quyền crop, tenant mismatch, outbound denied | Fail-closed, không retry đường lách |
| UNKNOWN | Chưa đủ bằng chứng phân loại | Không kết luận source sai; review |

### 9.3 Constrained repair

Tập ứng viên cho mỗi cell chỉ từ observed raw values có source provenance. Candidate repair graph gồm fact nodes, constraint edges và dependencies. Ưu tiên đọc lại ô có bất đồng, confidence thấp, geometry rủi ro, nhiều constraint liên quan và impact lớn. Bounded enumeration/constraint solver chỉ chọn giữa candidates thật; mỗi proposal ghi affected IDs, prior/after, rule runs, search completeness và uniqueness. Nếu search bị cắt vì budget thì không tuyên bố nghiệm duy nhất. Tất cả BLOCK applicable phải đạt; metadata và evidence không được thiếu. Hai ứng viên cùng khớp hoặc không ứng viên khớp → review. Đẳng thức chỉ là constraint, không tự tạo candidate từ residual. Hai lỗi bù trừ vẫn có thể làm cân đối đúng; test mutation bắt buộc. Nếu rule sai template/period/sign, sửa rule qua review version, không sửa dữ liệu để pass.

Ví dụ giả lập (đơn vị thống nhất): total assets A=10.500, liabilities=6.200, equity=4.100. Agent phát hiện lệch 200. OCR lại đúng vùng equity và totals từ ảnh gốc; nếu không đọc được 4.300 từ nguồn thì không được tạo số 4.300. Nếu nguồn thực in 4.100, giữ source inconsistency và chặn task phụ thuộc. Nếu hai đường đọc độc lập xác nhận một candidate khác thực sự có trên ảnh và mọi constraint/metadata đúng, đề xuất sửa reading với lineage. Đây không phải số liệu doanh nghiệp thật.

### 9.4 Human review và canonical publication

ReviewCase hiển thị source crop, trang gốc, header/neighbor cells, raw readings, engine versions, unit/period, rule issues, reason. Quyết định confirm_reading, correct_reading, acknowledge_source_conflict hoặc yêu cầu bổ sung evidence; không tự bấm hộ người duyệt. Ghi reviewer principal, timestamp, reason, expected revision, decision digest/idempotency. Hai concurrent review khác revision → conflict/409. Sau review, validator chạy lại và tạo revision append-only, không sửa trực tiếp snapshot trước đó. Human correction xác nhận “đọc đúng nguồn”, không biến source inconsistency thành PASS. Nếu không có người duyệt thì giữ WAITING_REVIEW/PARTIAL, Agent trả thiếu dữ liệu. Gold reviewer và runtime reviewer là hai workflow khác; runtime corrections chỉ là candidate cho benchmark, không tự thành Gold.

---

## O. Hợp đồng adapter thực thi và acceptance

T0 native không phải OCR; T2 structure là capability bổ trợ; T3 independent verification có thể chạy song song T1; T4 recovery chỉ khi cần, không bắt buộc đi tuần tự. `OCR Registry` tách với `LLM ModelRegistry`. Nhận diện lineage từ artifact/model family thực tế, không từ tên package. Nếu không xác minh độc lập, đánh dấu unknown/correlated. Không gọi RapidOCR và Paddle cùng weights là hai phiếu. Native + OCR đối chiếu chỉ hỗ trợ khi lớp text thật sự đáng tin và cùng vùng nguồn; không tính một hidden OCR layer là native độc lập nếu chưa chứng minh.

| Port | Input | Output / lỗi |
|---|---|---|
| DocumentInspector.inspect | DocumentRef, task requirements, ctx | PagePlan[] (native/ocr/hybrid, reason, risk, capabilities) |
| Renderer.render/crop | PageRef, RenderPolicy, region | raster ref, actual pixel dims, source coordinate transform, hash; oversize/corrupt typed error |
| LayoutAdapter.detect | PreparedPage, model lease | blocks, tables, raw polygons, scores, lineage |
| TableAdapter.structure | region, words/layout candidates | row/col boundaries, role candidates, spans, continuation refs, quality reasons |
| OcrAdapter.read | CellBatch/RegionBatch, EngineOptions, lease, ctx | item-ID keyed readings, raw text, raw score, artifact lineage, elapsed/failed items |
| QualityEvaluator.evaluate | observations + semantic bindings + rule results | QualityVector, missing/conflict sets, admission recommendation only |
| OcrOrchestrator.plan/execute | Page/region requirements, resource/policy budget | attempt plans, immutable observations, retry status |
| ResourceManager.acquire/release | engine capability, task class, budget | exclusive/shared lease, deadline, resource estimate; denied/timeout outcome |
| RecoveryPort.submit | authorized plan, source revision | job ref, proposed observations (not facts) |

### O.1 Engine lifecycle

`UNAVAILABLE → COLD → LOADING → READY → BUSY → READY → EVICTING → COLD` và lỗi `FAILED/QUARANTINED` là trạng thái logic đề xuất, chưa freeze enum. Model load qua registry, kiểm hash/rights/dependencies trước import. Chỉ một loader mỗi artifact/worker, lease refcount giữ model đang dùng không bị evict; cancellation gửi signal rồi kill worker nếu quá hạn. IPC chỉ truyền IDs/path do server tạo và typed DTO, không pickle tùy ý hoặc đường dẫn user. Worker chết thì invalidate lease, bỏ output chưa commit, retry idempotent. Không giả định `del model` giải phóng native RSS/VRAM; đo process tree, worker recycling khi cần. Cap concurrency theo CPU threads/RAM/VRAM, ưu tiên interactive có fair queue. Không cài đồng thời mọi backend; optional extras sau smoke test. Profile minimal phải còn khả năng independent reading hoặc fail-closed.

### O.2 Điều phối đọc lại và điểm dừng

| Tín hiệu | Recovery action đầu tiên | Nếu vẫn không đạt |
|---|---|---|
| Native thiếu/garbled/overlay | route đúng vùng scan | T1 + independent T3 |
| Lệch cột / header mơ hồ | đọc header+neighbor, đổi segmentation | T2 structure adapter; review binding |
| Mất dấu, chữ số, dash/blank | crop rộng đủ context, ảnh gốc + biến thể có lineage | independent model hoặc higher DPI có budget |
| Đẳng thức lệch | tìm conflict dependency, đọc lại cả total và leaf cần thiết | bounded candidate solver, không sinh residual |
| Hai đường đọc đồng thuận nhưng metadata sai | kiểm đúng unit/period/role trước | review metadata, không nâng hạng |
| Đã đọc đúng nguồn nhưng báo cáo mâu thuẫn | giữ observations và source conflict | block affected task hoặc WARN khi có bridge |
| OOM/model unavailable | fence attempt, stop/kill worker và reconcile allocation trước release theo O.5; hạ batch/đổi eligible backend | partial + review; không giảm trust policy |

Mỗi plan có `attempt_fingerprint` gồm source region + transform + model artifact/options + purpose. Không lặp fingerprint trừ transient retry budget. Recovery không có tiến bộ nếu không thêm candidate mới, cải thiện geometry/semantic evidence hoặc giải quyết issue. Kết thúc `resolved`, `unresolved`, `budget exhausted`, `policy denied`, `source missing` là outcomes logic; không tự thêm closed enum. Không dùng confidence raw làm cutoff admission. Đọc lại vùng ảnh luôn giữ original crop và inverse mapping. Mọi candidate kể cả loại bỏ phải truy vết.

### O.3 Chương trình triển khai và đo tối ưu

M1 chỉ native + rendering. M2 tích hợp một primary mobile và Tesseract independently; chạy smoke trên ảnh thật có quyền, đo cold/warm từng adapter, exact numeric fixtures, sign/mark/crop, timeout. M3 repair/review cùng Validator. M6 chỉ thêm T2/T4 nếu dev ablation chứng minh lợi ích. So B3/B4 trên cùng tập, same policy và hardware; báo peak total RSS, peak VRAM, CPU time, wall latency, engine attempts, cache hit, review count, admitted coverage, exactness, silent errors. Tối ưu không được tăng lỗi không cờ hoặc giảm chất lượng/coverage ngoài biên đã duyệt. Kết quả profile và license còn NOT_RUN; không khẳng định engine nào thắng trước số đo.

### O.4 Composed rendering và source coverage contract

Nguồn chính của `RenderProvenance`; coordinate primitive ở DATA_MODEL D.2. Input là exact source revision/page/box + server-owned render options. Output phân biệt `composed_page_raster` (PDF graphics, masks, transparency, text và clipping đã compose) với `extracted_image_plane` (xref/occurrence riêng, không tương đương page). PreparedPage mặc định dùng composed source; tối ưu từ plane chỉ được dùng khi chứng minh coverage/context/parity và vẫn giữ original composite cho review.

Ghi source hash/page, media/crop/clip boxes, raw PDF rotation, display orientation, printed label tách physical index; composition renderer/version/options, image occurrence/mask/placement refs nếu inspect được (không giả metadata encoder), source coverage polygon/clipped flags, actual raster width/height/channels/stride, forward/inverse transform và derivative hashes. Không suy kích thước từ nominal DPI. Missing composition detail ghi unknown, không fabricate xref lineage; không đủ chứng minh coverage thì không dùng optimized plane path.

Ba trường khác nghĩa: embedded DPI metadata do nguồn khai; placement-derived sampling density tính từ pixel dimensions và actual PDF placement (x/y, transform-aware); requested/effective render DPI là sampling của renderer. Không trường nào tự chứng minh optical scanner detail. Upscale/resample/DPI cao hơn không tạo source detail mới hoặc independence mới. Các plane/softmask/crop/preprocessed variants cùng source giữ ancestry, không thành votes. Image-plane path bỏ màu/stamp/sign/headers hoặc clipping không rõ → quay lại composed render/review, không erase nguồn.

Acceptance M1/M2: layered+mask fixture, bbox vượt page/nonzero crop, rotations 0/90/180/270 + deskew, inverse roundtrip/clipped coverage, actual dims; signature-only không native financial content; positive native fixture riêng. Không hard-code page offset/bbox/layout của dev reference. Context row/column/subtable theo DATA_MODEL D.5, không chỉ column binding §7.2.

### O.5 Artifact qualification, resource envelope và finite recovery

OCR Registry phân biệt candidate/qualified/disabled. Candidate tên package không có quyền chạy production. `ArtifactIdentity` gồm code adapter/runtime/backend/version, detector/recognizer/structure component hashes, exact weights/checkpoint ancestry, language/dictionary/preprocess versions, license/rights scope, OS/arch/device capability và provenance. Missing ancestor → independence UNPROVEN. Paddle weights qua RapidOCR/ONNX vẫn cùng recognizer ancestry; structure tool nhúng recognizer phải khai báo. Cache preserve origin reading IDs và ancestry, không cấp fresh independent identity.

Qualified chỉ cho exact bundle+OS/backend/profile đã có hash/rights/compatibility review và real offline adapter smoke, geometry/sign/mark/batch mapping/independence tests + resource/fault evidence. Owner qualification record chỉ rõ tested scope; không suy capability OS/GPU khác. Rights revoked/hash mismatch → disabled/quarantined, no auto download/replacement. Candidate Paddle Mobile/Tesseract chưa qualified; M2 mới chứng minh, M6 mới optional structural/advanced. Native/PDF dependency và model artifact review tách riêng.

`ResourceEnvelope` tổng hợp theo device/process tree/tenant/job: model resident (count shared resident một lần), incremental active job allocation, decoded/raster buffers + copies/preprocessing/IPC, batch/work queue/cache/temp disk, threads/CPU slots, RAM/VRAM/headroom và aggregate in-flight pixels. Reservation atomic ở single local manager ban đầu; không mỗi worker tự cấp toàn RAM. Estimate không là đo thực; enforce OS hard bounds theo SECURITY S.5, reconcile measured peaks, underestimation/OOM → bounded downgrade batch/concurrency hoặc fail/review, không hạ evidence/trust. Cap queue/jobs và admission fairness, không chỉ per-image cap.

Lease gắn owner, job/stage/attempt, monotonic fencing epoch, resource amount, expiry/heartbeat/cancel status. Worker không được tự gia hạn hoặc reclaim lease; manager cấp/refcount/release idempotently. Expired/killed/late owner result bị fence theo ARCHITECTURE §11.6; lease expiry không có nghĩa memory đã reclaim, giữ accounting cho resident process tới khi OS confirms termination/release. Không evict model đang có active refs. GPU optional; nếu không fit independent path thì partial/review, không single-reading A/B.

Candidate repair profile phải giới hạn max cells/candidates per cell, total candidate states, graph nodes/edges, attempts/new configurations, pixels, memory và search deadline; từng bound/version ghi vào proposal. Search enumeration chỉ từ observed candidates, deterministic order/fingerprint. Exhausted/truncated → search_complete=false, uniqueness=UNPROVEN, không admit qua “unique solution”. Complete unique equality solution **vẫn cần** support predicate FINANCIAL F.6. No-progress hoặc source inconsistency đã xác nhận → stop/review; budget không reset qua ID/cache/backend khác. Numeric caps/resource values chưa approved hoặc measured; M2/M6 chọn bằng profile, không quảng cáo performance từ design.

### O.6 M1 native renderer và pre-engine handoff

[PDFium adapter](../src/finagent/native_pdf.py) dùng pypdfium2==5.15.2 và Pillow==13.0.0 cho controlled synthetic M1: glyph/font/source geometry, words/lines/reading-order candidates, annotations, image occurrences/matrix/sampling, page/document/region routing, composed rendering và source crop. PDFium calls chỉ trong single-use process; không dùng concurrent threads. Native body phải có geometry/structure; signature/annotation text, hidden render mode và nested Form geometry chưa resolve không được coi native financial evidence.

Native/scanned/hybrid/ambiguous/unsupported decisions có source/page/region evidence refs, reason codes, required capabilities và extraction plan. Overlapping image planes được coalesce thành vùng composed; OCR requirement hiện conservative ở page CropBox. Soft mask/transparency/clipping được PDFium compose và kiểm bằng pixel oracle synthetic, không chọn largest image. Individual image clip-path/soft-mask metadata chưa reconstruct độc lập; occurrence.clipping=unknown giữ rõ. Nested Form geometry route UNSUPPORTED + composed OCR/review requirement. Hidden text route AMBIGUOUS; không khẳng định tìm hết mọi overlay/occlusion.

[OcrRequirement](../src/finagent/contracts/native.py) giữ exact source/page/region/composed raster hash/dims/coverage/transform, item/task/attempt/context/budget/reasons/capabilities. engine_available=false, status NEEDS_OCR; không tạo OcrAdapter/OcrReading giả và không selected-engine task khi chưa có engine. M2 sẽ kiểm lại current auth/current attempt/rights/storage/isolation/engine qualification trước dispatch; M1 handoff không cấp quyền thực thi hoặc A/B support.

Sampling/provenance và tolerance theo DATA_MODEL D.10. [RESOURCE_PROFILE](../artifacts/native/RESOURCE_PROFILE.json) là historical M1 stage/process-tree measurements trên tiny authored PDFs, không OCR benchmark hay optimum concurrency profile. Tại handoff M1 chưa tải/chạy OCR. Delta M2 ở O.7.

### O.7 Controlled M2 consumer và qualification gate (28/11/2026)

Current capability authority permits actual offline Paddle Mobile numeric/code/detection and Tesseract vie/eng qualification on authored fixtures. Paddle zero->O, dash UNREADABLE and full Vietnamese limitations remain BLOCKED. Tesseract PSM10 reads dash in Raw/Clean, which remain correlated. Native-first routing is unchanged. Actual Paddle polygons preserve input variant/hash and inverse source mapping; shared geometry is not independent evidence. ContextBinding stays UNKNOWN; M2 does not admit financial facts (F.6 remains canonical).

Acquisition-only/no-inference/resource-NOT_RUN statements below describe historical handoff stages. Current measurements and limits: [capability profile](../artifacts/ocr/CAPABILITY_RESOURCE_PROFILE.json), [M2 report](../artifacts/ocr/M2_IMPLEMENTATION_REPORT.md). Owner approved aggregate512,000,000/child384,000,000 bytes and coordinator reserve128,000,000. Aggregate is polled coordinator private commit plus OS child Job peak commit, not an OS aggregate hard quota or RSS. Final RSS samples have explicit missing counts/PARTIAL; legacy incomplete sums are not full tree peaks. Cold=fresh process, warm=second item in the same runtime/batch; no warm pool or OS-cache-cold claim.

Recovery fingerprint includes installation/mode/languages while retaining the same parent attempts/deadline. SDKs use verified server assets and child-local profile/cache/PATH plus Python socket denial; no global environment/OS network confinement claim. Exact synthetic runtime root is authorized by ASSUMPTIONS7.3; real/untrusted input remains BLOCKED.

Owner đã giao M2.01–M2.03 sau conditional M1 checks; [M1 condition](../artifacts/ocr/M1_CONDITION.json) ghi observed preflight và authority, không full acceptance thay owner. [Coordinator](../src/finagent/ocr_coordinator.py) đọc committed NativeResult/current source/raster bytes/auth/revision, cấp fresh OCR task/attempt/lease với parent lineage và deadline nằm trong parent. Full CropBox route được reuse; native sạch bypass, hidden/no-image ambiguous có explicit unresolved/review. Không có financial publication.

OcrAdapter.read vẫn là port duy nhất. Item binding thêm raster/variant/hash/geometry; fixed [dispatch/response](../src/finagent/contracts/ocr.py) là private IPC cho port, không protocol public thứ hai. Worker kiểm bytes/hash/dimensions và exact item IDs; model assets giữ read handle chặn write/delete suốt call. Raw/Clean là derivatives, không independent reading; lexical normalize cần explicit role/locale. Candidate-specific EvidenceSupportSet giữ conflict/sign/mark/context và cache ancestry, luôn admitted=false ở M2. Confidence/equation không admission.

[Paddle/Tesseract adapters](../src/finagent/ocr_adapters.py) có đường SDK thật, lazy import và local assets; **chưa chạy inference** khi owner chỉ cho acquisition. Candidate → controlled qualification execution → qualified tách biệt: exact installation/rights/current owner receipt mới cho synthetic smoke; production vẫn cần RegistryBundle.require_engine_ready và QualificationVerifier hợp lệ. Không tự set qualified. Exact inventory/license/dictionary blockers ở [bundle review](../artifacts/ocr/BUNDLE_REVIEW.md); không auto-download. PaddleX ocr-core kéo OpenCV transitively là đề xuất runtime cần review riêng, không application dependency đã cài.

Một local coordinator/root, CPU sequential, no queue. Shared attempts/no-progress qua engine và variant; retry chỉ transient trong parent cap; policy/auth/rights failure không retry. OCR/crop/input fault về S1/S4 tương ứng và fresh bound dispatch; worker failure không biến thành EMPTY. Không DAG engine/microservice/Agent framework. Immutable checkpoints dùng local JobStore, current auth/revision/attempt fence trước commit/read. Cancel/expiry không release resident accounting trước OS active_processes=0; restart giữ reservation chưa reclaim để reconcile, không tự suy đã chết.

[Resource profile](../artifacts/ocr/RESOURCE_PROFILE.json) đo actual unavailable-worker/startup/timeout/cancel/bounded allocation/cleanup; cold=fresh process, warm/model load/inference **NOT_RUN/BLOCKED**. RAM384MB là existing authorized synthetic child cap, không measured model cap hoặc whole-application aggregate cap. Coordinator buffers và engine residency calibration còn thiếu; không claim M2.03 full resource PASS. RSS polling và Job committed bytes ghi riêng; temp quota polling, thread hints không OS hard limits. Real/untrusted gate theo SECURITY S.5/S.10/S.11; không full sandbox hoặc tài liệu thật từ catalog-only path. Full M2 exit còn BLOCKED, không tự chuyển M3.

# Canonical Data Model, evidence lineage và persistence

**Phiên bản:** Master Design Package 3.0 / standalone draft · **Ngày:** 28/11/2026 · **Trạng thái:** consumed M0/M1/M2 subset IMPLEMENTED_UNREVIEWED; future business schemas draft, chưa freeze/owner approval toàn catalog.

## 10. Canonical Data Model và storage

### 10.1 Các thực thể chính

| Entity | Trường bắt buộc/ý nghĩa |
|---|---|
| Entity | tenant, legal name/aliases, ticker nếu có, fiscal calendar, family/industry evidence |
| Document | document_id, SHA256, source URI/ref, MIME, source version, tier, rights scope/evidence, ingestion/audit metadata |
| Page | physical index + printed label, geometry, original/render transforms, route/quality, raster refs |
| Table | table_id, page segments, grid, headers, roles, continuation, units, scope, note number |
| SourceCell | stable source position/row/column, printed code (string), raw mark/text, original bbox, observation refs |
| OcrAttempt/CellReading | attempt/reading IDs, source cell/region ref, engine+weights lineage, preprocessing/crop, raw text, score, options, status |
| NormalizedCandidate | raw ref, canonical typed candidate or null, locale/format/scale, semantic binding proof, issues |
| StatementRevision | family/template version, B01/B02/B03/B09, entity/scope, PeriodKey, currency/unit, scoped assertion/evidence refs (D.8), completeness/trust, source revision |
| LineItem/AdmittedFact | immutable fact_id, observation refs, canonical concept/code, typed measure, dimensions, period/scope, parent/memo, value/presence, grade |
| Provenance | source hash/page/bbox/transform, candidates/decisions, rule runs, review refs |
| ValidationRun/Issue | ruleset version, result/severity, discrepancy, affected fact/observation refs, error origin |
| ReviewCase/ReviewAction | source/candidates, revision, status, reviewer, reason, before/after, idempotency |
| CanonicalSnapshot | pinned revision/fact refs + policy/template/ratio/rule versions + unavailable/conflict sets + hash |
| DerivedFact/Calculation | calculation_id, typed expression, definition version, input fact IDs, result/basis, warnings |
| EvidenceSpan | local text/span, page/bbox, source rev, trust/tier, numeric links, index version |
| AgentRun/AnalysisResult | run/trace refs, selections, snapshot, AnswerSet, verdict, verified output/receipt |

Các trường là logical design; không coi là schema đã frozen. `SourceCell` identity tách khỏi mã in để giữ duplicate code hoặc no-code; Đề xuất canonical mới có typed measure `amount`, `count`, `ratio` và mở rộng `per_share` chỉ qua schema review. Nếu chưa hỗ trợ thì giữ source observation/quarantine, không mất dữ liệu hoặc tự sửa code.

### 10.2 Time, scope, revisions và đơn vị

- `StockPeriod(as_of,fiscal_year)` và `FlowPeriod(start,end,period_type,fiscal_year,quarter?,months?,derivation?)` tagged union. Không hoán đổi stock với flow; ratio được join đúng opening/closing theo định nghĩa. Q1 và YTD cùng ngày có thể alias chỉ khi interval, scope, version, basis và value đều khớp.
- Statement key có entity/family/template/type/scope/period/version; cùng quý nhưng riêng và hợp nhất là hai tập facts. Kỳ so sánh từ báo cáo sau không ghi đè bản gốc. Restatement/version policy explicit; chưa xác minh conflict không tự latest-wins.
- Currency, unit_scale, measure, display raw, basis gross/net và dimensions typed. Không đổi currency bằng tỷ giá đoán. VND full-scale lưu integer; API số lớn dùng string canonical, ratio Decimal fraction; display percent nhân 100 ở formatter. Precision38 và ROUND_HALF_UP là tham số đề xuất, chưa approved; finite domain theo D.6, không float cho amount/ratio; so threshold trên giá trị chưa làm tròn.
- Source mark DASH/EMPTY/UNREADABLE/N_A cần lưu riêng với numeric presence. Explicit zero chỉ khi nguồn có dấu hợp lệ và đúng ngữ nghĩa; derived zero có calculation lineage và completeness proof, không giả explicit zero.

### 10.3 Admission và lifecycle

`CanonicalRepository.publish(validated_bundle,expected_revision,ctx)` atomic: admission predicate và affected/publication scope theo FINANCIAL_KERNEL_DESIGN F.6. VERIFIED mọi mandatory BLOCK applicable trong declared scope được đánh giá PASS; PARTIAL chỉ closure độc lập đủ điều kiện; REJECTED scope không Analytics. Rule thiếu input không được coi PASS. Một statement VERIFIED về pipeline không có nghĩa được kiểm toán; audit evidence riêng. `read_snapshot(selection,ctx)` pin refs bất biến trong cả run; Agent recovery tạo snapshot mới thì ghi switch và tính lại mọi claim phụ thuộc, không trộn snapshot giữa chừng. Stale snapshot trước publish → retry bounded hoặc yêu cầu reload.

PostgreSQL authoritative, NUMERIC/integer và constraints; local blob adapter dev, object store sau. Composite tenant FK; ACL trên every derivative. DB transaction bao gồm facts/provenance/issues/revision pointer/outbox. Index worker at-least-once, handler idempotent, financial index chỉ nhìn admitted snapshot; text/review index phân loại theo D.8; retry từ DB checkpoint, không hứa exactly-once qua DB+Redis. Memory store cùng semantics test, restart mất queue phải ghi rõ. Raw source/quarantine giữ theo retention có kiểm, không public path. Xóa có audit và purge all derived artifacts theo quyền và policy.

### 10.4 Hợp đồng quan sát mẫu (minh họa, không phải DTO wire chính thức)

```json
{
  "schema_version": "ocr-observation-draft/0",
  "source_cell_ref": "cell_demo",
  "document_sha256": "<verified hash>",
  "page_index": 2,
  "source_bbox": {"space": "original_page", "coordinates": [100, 200, 180, 220]},
  "readings": [
    {"reading_id": "r1", "engine": "paddle-mobile", "lineage_group": "paddle-model-A", "raw_text": "(1.234)", "confidence": 0.96},
    {"reading_id": "r2", "engine": "tesseract", "lineage_group": "tesseract-model-B", "raw_text": "(1.234)", "confidence": 0.88}
  ],
  "column_binding": {"role": "value", "scope": "consolidated", "period_ref": "period_demo", "unit_ref": "unit_demo"},
  "candidate": {"kind": "amount", "currency": "VND", "value": "-1234"},
  "admission": {"eligible": false, "reason": "awaiting_validation"}
}
```

Ví dụ không sử dụng như fact thật, không đưa confidence này vào policy calibration. Bbox/model hash/period refs đầy đủ là bắt buộc khi hiện thực.

---

## D. Hợp đồng chung, khóa và giới hạn

Các contract dưới đây là logical DTO, không phải JSON Schema đã sinh hoặc freeze. Thiết kế mới ở M0, dùng Pydantic v2 immutable, extra=forbid, schema versions. Mỗi version mới phải có validation/serialization snapshot, negative fixture, migration plan khi có dữ liệu.


---

| Schema | Trường và ràng buộc |
| --- | --- |
| `ExecutionContext` | `tenant_id`, authenticated principal/key ID, authorization ref (không đóng băng quyền), `request_id`, `trace_id`, pinned calculation policy IDs + current authorization ref, `mode`, `source_tier`, deadline; tenant không lấy từ params do LLM gửi |
| `PolicySnapshot` | `policy_version`, resolved system/tenant/key/request limits, mode, registry/template/rule/pack versions, feature flags, ratio options, budget, retention; hash bất biến theo run |
| `DomainError` | `code`, `message_key`, safe parameters, retryable, correlation ID, missing requirements; không traceback/secret/raw input trong API |
| `Warning` | `code`, severity, `message_key`, localized message, `evidence_ids`, `affected_ids`, `assumption_ids`, blocking flag; nguyên văn receivables130 khóa riêng |
| `PeriodKey` | Tagged union `StockPeriod(as_of, fiscal_year)` / `FlowPeriod(start,end,period_type,fiscal_year,fiscal_quarter?,months?,derivation?)`; stock không được có flow interval, flow start≤end |
| `Selection` | entity, statement_family, scope, `PeriodKey`, revision policy và pinned snapshot refs; không tự chọn công ty/kỳ khi nhiều đáp án |
| `EvidenceRef` | immutable ID, fact/span/calculation ID, source observation refs, entity/scope/period/tier/trust, source revision; quyền xem kiểm tại server |
| `NumericClaim` | claim ID, Decimal/integer value, measure/unit, entity/scope/period/variant, allowed display strings, evidence/calculation refs; date/code là typed metadata khác amount |
| `PageResult[T]` | typed items, opaque `next_cursor`, limit; cursor bind tenant/filter và ACL được kiểm lại |
| `ResultEnvelope[T]` | schema version, result/run ID, effective mode/tier, policy/snapshot versions, data, warnings, missing, trace ref; metadata tier/mode vẫn có khi endpoint không dùng financial data |

`strict`/`useful`, `public`/`private`/`strict_private`, `ANSWER`/`ANSWER_WITH_CAVEATS`/`ABSTAIN` là enum riêng. `VERIFIED`/`PARTIAL`/`REJECTED` không đồng nghĩa audit status. Lỗi nghiệp vụ thiếu evidence thành kết quả có reason, lỗi malformed/schema/auth thành HTTP4xx; không biến ABSTAIN thành HTTP500.

Integer VND serialize thành chuỗi thập phân để client không mất chính xác trên53bit. Ratio lưu fraction (ví dụ ROA `0.055281350608394...`), display_kind=percent mới nhân100 ở formatter; count có measure kind riêng, percent chỉ là hiển thị ratio. Numeric profile hữu hạn theo D.6; precision38/ROUND_HALF_UP mới là đề xuất. Localized display tách khỏi calculation. Float chỉ cho thời gian/toạ độ/ML scores, không chuyển float vào amount/ratio.

**Biên tương thích đề xuất:** bare JSON integer chỉ nhận trong ±(2^53−1); ngoài khoảng, amount/count phải là chuỗi canonical, lưu integer cục bộ. Metadata integer cũng giữ safe bound cùng ràng buộc riêng. Ratio dùng `kind=ratio`, `representation=fraction`, value string Decimal fixed-point, `scale` (số chữ số thập phân) và numeric profile ref; rounding theo approved definition/profile, ROUND_HALF_UP chỉ proposal display; `display_kind=percent` chỉ là cách hiển thị, không còn kind/measure_kind `percentage`. Ví dụ0.1250 có scale4 và hiển thị12,50%; DTO không nhân100, làm tròn hoặc quy năm. NonEmpty4096 chỉ cho trường ngắn; PageText1.000.000, ChunkText64.000, CitationText64.000, ExportText10.000.000 ký tự là trần riêng **PROPOSED, cần duyệt M0**; vượt trần báo lỗi, không cắt dữ liệu. OpenAPI sẽ được sinh từ DTO mới.

---

### 23.1 Checklist nhóm schema dự kiến

Danh mục tương lai; M0.03 chỉ triển khai subset ở DEVELOPMENT_PLAN P.4.2, phần còn lại giữ DRAFT, không freeze toàn catalog.

- `canonical/1`
- `api/1`
- `event/1`
- `spack/1`
- `role/1`
- `tool/1`
- `template/1`
- `ratio-def/1`
- `rule/1`
- `policy/1`
- `applicability/1`
- `gateway/1`
- `prompt/1`
- `model-registry/1`

---

## D.1 Mô hình bảng và ràng buộc lưu trữ đề xuất

| Bảng/collection logic | Key, foreign keys và constraint |
|---|---|
| tenants/principals/policies | tenant ID + revision; policy immutable/hash, principal server-authenticated |
| documents/source revisions | tenant+doc+rev; SHA256, tier, rights refs; không dedup xuyên tenant |
| pages/tables/source_cells | tenant+revision+page/table/cell IDs; physical position độc lập printed code; inverse geometry |
| ocr_attempts/readings/candidates | tenant+cell/region+attempt IDs; unique fingerprint trong scope; raw mark giữ nguyên |
| statement_revisions/facts | tenant+statement+rev; unique observation identity (concept, dimensions, source column); no overwrite |
| validation_runs/issues | tenant+ruleset+snapshot/run; per rule affected dependencies |
| reviews/actions | tenant+case+expected rev; immutable action, idempotency digest, reviewer principal |
| snapshots/calculations | tenant+snapshot hash; FK typed fact revision; derived DAG không cycle |
| evidence/index metadata | tenant+span/revision; index version + tombstone, authorized numeric links |
| jobs/outbox/results | tenant+job/event/run; state transition optimistic, sequence, verified receipt and hash |

API amounts/counts serialize decimal strings; exact integer storage VND; ratio Decimal fixed-point fraction, compare unrounded. Source foreign currency or per-share values remain typed source observations until explicit approved contract, never silently converted into VND. Source cell mark `DASH`, `EMPTY`, `UNREADABLE`, `N_A`, `NUMERIC_TEXT` is separate from value presence and eligibility; names illustrative pending freeze. `code` optional at raw layer, canonical ID only if mapping confirmed. Duplicate printed codes keep distinct cell IDs. Opening Jan1 and Dec31 comparison maintain literal dates and classification basis; join only per-fact bridge approved, otherwise unavailable, not blanket rejection.

### D.2 Coordinates and provenance

Store physical page index0 and display page index1 plus printed label if present. Coordinate space ID must specify unit, orientation, origin, page box, actual raster dimensions and forward/inverse affine transform. Roundtrip test for all four rotations, deskew and nonzero CropBox; polygon clipping must mark clipped/lost coverage. Never reconstruct coordinates from nominal DPI alone. Evidence crop hash includes source revision and transform; review UI displays original and transformed crops separately. Source ref identifies exact bytes; derived fact has all parent refs and formula version.

### D.3 Transactions, revisions, index and delete

1. Job coordinator prepares bundle; revalidate rule/eligibility and expected revision under transaction.
2. Insert immutable observations, facts admitted, issues, statement revision, snapshot and outbox; rejected observations only quarantine, never analytics.
3. Commit atomically or rollback; index processes outbox idempotently, drops stale/tombstoned index refs; retrieval checks canonical revision and ACL after search.
4. Review/recovery creates new revisions. Running analyses pin snapshot; never mix values across revisions. Switch only with logged re-evaluation of dependencies.
5. Purge marks tombstone before derivative deletion; subsequent reads/cache hits blocked. Retention by artifact category, backup expiration/restore tests; no physical erasure claim without evidence.

### D.4 Schema approval checklist

Catalog liệt kê shared/canonical/OCR/policy/template/rule/ratio/role/tool/API/event/Gateway/evaluation theo consumer milestone; M0.03 chỉ thực thi subset DEVELOPMENT_PLAN P.4.2, không tạo/freeze cả catalog. Review enums (closed default), unknown fields, safe integer ±(2^53−1), Decimal no exponent/float/bool, text lengths, AST limits, unit/time/scope compatibility and compatibility snapshots. Only owner freeze; no manifest generated by tests alone. Before first real write verify schema version and migration strategy; after freeze additive optional fields only in same major, changed enum behavior/semantic meaning breaking. No truncate to fit. Acceptance covers stale review, cross-tenant FKs, precision, duplicate code, no-code, source mark, partial publication, conflict/restatement, index lag and purge.

### D.5 ContextBinding và EvidenceSupportSet

Đây là nguồn chính của hai cấu trúc dữ liệu; predicate admission nằm ở FINANCIAL_KERNEL_DESIGN F.6. Các field là logical contract, chưa wire schema frozen.

| Nhóm | Nội dung bắt buộc khi áp dụng |
|---|---|
| Identity/context | tenant/source revision; document, statement, table, subtable, header hierarchy/path, row và column IDs; các cấp có source evidence riêng |
| Semantics | concept + dimensions; row role (opening/movement/closing/total/memo), column role (code/note/value/cost/book/repayable…); stock/flow PeriodKey, scope, measure |
| Numeric context | currency hoặc explicit not-applicable, unit multiplier, source display precision/rounding evidence, basis (gross/net, actual/comparative, standalone/consolidated quyền lợi tương ứng) |
| Resolution | per-field proposed value, supporting/opposing source refs, inheritance/override reason, alternatives; status RESOLVED/AMBIGUOUS/CONFLICTING/UNKNOWN đề xuất; resolver/version/review refs |

Resolver áp dụng theo từng field: (1) chứng cứ trực tiếp thuộc cell/row/column/subtable tương ứng; (2) header/continuation có linkage đã chứng minh; (3) kế thừa từ table/statement/document chỉ khi cấp con không có bằng chứng trái. Filename, ticker, metadata scanner và disclosure chung chỉ gợi ý, không chứng minh scope/kỳ. Local metadata không tự thắng contradiction thật: giữ alternatives, provenance và unresolved status, BLOCK đúng phụ thuộc. Row-time kết hợp column-time để tạo fact interval; nếu không tương thích thì conflict, không chọn một bên theo độ gần. Sang subtable mới phải resolve lại những field đổi nghĩa. Cùng value không dedup columns khác role; cùng Q1/YTD chỉ alias theo §10.2. Review sửa binding tạo revision và revalidation, không sửa lịch sử.

`EvidenceSupportSet` gắn một **candidate cụ thể**: candidate/value fingerprint, typed value + sign + source mark/presence, ContextBinding ref/hash, exact source bytes/page/geometry/coverage, originating reading IDs, engine artifact/weight ancestry, preprocessing/composition chain, cache-origin IDs; native proof hoặc authorized review evidence nếu chọn đường tương ứng. Support của candidate khác không được cộng sang candidate đã chọn. Two recognizers không chứng minh geometry/binding chung đúng; các proof này vẫn bắt buộc.

### D.6 Finite NumericDomainProfile

Trước thực thi một numeric boundary phải resolve profile version/hash với max integer digits, Decimal precision, max scale, result/intermediate magnitude, division result scale/rounding, display precision/rounding và typed dimension rules. Chưa có approved profile thì không phát financial calculation; M0 primitive tests dùng explicit synthetic profile, không ngầm phê duyệt precision38. Đề xuất precision38/ROUND_HALF_UP ở phần trên chưa phải database/wire freeze.

- Amount VND full-scale và counts là signed integer (count concept có thể cấm âm riêng); ratios là finite Decimal fraction. Bool, float, NaN, infinity, exponent input và malformed grouping bị reject. Canonical wire amount/count dùng decimal string; input bare integer chỉ trong safe range nêu ở D. Metadata có bound riêng.
- Kiểm bounds trước allocation/parse, sau unit multiplication và **từng intermediate operation**, aggregate bounded cả số phần tử lẫn magnitude. Không wrap/truncate/clamp, không giảm scale im lặng; overflow trả typed error/unavailable đúng dependency. Các lỗi arithmetic không tự biến thành source conflict.
- Sums/products trên integer giữ exact nếu trong domain. Division có explicit scale/rounding theo definition+profile, ghi inexact/rounded flags và calculation lineage; không coi decimal đã quantize là exact equality oracle. Mẫu số domain (zero/negative) do từng definition quy định trước M4.
- Wire serialization fixed-point không exponent, explicit scale cho ratio, round-trip lossless trong domain. Display rounding/localization chỉ tại formatter, không ghi đè stored value hoặc dùng display để so thresholds. Source precision theo D.8 giới hạn diễn giải độ chính xác.
- Acceptance: biên safe integer, max digits/scale ±1, oversized raw input, unit overflow, intermediate overflow rồi triệt tiêu, division/round-trip/negative-zero, float/bool/nonfinite bị reject. Numeric bounds là quyết định M0.03 cho subset dùng thực, chưa chọn số bằng suy đoán.

### D.7 MultiPeriodSnapshotManifest

M4 synthetic dùng `MultiPeriodSnapshotManifest` draft để ghim yêu cầu concept/kỳ, exact snapshot, fact và chứng cứ ngày công bố/hiệu lực/ingest từ catalog synthetic đã cấu hình. Selection theo cutoff hỗ trợ chuỗi restatement có relation khai báo. Record thiếu publication date chỉ dùng với ingestion basis ghi rõ. Kernel dùng ngày mở trực tiếp trong admitted fact. Trường hợp nối ngày mở cần evidence riêng cho từng fact sẽ trả thiếu input trong subset này. [M4 implementation](../artifacts/m4/M4_IMPLEMENTATION_REPORT.md)

Trong M3 synthetic, `FinancialStore.publish` nhận job ID đã commit và expected revision. Một transaction SQLite ghi revision gồm canonical body, evidence/issue/rule records và outbox. `SnapshotRef` là pin của một source revision trong namespace controlled-synthetic-m3. Consumer đọc theo pin với quyền hiện tại; reviewer đọc quarantine qua `inspect`. Tombstone chặn đọc lại các revision cũ. Opaque source ID khác nhau được giữ riêng cho tới khi có chứng cứ quan hệ restatement. Selector theo cutoff và manifest nhiều kỳ thuộc consumer M4.

Fixture B01 authored kiểm chứng `PublicDevSnapshotRef` và `PublicDevSnapshotManifest` draft với namespace `public-development-m3` và SQLite riêng. Trusted host ghim parent, cặp checkpoint, registry, kỳ và các fingerprint tài chính. Publication và read kiểm quyền hiện hành, checkpoint và pin. F.6 đánh giá mọi dependency B003 trong từng kỳ được cấp quyền. Các draft namespace synthetic lịch sử giữ nguyên byte. OCR inspection của PDF thật vẫn cần luồng commit và policy admission đủ thẩm quyền.

`CanonicalSnapshot` là đơn vị admitted revision; `MultiPeriodSnapshotManifest` là đầu vào duy nhất của phân tích nhiều kỳ. Manifest immutable gồm tenant/entity/scope, required concepts/periods, selected snapshot+statement+fact revisions, source hashes, source publication/effective/ingested-at evidence, knowledge cutoff, selection-policy/version, template/rule/definition/numeric-profile hashes, bridges, missing/conflicts và canonical manifest hash.

Selection hỗ trợ explicit-original, explicit-revision hoặc latest-restatement-known-at-cutoff **chỉ khi policy đó được chọn và revision relation có evidence**. Không latest-wins theo upload time. Mỗi revision phải có source availability trước cutoff; unknown publication time không được dùng để khẳng định lịch sử as-of, chỉ có thể chọn theo ingestion cutoff với nhãn giới hạn đó. Revision so sánh trong báo cáo mới giữ nguồn riêng, không ghi đè báo cáo cũ. Conflicting eligible revisions không có selection decision → unavailable; không ghép các ô thuận lợi từ nhiều bản. Fiscal calendar, interval, scope, measure, basis phải compatible; Jan1/Dec31 bridge phải per-fact có evidence/policy, không tự alias dates.

Recovery/review/restatement tạo revision mới và manifest mới bằng expected-revision publish. Switch ghi old/new manifest + reason; invalidate/recompute transitive calculations, comparisons, requirements/Gate, AnswerSet, draft và receipt **của run đang tiếp tục**, kể cả fact không đổi value nhưng đổi lineage. Index/cache projections cập nhật qua outbox. Lịch sử manifest/run cũ bất biến, quyền đọc hiện hành theo SECURITY S.4; không tái sử dụng receipt cũ cho manifest mới. Acceptance M3/M4/M5: cutoff excludes future revision, mixed-revision join denied, missing prior-year stock không lấy closing gần nhất, recovery recomputes all dependent claims.

### D.8 Source precision, assertions và index eligibility

| Kind | Contract và authority |
|---|---|
| Precise primary source fact | Giữ raw display, multiplier và precision evidence. Chỉ thành admitted fact qua F.6; primary không có nghĩa auto-correct |
| Rounded secondary summary | Giữ source quantization/display increment; quy đổi đơn vị không tạo optical/numeric precision mới. Không overwrite primary; comparison chỉ theo tolerance policy đã duyệt, chưa rõ thì unavailable |
| Source-reported comparison/explanation | Giữ source assertion + spans/period/basis; không giả là local calculation hoặc sự thật nhân quả đã chứng minh |
| Local deterministic calculation | Calculation ID + all input revisions + definition/profile + rounding flags; không dùng source comparison làm calculation input nếu không đủ admission |
| Source-reported audit assertion | Evidence scope gắn entity/statement/period/revision và exact assertion; có thể nói “nguồn báo cáo cho biết”, không nâng audit status toàn tài liệu |
| Signature appearance | Widget/image/mark observation; không chứng minh signature hợp lệ hoặc đã kiểm toán |
| Independently verified digital signature | Separate verification record: bytes digest, signer, integrity/chain/revocation policy/time/result và verifier evidence; NOT_RUN giữ riêng |
| Independently verified audit evidence | Auditor report/evidence có provenance, phạm vi và verification decision riêng; không suy từ signature hoặc assertion |
| FinAgent validation | Admission/rule/pipeline status độc lập hoàn toàn với các mục audit/signature trên |

Text index giữ `content_kind` + numeric-linked refs + admission/ACL/revision metadata: admitted financial fact links, source assertions, policy text, administrative/signature text, raw review/quarantine. Chỉ fact/calculation admitted tạo NumericClaim. Raw C chỉ source viewer/review được phép; raw numeric spans không được quote vào official answer để né Gate. Local source assertion định tính có thể cite với authority rõ; con số chưa admitted dẫn viewer/review, không nhúng financial answer. Administrative/signature text không vào financial evidence rank. Retrieval kiểm eligibility trước rank và current authorization sau rank; index lag không tạo authority.

### D.9 M0 implemented subset — chưa freeze

Assignment M0.02–M0.04 ngày 27/11/2026 đã triển khai contracts ở [src/finagent/contracts](../src/finagent/contracts/) và [registry loader](../src/finagent/registry.py). [schemas/manifest.json](../schemas/manifest.json) là catalog **34 implemented schemas**, version0.1.0, status IMPLEMENTED_UNREVIEWED; có ownership, implementation refs, content hashes, compatibility và test evidence. Không schema APPROVED/FROZEN; future M3–M9 giữ DRAFT, không phải 34 features hoàn chỉnh.

| Scope thực | Implementation/verification boundary |
|---|---|
| Identity/current context | Nominal frozen IDs, source/page refs; current-authorizer Protocol và per-call binding check; deadline/resource/epoch/lease descriptors. Không authentication server/ACL database hoặc current lease authority |
| Numeric | Canonical integer string/Decimal fixed-point, finite profile bounds/intermediate checks, explicit rounding, overflow/invalid issue codes và source marks/precision. Synthetic profile riêng; không financial formula hoặc production numeric policy |
| Geometry/provenance | Affine/inverse/rotation, page/crop/coordinate spaces, actual raster/clip/polygon coverage; embedded/placement/render DPI tách biệt. Synthetic geometry tests; không PDF renderer hoặc optical-detail proof |
| ContextBinding | Stock/flow và hierarchy/evidence/opposition consistency, unresolved không default, typed measure/unit/basis. M0 chỉ biểu diễn/validate metadata; chưa đọc ảnh hoặc resolve assertion semantics/Financial Mapping |
| OCR/support | Task/item/attempt/source matching, lease/deadline/tenant/batch preflight, immutable raw observations/candidates, cache/weights lineage metadata và separate OCR/native/human SupportSet. Không OCR runtime, qualification, statistical independence hoặc admission |
| Registry | Bounded strict JSON, duplicate/unknown field/ref/hash/cycle rejection, candidate vs qualified, current qualification Protocol. Synthetic config không chứa model weights; config tự khai qualified không đủ authority |

Numeric wire dùng strings, không bool/float/exponent/nonfinite coercion; source precision không suy từ số chữ số. `classify_token` chỉ nhận canonical tokens và explicit synthetic mark conventions; vi-VN grouping/locale/OCR normalization thuộc M1. Wire source số âm/zero/dash/blank/missing/unreadable/invalid tách riêng; derived negative-zero normalize về0, không đổi source mark. Calculation context tách ambient Decimal context; không dùng display-rounded value làm input.

Các draft **transport ceilings** trong code (ID128 ký tự, raw token≤4096, profile precision/integer digits/scale≤1024, config≤1MiB, OCR batch≤256, coordinates trong ±1e9, raster≤100M pixels, polygon≤64 vertices) chỉ chống oversized metadata trong subset hiện tại. Chưa approved production/resource tuning; actual synthetic profile giới hạn nhỏ hơn. Thay đổi sau owner review cần compatibility/version review; không nới trần ngầm.

Một DTO hợp lệ không chứng minh reading/binding/rights/current principal thật. SupportSet có đủ field hoặc metadata roots khác nhau không cấp gradeA/B; human evidence là record riêng, không OCR vote. FINANCIAL F.6 vẫn chưa implement. Tests/commands thực tại [quality gate](../tools/quality_gate.py) và [handoff report](../artifacts/foundation/M0_FOUNDATION_IMPLEMENTATION_REPORT.md).

### D.10 M1 implemented native subset — IMPLEMENTED_UNREVIEWED

M0 conditional acceptance đã được xác nhận lại bằng [M0_ACCEPTANCE](../artifacts/native/M0_ACCEPTANCE.json); không freeze catalog. M1 thêm 17 contracts có consumer thực trong [contracts/native.py](../src/finagent/contracts/native.py), tổng 51 draft snapshots v0.1.0 trong [manifest](../schemas/manifest.json). Review chỉ subset dùng bởi ingestion/job/worker/native/normalizer/handoff; không yêu cầu future business schemas. M0 wire snapshots giữ nguyên; validator BLANK cho phép whitespace nhưng giữ exact raw_text, và RasterProvenance cho 32 ULP arithmetic roundoff ở edge. Đây là thay đổi draft được ghi rõ, không production policy approval.

| Boundary | Input → output / invariants |
|---|---|
| Local ingestion | Configured authorized source root + relative PDF path/MIME + current ExecutionContext → ACCEPTED/DUPLICATE SourceRef hoặc REJECTED/QUARANTINED safe code. Server catalog kiểm exact synthetic hash; không caller trusted flag |
| Immutable source | Tenant-scoped SHA-256 blob + exact byte length → immutable SourceRef/revision; read kiểm hash/length và current permission. Filename không source identity |
| Native execution | WorkerRequest gồm exact source/attempt/context/budget/limits → WorkerResponse OK/FAILED, attempt-bound NativeResult; không arbitrary command/pickle |
| Inspection | PageGeometry/raw glyph/font/word/line/source regions/image occurrences/annotation rectangles → page + region route reasons/capabilities/plan, metadata và simple table candidates |
| Numbers | Raw token + explicit vi-VN/en-US locale + role + bounded NumericProfile → NormalizedToken/SourceNumber hoặc typed error. Grouping/sign/parentheses/percentage exact integer/Decimal strings; raw không bị rewrite |
| Tables/context | Geometry anchors/gaps → stable positional row/column/cell IDs, duplicate/no-code rows giữ riêng, evidence-backed ContextBinding AMBIGUOUS. Entity/period/scope/unit/measure/header/footer là UNRESOLVED candidates |
| OCR boundary | Exact source/page/region + composed raster hash/dimensions/coverage/affine + attempt/context/budget/reasons/capabilities → OcrRequirement NEEDS_OCR, engine_available=false. Chưa là selected-engine OcrTask và không OCR observation/fact |

**Native window cho As-Reported.** Kiểu IPC riêng `NativeWindowRequest` ghim cửa sổ theo trang vật lý vào exact source và ngân sách hiện hành. `NativeWindowResult` giữ tổng số trang của PDF gốc, phạm vi đã xử lý và provenance của từng raster. Chỉ workflow gắn với catalog và grant của cửa sổ có thể commit hoặc đọc lại checkpoint này. Financial admission vẫn do F.6 quyết định. Kiểu IPC full-document và draft snapshot cũ không đổi. [Kiểu dữ liệu và validator](../src/finagent/contracts/native.py) · [Commit và recheck](../src/finagent/native_service.py)

Amount/count normalizer hiện chỉ nhận integer source units; fractional integer measure, per-share và unknown role không tự chuyển thành tiền. Ratio giữ decimal scale; percent chia100 bằng digit arithmetic. Leading zeros của statement code/note/date/duration/metadata giữ nguyên; role candidates không tự chọn semantic role. Precision mặc định unknown; số chữ số không chứng minh rounded/exact source precision. Dash/blank/missing/unreadable không thành0.

**As-Reported B01 v1.0.** ContextBinding giữ precision trước khi trình bày ở `unknown`. `AsReportedCell` đòi đúng source region, code, kỳ, scope, currency, scale và bằng chứng cho các trường khác. Disclosure lưu basis `as-reported` và version riêng. Display increment chỉ có khi positive và đi cùng nguồn chứng minh. Exact normalized value của số in đi qua F.6 theo scope As-Reported và được gắn vào snapshot, tính toán và receipt. [Kiểu dữ liệu có consumer](../src/finagent/contracts/analytics.py) · [Quyết định Owner](ASSUMPTIONS.md#733-owner-acceptance--baseline-482-pass-và-as-reported-public-dev)

**Bằng chứng ký tự trong Public DEV.** `SymbolProof` là kiểu kiểm chứng nội bộ. Proof giữ riêng literal gốc và literal tái dựng cùng reading ID, lineage, cell, composed raster, ký tự theo thứ tự, hộp, baseline, khoảng ghép, phiên bản thuật toán và kết quả chuẩn hóa. F.6 preflight mở lại checkpoint và pixel đã ghim, kiểm sở hữu ô và mực trong hộp rồi tái dựng trước khi đối chiếu reader độc lập. Publication vẫn cần exact implementation pins, policy và quyền riêng. [Proof type](../src/finagent/symbol_evidence.py) · [F.6 preflight](../src/finagent/financial_validation.py)

Actual render transform dùng CropBox/rotation mà PDFium đọc được và kích thước bitmap thực; đối chiếu FPDF_DeviceToPage trong 8 float32 relative eps của source coordinates, nhưng từ chối nếu envelope vượt0,01 pixel. Test oracle hình học độc lập kiểm transform ở1e-8; pixel crop làm tròn outward tối đa1 pixel mỗi edge và record actual coverage/parent hash. Requested DPI nằm trong NativeLimits; RasterProvenance.render_dpi_x/y ghi effective sampling từ actual dimensions. Embedded DPI không rõ → null; image placement PPI là field riêng, không optical-detail/independence proof.

[Implementation report](../artifacts/native/M1_IMPLEMENTATION_REPORT.md), [tests](../tests/test_native_pdf.py) và [profile](../artifacts/native/RESOURCE_PROFILE.json) chỉ chứng minh controlled synthetic scope. Financial admission/Mapping/Kernel, full semantic resolver và real financial accuracy chưa triển khai.

### D.11 M2 consumed boundary delta — IMPLEMENTED_UNREVIEWED

Chỉ extend existing OCR contracts cho actual [coordinator/adapter/worker](../src/finagent/ocr_coordinator.py), không freeze catalog hoặc tạo financial schema. Tổng55 snapshots v0.1.0 trong catalog hiện có; tất cả owner_approval_ref=null theo ADR-0002. Tái sinh snapshot vì nested schema tham chiếu thay đổi không đồng nghĩa review/freeze mọi contract.

| Existing boundary / consumed DTO | Delta và compatibility rationale |
|---|---|
| OcrItem | Optional input_raster/input_variant paired, exact page/source space/coverage; role/locale paired và explicit. Legacy unbound draft task vẫn parse; actual M2 dispatch bắt buộc bound inputs |
| OcrTask | Optional complete parent_attempt/parent_result_sha256/parent_job_revision trio; child task/attempt mới, task_id=attempt.task_id. Không reuse native attempt hoặc kéo dài authorized parent deadline |
| OcrObservation | Optional input_sha256; bound task bắt buộc exact variant hash. Raw/status giữ riêng, raw confidence không admission probability; batch exact unique item set, không dựa thứ tự |
| OcrInstalledFile/OcrInstallation | Server-owned relative asset path/hash/length/artifact binding, exact package/runtime versions và registry digest. Dùng để kiểm installation trước SDK import; không là qualification approval |
| OcrDispatch/OcrWorkerResponse | Fixed private JSON transport của existing OcrAdapter.read, không public API thứ hai. Dispatch gồm committed parent/task/lease/context/registry/installation ID; response gồm dispatch hash/attempt/typed status/result hoặc safe error/inference flag |
| JobRecord | Draft stage enum thêm OCR cho actual checkpoint consumer. Đây là closed-enum wire delta, cần selective owner review trước freeze; không gọi additive-safe với frozen consumer |

OcrTask/Observation additions là optional để giữ M0/M1 draft callers, nhưng bound input validation chặt hơn ở actual M2 path. Chưa frozen predecessor hoặc persisted production data cần migration; không tự duyệt meanings hay version major policy. Selective review gồm OCR task/item/observation/batch, JobRecord và4 consumed private DTOs, không51 công việc mới. Future admission/transactions/Kernel/Agent contracts giữ DRAFT.

Source PNG được kiểm hash cả dispatch và consumption, dimensions/transform/coverage có provenance; per-input immutable bytes và model asset read handles bảo vệ call khỏi concurrent write/delete. Clean giữ parent lineage, không ghi đè Raw. Crop edge cancellation roundoff chỉ snap trong32 ULP theo source-frame magnitude trước intersect; actual outward pixel coverage vẫn được giữ. Temp stat race với atomic child unlink xử lý FileNotFoundError, không bỏ qua I/O lỗi khác. [Tests](../tests/test_m2_coordinator.py) và [gate](../artifacts/ocr/QUALITY_GATE.json) ghi actual synthetic proof, không financial truth.

Native/OCR supervisors kiểm absolute deadline sau OS tree drain trước nhận result. Nếu CPU guard và wall deadline cùng polling turn, expired deadline outcome là TIMED_OUT, supervisor_stop_trigger giữ nguyên lý do vật lý; không đổi old timeout oracle hoặc nới CPU/resource limit. Đây là targeted worker race fix từ reproducibility failure, không financial policy delta.

CT1/CT2 reuse cùng ContextBinding; M2 unresolved nếu thiếu structure/semantic evidence. Explicit role/locale normalization chỉ tạo lexical candidates; support sets gắn đúng candidate/source/region/context, giữ conflicting signs và ancestry/cache origin. Same weights/Raw-Clean/rerun không independent vote; metadata khác roots không chứng minh statistical independence. admitted=false; admission authority duy nhất vẫn FINANCIAL F.6, chưa implement trong M2.

Capability-scoped qualification delta (28/11/2026): OcrInstallation.packages now uses bounded exact distribution-version strings (128 characters, map32 retained), because actual OpenCV4.10.0.84 and post-release versions are not SemVer. The full65-package lock is verified separately. Optional tesseract_psm accepts6/7/10/13 only on that adapter; legacy region6/cell7 defaults remain. Optional OcrObservation.detected_regions maps actual Paddle polygons into the same authorized source page/space/item. Raw/status/admission meanings are unchanged; frozen strict consumers may reject added fields, so selective compatibility review is still required. All55 snapshots remain v0.1.0 IMPLEMENTED_UNREVIEWED. Consumers: ocr_adapters/ocr_worker; tests: test_m2_adapters/test_m2_bindings. Actual checkpoint comparison exposed missing reasons on UNREADABLE normalization; regression now preserves raw and typed UNREADABLE even for raw zero/dash, without numeric reinterpretation.

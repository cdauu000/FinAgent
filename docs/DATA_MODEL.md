# Canonical Data Model, evidence lineage và persistence

**Phiên bản:** Master Design Package 3.0 / draft 1 · **Ngày:** 27/11/2026 · **Trạng thái:** đặc tả greenfield đề xuất, chưa triển khai.

**Căn cứ:** V3 §10,23.1; S3 §§3–4; S4 A11–A17/A61/A84–A85. ID S1–S5 và V3 xem `SOURCE_REGISTER.md` (trong docs).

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
| StatementRevision | family/template version, B01/B02/B03/B09, entity/scope, PeriodKey, currency/unit, audit status, completeness/trust, source revision |
| LineItem/Fact | immutable fact_id, observation refs, canonical concept/code, typed measure, dimensions, period/scope, parent/memo, value/presence, grade |
| Provenance | source hash/page/bbox/transform, candidates/decisions, rule runs, review refs |
| ValidationRun/Issue | ruleset version, result/severity, discrepancy, affected fact/observation refs, error origin |
| ReviewCase/ReviewAction | source/candidates, revision, status, reviewer, reason, before/after, idempotency |
| CanonicalSnapshot | pinned revision/fact refs + policy/template/ratio/rule versions + unavailable/conflict sets + hash |
| DerivedFact/Calculation | calculation_id, typed expression, definition version, input fact IDs, result/basis, warnings |
| EvidenceSpan | local text/span, page/bbox, source rev, trust/tier, numeric links, index version |
| AgentRun/AnalysisResult | run/trace refs, selections, snapshot, AnswerSet, verdict, verified output/receipt |

Các trường là logical design; không coi là schema đã frozen. `SourceCell` identity tách khỏi mã in để giữ duplicate code hoặc no-code; Gold/3 tooling đã dùng nguyên tắc tương tự nhưng canonical per-share/null-code chưa được duyệt. Đề xuất canonical mới có typed measure `amount`, `count`, `ratio` và mở rộng `per_share` chỉ qua schema review. Nếu chưa hỗ trợ thì giữ source observation/quarantine, không mất dữ liệu hoặc tự sửa code.

### 10.2 Time, scope, revisions và đơn vị

- `StockPeriod(as_of,fiscal_year)` và `FlowPeriod(start,end,period_type,fiscal_year,quarter?,months?,derivation?)` tagged union. Không hoán đổi stock với flow; ratio được join đúng opening/closing theo định nghĩa. Q1 và YTD cùng ngày có thể alias chỉ khi interval, scope, version, basis và value đều khớp.
- Statement key có entity/family/template/type/scope/period/version; cùng quý nhưng riêng và hợp nhất là hai tập facts. Kỳ so sánh từ báo cáo sau không ghi đè bản gốc. Restatement/version policy explicit; chưa xác minh conflict không tự latest-wins.
- Currency, unit_scale, measure, display raw, basis gross/net và dimensions typed. Không đổi currency bằng tỷ giá đoán. VND full-scale lưu integer; API số lớn dùng string canonical, ratio Decimal fraction; display percent nhân 100 ở formatter. Precision38, ROUND_HALF_UP ở display theo A19/A61, không float cho amount/ratio; so threshold trên giá trị chưa làm tròn.
- Source mark DASH/EMPTY/UNREADABLE/N_A cần lưu riêng với numeric presence. Explicit zero chỉ khi nguồn có dấu hợp lệ và đúng ngữ nghĩa; derived zero có calculation lineage và completeness proof, không giả explicit zero.

### 10.3 Admission và lifecycle

`CanonicalRepository.publish(validated_bundle,expected_revision,ctx)` atomic: chỉ admitted facts; VERIFIED mọi BLOCK applicable đủ và đạt; PARTIAL chỉ phần độc lập không phụ thuộc BLOCK; REJECTED không dùng cho Analytics. Rule thiếu input không được coi PASS. Một statement VERIFIED về pipeline không có nghĩa được kiểm toán; audit evidence riêng. `read_snapshot(selection,ctx)` pin refs bất biến trong cả run; Agent recovery tạo snapshot mới thì ghi switch và tính lại mọi claim phụ thuộc, không trộn snapshot giữa chừng. Stale snapshot trước publish → retry bounded hoặc yêu cầu reload.

PostgreSQL authoritative, NUMERIC/integer và constraints; local blob adapter dev, object store sau. Composite tenant FK; ACL trên every derivative. DB transaction bao gồm facts/provenance/issues/revision pointer/outbox. Index worker at-least-once, handler idempotent, index chỉ nhìn snapshot admitted; retry từ DB checkpoint, không hứa exactly-once qua DB+Redis. Memory store cùng semantics test, restart mất queue phải ghi rõ. Raw source/quarantine giữ theo retention có kiểm, không public path. Xóa có audit và purge all derived artifacts theo quyền và policy.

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

Các contract dưới đây là logical DTO, không phải JSON Schema đã sinh hoặc freeze. Thiết kế mới ở M0, dùng Pydantic v2 immutable, extra=forbid, schema versions. Mỗi version mới phải có validation/serialization snapshot, negative fixture, migration plan khi có dữ liệu. Dùng 14 nhóm cũ làm checklist ngữ nghĩa, không chuyển hash/snapshot hoặc viện dẫn cửa sổ canonical cũ.


---

| Schema | Trường và ràng buộc |
| --- | --- |
| `ExecutionContext` | `tenant_id`, authenticated principal/key ID, permissions, `request_id`, `trace_id`, effective policy IDs, `mode`, `source_tier`, deadline; tenant không lấy từ params do LLM gửi |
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

Integer VND serialize thành chuỗi thập phân để client không mất chính xác trên53bit. Ratio lưu fraction (ví dụ ROA `0.055281350608394...`), display_kind=percent mới nhân100 ở formatter; count có measure kind riêng, percent chỉ là hiển thị ratio. Precision38, ROUND_HALF_UP và localized format theo A19/A61. Float chỉ cho thời gian/toạ độ/ML scores, không chuyển float vào amount/ratio.

**Biên tương thích kế thừa đề xuất R2–R4:** bare JSON integer chỉ nhận trong ±(2^53−1); ngoài khoảng, amount/count phải là chuỗi canonical, lưu integer cục bộ. Metadata integer cũng giữ safe bound cùng ràng buộc riêng. Ratio dùng `kind=ratio`, `representation=fraction`, value string Decimal fixed-point, `scale` (số chữ số thập phân) và `rounding_mode=ROUND_HALF_UP`; `display_kind=percent` chỉ là cách hiển thị, không còn kind/measure_kind `percentage`. Ví dụ0.1250 có scale4 và hiển thị12,50%; DTO không nhân100, làm tròn hoặc quy năm. NonEmpty4096 chỉ cho trường ngắn; PageText1.000.000, ChunkText64.000, CitationText64.000, ExportText10.000.000 ký tự là trần riêng **APPROVED A61**; vượt trần báo lỗi, không cắt dữ liệu. OpenAPI sẽ được sinh từ DTO mới.

---

### 23.1 Checklist 14 nhóm schema từ hồ sơ cũ (không nhập freeze)

Nguồn S3 §13.1; chỉ là danh sách phiên bản đã ghi nhận, chưa kiểm manifest bytes.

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

API amounts/counts serialize decimal strings; exact integer storage VND; ratio Decimal fixed-point fraction, compare unrounded. Source foreign currency or per-share values remain typed source observations until explicit approved contract, never silently converted into VND. Source cell mark `DASH`, `EMPTY`, `UNREADABLE`, `N_A`, `NUMERIC_TEXT` is separate from value presence and eligibility; names illustrative pending freeze. `code` optional at raw layer, canonical ID only if mapping confirmed. Duplicate printed codes keep distinct cell IDs. HPG-style opening Jan1 and Dec31 comparison maintain literal dates and classification basis; join only per-fact bridge approved, otherwise unavailable, not blanket rejection.

### D.2 Coordinates and provenance

Store physical page index0 and display page index1 plus printed label if present. Coordinate space ID must specify unit, orientation, origin, page box, actual raster dimensions and forward/inverse affine transform. Roundtrip test for all four rotations, deskew and nonzero CropBox; polygon clipping must mark clipped/lost coverage. Never reconstruct coordinates from nominal DPI alone. Evidence crop hash includes source revision and transform; review UI displays original and transformed crops separately. Source ref identifies exact bytes; derived fact has all parent refs and formula version.

### D.3 Transactions, revisions, index and delete

1. Job coordinator prepares bundle; revalidate rule/eligibility and expected revision under transaction.
2. Insert immutable observations, facts admitted, issues, statement revision, snapshot and outbox; rejected observations only quarantine, never analytics.
3. Commit atomically or rollback; index processes outbox idempotently, drops stale/tombstoned index refs; retrieval checks canonical revision and ACL after search.
4. Review/new report creates new revisions. Running analyses pin snapshot; never mix values across revisions. Switch only with logged re-evaluation of dependencies.
5. Purge marks tombstone before derivative deletion; subsequent reads/cache hits blocked. Retention by artifact category, backup expiration/restore tests; no physical erasure claim without evidence.

### D.4 Schema approval checklist

Prepare schema catalog of shared contracts, canonical, OCR observation/task/registry, policy, template/rule/ratio/applicability, role/tool, API/event, gateway/prompt/model-registry, evaluation. Review enums (closed default), unknown fields, safe integer ±(2^53−1), Decimal no exponent/float/bool, text lengths, AST limits, unit/time/scope compatibility and compatibility snapshots. Only owner freeze; no manifest generated by tests alone. Before first real write verify schema version and migration strategy; after freeze additive optional fields only in same major, changed enum behavior/semantic meaning breaking. No truncate to fit. Acceptance covers stale review, cross-tenant FKs, precision, duplicate code, no-code, source mark, partial publication, conflict/restatement, index lag and purge.

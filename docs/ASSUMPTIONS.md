# Decision register và giả định cần xác minh

**Phiên bản:** Master Design Package 3.0 / draft 1 · **Ngày:** 27/11/2026 · **Trạng thái:** đặc tả greenfield đề xuất, chưa triển khai.

**Căn cứ:** V3 §§2,22; S4 A01–A90, D-GW/D-SCH/D-DATA; latest user direction. ID S1–S5 và V3 xem `SOURCE_REGISTER.md` (trong docs).

## 1. Quy tắc trạng thái

Repo greenfield: `DIRECTION_CONFIRMED` = định hướng người dùng đã chọn; `INHERITED_DESIGN` = nghĩa nghiệp vụ/bất biến kế thừa từ hồ sơ đã duyệt trước đây, được dùng làm baseline đề xuất nhưng không phải evidence repo mới; `PROPOSED` = thiết kế cần owner review; `OPEN` = thiếu thông tin; `NOT_RUN` = chưa thực thi. `APPROVED` chỉ khi có xác nhận thật trên đúng phiên bản/commit và scope; `PASS` chỉ có test/evidence thực. Không dùng lịch sử cũ để tự cấp approval mới, không hỏi lại định hướng greenfield đã được chọn.

| ID | Quyết định | Trạng thái | Tác động / xác minh |
|---|---|---|---|
| R01 | Repository mới từ đầu, không chuyển code/Git/data cũ; capability-first, benchmark độc lập sau core | DIRECTION_CONFIRMED | M0 ghi nhận, GO0 cũ chỉ lịch sử, M8 proof gate |
| R02 | Thiết kế lại hợp đồng từ nghĩa nghiệp vụ, không nhập frozen schemas cũ | DIRECTION_CONFIRMED về repo; PROPOSED về quy trình freeze mới | M0 schema catalog/compat/owner approval |
| R03 | OCR-on-OCR adaptive: native-first; primary mobile, independent Tesseract; structure/advanced on demand | DIRECTION_CONFIRMED về kiến trúc; PROPOSED engine choice | M2 smoke, M6 dev ablation, M8 independent evaluation |
| R04 | Hai orchestrator, local typed recovery ports; external chỉ intent/compose | PROPOSED; safety boundary inherited | M0 architecture review, M5 end-to-end |
| R05 | CPU-first, GPU optional, lazy worker pool và budget | PROPOSED | M0 hardware inventory, M2/M6 actual profiling |
| R06 | Local VLM optional mặc định tắt, no sole numeric authority | PROPOSED | M6 license, model capability và incremental value |
| R07 | Freeze holdout independent, labels/census/questions/metrics trước đo | DIRECTION_CONFIRMED về independent evaluation; protocol PROPOSED | M8 owner signoff, no tuning holdout |
| R08 | Corporate templates versioned, kiểm nguồn chính thống theo hiệu lực | OPEN | M0/M3 authority and mapping validation; unknown→block |
| R09 | Generic scoring profile chờ corpus-run approval | INHERITED_DESIGN | POLICY_UNAPPROVED; M8 expert + owner review |
| R10 | Nội bộ phi thương mại, không cấp lại quyền cũ cho source mới | INHERITED_DESIGN | từng source/model rights review; commercial review riêng |
| R11 | Backend-first, UI sau core, có thể minimal review workbench | PROPOSED | M7/M9 user testing, no UI bypass |
| R12 | Python/Pydantic/FastAPI/PostgreSQL/pgvector/local BM25/Redis | INHERITED_DESIGN; package versions OPEN | M0 compatibility/lock; production checks M9 |

## 2. Tham số chưa đo — không biến thành mặc định đã duyệt

| Parameter | Giá trị đề xuất/căn cứ | Gate xác minh |
|---|---|---|
| Native triage, quality/confidence calibration | A09/A64: 80 body chars, image fraction <0,2 là heuristic cũ, không bắt buộc tái dùng | M1/M6 dev, false native acceptance |
| OCR DPI, deskew, crop, independent groups | 300–400 DPI ứng viên; lineage verified, pixel caps | M2/M6 exact sign/geometry/resources |
| Worker pool concurrency, memory/VRAM, cache, TTL, batch size | chưa có hardware | M0 inventory, M2/M6 profiling |
| Escalation | 2 initial independent reads, 1–2 purposeful re-reads, 1 structural retry ứng viên | M2/M6 no downgrade; no-progress stop |
| Agent budget | A34 max8 calls/run, 2/tool, 15s interaction, 2 transient retries | M5/M7 measured; batch separate |
| File/URL limits | A38/A64 khởi điểm trong SECURITY_POLICY | M0/M7 load & malicious input |
| AST bounds / number wire | A61 depth32, nodes1024, width100; ±2^53−1 safe JSON int; Decimal38 | M0 review; no truncate |
| Ratio policies | A20/A21/A22–A24: applicability, annualize, bases; giữ nghĩa và variants | M4 oracle/expert review |
| Generic v0 thresholds / coverage | A25–A28 provisional corpus approval | M8; no grade until approved |
| Provider route/terms/quota/cost | Groq/Gemini candidates, paid disabled; no verified account info | M7 only with authorization |
| Provider timeout/retry/circuit | 5s/8s, 2/1 retries, 5 failures/60s/30s proposal | M7 baseline |
| Private retention | A46 operational artifacts 30 days proposed inherited; A89 legal retention OPEN | M0/M9 legal+deployment |
| Holdout sample size / admitted coverage / K19/K20 | targets must lock pre-run; sample adequacy and CI | M8 protocol approval |

## 3. Bất biến và những xung đột đã xử lý

| Source ID | Hành vi v3.0 |
|---|---|
| A06–A10 | Không majority che conflict; độc lập lineage; equation not truth; observed-only bounded repair, uniqueness only if complete search |
| A11–A18 | Typed period/measure, restated versions, missing != PASS, human reading != source truth |
| A19–A30 | Integer/Decimal, explicit variants/zero/missing, applicability, score unapproved, F7 evidence |
| A31–A36 | Value-blind draft, renderer then Verifier, local clarification, bounded steps |
| A37–A39 | Storage/queue baseline, safety limits, atomic replay and revision semantics |
| A40–A42 | Old corpus quota historical only; new build/dev/holdout separation and exact denominator |
| A43–A48 | No unauthorized calls; privacy default; local only raw, EP extension constraints |
| A49–A52 | CF label anomaly, finance cost/net FX, unresolved bridge, debt dimensions; use verified fixture not hard-coded company |
| D-GW-1–8, A53–A60 | No values/history, typed refs, random aliases, no streaming/hedging, explicit terms/retention/fairness, safe fallback |
| D-SCH, A61–A64 | Retain semantic bounds as review inputs, new schema freeze from scratch; no old frozen artifact or old Phase1a runtime status |
| A65–A67 | Native parser/geometry portability/license reviews; no auto selection based on old environment |
| A84/A85/A90 | Source identity/mark independent of code/value; preserve opening dates/basis; scoped census; no auto gold |
| A88/A89 | Scoped internal use not public/commercial license; legal retention unresolved |

Historical GO0 status was NO_GO, not relevant as build gate now. The old 30/10/100/150 data counts and one-reviewer forms are not mandatory M0 gates. Keep their evidence outside this repo. No old data is present or claimed approved here. If old reviewed samples are later proposed for regression, import as separately authorized data, verify hash/rights, never reuse as unseen holdout.

## 4. ADR template

```text
ADR-ID / date / status / owner approval reference
Problem and impacted design/contracts
Source decisions and current evidence
Options considered, selected option and why
Security/financial integrity/compatibility/resource implications
Migration or no migration (new repo)
Tests, metrics and rollback
Open questions, affected files, follow-up owner
```

Decisions changing an invariant, privacy, financial formula, admission, benchmark protocol, schema meaning or public API must be reviewed and recorded before implementation. New minor config values may be proposed and measured on dev, not silently declared approved. Do not modify source or expected oracle to resolve conflict. All docs maintain same revision after accepted ADR.


---

## 22. Rủi ro, ADR cần chốt và kết luận

### 22.1 Risk register

| Risk | Impact | Mitigation / release blocker |
|---|---|---|
| Correlated OCR errors | False consensus | Lineage groups, geometry checks, independent engine and benchmark; silent errors measured |
| Accounting equalities cancel errors | False verified | Multi-constraint + source evidence; mutation tests; no equation-as-truth |
| Wrong column/period/scope/unit | Financial answer wrong despite correct digits | Typed bindings, hard gates, template coverage |
| Heavy OCR stalls system | Slow/OOM | Lazy bundles, worker limits, region routing, profiler and fallback partial |
| Schema drift in rebuild | Incompatible facts or results | Preserve contracts, frozen manifests, ADR/version/migration/snapshot tests |
| No gold early | False confidence, regression blind | Small checked dev fixtures, distinct holdout later, no KPI claims early |
| Holdout leakage | Inflated results | Entity split, freeze before selection/eval, no tune, cohort hash |
| Wrong source/legal use | Rights/privacy risk | Scoped source records, legal review, no distribution, model license SBOM |
| LLM hallucinates or leaks | Wrong output/data loss | Value blind, typed draft, local renderer, gate/Verifier, permit-only |
| Review workload high | Human bottleneck | Prioritize affected facts, quality UI, measure effort; don't auto approve |
| Source template changes | Invalid mapping | Registry/version/effective date, unknown→review, verified fixtures |
| Free API quota instability | Service degraded | Local fallback, account quota budget, no fixed free quotas |
| Unverified financial thresholds | Misleading ratings | POLICY_UNAPPROVED, no score until expert/owner corpus review |

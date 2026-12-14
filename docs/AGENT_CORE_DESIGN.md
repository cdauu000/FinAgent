# Agent Core — planning, tool calling, recovery và evidence

**Phiên bản:** Master Design Package 3.0 / standalone draft · **Ngày:** 27/11/2026 · **Trạng thái:** đặc tả khởi tạo đề xuất, chưa triển khai.

## 13. Evidence Store, Retrieval và RAG

Tách **numeric structured retrieval** (SQL canonical selection, exact fact/calculation) và **text evidence retrieval** (local spans). Không dùng vector similarity để chọn giá trị của chỉ tiêu nếu structured key đã có. Query planner xác định entity/scope/period/template/trust/tier trước rank, nếu nhiều đáp án thì clarification. Local BM25 + embedding + rank fusion, rerank local optional. Chunk theo heading/note/table, giữ source location, numeric links khi verified; cover/toc/signature loại khỏi numeric index; page text có số chưa admission chỉ source viewer/review, không quote số vào financial answer (DATA_MODEL D.8). Search on rejected/raw chỉ khi công cụ review có quyền, không nhập AnswerSet numeric.

Pipeline: parse intent → identify requirements → hard-filter → structured lookup + local search → rank → coverage/conflicts → evidence assembly. `EvidenceSet` giữ ranked refs, source spans cục bộ, coverage map, missing/conflicts; không gửi spans ra external provider. Tin tức/bối cảnh ngành qua approved connectors, date/quality/trust/citations; không làm nguồn thay thế BCTC hoặc thay financial score. URL BCTC chính thức phải qua ingestion, news chỉ context. Khi index trễ sau revision, kiểm snapshot ref và không dùng stale results; tìm lại hoặc caveat.

Đo retrieval Recall@k, Precision@k, citation exact page/region, entity/period/scope match, numeric link correctness, duplicate contamination, retrieval time. Top-k strict5/useful10 là đề xuất chưa calibration; thay khi có dev evidence, không tự mở filter để tăng recall. Embedding model artifact có license/hash, offline. Baseline BM25 + structured query hoạt động cả khi chưa cài embedding.

---

## 14. Agent Core và khả năng tự dùng công cụ

### 14.1 Agentic không đồng nghĩa vòng LLM tự do

Core là một Orchestrator `single`, local typed state machine. LLM ngoài chỉ phân tích ý định và soạn từ descriptors mù giá trị; không nhận tool result raw và không tự thực thi. Agent được tự chọn công cụ bổ sung dựa trên typed feedback (missing/conflicts/requirements) mà không cần người dùng quyết từng OCR call. Điều phối tất định + policy, có thể bổ sung local planner sau khi chứng minh cần, nhưng mọi action vẫn schema/ACL/budget-validated. Đây là cách đạt autonomy trong ràng buộc bảo mật. Không cần LangChain/đa-agent để bắt đầu.

### 14.2 State machine theo lượt hỏi đáp

```mermaid
stateDiagram-v2
    [*] --> ResolveContext
    ResolveContext --> Clarify: entity period scope ambiguous
    ResolveContext --> Plan: resolved
    Plan --> ExecuteTools
    ExecuteTools --> EvaluateEvidence
    EvaluateEvidence --> Recover: recoverable issue and budget
    Recover --> ExecuteTools: new verified snapshot or evidence
    EvaluateEvidence --> Gate: sufficient or no recovery remaining
    Gate --> Compose: supported answer or caveats
    Gate --> Abstain: essential evidence missing
    Compose --> ValidateDraft
    ValidateDraft --> Render: valid
    ValidateDraft --> TemplateFallback: invalid after bounded retry
    TemplateFallback --> ValidateFallback
    ValidateFallback --> Render: closed grammar valid
    ValidateFallback --> SafeFallback: invalid
    Render --> Verify
    Verify --> Output: receipt
    Verify --> SafeFallback: unsafe or irrecoverable
    Clarify --> VerifySafeEnvelope
    Abstain --> VerifySafeEnvelope
    SafeFallback --> VerifySafeEnvelope
    VerifySafeEnvelope --> Output: verified structured result
    VerifySafeEnvelope --> SafeFailure: cannot verify
    SafeFailure --> [*]
    Output --> [*]
```

1. `ExecutionContext` từ auth, pin policy/tier/deadline; validate query, resolve identity tokens và selection. Không default “latest” khi ambiguous; clarification enum, local template một câu gộp.
2. Planner tạo `EvidenceRequirements`: atomic claims, essential/optional inputs, requested basis, allowed source types. IntentPlan external chỉ action/params allowlist; local planner có rule mapping và fallback.
3. ToolRegistry execute với ctx inject, schema, permission, timeout, side effect policy, allowed role. ToolResult chứa typed payload, evidence/calculation IDs, missing/warnings và trace ref; không free SQL/Python/HTTP. Tool failure được phân loại, không nuốt lỗi.
4. Collect facts và calculations từ cùng pinned snapshot. Dependency graph cho ratio/claim; khi thiếu metadata hoặc BCTC kỳ trước, gọi list_periods/search/recovery tools thích hợp nếu có quyền. Khi thiếu essential do file chưa có, không cố OCR lại vô ích.
5. RecoveryController kiểm issue type, eligible source, repeat fingerprint, budget; yêu cầu re-read hoặc review proposal. Không cho Agent tự human approval, tự cấp egress, tự ghi canonical. Snapshot mới qua coordinator validation/admission; pin lại có audit và recompute tất cả affected claims.
6. Gate ra verdict từng requirement. Hết budget không đồng nghĩa đủ evidence; trả CAVEATS/ABSTAIN.
7. Compose typed draft, OutputValidator, local renderer, final Verifier. Chỉ trả output sau receipt, kể cả template/ABSTAIN có cấu trúc. SSE chỉ status/ref.

### 14.3 Tool Registry

Danh mục 16 tools tại mục 23.4. Bổ sung năng lực OCR theo **internal recovery ports**, không tự động mở external intent schema hoặc enum frozen. Đề xuất các công cụ chỉ đăng ký cho local orchestration sau review:

| Tool/port | Input | Output/giới hạn |
|---|---|---|
| inspect_document_regions | document/page refs, purpose | PagePlan/capabilities, không tự tải URL |
| get_source_evidence | fact/observation refs, requested view | Authorized source crop/header/lineage local-only |
| get_ocr_observations | cell refs | Candidates và conflicts local-only, không canonical facts |
| plan_recovery | issue/fact refs, requirement, budget | RecoveryPlan no side-effect |
| execute_recovery | plan ref + expected revision | Job receipt, observation proposals; có quota/quyền và idempotency |
| get_recovery_status | job ref | Typed result/available snapshot refs |
| request_review | existing authorized tool | Queue proposal, không resolve review |

Nếu thay đổi ToolSpec/IntentAction sau freeze mới mà có finite enum, phải ADR/version. External model không thấy các raw tools; nếu user muốn “đọc lại” thì local intent hoặc request action được schema duyệt. `request_review`/export có side effect, yêu cầu user/server authorized flow; read-only intent chỉ ghi nhận yêu cầu, không tự phát quyền.

### 14.4 Budget và hành vi thông minh

Cấu hình khởi điểm đề xuất: max8 tool calls/run, 2 lần/tool, interactive deadline 15s, 2 retry transient trong deadline, 1 compose retry. Giữ là candidate config để đo, không KPI đã đạt. OCR ingest có job deadline riêng; child recovery debit shared parent run budget A.5, không reset caps. Job ngoài deadline tương tác không mutate terminal answer. Budget gồm steps, retries, OCR attempts, provider tokens/cost, wall time và resource leases. Stop nếu không có new evidence, loop plan fingerprint trùng, missing source không thể giải, hard denial, deadline. Trace ghi reasons, không chain-of-thought. Đề xuất eventual background ingestion theo job API có status, không trả giá trị chưa verify. User có quyền hủy job và thấy partial coverage.

### 14.5 Kịch bản chức năng

| Câu hỏi/tình huống | Chuỗi hành động kỳ vọng |
|---|---|
| “ROE hợp nhất Q2/2025?” | Resolve entity/scope/period → get_statement → compute_ratios → evidence → Gate; thiếu parent values thì unavailable |
| “Số tổng tài sản này đúng không?” | Mask số user trước external, local verify_user_claim → source fact/crop → compare typed values → caveat nếu conflict |
| “Tại sao lợi nhuận tăng nhưng CFO âm?” | Compare comparable periods → CF20/NI ratios → search note spans → chỉ kết luận có nguồn; không bịa nguyên nhân |
| B01 lệch tổng | get_validation_report → plan_recovery → re-read affected regions → revalidate → nếu không đủ review/ABSTAIN |
| Chỉ có BCTC riêng nhưng hỏi hợp nhất | SCOPE_MISMATCH; yêu cầu báo cáo đúng scope, không thay bằng riêng |
| Hỏi P/E khi chưa có dữ liệu giá | MISSING_ITEM/OUT_OF_DOMAIN theo policy, không giá đoán |
| Provider hết quota | Local parser/template, số/kỳ/evidence unchanged, degraded flag |
| Người dùng dán nguyên bảng nhạy cảm | Query guard local-only, không outbound |

---

### 23.4 16 công cụ core

| Tool | Input schema cốt lõi (ngoài ctx) | Output schema / quyền |
| --- | --- | --- |
| `list_documents` | entity?,status?,scope?,cursor?,limit | `PageResult[DocumentSummary]`; document:read |
| `get_document_status` | document_id | `DocumentStatus(job,stages,completeness,verification,review_count)`; document:read |
| `list_periods` | entity_id,scope?,statement_type? | `AvailablePeriod[]` có audit/revision/type; statement:read |
| `get_statement` | Selection,statement_type | `StatementView` từ admitted revision+provenance refs; statement:read |
| `get_note_table` | document_id,note_number,table_id?,PeriodKey? | `NoteTableView` local-only, typed facts+locations; statement:read |
| `search_evidence` | query,entity/scope/period filters,document_ids?,top_k bounded | `EvidenceSet` với source spans local-only; evidence:read |
| `get_validation_report` | statement_id hoặc snapshot_id,rule_group? | `ValidationReport` runs/issues/cell trust/completeness; statement:read |
| `compute_ratios` | Selection,ratio_ids?,cash_basis?,receivables_basis?,period_basis? | `RatioBatch(core,variants,reference_metrics)`; analysis:read |
| `compute_trend` | Selection/ratio_id,period_sequence,comparison_mode | `TrendResult`; analysis:read |
| `compute_piotroski` | entity/scope,period,comparison_mode,basis policy ID | `PiotroskiResult`; analysis:read |
| `compare_periods` | first/second Selection,line_ids/ratio_ids?,basis | `PeriodComparison` deltas+lineage, explanation evidence; analysis:read |
| `get_industry_context` | entity?,industry?,as_of?,approved_source_ids? | `IndustryContext` source list/date/trust/citations; context:read; connector egress permission riêng |
| `assess_health` | Selection,pack_ref=generic@1,score_policy_ref | `AssessmentResult`; analysis:read; tự force strict |
| `request_review` | target observation/issue IDs,reason,expected_revision,idempotency_key | `ReviewReceipt`; review:request, **có side effect**; không tự resolve/correct |
| `explain_ratio` | ratio_id,definition_version,variant?,language | `RatioExplanation` approved formula/thresholds/limitations/source refs; registry:read |
| `export_result` | run_id, format=json/md/xlsx, purpose=interactive/official | `ExportArtifactRef`; export:create; official strict + full reverify |

---

## 15. Evidence Gate, AnswerSet và Output Verifier

### 15.1 Gate theo yêu cầu nguyên tử

`EvidenceRequirements` tách yêu cầu thành từng claim và dependency closure, đánh dấu essential/optional, scope/period/entity/basis, allowed evidence kinds, trust/audit requirements. Gate kiểm các điều kiện cứng (permission, source integrity, exact selection, admissibility, unit, applicability) trước coverage. Không dùng scalar confidence bù cho hard fail. Câu hỏi nhiều phần có thể trả từng phần đủ nguồn và nêu phần thiếu; nếu phần thiết yếu của claim không đủ thì abstain claim đó. Aggregate verdict theo policy version, không che phần thiếu bằng văn phong.

| Điều kiện | Strict | Useful |
|---|---|---|
| Sai tenant/entity/scope/period, unit unknown, required fact thiếu hoặc REJECTED | ABSTAIN claim | ABSTAIN claim |
| A/B admitted và đủ essential | ANSWER, hoặc CAVEATS nếu có warning | Như Strict |
| Thiếu optional | CAVEATS phần có bằng chứng | CAVEATS phần có bằng chứng |
| C | Chặn financial claim; chỉ viewer/review có quyền | Như Strict; Useful không mở raw financial output |
| D | Chặn | Chặn |
| NOT_MEANINGFUL | Giá trị có thể hiển thị nếu đủ trust; giải thích, không score | Như Strict |
| Q claim định tính | Typed semantic proof; không đủ thì bỏ hoặc ABSTAIN | Như Strict; assumption có nhãn không thay proof |
| Assessment/official export | Strict | Force Strict |

Kết quả chuẩn: `verdict`, `answer`, `evidence[]`, `calculations[]`, `assumptions[]`, `warnings[]`, `missing[]`, `next_actions[]`, `effective_mode`, `tier`, `snapshot_ref`, `policy_versions`, `trace_ref`, `verifier_receipt`. Các reason codes đề xuất MISSING_ITEM, MISSING_PERIOD, SCOPE_MISMATCH, UNIT_AMBIGUOUS, LOW_OCR_CONFIDENCE, UNVERIFIED_STATEMENT, CONFLICTING_SOURCES, NOT_APPLICABLE_RATIO, STALE_SOURCE, OUT_OF_DOMAIN; reason mới không thêm closed enums ngầm.

### 15.2 Số và lời giải thích đều phải được kiểm

`AnswerSet` cục bộ giữ NumericClaim, SemanticClaim, warnings/status, evidence và multi-period manifest. Composer chỉ nhận value-blind view; Closed Draft Grammar và proof predicates có nguồn chính ở A.4. Không có arbitrary prose. Template cũng tạo draft cùng grammar; local OutputValidator → renderer → final Verifier là bắt buộc cho mọi financial sink.

Nếu draft sai: tối đa một recompose trong **global** budget A.5, sau đó local template cùng pipeline. Renderer/Verifier fail thì block; trả verified local ABSTAIN/status-only nếu còn có thể verify, nếu không chỉ typed error không financial payload. Receipt authoritative theo A.4, không dùng client-computable hash làm quyền xác nhận. Official export re-evaluate Strict, current authorization và verify exact artifact mới.

---

## A. Execution contract chi tiết

`AgentRequest` = question, optional Selection, requested mode, purpose, client idempotency key; tenant/principal/tier/deadline từ server. `IntentPlan` chỉ enum action/typed slots, clarification enum; local planner build DAG từ requirements. `PlanStep` (đề xuất): step_id, tool_id/version, typed args, deps, purpose, expected evidence kind, effect class, budget, idempotency ref; không có free code. `ToolResult` = status, typed data/ref, evidence refs, missing/issue codes, warnings, elapsed, trace. `RecoveryPlan` = requirement refs, issue/region refs, expected source revision, allowed operations, attempts/deadline; recovery không human approve. `AgentResult` = approved AnswerSet-derived output, verdict, selection, snapshot, warnings/assumptions/missing, trace, receipt; không chứa raw private inputs trong public response.

### A.1 Planning và execution loop (pseudocode)

```text
ctx := authorize_and_pin_policy(request)
intent := parse_guarded_intent_or_local(request, ctx)
selection := resolve_explicit_selection(intent, ctx)
if ambiguous: return verified_local_clarification()
requirements := build_requirements(intent, selection)
snapshot := pin_snapshot(selection, ctx)
while budget_allows:
    plan := local_planner.next(requirements, current_evidence, attempts)
    if plan is empty or fingerprint repeated: break
    tool_result := tool_registry.execute(plan, ctx, snapshot)
    collect_typed_results(tool_result)
    if recovery_is_justified: submit_authorized_recovery_and_check_status()
    if new_admitted_snapshot: repin_and_recompute_dependencies()
    if requirements_satisfied or no_recoverable_issue: break
verdict := evidence_gate.evaluate(requirements, evidence, answer_set)
draft := compose_only_approved_claims(verdict)
output := validate_render_verify_or_safe_fallback(draft, ctx)
return output_with_receipt
```

Execution history lưu fingerprint, reason, result refs; không lưu raw chain-of-thought. No progress stop áp dụng cả tool failure và OCR loops; interaction không đợi job lâu quá deadline. Side effects export/review được user/server authorize; agent may request OCR recovery only qua scoped policy/budget, không ghi canonical. ToolRegistry dùng allowlist và schema per role; no dynamic imports, arbitrary SQL, shell hoặc HTTP. External LLM không xem results và không có recovery authority. Local planner dùng deterministic strategy trước; local LLM tùy chọn cần ADR, không phá gate.

### A.2 Claim-level evidence và retrieval

Structured retrieval ưu tiên entity/scope/period + concept; hybrid BM25/vector/rerank cục bộ cho note text. Lọc ACL/revision/tier trước rank và kiểm lại lúc render. Numeric claim không lấy từ chunk, raw snippet hay user number; dùng fact/calculation. Qualitative question về note dùng local typed source assertion (source page/span, authority rõ), theo DATA_MODEL D.8; raw unadmitted numbers chỉ dẫn source viewer/review. Không gửi snippet để tóm tắt ngoài. Relation như "ROE tăng" do kernel so sánh cùng basis, không tự model kết luận từ descriptors. Citation binds exact claim/ref; stale index hoặc snapshot mismatch → missing, recovery có budget.

### A.3 Acceptance scenarios (bắt buộc)

- Câu hỏi thiếu company/period/scope → một clarification local, không tự latest. User đưa số sai → verify_user_claim local, không tin số user.
- Agent thiếu B01 opening → list_periods / retrieve, nếu không có thì unavailable hoặc approved closing variant với caveat; không bịa bình quân.
- OCR discrepancy → typed recovery; chỉ publish candidate có source proof qua validator; unresolved → CAVEATS/ABSTAIN đúng dependency.
- C/D không official financial claims hoặc Kernel trong mọi mode; C chỉ source viewer/review có quyền. Kỳ riêng/hợp nhất không hoán đổi.
- Draft tráo nhãn/scope/sign, bỏ warning, dùng số chữ/Unicode, fake citation → reject; local template cũng phải qua Verifier; tampered receipt → block.
- Provider disabled, quota exhausted, query injection, tool forbidden, stale snapshot, cancellation → safe fallback, trace; no unauthorized effect.

M5 cần vertical slice PDF thật dev hoặc approved fixture → evidence → local Agent → output receipt; test fixture-only và real input báo riêng. M8 so A0/A1 cùng trust policy, đo answerability, recovery, unsupported claims và tài nguyên; không dùng lời giải thích trôi chảy như bằng chứng Agent đúng.

### A.4 Typed Semantic Claims, Closed Draft Grammar và Verification Receipt

Nguồn chính cho output semantics. `SemanticClaim` có id, predicate/type, subject/concept refs, exact selection/period/basis, proof refs, authority (local calculation/source-reported assertion), status và approved phrase IDs. Ví dụ `INCREASED` cần comparable current/prior calculations + deterministic comparison; `PROLONGED_NEGATIVE` cần approved Trend predicate; `SOURCE_REPORTS_CAUSE` cần exact local source span, scope và attribution. Correlation không chứng minh cause; source tự giải thích không thành independently established causality. Unknown/unproven predicate bị loại, kể cả “không có rủi ro”, “đã kiểm toán”, “ổn định” hay kết nối “do đó/bởi vì”. Audit assertions theo DATA_MODEL D.8. NumericClaim chỉ admitted fact/calculation, giữ label/value/unit/period/scope/variant/citations trong một binding bất khả tách.

`AnswerDraft` là cây đóng, versioned, có bounded node/depth limits: sequence/section/list và leaf `phrase_ref`, `claim_ref`, `relation_ref`, `warning_ref`, `entity_ref`, `citation_ref`. Leaf chỉ IDs thuộc run-scoped ReferenceManifest; không `prose`, raw text/HTML/Markdown, free connector, numeric value, name, URL hay arbitrary attributes. Phrase registry local có semantics/slot types; relations chỉ dùng SemanticClaim đã approved, không dùng phrase trung tính để chèn causal assertion. Unknown node/field/ref, duplicated/missing mandatory warnings/status hoặc incompatible ordering → reject. Composer có thể sắp xếp các lựa chọn cho phép, không tạo meaning mới. Metadata dates/codes/pages là typed refs riêng, không financial amounts trá hình.

OutputValidator kiểm tree schema/refs/required coverage và semantic compatibility. Renderer local bind exact allowed display, phrase, relation, warning và server citation. Final Verifier độc lập traversal đối chiếu rendered claim bindings/coverage và artifact bytes với AnswerSet/manifest/profile/policy: value/sign/mark, label/entity/period/scope/unit/basis/variant, semantic predicates/attribution và current ACL. Không chỉ regex tìm số. Payload source snippets không đi qua composer; inert source viewer/review là envelope riêng không gắn financial accuracy receipt.

**Receipt design đề xuất:** final Verifier server là issuer duy nhất. Sau successful verify, lưu append-only receipt trong authoritative server store, trả opaque unpredictable receipt ID. Record bind exact artifact digest, AnswerSet/ReferenceManifest hashes, MultiPeriodSnapshotManifest, calculation/policy/profile versions, tenant/principal/effective tier+mode, verifier version/time và authorization decision ref. Hash do client tính không đủ authority. Consumer lookup record qua authenticated service, kiểm artifact hash/selection/tenant/version/current access và không revoked/tombstoned; missing/forged/cross-tenant/stale-context receipt → deny.

Canonical byte representation (JSON canonicalization/MD bytes/XLSX exact bytes), hash algorithm và wire layout **còn DRAFT**, chọn/test trước sink M5/M7, không freeze ở M0.03. Receipt metadata nằm ngoài hashed payload (envelope/sidecar); không tự hash receipt vào chính artifact. Structured direct financial endpoints cũng là một artifact qua cùng Gate/typed-claims/renderer/Verifier; không trả RatioResult trực tiếp rồi tự gắn hash. HTTP/CLI/UI/download/export/cache-hit đều delivery-check; SSE chỉ progress + authorized result_ref. Source viewer/review receipt chỉ chứng thực access/provenance nếu có, không claim accuracy. Tamper payload, receipt, manifest, role/tier/cancel/delete races là acceptance M5/M7.

### A.5 Local user-claim verification và shared execution budget

M6 cho phép server cấp `ScopedOcrRecovery` trên snapshot và native parent đã ghim. Profile `m6-synthetic-ocr-1.0.0` tính một child vào logical/physical/total debit và giới hạn child tới 8 giây, đồng thời giữ reserve của Agent và lease parent. Observation thiếu context nằm ở OCR checkpoint. Canonical publication tiếp tục do F.6 và M3 quyết định. [Recovery evidence](../artifacts/m6/M6_IMPLEMENTATION_REPORT.md)

M5 dùng profile controlled synthetic `synthetic-1.0.0` và một deadline đơn điệu lấy min của server deadline và 15 giây. Local sink `m5-json-1` dùng UTF-8 canonical JSON, SHA-256 và receipt ngẫu nhiên do Verifier ghi trong SQLite. Budget, artifact bytes, scope và các trường receipt đã kiểm nằm trong hồ sơ bàn giao. [M5 implementation](../artifacts/m5/M5_IMPLEMENTATION_REPORT.md)

`verify_user_claim` là local operation của Agent/ToolRegistry, không external LLM task và không thêm unrestricted tool. Input: user literal giữ trong run-local protected map, typed concept/selection/basis, comparison request và execution context. User value là untrusted **claim-to-check**, không candidate/fact. Local normalizer kiểm numeric profile, lấy authorized admitted snapshot/calculation; compare theo approved exact/precision policy cùng unit/period/scope. Output typed MATCH/MISMATCH/UNAVAILABLE/AMBIGUOUS + trusted evidence/calculation refs, reason/warnings và semantic proof; final financial response qua A.4. Unsupported unit/tolerance/basis → unavailable/clarify, không tự chọn tolerance; không promote user value, không gửi số hoặc context nguồn ra Gateway.

Một run có monotonic deadline và shared budget ledger. `logical_tool_calls` đếm mỗi tool invocation được planner chấp nhận (poll/status/retrieve cũng tính), `physical_attempts` đếm từng actual execution/retry kể cả lỗi; child OCR/Gateway có sub-budget nhưng mọi debit atomically vào parent, không reset khi đổi provider/tool/attempt ID. Fingerprint gồm task/selection/source revision/region/operation/options để nhận diện lặp thực sự. Tool cap8, per-tool2, wall15s và retry2 là proposals, chưa effective profile; trước M5 phải đặt rõ tổng và child caps + reserved local validation/render/verify time. Compose cap tính cả schema retry, recompose và provider fallback, không nhân các cap con.

Stop khi requirements đủ, không tiến bộ/fingerprint lặp, hết budget/deadline, missing source hoặc denied policy. Agent có thể submit authorized recovery job rồi trả verified pending/missing status trong deadline. Run terminal không được late job sửa AnswerSet/result/receipt; job mới hoàn tất chỉ có thể dùng trong run mới được authorize, hoặc continuation **chưa terminal** còn parent budget và repin/recompute theo DATA_MODEL D.7. Recovery không tự approve human review; authorization/fencing theo ARCHITECTURE §11.6 và SECURITY S.4.

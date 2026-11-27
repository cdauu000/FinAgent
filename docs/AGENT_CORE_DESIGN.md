# Agent Core — planning, tool calling, recovery và evidence

**Phiên bản:** Master Design Package 3.0 / draft 1 · **Ngày:** 27/11/2026 · **Trạng thái:** đặc tả greenfield đề xuất, chưa triển khai.

**Căn cứ:** V3 §§13–15,23.4; S3 §§8–9; S4 A31–A36,A53,A60. ID S1–S5 và V3 xem `SOURCE_REGISTER.md` (trong docs).

## 13. Evidence Store, Retrieval và RAG

Tách **numeric structured retrieval** (SQL canonical selection, exact fact/calculation) và **text evidence retrieval** (local spans). Không dùng vector similarity để chọn giá trị của chỉ tiêu nếu structured key đã có. Query planner xác định entity/scope/period/template/trust/tier trước rank, nếu nhiều đáp án thì clarification. Local BM25 + embedding + rank fusion, rerank local optional. Chunk theo heading/note/table, giữ source location, numeric links khi verified; cover/toc/signature loại khỏi numeric index; page text có số chưa admission vẫn là source_quote, không tự là fact. Search on rejected/raw chỉ khi công cụ review có quyền, không nhập AnswerSet numeric.

Pipeline: parse intent → identify requirements → hard-filter → structured lookup + local search → rank → coverage/conflicts → evidence assembly. `EvidenceSet` giữ ranked refs, source spans cục bộ, coverage map, missing/conflicts; không gửi spans ra external provider. Tin tức/bối cảnh ngành qua approved connectors, date/quality/trust/citations; không làm nguồn thay thế BCTC hoặc thay financial score. URL BCTC chính thức phải qua ingestion, news chỉ context. Khi index trễ sau revision, kiểm snapshot ref và không dùng stale results; tìm lại hoặc caveat.

Đo retrieval Recall@k, Precision@k, citation exact page/region, entity/period/scope match, numeric link correctness, duplicate contamination, retrieval time. Top-k strict5/useful10 là đề xuất cũ chưa calibration; thay khi có dev evidence, không tự mở filter để tăng recall. Embedding model artifact có license/hash, offline. Baseline BM25 + structured query hoạt động cả khi chưa cài embedding.

---

## 14. Agent Core và khả năng tự dùng công cụ

### 14.1 Agentic không đồng nghĩa vòng LLM tự do

Core là một Orchestrator `single`, local typed state machine. LLM ngoài chỉ phân tích ý định và soạn từ descriptors mù giá trị; không nhận tool result raw và không tự thực thi. Agent được tự chọn công cụ bổ sung dựa trên typed feedback (missing/conflicts/requirements) mà không cần người dùng quyết từng OCR call. Điều phối tất định + policy, có thể bổ sung local planner sau khi chứng minh cần, nhưng mọi action vẫn schema/ACL/budget-validated. Đây là cách đạt autonomy trong ràng buộc bảo mật cũ. Không cần LangChain/đa-agent để bắt đầu.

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
    TemplateFallback --> Render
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

Giữ 16 tools trong S3 §8 (phụ lục 23.4). Bổ sung năng lực OCR theo **internal recovery ports**, không tự động mở external intent schema hoặc enum frozen. Đề xuất các công cụ chỉ đăng ký cho local orchestration sau review:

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

Gợi ý cũ A34: max8 tool calls/run, 2 lần/tool, interactive deadline 15s, 2 retry transient trong deadline, 1 compose retry. Giữ là candidate config để đo, không KPI đã đạt. OCR job budget tách vì ingest có thể lâu hơn. Budget gồm steps, retries, OCR attempts, provider tokens/cost, wall time và resource leases. Stop nếu không có new evidence, loop plan fingerprint trùng, missing source không thể giải, hard denial, deadline. Trace ghi reasons, không chain-of-thought. Đề xuất eventual background ingestion theo job API có status, không trả giá trị chưa verify. User có quyền hủy job và thấy partial coverage.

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

### 23.4 16 công cụ core (S3 §8)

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
| C | Chặn raw | Có thể hiện raw với nhãn chưa xác minh, không dùng ratio/score |
| D | Chặn | Chặn |
| NOT_MEANINGFUL | Giá trị có thể hiển thị nếu đủ trust; giải thích, không score | Như Strict |
| Q claim định tính | Direct evidence; không đủ thì bỏ hoặc ABSTAIN | Giả định ghi rõ, không biến suy luận thành sự kiện; core vẫn kiểm mọi assertion |
| Assessment/official export | Strict | Force Strict |

Kết quả chuẩn: `verdict`, `answer`, `evidence[]`, `calculations[]`, `assumptions[]`, `warnings[]`, `missing[]`, `next_actions[]`, `effective_mode`, `tier`, `snapshot_ref`, `policy_versions`, `trace_ref`, `verifier_receipt`. Các reason codes kế thừa MISSING_ITEM, MISSING_PERIOD, SCOPE_MISMATCH, UNIT_AMBIGUOUS, LOW_OCR_CONFIDENCE, UNVERIFIED_STATEMENT, CONFLICTING_SOURCES, NOT_APPLICABLE_RATIO, STALE_SOURCE, OUT_OF_DOMAIN; reason mới không thêm closed enums ngầm.

### 15.2 Số và lời giải thích đều phải được kiểm

`AnswerSet` cục bộ gồm typed numeric claims (fact/calculation refs, value, measure/unit, label, period, scope, entity, basis, allowed displays), status/caveats/warnings, qualitative claim descriptors và evidence table. Composer chỉ nhận value-blind view. `AnswerDraft` gồm prose/claim_ref/warning_ref/entity_ref; prose cấm số/tên và assertion ngoài approved descriptors, giới hạn từ vựng, local template nếu không chắc. OutputValidator kiểm schema, unknown/required references, warning/status coverage, prose guard; local renderer bind claim atomically (không tách số thành chuỗi để gán nhầm nhãn); chèn warnings nguyên văn. Final Verifier kiểm cả content binding và scope/period/unit/currency/sign/variant, tên, metadata dates/pages/codes, citations, policy, ACL, unsupported statements. Cần tests số Unicode/viết bằng chữ, percent, âm trong ngoặc, tỷ/triệu, nhãn ROA/ROE đổi chỗ. Regex đơn thuần không đủ chứng minh mọi mệnh đề.

Nếu draft sai: tối đa một lần recompose với mã lỗi an toàn, rồi template; template đi cùng pipeline. Renderer sai: block, không gửi giá trị lỗi cho provider. Cuối cùng trả ABSTAIN tối thiểu có kiểm chứng, không phát bytes sai. Receipt bind output hash, AnswerSet hash, snapshot/policy/mode, verifier version; export official re-evaluate Strict rồi verify lại, không reuse receipt cho nội dung đã sửa. CLI/UI/HTTP/export/SSE đều không bypass.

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

Structured retrieval ưu tiên entity/scope/period + concept; hybrid BM25/vector/rerank cục bộ cho note text. Lọc ACL/revision/tier trước rank và kiểm lại lúc render. Numeric claim không lấy từ chunk, raw snippet hay user number; dùng fact/calculation. Qualitative question về note trả extractive quote (source page/span), không gửi snippet để tóm tắt ngoài. Relation như "ROE tăng" do kernel so sánh cùng basis, không tự model kết luận từ descriptors. Citation binds exact claim/ref; stale index hoặc snapshot mismatch → missing, recovery có budget.

### A.3 Acceptance scenarios (bắt buộc)

- Câu hỏi thiếu company/period/scope → một clarification local, không tự latest. User đưa số sai → verify_user_claim local, không tin số user.
- Agent thiếu B01 opening → list_periods / retrieve, nếu không có thì unavailable hoặc approved closing variant với caveat; không bịa bình quân.
- OCR discrepancy → typed recovery; chỉ publish candidate có source proof qua validator; unresolved → CAVEATS/ABSTAIN đúng dependency.
- D/raw bị chặn mọi mode; C chỉ raw hữu ích có nhãn, không ratio/grade. Kỳ riêng/hợp nhất không hoán đổi.
- Draft tráo nhãn/scope/sign, bỏ warning, dùng số chữ/Unicode, fake citation → reject; local template cũng phải qua Verifier; tampered receipt → block.
- Provider disabled, quota exhausted, query injection, tool forbidden, stale snapshot, cancellation → safe fallback, trace; no unauthorized effect.

M5 cần vertical slice PDF thật dev hoặc approved fixture → evidence → local Agent → output receipt; test fixture-only và real input báo riêng. M8 so A0/A1 cùng trust policy, đo answerability, recovery, unsupported claims và tài nguyên; không dùng lời giải thích trôi chảy như bằng chứng Agent đúng.

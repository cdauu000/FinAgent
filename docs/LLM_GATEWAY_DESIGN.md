# LLM Gateway — external intent và value-blind composer

**Phiên bản:** Master Design Package 3.0 / standalone draft · **Ngày:** 27/11/2026 · **Trạng thái:** đặc tả khởi tạo đề xuất, chưa triển khai.

## 16. LLM Gateway: mô hình ngôn ngữ không phải nguồn số

### 16.1 Hai task duy nhất khi runtime

| Task | Payload được phép | Không được gửi |
|---|---|---|
| intent_parse | Typed intent skeleton được local parser chứng nhận (G.5), run-random entity/number tokens, typed period/scope selection | Raw tài liệu, ảnh, số user gõ, tên, answers/history/tool results |
| answer_compose | Claim ID/concept/status/band đã tính cục bộ, qualitative relation, warning codes, period/scope codes và schema | Financial values, tables, snippets, provenance, identity map, AnswerSet raw |

Không triển khai `with_values`, không streaming, không hedging. Query guard chỉ dựng typed projection theo G.5; số/tên giữ local map, pasted report/injection/mơ hồ không chứng minh safe projection → local-only, không gửi residual query sau masking. Năm/quý chỉ giữ khi typed rõ; verify_user_claim refer placeholder, compare tại local. Token ngẫu nhiên theo run, không stable cross-run mặc định; collision checks theo contract. History mặc định rỗng. Local inference qua `LocalModelPort`, không qua external Gateway; OCR worker không giữ provider secrets.

### 16.2 Provider, privacy và route

Groq/Gemini là ứng viên ưu tiên; OpenAI/DeepSeek paid fallback mặc định false; mock phục vụ CI. Route intent Groq→Gemini và compose Gemini→Groq là cấu hình đề xuất, chọn sau probe và account terms/quota thật. Tắt toàn bộ provider vẫn local parser/template hoạt động. Registry gồm model id/version, task/schema strategy, endpoint/region, terms evidence + checked_at, training_use, retention, account_scope, quota source, price source, status. Không gán quota/terms khi thiếu bằng chứng hiện hành.

| Data tier | External intent/compose |
|---|---|
| public | Chỉ sanitized/value-blind, policy và provider eligibility; public document cũng không gửi raw |
| private | Mặc định local, chỉ opt-in và training_use=none_verified + verified retention <= tenant bound, terms còn hiệu lực; missing/unknown→local |
| strict_private | Cấm external, không override |
| mixed | Kế thừa tier nghiêm nhất xuống mọi derivative |

Public classification cần evidence/admin, ticker không đủ. `EgressPermit` one-use bind payload hash/task/provider/model/tenant/tier/deadline/token budget; retry cấp permit mới, denial→local, không route vòng để lách. Connector/webhook cũng phải có permission riêng. Không teacher/dev runtime import; không remote telemetry raw.

### 16.3 Quota, retry, fallback

Quota account_scope tổ chức/dự án theo evidence, không nhân quota bằng nhiều key. Atomic reserve/reconcile RPM/TPM/RPD và các chiều provider đã xác minh; Redis khi multi-worker; fair queue weights/burst theo tenant, account quota và deadline. Budget tháng/job/user/tenant hard cap; unknown price không free; paid disabled thì zero paid calls. Secret env/secret manager, runtime/dev keys tách và không dùng dev job ăn quota runtime. Không tự chạy probe khi chưa được cấp quyền/key.

Transient timeout/5xx/network: backoff+jitter bounded; 429 dùng reset hint, route đủ quota hoặc local; auth error không retry, circuit theo key; policy/budget denial local; schema invalid retry một lần hoặc fallback; model unavailable disable registry entry; uncertain upstream acceptance không blind resend (không hứa exactly-once billing). Circuit breaker tham số §11.1 (5 lỗi/60s/30s) và timeout 5s intent/8s compose chỉ đề xuất, cần đo. Cache tenant/tier/task/policy/model/schema/prompt hashes; composer no cross-run reuse trước safe remapping; cache hit recheck rights/terms/refs. Log hashes/usage/latency/reason, không raw prompt/tool output.

### 16.4 Kiểm thử Gateway

Contract suite chung mock và adapters; schema strategy ladder native JSON schema→tool-call schema→JSON validated→ineligible. Probe synthetic only; token exact-copy, schema, intent accuracy, cost/latency, fallback và rejection. K19=invalid drafts / responses validated theo model (first/all attempts), K20=external-routed requests cuối dùng template / external-routed requests; tách forced-local và renderer faults, không đặt threshold trước baseline. Canary số user, raw document, names, cross-run tokens, private denied, no streaming, no hedging, quota concurrency, stale terms, cache revalidation, no provider direct import. Account/live test NOT_RUN tới khi đủ quyền.

---

## G. Kiến trúc và luồng thực thi chi tiết

Chuẩn an toàn: value-blind mọi tầng, typed draft, mask user values, clarification enum, run-random tokens, không streaming/hedging, training-use/retention tách, fair quota và tách dev/runtime. History mặc định rỗng. Chỉ hai tác vụ runtime, mọi local inference qua LocalModelPort. Gateway không import canonical/AnswerSet, Gate, Verifier, tools hoặc local model implementations.


---

## 3. Thành phần

| Thành phần | Trách nhiệm | Phụ thuộc |
| --- | --- | --- |
| `GatewayFacade` | Hai phương thức `parse_intent`, `compose_answer`; điều phối toàn bộ chuỗi bước | Tất cả bên dưới |
| `TaskPolicy` | Phân loại tác vụ, quyết định chuỗi thử theo tầng, chế độ, cờ | `policy.PolicyResolver`, `FeaturePolicy` |
| `PayloadBuilder` | Dựng payload có kiểu từ whitelist; từ chối trường ngoài whitelist | Schemas `gateway/1` |
| `AnonymizerPort`, `QueryGuardPort` | Ẩn danh, che số, phát hiện văn bản dán vào câu hỏi (cục bộ) | Chạy trước Gateway; không import adapters |
| `PromptRegistry` | Lưu prompt có phiên bản theo tác vụ và ngôn ngữ | Tệp khai báo có hash |
| `ModelRegistry` | Danh sách model và năng lực đã xác minh (`ModelCapability`) | Qualification evidence M7.01, tệp có `checked_at` |
| `Router` | Lọc rồi xếp hạng ứng viên (G.3) | Registry, Quota, Breaker, Budget |
| `QuotaStore` | Logical account scope + applicable shared/model dimensions theo G.5; key chỉ identity/circuit | Bộ nhớ hoặc Redis |
| `BudgetLedger` | Ngân sách tháng, job, người dùng, tenant; bảng giá có nguồn và ngày | Postgres hoặc bộ nhớ |
| `CircuitBreaker` | Trạng thái đóng, mở, nửa mở theo provider/model/key-ID (không quota scope) | Bộ nhớ hoặc Redis |
| `EgressGuardPort` | Cấp `EgressPermit` một lần | `security` |
| `ProviderAdapter` (×4 + mock) | Chuyển yêu cầu chuẩn sang định dạng provider và ngược lại | HTTP client |
| `OutputValidator` | Kiểm schema, trường lạ, quy tắc đầu ra (AGENT_CORE_DESIGN A.4) | Schemas |
| `GatewayCache` | Cache theo khóa an toàn (G.2/G.3) | Bộ nhớ hoặc Redis |
| `LocalIntentParserPort`, `TemplateComposerPort` | Đường dự phòng trên safe typed view | Shared port contracts; bootstrap inject, không import agent implementation |
| `GatewayTrace` | Metadata an toàn cho trace và metric | `observability` |

---

## G.1 DTO và schema (đề xuất, chưa freeze)

| Contract | Trường tối thiểu |
|---|---|
| GatewayRequest | task, typed payload, context ref, policy/prompt/schema versions, deadline |
| IntentPayload | locally constructed typed intent skeleton, run-scoped entity/number tokens, typed period/scope selection, allowed action descriptors; history empty |
| IntentPlan | actions enum + typed parameters, clarification enum, no free code; server validates IDs/permissions |
| ComposeView | value-free manifest: claim IDs/concepts/status/qualitative relation/approved bands/warning codes/typed period/scope, allowed refs |
| AnswerDraft | Closed Draft Grammar, nguồn chính AGENT_CORE_DESIGN A.4; không free prose |
| ProviderRequest | model/task/prompt/schema whitelist, temperature/token cap, timeout, one-use permit hash |
| ProviderResult | validated typed result, usage/latency, model/schema/prompt versions, cost/source, normalized error |
| GatewayOutcome | source=provider/local, typed result, degraded, fallback_reason, versions, trace ref |
| ModelCapability | task/strategy, model version, checked_at, endpoint/region, plan, account_scope, verified training_use/retention, price/quota evidence |
| EgressPermit | payload hash, task, provider/model, tenant/tier, deadline, token budget, single-use nonce |

All outputs extra=forbid, schema versioned, no raw provider response exported. Local caller owns fallback AnswerSet and invokes template with actual local data; Gateway only coordinates injected fallback ports on safe views. Intent output may request export but actual effect must be explicit authorized server call. Query guard dựng payload từ typed whitelist đã chứng minh; không gửi residual free text sau masking. Unknown/mixed pasted data → local-only. Mask all financial values including written numbers if not proven safe; retain typed year/quarter only when clearly metadata. Token rules đề xuất: ent_/num_ + Crockford32 8 chars, collision against original and allocated suffix, max32 tries then local-only; never use as access ID.

### G.2 Call sequence

Resolve policy/tier → guard/mask → typed whitelist → cache rights check → model capability filter → quota/budget atomic reservation → EgressPermit → adapter call → local structured validation → reconcile usage/journal → outcome. Egress denied goes local, not alternate path. Cache hit never bypass ACL/terms; no cross-run composer draft reuse without verified remapping. Upstream accepted-but-unknown after crash: do not blindly resend; local fallback with typed uncertain outcome and audit. No promise exactly-once billing.


---

### 5.2 Ma trận lỗi và hành vi

| Loại lỗi (đã chuẩn hóa) | Hành vi |
| --- | --- |
| `TIMEOUT`, `UPSTREAM_5XX`, lỗi mạng | Thử lại cùng provider tối đa 2 lần với backoff mũ cộng jitter, trong deadline; hết thì ứng viên kế tiếp (xin permit mới) |
| `RATE_LIMITED` (429) | Không dồn dập thử lại; đánh dấu bucket cạn đến thời điểm reset (dùng thông tin provider trả về làm gợi ý, không tin tuyệt đối); ứng viên kế tiếp |
| `AUTH_FAILED` (401/403) | Không thử lại; mở circuit cho khóa đó; cảnh báo quản trị; ứng viên kế tiếp |
| `POLICY_DENIED` (permit, ngân sách, cờ) | Không thử lại; không đi đường trả phí; chuyển đường cục bộ |
| `SCHEMA_INVALID`, đầu ra không parse được | Thử lại một lần cùng model chỉ với mã lỗi schema (không chứa nội dung); sau đó ứng viên kế tiếp |
| `CONTENT_BLOCKED` hoặc model từ chối | Ứng viên kế tiếp; hết thì cục bộ |
| `MODEL_UNAVAILABLE` (bị gỡ, không tồn tại) | Đánh dấu `deprecated` trong registry (cục bộ), cảnh báo; ứng viên kế tiếp |
| `CONTEXT_TOO_LARGE` | Coi là lỗi lập trình (payload nhỏ theo thiết kế); cảnh báo và đường cục bộ |
| `BUDGET_EXCEEDED` | Không gọi; đường cục bộ |
| Verifier từ chối bản soạn | Một lần soạn lại với mã lỗi (AGENT_CORE_DESIGN A.4–A.5); sau đó template cục bộ |

---

### 8.2 Thang đầu ra có cấu trúc (M7.01)

Registry ghi `structured_strategy` đã thăm dò cho từng model, theo thứ tự ưu tiên:

1. **Schema gốc của provider** (ràng buộc đầu ra theo JSON schema).
2. **Gọi hàm/công cụ làm khung schema** (khi chỉ hỗ trợ tool-call có schema).
3. **Chế độ JSON + kiểm schema cục bộ** (OutputValidator là chốt cuối).
4. Không đạt bậc nào: model **không được chọn** cho tác vụ.

Ý nghĩa prompt không đổi giữa các bậc; chỉ cách ràng buộc đầu ra đổi. Kiểm schema cục bộ luôn chạy, kể cả bậc 1.

---

### 8.4 Khóa

- Khóa chỉ từ biến môi trường hoặc secret provider; có `.env.example` với giá trị giả; không ghi log; che trong mọi lỗi.
- Nhiều key chỉ hỗ trợ rotation/revocation, không mặc định quota pool riêng. Account scope và mọi shared/model dimensions cần evidence hiện hành trước M7; core không suy scope từ key string. Breaker theo key không sở hữu quota.
- Khóa runtime và khóa phát triển tách riêng. Vì hạn mức theo tổ chức hoặc dự án, **tách khóa chưa đủ để tách hạn mức**: công cụ phát triển cần tổ chức hoặc dự án riêng, hoặc trần mềm nội bộ để không làm cạn hạn mức của runtime (G.5).
- Core không hỗ trợ khóa riêng theo tenant; nếu sau này cần, đó là mở rộng qua EP9.

---

## 10. Hạn mức, ngân sách và chi phí

### 10.1 `QuotaStore`

- Port có hai triển khai: **bộ nhớ** (một tiến trình, dev và test) và **Redis** (nhiều worker, bắt buộc khi chạy nhiều tiến trình; G.5). Giữ chỗ phải **nguyên tử**.
- Chiều đo: RPM, TPM, RPD (và TPD, số lời gọi đồng thời) theo (provider, `account_scope`, model). Một số tổ chức còn bị giới hạn riêng token vào và token ra theo phút; registry phải mô tả được các chiều này.
- Mỗi limit/dimension ghi evidence, observed_at/effective expiry và adapter semantics. Console/probe/header hint phải được xác minh theo provider/account khi M7 được giao; unknown/stale scope hoặc limit → local. Các ví dụ provider cũ không được coi là quota hiện hành.
- **Giữ chỗ trước, đối soát sau** theo usage thực tế. Không dựa vào việc token đã cache có thể không bị tính để giữ chỗ ít hơn.
- Đồng hồ giả (mock clock) cho mọi test.

### 10.2 `BudgetLedger`

- Phạm vi: tháng, job, người dùng, tenant; trần cứng. Cảnh báo ở 80%.
- **Bảng giá** `PriceEntry`: provider, model, đơn giá theo đơn vị, `source`, `effective_date`, `free_tier_verified`. Chỉ coi chi phí bằng 0 khi `free_tier_verified=true` kèm ngày; **giá không biết không là miễn phí**: nếu không có verified upper-bound cost để reserve thì adapter ineligible/local theo G.5; chỉ approved paid path có bound mới qua budget gate.
- Giữ ngân sách trước lời gọi, đối soát sau; vượt trần thì `BUDGET_EXCEEDED` và đường cục bộ.
- Mọi lời gọi trả phí ghi trace (provider, model, token, chi phí, lý do chuyển).

### 10.3 Ước lượng token

Dùng bộ đếm xấp xỉ cục bộ. Payload nhỏ theo thiết kế nên sai số ít quan trọng; mỗi tác vụ có trần token ra riêng. Đối soát theo usage thực tế là nguồn sự thật cho ngân sách.

---

## 11. Chịu lỗi và suy giảm

### 11.1 Circuit breaker

Trạng thái đóng, mở, nửa mở, theo (provider, model, khóa). Đề xuất khởi điểm (chọn/đo ở M7.01): mở khi 5 lỗi liên tiếp hoặc quá 50% lỗi trong 60 giây; giữ mở 30 giây; nửa mở chỉ cho **một** lời gọi thăm dò **tổng hợp, không chứa dữ liệu tài chính** hay dữ liệu người dùng. Lỗi xác thực mở circuit đến khi quản trị xử lý.

### 11.2 Thang suy giảm

| Mức | Trạng thái | Biểu hiện |
| --- | --- | --- |
| L0 | Chuỗi chính miễn phí hoạt động | Bình thường |
| L1 | Dùng ứng viên miễn phí kế tiếp | `degraded=false`, ghi vào trace |
| L2 | Dùng trả phí (nếu bật và trong ngân sách) | Ghi chi phí; cảnh báo quản trị |
| L3 | Cục bộ: nhận diện ý định cục bộ và template | `degraded=true`; kết quả vẫn qua Gate và Verifier |
| L4 | Chỉ có khuôn mẫu có cấu trúc tối thiểu (khi template cũng thất bại) | ABSTAIN có cấu trúc, không số sai |

Người dùng thấy `degraded` trong `ResultEnvelope`. Hết mọi provider không làm dừng lõi số, chỉ giảm khả năng hiểu câu hỏi tự do và độ trôi chảy.

### 11.3 Phân bổ thời gian (đề xuất, hiệu chỉnh ở M7.01)

Mục tiêu đề xuất hỏi đáp p95 dưới 15 giây (chưa đo). Đề xuất: `intent_parse` tối đa 5 giây, `answer_compose` tối đa 8 giây; timeout từng lời gọi là phần còn lại của deadline, không lớn hơn mức trần của tác vụ. Phần còn lại dành cho công cụ cục bộ và Verifier. Đây là con số khởi điểm chưa đo.

---

## G.3 Routing, policy và cấu hình

| Key | Proposed default / constraint |
|---|---|
| gateway.enabled | false ở offline M0–M6; bật theo capability/terms review M7 |
| gateway.paid_fallback | false |
| gateway.payload_detail | value_blind only |
| gateway.anon_token_scope | run |
| gateway.history | empty |
| gateway.stream / hedging | false, không override |
| timeouts.intent_ms / compose_ms | 5000 / 8000 ứng viên chưa đo, parent deadline thắng |
| retry.transient_max / schema_max / compose_retry | 2 / 1 / 1 ứng viên bounded |
| circuit thresholds | 5 errors hoặc >50%/60s; open 30s, đề xuất chưa đo |
| budget / tenant share / retention bound | required when applicable, không mặc định cấp tiền/quota/quyền |

Groq/Gemini ứng viên, OpenAI/DeepSeek trả phí tắt, Mock offline. Model/terms/quota/price hiện hành chưa xác minh trong package; không pin tên model hoặc số quota chưa xác minh. `private` chỉ opt-in, training_use=none_verified và retention verified <= tenant bound; unknown fail-closed. `strict_private` cấm. Public cũng không raw docs/values. Không gọi network probe khi chưa quyền/key; account quotas shared theo provider scope đã xác minh, không xoay keys để lách hạn mức. Provider-specific adapter riêng và cùng contract tests. Provider error message không đưa vào prompt. Template fallback qua OutputValidator/renderer/Verifier như đường model.

### G.4 Acceptance

Offline mock parity: all error classes, malformed output, retry count, deadline, atomic reservations, usage uncertainty, stale terms/cache, tenant fairness, key revoke, disabled paid fallback, no streaming/hedging, no raw egress canaries, no direct provider imports, no history/tool results. Live: synthetic probes only after explicit authorization; record model/task/account-scope/version/terms/date/quota and exact token-copy rate, latency, cost, rejection. K19/K20 definitions ở đầu tài liệu; threshold chưa duyệt, không báo đạt. Nếu không có key thì live NOT_RUN, local core vẫn hoạt động. Gate/Verifier thuộc AGENT_CORE_DESIGN, security thuộc SECURITY_POLICY.

### G.5 Account quota, reservations và value-blind boundary

Nguồn chính của quota contract. `QuotaScope` định danh logical account/org/project và evidence quyền hạn thực tế, cùng các applicable dimensions dùng chung (account tổng, family/model group, riêng model, request/input/output tokens/day/concurrency nếu provider áp). Atomic reservation kiểm **tất cả** shared ancestors + leaf + tenant/user/job budget trong một authority; không chỉ (account,model) nếu quota còn shared across models. Nhiều keys cùng scope dùng cùng pool. Unknown scope/terms/price/dimension → adapter ineligible/local; không tự tách scope để tăng quota. Memory authority chỉ single-process dev; multi-process cần shared transactional authority theo §10.1.

Reservation ID bind account/dimensions, tenant/run/task/physical-attempt, max input/output/cost, permit nonce/payload hash và deadline. Trạng thái đề xuất reserved→dispatched→reconciled; reserved chưa dispatch có proof thì release, dispatched timeout/crash/unknown acceptance → usage_uncertain và conservative hold, không release capacity chỉ vì local timeout/lease expiry/cancel. Reconcile idempotent bằng attempt/provider request IDs và authoritative usage/reset evidence; request/token/cost dimensions có expiry/reset riêng. Quota window reset không tự xóa unknown financial charge ledger. Underestimate không được vượt cap im lặng; adapter/token cap bảo đảm upper bound trước call. Retry/fallback cần permit+reservation mới và debit parent budget AGENT A.5, không tái dùng one-use permit. Không hứa exactly-once billing hoặc automatically retry ambiguous dispatch.

Value-blind `IntentPayload` chỉ gồm action vocabulary được local parser chứng nhận, typed period/scope, run-random entity/number placeholders và approved clarification choices. Không còn trường free user question gửi ngoài; nếu local parser không chứng minh được projection thì xử lý local/clarify. Numeric user claims xử lý AGENT A.5; tên, financial values viết số/chữ/Unicode, pasted tables/prose không đi qua bằng “mask có vẻ đủ”. ComposeView chỉ approved descriptors/refs, không values, raw snippets, tool outputs/history. Qualitative descriptor vẫn có thể tiết lộ thông tin: value-blind không có nghĩa anonymous; privacy eligibility/opt-in/terms/current auth ở SECURITY vẫn bắt buộc. strict_private local-only, private không đủ điều kiện thì local.

Output grammar do AGENT A.4 sở hữu; Gateway không định nghĩa prose dialect thứ hai. OutputValidator là pure offline component dùng từ M5, không import SDK/network hoặc đợi M7 provider. Provider/local template cùng validation/render/Verifier pipeline. Provider disabled là cấu hình mặc định M0–M6; live qualification/terms/license/account checks và các canary/concurrency/uncertain-dispatch tests ở M7. Không có provider live test trong M0.01.

M7 controlled synthetic có một compose mock in-process. DTO outbound chỉ có version, purpose, intent enum và thứ tự ref kinds. Mock reply chỉ trả status và thứ tự slot. Agent giữ mapping nội bộ, kiểm reply rồi dùng chung A.4. Grant hiện hành `gateway-mock:compose` và tier public synthetic là điều kiện dispatch. Quota SQLite dùng chung account 12 lượt và mỗi principal 4 lượt mỗi cửa sổ monotonic 60 giây. Số liệu này dành cho harness local. Live provider DISABLED, qualification NOT_RUN. [Báo cáo M7](../artifacts/m7/M7_IMPLEMENTATION_REPORT.md)

Development local đã kiểm thử `LocalModelPort` riêng cho planning trên fixture public synthetic. Qwen2.5 0.5B chạy CPU trong AppContainer và chỉ nhận câu hỏi cùng danh mục hành động. Agent kiểm grant, giới hạn, mục tiêu được nhắc và reply trước khi gọi Tool Registry. Claim, phép tính và receipt giữ luồng Kernel, Evidence Gate và Final Verifier. [Lượt local LLM](../artifacts/m7/runs/20261205T041026Z-667206539cfe4aafb7aa36eaff2bb2b6/LOCAL_INTENT_EXECUTION.json)

# ADR-0002 — Đề xuất các execution contracts sau design resolution

- Date: 2026-11-27.
- Status: **PROPOSED**; không wire/schema/parameter freeze.
- Decider: Chủ dự án tại gate của consumer; financial/security reviewers cho phần tương ứng.
- Evidence: [Master Review](../../artifacts/architecture-review/FINAGENT_MASTER_ARCHITECTURE_REVIEW_2026-11-27.md), [Refinement](../../artifacts/document-analysis/ARCHITECTURE_REFINEMENT_REPORT.md), owner request resolve M0.01. [ADR-0001](0001-confirmed-direction.md) đã xác nhận direction/safety constraints, không các lựa chọn dưới đây.

## Context và proposal

Cần contracts đủ rõ để M1/M2 triển khai mà không freeze toàn future schemas. ADR này ghi rationale/alternatives; **không định nghĩa contract lần hai**.

| Lựa chọn đề xuất | Canonical semantics | Alternatives và hệ quả |
|---|---|---|
| Fact-level ContextBinding + candidate-specific support; rule propagation theo dependency closure | [DATA_MODEL D.5](../DATA_MODEL.md), [FINANCIAL F.6](../FINANCIAL_KERNEL_DESIGN.md) | Document-global metadata hoặc equation-only consensus mất row/subtable/lineage proof; cần track more refs nhưng không thêm module riêng |
| Immutable multi-period manifest với explicit revision/cutoff và transitive recompute | [DATA_MODEL D.7](../DATA_MODEL.md) | Latest-upload-wins hoặc mix thuận lợi phá reproducibility; manifest hashing/byte encoding deferred M3/M4 |
| Profile-bound finite integer/Decimal với intermediate checks, source precision riêng display | [DATA_MODEL D.6/D.8](../DATA_MODEL.md) | Float/silent clamp gây lỗi; precision38 chưa approved; limits subset quyết tại M0.03 |
| Closed reference/phrase tree, typed semantic predicates; opaque server-stored receipt | [AGENT A.4](../AGENT_CORE_DESIGN.md) | Free prose+regex không proof mọi claim; client hash không authority. Signed stateless receipt cần key lifecycle/canonicalization vẫn không miễn current auth. Server lookup đề xuất giữ một authority, cần protected receipt storage/invalidation M5/M7 |
| Current authorization ở delivery/dispatch/commit; monotonic attempt fencing, cancel linearization | [SECURITY S.4](../SECURITY_POLICY.md), [ARCHITECTURE §11.6](../ARCHITECTURE.md) | Pinned permissions/expected revision đơn lẻ không chống revoke/stale lease; authority/transaction implementation theo milestone, không thêm distributed framework M0 |
| Aggregate resource reservation và OS-enforced worker restrictions | [OCR O.5](../OCR_ARCHITECTURE.md), [SECURITY S.5](../SECURITY_POLICY.md) | Per-worker RAM estimate/Python guard không enforce process-tree/network; OS capability chưa đủ thì input readiness fail, pure tests vẫn tiếp tục |
| Shared logical account quota + conservative uncertainty ledger + typed whitelist projection | [Gateway G.5](../LLM_GATEWAY_DESIGN.md) | Per-key/model-only bucket và release-on-timeout có thể overrun; unknown scope/usage local fallback. Không provider dependency trước M7 |
| Formula-cache viewer-only mặc định; receipt metadata tách exact artifact payload | [ARCHITECTURE A.4](../ARCHITECTURE.md), [AGENT A.4](../AGENT_CORE_DESIGN.md) | Workbook cache không freshness proof; self-hashing receipt circular. Office/encoding gate ở M7, không chặn PDF/common contracts |

## Approval scope và sequencing

M0.03 chỉ review/freeze primitives/ports thực cần cho M1/M2 theo [DEVELOPMENT_PLAN P.4.2](../DEVELOPMENT_PLAN.md). Không yêu cầu approve toàn ADR-0002 trước environment inventory hoặc DTO coding; các part chạm actual consumer cần decision trước semantic freeze/activation của part đó. Full snapshot/admission/output/quota/Office/Assessment payloads giữ DRAFT theo milestone. Owner decision còn thực sự mở tập trung ở [ASSUMPTIONS §3](../ASSUMPTIONS.md); không lặp direction đã xác nhận.

## Verification và rollback

Acceptance cases/owner/runtime cho từng AR/RF/RDP có trong [Resolution Matrix](../RESOLUTION_MATRIX.md); tất cả product execution **NOT_RUN**. Implementation tests phải dùng exact profile/schema/registry/source refs và thực thi negative/race paths, không mock rồi coi qualified. Trước persistence freeze có thể đổi draft qua docs/decision; sau freeze đổi meaning cần version/migration/compatibility tests. Nếu feature thiếu approved policy/capability, disable đúng feature và trả missing/unavailable, không nới safety constraints.

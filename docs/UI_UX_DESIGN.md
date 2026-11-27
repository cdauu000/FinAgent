# UI/UX — giao diện nghiệp vụ và review workbench

**Phiên bản:** Master Design Package 3.0 / standalone draft · **Ngày:** 27/11/2026 · **Trạng thái:** đặc tả khởi tạo đề xuất, chưa triển khai.

## 1. Phạm vi và nguyên tắc

Giai đoạn M7 có thể có review workbench tối thiểu nếu giúp kiểm tra thực tế; UI sản phẩm sau backend ổn định ở M9. Đây là thiết kế đề xuất, không phải frontend đã tạo. Giao diện tiếng Việt ưu tiên, có i18n key vi/en. Professional, trung tính, không màu mè, mật độ phù hợp bảng tài chính, rõ trạng thái nguồn. Không dùng chart hoặc hiệu ứng che cảnh báo. Mobile đọc kết quả, desktop/tablet ưu tiên review bảng rộng. Mọi action qua API/ACL, không truy cập file path hoặc DB trực tiếp.

## 2. Information architecture

| Màn hình | Nội dung chính | Action và trạng thái |
|---|---|---|
| Overview | documents, jobs, recent verified analyses, unresolved issues | upload, resume job status; no unsupported score |
| Documents | entity, scope, period, template, audit status, version, source/tier | filter, open source, authorized recovery, delete request |
| Ingestion details | page route, stages, progress, capability/engine errors, review count | cancel, retry authorized, inspect issue; no raw SSE answers |
| Review workbench | page viewer + selected cell crop + table headers/row context + candidates | confirm/correct reading, source conflict, next, keyboard shortcuts; expected revision |
| Financial analysis | 15 ratios/variants, Piotroski, trend, applicability, coverage | compare same basis, evidence drilldown, export strict |
| Agent Q&A | question, selection chips, verified answers, sources/calculations/warnings | clarify, view evidence, request authorized recovery |
| Settings | CPU minimal/balanced/GPU enhanced, strict/useful mode, permissions, availability | profile changes within policy; no trust downgrade |
| Admin | policy versions, keys, data rights, model registry, retention, audit/metrics | explicit confirmation and server-side authorization |

## 3. Review interaction contract

Desktop layout: left source page navigation/thumbnail, center original document/crop with highlighted bbox and zoom/rotate, right selected row/value/period/scope/unit, candidate observations, engine lineage, validation issue and decision controls. For long tables, freeze label/code/header, show physical and printed page, preserve current/prior and quarter/YTD. Mark raw dash/zero/blank/unreadable distinctly. Show source and selected normalized amount (currency/scale) separately. If no template or scope unresolved, block confirm-to-canonical workflow and allow classification review. Highlight issue by text+icon, not color alone.

`confirm_reading` confirms source reading only; `correct_reading` requires typed value/mark/reason and source evidence; `acknowledge_source_conflict` preserves source values and issue. Preview before submit, show resulting revision/validation state. 409 stale: refresh and require reviewer re-evaluate, never overwrite. No approve-all shortcut, no auto signature, no copying candidate into human gold silently. Gold label workbench separate from runtime review; design follows EVALUATION_DESIGN. Keyboard actions proposed, accessible labels/focus/undo before submit; post-submit correction via new revision only.

## 4. Agent output and accessibility

Answer states: ANSWER, ANSWER_WITH_CAVEATS, ABSTAIN; separate ingestion status, trust grade, audit status and applicability. Missing or blocked value displays reason, never zero. Citation click opens authorized crop/page and evidence context; calculation detail shows inputs, formula/version/basis. Source warning remains visible in export. C raw chỉ trong source viewer/review có quyền, không official answer/panel tài chính dù Useful; D giữ quarantine/review. Viewer hiển thị composed source + source coverage/clipping và ContextBinding, không giả là admitted output. No grade if POLICY_UNAPPROVED. Chart gaps for missing periods, no interpolation that implies real data. Show units/currency, scope and period always; precise raw amount accessible. SSE only progress/result_ref; completed answer via verified GET. UI handles slow job, no provider available, denied permissions, missing template, partial and offline errors distinctly. No fabricated answer animation.

## 5. Acceptance

Use actual API contract tests, keyboard/focus and contrast review, narrow viewport, large data table, localization, long numbers without JS precision loss, citation/revision stale, no unauthorized crop, export receipt, error/empty/loading/partial states. User testing with financial report workflow before design lock. M9 frontend technology choice pending; no default large framework installed by this package. User-friendly UI cannot bypass any Gate, role or budget. See ARCHITECTURE, AGENT_CORE_DESIGN, DATA_MODEL and SECURITY_POLICY.

### 4.1 Authority và delivery

Hiển thị riêng source-reported audit assertion (ghi rõ “nguồn báo cáo cho biết”), signature appearance, cryptographic signature verification, independently verified audit evidence và FinAgent validation; không dùng một badge audited chung (DATA_MODEL D.8). Tách assertion kỳ comparative khỏi current kỳ. Financial UI chỉ render artifact có server-issued Verification Receipt còn hợp lệ và current authorization; client hash/JSON trực tiếp không là proof. OCF14 có thể hiện ở Liquidity nhưng contribution chỉ Cash Flow; POLICY_UNAPPROVED không score/bands/caps. Inert source rendering/citations theo SECURITY S.6.

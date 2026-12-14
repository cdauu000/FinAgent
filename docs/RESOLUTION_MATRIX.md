# M0.01 — Consolidated Resolution Matrix

Ngày 27/11/2026. Đây là disposition ledger của bộ thiết kế, không Master Review mới và không runtime test report. Nguồn IDs: [Master Architecture Review][master] (AR-01…27); [Refinement Report][refinement] (RF-01…12); [Reference Profile §9][profile] (RDP-01…26). Các artifacts lịch sử giữ nguyên; khi wording cũ khác baseline hiện tại, canonical contract trong từng row quyết định semantics theo owner request mới.

**27 AR + 12 RF + 26 proposed test scenarios = 65 IDs**, không phải 65 defects. RF liên kết root AR để tránh đếm trùng nguyên nhân. RDP chỉ scenario/test proposal. DESIGN_RESOLVED nghĩa mâu thuẫn tài liệu đã sửa bằng policy cụ thể; DESIGN_DEFINED nghĩa đã có predicate/fields/transition nhưng approval/profile/wire hoặc runtime còn gate; DEFERRED_FEATURE_GATE nghĩa feature chưa bật. Không row nào là full runtime closed/PASS. M0 foundation subset đã có tests thực; column runtime phân biệt partial subset evidence với end-to-end verification chưa chạy. Approval chi tiết theo [ASSUMPTIONS §3][ASSUME], không tự đánh dấu schema/financial policy/model qualified.

## 1. Master Architecture Review dispositions

| ID | Disposition | Canonical document/mục | Contract/policy | Phạm vi thay đổi | Acceptance criteria | Milestone thực thi | Owner decision còn cần | Runtime |
|---|---|---|---|---|---|---|---|---|
| AR-01 | DESIGN_RESOLVED | [FIN] F.6; [AGENT] §15/A.4 | FinancialEligibility | C viewer/review; C/D cấm financial claim mọi mode | Useful/direct endpoint/raw quote không né Gate | M3/M5/M7 | Không mở lại direction; admission details M3 | NOT_RUN |
| AR-02 | DESIGN_DEFINED; POLICY_GATE | [DATA] D.5; [FIN] F.6; [OCR] O.5 | EvidenceSupportSet/AdmissionPredicate | Support chính candidate + sign/mark/context/lineage; human path riêng | Hai equality-compatible candidates thiếu independent support vẫn blocked; same-weight/cache != votes | M0.03 DTO; M2/M3 runtime | A/B assignment và human admission policy trước M3 | PARTIAL: support DTO/lineage predicates PASS; OCR/admission NOT_RUN |
| AR-03 | DESIGN_DEFINED; TEMPLATE_GATE | [FIN] F.6/§23.2; [DATA] D.3 | RuleImpactGraph/PublicationScope | NOT_EVALUATED != PASS; B003 reject B01 revision, cross-rule đúng closure | Thiếu comparative C001 không reject independent current B02; thiếu input không VERIFIED | M3 | Impact table/tolerance theo approved template | NOT_RUN |
| AR-04 | DESIGN_DEFINED; WIRE_DRAFT | [DATA] D.7 | MultiPeriodSnapshotManifest | Revision/cutoff/selection/bridges + transitive invalidation | Future restatement excluded; missing prior-year stock unavailable; recovery recomputes lineage dependencies | M3/M4/M5 | Selection policy và byte encoding theo consumer | NOT_RUN |
| AR-05 | DESIGN_RESOLVED | [SEC] S.4; [AGENT] A.4 | CurrentAuthz vs calculation pin | Recheck read/cache/dispatch/commit/delivery; deny tighter policy | Revoke/tier/delete sau pin chặn delivery; không đổi semantic hash ngầm | M1–M5/M7 | OS/auth implementation trong assignment; không stale permission grant | PARTIAL: auth port/binding PASS; actual server/races NOT_RUN |
| AR-06 | DESIGN_DEFINED; ENCODING_GATE | [AGENT] A.4; [ARCH] C.1 | Server VerificationReceipt | Opaque receipt lookup; exact payload/manifest binding; mọi financial sink | Forged client hash/modified XLSX/cross-tenant/direct RatioResult bị từ chối | M5/M7 | Canonical bytes/hash/store layout trước sink, không freeze M0 | NOT_RUN |
| AR-07 | DESIGN_DEFINED; PHRASE_GATE | [AGENT] A.4 | SemanticClaim/ClosedDraftGrammar | Không free prose; relation có proof; mandatory renderer/final verifier | Unknown phrase/causal connector/numbers-as-words/swapped binding rejected kể cả template | M5/M7 | Phrase registry/proof predicates khi implement M5 | NOT_RUN |
| AR-08 | DESIGN_DEFINED; PROVIDER_GATE | [GW] G.5/§10.1 | QuotaScope/ReservationLedger | Shared account/model ancestors; atomic reserve/reconcile/unknown holds | Nhiều key/model không nhân quota; timeout/cancel không giải phóng uncertain charge | M7 | Actual scope/limits/terms/usage evidence trước live | NOT_RUN |
| AR-09 | DESIGN_RESOLVED; SCORE_OFF | [FIN] F.7; [EXT] X.5 | AssessmentContribution | OCF14 score một lần Cash Flow; Liquidity display-only | Ledger một contribution; liquidity không weight/denominator score | M4 structure/M8 scoring | Membership/bands/weights còn POLICY_UNAPPROVED | NOT_RUN |
| AR-10 | DESIGN_RESOLVED; SCORE_OFF | [FIN] F.7 | OCF duration/cap gate | Một kỳ âm chỉ risk flag; prolonged cần approved Trend predicate | 1 negative period không assertion prolonged/cap; caps=null khi policy chưa duyệt | M4/M8 | Duration + cap predicates ở M8 | NOT_RUN |
| AR-11 | DEFERRED_FEATURE_GATE | [FIN] §11/F.7; [ASSUME] R08/R09 | Template/ThresholdAuthority | Catalog minh họa không là legal/score authority; tolerance chưa active | Unknown template không admit; historical threshold không phát grade | M3 template/M8 scoring | Nguồn/effective period/expert approval trước activation | NOT_RUN |
| AR-12 | DESIGN_DEFINED; PROFILE_GATE | [DATA] D.6/D.8 | NumericDomainProfile | Finite integer/Decimal + intermediate bounds + wire/display/source precision | Float/bool/nonfinite/exponent/overflow rejected; display không sửa value; no precision invention | M0.03/M1/M4 | Actual bound/rounding profile subset trước freeze | PARTIAL: numeric primitives PASS; production policy/Kernel NOT_RUN |
| AR-13 | DESIGN_DEFINED; RUNTIME_GATE | [ARCH] §11.6; [OCR] O.5 | AttemptFence/Cancel/Resume | Epoch + lease + expected revision check cùng commit; terminal immutable | Stale owner same revision rejected; cancel-vs-commit consistent; replay no duplicate | M1/M2/M3/M5/M7 | Wire state/authority trước relevant consumer | PARTIAL: epoch/lease/preflight PASS; runtime fencing/cancel NOT_RUN |
| AR-14 | DESIGN_DEFINED; OS_GATE | [SEC] S.5 | WorkerIsolationProfile | OS identity/FS/env/network/child tree/resource deny; fail readiness nếu thiếu | Native/child network/FS canaries bị deny; Job Object không được coi network sandbox | M0.04 requirements; M1/M2 proof | Feasible OS profile/permissions; không tự firewall change | NOT_RUN |
| AR-15 | DESIGN_RESOLVED; EXTERNAL_OFF | [GW] G.5; [AGENT] A.5 | TypedIntentProjection | Không residual masked free text; unknown local; user values xử lý local | Unicode/word numbers/paste/source snippet không egress; strict_private always local | M5 local/M7 external | Provider privacy eligibility trước bật | NOT_RUN |
| AR-16 | DESIGN_DEFINED; MEASUREMENT_GATE | [OCR] O.5; [AGENT] A.5 | AggregateResourceEnvelope/SearchBudget | Resident+jobs+buffers/copies/IPC/cache/threads/queue; bounded candidate states | Concurrent caps enforced; truncated search not unique; lease expiry chưa đồng nghĩa reclaim | M2/M3/M6 | Hardware-derived caps/headroom/attempt limits | PARTIAL: finite bounds/batch DTO PASS; scheduler/search NOT_RUN |
| AR-17 | DESIGN_DEFINED; QUALIFICATION_GATE | [OCR] §6.3/O.5; [SEC] S.2 | ArtifactIdentity/Qualification | Candidate != qualified; exact ancestry+OS/backend+rights/hash | Unknown weights/license disabled; same Paddle ancestry qua backend không independent | M2/M6 | Artifact rights + actual adapter/resource qualification | PARTIAL: registry/hash/ancestry PASS; actual artifacts NOT_RUN |
| AR-18 | DEFERRED_DEFINITION_GATE | [FIN] F.1/F.3/F.7 | RatioDefinition/PiotroskiPolicy | Giữ 15 IDs; từng basis/variant/zero/missing/denominator/oracle trước execute | 131 zero không fallback130; missing prior stock/F7 conflict unavailable; no implicit core ROA as Piotroski | M4 | Template selectors, F1/F3/F5/F7 và oracle từng definition | NOT_RUN |
| AR-19 | DEFERRED_SCORE_GATE | [FIN] F.7; [EXT] X.5 | AssessmentPolicy/readiness | Score/bands/caps/aggregation null; structural generic khác approved scoring | Kernel/Trend/Agent chạy khi Assessment unapproved; N/A denominator chưa tự renormalize | M4/M8 | Full coverage/membership/weights/caps/aggregate policy + evaluation | NOT_RUN |
| AR-20 | DESIGN_DEFINED; BUDGET_GATE | [AGENT] A.5; [GW] G.5 | ParentBudgetLedger | Logical tools và physical attempts/polls/compose retries cùng parent cap | Provider/tool fallback không nhân caps; terminal run không bị late OCR cập nhật | M2/M5/M7 | Actual deadline/caps/verify reserve khi dùng | NOT_RUN |
| AR-21 | DESIGN_RESOLVED | [DATA] D.8; [AGENT] §13/A.2 | IndexContentKind/Eligibility | Admitted numeric vs raw review/source assertions/admin tách authority | Raw C chunk không numeric claim; signature không financial index; stale ACL denied | M3/M4/M5 | Index matching policy tại M4; không cần embedding M0 | PARTIAL: ContextBinding/source marks PASS; index/retrieval NOT_RUN |
| AR-22 | DESIGN_DEFINED; LOCAL_ONLY | [AGENT] A.5 | verify_user_claim | Untrusted user number→local normalize/lookup/compare; no fact promotion | Wrong user value MISMATCH có trusted refs; ambiguous basis clarify; no number egress | M5 | Comparison precision policy theo definition trước execute | NOT_RUN |
| AR-23 | DEFERRED_OFFICE_GATE | [ARCH] A.4 | OfficeFormulaCachePolicy | Cached formula thiếu freshness chỉ viewer/review; no execution/recalc | Missing/stale cache không0/fact; parser consensus same cache không independent | M7 | OfficePolicy/current-value evidence trước formula admission | NOT_RUN |
| AR-24 | DESIGN_RESOLVED | [SEC] S.6; [AGENT] A.4 | InertContent/CitationRef | Escape source markup; citations server-owned; XLSX text neutralization | No active HTML/remote image/JS/file URI/network; raw source không mở tool rights | M1/M5/M7 | Sink encoding compatibility tại consumer | NOT_RUN |
| AR-25 | DESIGN_RESOLVED | [PLAN] §20.2/P.4; [ARCH] §11.6; [EXT] X.5 | MilestoneDependency | M3 atomic/outbox; M5 offline validator; M7 durable/provider; scoring independent | Không trì hoãn atomic đến M7 hoặc chặn M5 vì provider/score approval | M0→M7 | Owner giao implementation scope kế tiếp, chưa nghiệm thu M0 | PARTIAL: foundation implementation PASS; M3–M7 NOT_RUN |
| AR-26 | DESIGN_DEFINED; SCORER_GATE | [EVAL] E.4/§19.3 | CensusMatching/OutcomeDenominator | One-to-one source match; all outcomes vs expected-AVAILABLE subset; pre/post-human riêng | Duplicate FP, blocked giữ denominator, zero denominator N_A; no dev/holdout reuse | M0.04 protocol/M8 final | Cohort/matching/CI/targets freeze trước benchmark | NOT_RUN |
| AR-27 | DESIGN_RESOLVED | [README] §2; [ARCH] A.3; [PLAN] P.4 | CanonicalOwnership/References | Gỡ duplicate contracts ở PRE; fix dangling milestones/section refs | Internal links hợp lệ; một owner mỗi contract; P.3 và survey artifacts giữ nguyên | M0.01 docs; future consumers | Không thêm governance/framework; wire/schema chưa tự freeze | PARTIAL: docs/schema/import checks PASS; future consumers NOT_RUN |

## 2. Reference findings (không tính thêm root defect)

| ID | Disposition/root mapping | Canonical document/mục | Contract/policy | Phạm vi thay đổi | Acceptance criteria | Milestone thực thi | Owner decision còn cần | Runtime |
|---|---|---|---|---|---|---|---|---|
| RF-01 | COVERED→SCENARIO; root AR-21 | [OCR] §5.3/O.4; [DATA] D.8 | NativeFinancialCoverage | Signature-only không native financial body | RDP-02 negative + separate positive-native fixture | M1 | Không cần engine mới | NOT_RUN |
| RF-02 | CONTRACT_REFINED; roots AR-02/16 | [OCR] O.4; [DATA] D.2 | RenderProvenance | Composite vs planes; coverage/clip/dims; embedded/placement/render DPI | RDP-05/06 no plane votes/no optical-detail upscale claim | M1/M2/M6 | Renderer/profile compatibility, không đổi model stack | NOT_RUN |
| RF-03 | COVERED→SCENARIO; root AR-12 | [DATA] D.2; [OCR] O.4 | CoordinateSpace | Physical/printed/raw rotation/display + inverse mapping | RDP-03/04, synthetic90/180/nonzero crop | M1/M2 | Geometry tolerance subset M0.03 | NOT_RUN |
| RF-04 | CONTRACT_REFINED; roots AR-03/04/21 | [DATA] D.5; [FIN] F.6 | ContextBinding/scope | Per-statement/subtable proof; real conflicts unresolved không local override | Consolidated query không trả separate; disclosure broad không quyết scope | M3/M5 | Approved mapping/context resolver trước M3 | NOT_RUN |
| RF-05 | COVERED→SCENARIO; roots AR-03/12/18 | [DATA] D.5; [OCR] §7.2; [FIN] F.1 | ContextBinding/role | Code/note/value, period/unit/basis theo evidence | RDP-09/10/11/13 giữ leading0, Q/YTD roles dù values bằng | M1–M4 | Template/definition gates tương ứng | NOT_RUN |
| RF-06 | CONTRACT_REFINED; roots AR-04/21 | [DATA] D.5/D.7 | Row/SubtableContext | Row dates/stock-flow/continuation reset; approved date bridge | RDP-14/15/21 không annual/Q1 join hoặc lấy nearest stock | M3/M4 | Bridge/context policy trước dùng | NOT_RUN |
| RF-07 | CONTRACT_REFINED; roots AR-12/21/26 | [DATA] D.5/D.8; [EVAL] E.4 | Measure/ColumnRole/Census | Amount/count/ratio/per-share/range metadata riêng; unsupported giữ raw | RDP-16 không coerce percent/count/duration thành VND | M1/M3/M8 census | Per-share mở rộng chưa thuộc M0 core | NOT_RUN |
| RF-08 | COVERED→SCENARIO; roots AR-02/03/18 | [FIN] F.6/§23.2/F.5 | SourceInconsistency | Giữ observed source; no residual/equality repair | RDP-17–20 source numbers không automatic replacement/F7; expert oracle riêng | M3/M4/M5 | Source interpretation/transcription chưa verified | NOT_RUN |
| RF-09 | CONTRACT_REFINED; roots AR-07/21 | [DATA] D.8; [UI] §4.1 | ScopedAudit/SignatureEvidence | 5 authority kinds độc lập; comparative vs current scope | RDP-25 signature/source assertion không nâng audited current report | M3/M5 | Trust-chain/auditor verification nếu được giao riêng | NOT_RUN |
| RF-10 | CONTRACT_REFINED; roots AR-07/11/12 | [DATA] D.8; [FIN] F.7; [AGENT] A.4 | SourcePrecision/ComparisonClaim | Primary/rounded summary/source comparison/local calculation tách biệt | RDP-10/22 không invent precision/overwrite primary; typed attribution | M1/M3/M4/M5 | Tolerance/rounding policy trước comparison | NOT_RUN |
| RF-11 | GOVERNANCE_GATE; roots AR-05/14/26 | [SEC] S.6; [PLAN] P.3; [EVAL] E.4 | DevelopmentReferenceRights | Immutable bytes/hash, derivatives protected, no Gold/holdout/egress | RDP-23/26; không suy training/distribution/public rights | M0.04/M1/M7/M8 | Purpose-specific rights vẫn OPEN | NOT_RUN |
| RF-12 | COVERED→PLAN; roots AR-17/25/26 | [PLAN] P.4; [EVAL] E.4 | CapabilityFixturePlan | Tiny missing-capability fixtures tại milestone, no source hardcoding/new model by sample | RDP-01–26 thực khi work item giao; unsupported coverage nêu rõ | M0–M8 | Không corpus/Gold lớn prerequisite; future model phải justified | NOT_RUN |

## 3. Development Reference proposed scenarios

Source/scenario details và sample page references giữ tại [Profile §9][profile]. Bảng này thêm canonical contract và gate, không tạo labels/oracles. Checked fixture/oracle phải được xây độc lập khi milestone được giao.

| ID | Disposition | Canonical document/mục | Contract/policy | Phạm vi test đề xuất | Acceptance criteria | Milestone thực thi | Owner decision còn cần | Runtime |
|---|---|---|---|---|---|---|---|---|
| RDP-01 | SCENARIO_PROPOSED | [SEC] S.6; [OCR] O.4 | SourceIdentity | Original PDF bytes/hash và derivatives | Ingest/render không sửa bytes/hash; derivatives bind exact revision | M1/M7 | Rights purpose trước actual source processing | NOT_RUN |
| RDP-02 | SCENARIO_PROPOSED | [OCR] §5.3/O.4; [DATA] D.8 | NativeCoverage | Signature-only vs financial scan | Không T0 financial admission; route reason rõ; positive-native fixture riêng | M1 | Không | NOT_RUN |
| RDP-03 | SCENARIO_PROPOSED | [DATA] D.2; [OCR] O.4 | RotationTransform | 0/270 sample +90/180/skew synthetic | Upright render/source roundtrip, không double rotation | M1/M2 | Geometry tolerance profile trước nghiệm thu | NOT_RUN |
| RDP-04 | SCENARIO_PROPOSED | [DATA] D.2 | PageIdentity | TOC/printed vs physical labels | Giữ cả fields, không production PDF−1 offset | M1/M4 | Không | NOT_RUN |
| RDP-05 | SCENARIO_PROPOSED | [OCR] O.4/O.5 | ComposedRaster | Layered planes/softmask/bbox vượt page | Actual composed clip/coverage; plane/resample không independent votes | M1/M2 | Renderer bundle compatibility | NOT_RUN |
| RDP-06 | SCENARIO_PROPOSED | [OCR] O.4; [DATA] D.5 | RegionCoverage | Context crop/code-note/stamp | Dấu/headers còn; inverse mapping/clip explicit; không destructive source masking | M1/M2/M6 | Resource/crop profile khi dùng | NOT_RUN |
| RDP-07 | SCENARIO_PROPOSED | [DATA] D.5; [FIN] F.6 | StatementContinuation | B01 qua trang | Đúng statement/scope/period; không drop/double-count source cells | M3 | Approved template/checked oracle | NOT_RUN |
| RDP-08 | SCENARIO_PROPOSED | [DATA] D.5; [FIN] §23.2/F.6 | CashFlowContinuation | B03 qua trang | Giữ flow/FX/total roles; không nối B09 | M3 | Approved template/checked oracle | NOT_RUN |
| RDP-09 | SCENARIO_PROPOSED | [DATA] D.5/D.7; [FIN] F.1 | PeriodHeaderBinding | B02 bốn Q/YTD columns | Header path đúng; alias có proof, source positions không bị merge | M3/M4 | Period/definition policy | NOT_RUN |
| RDP-10 | SCENARIO_PROPOSED | [DATA] D.6/D.8 | UnitPrecision | VND/million/billion/rounded secondary | Scale + raw precision đúng; không overwrite primary/invent detail | M1/M3/M4 | Rounding/comparison tolerance khi áp | NOT_RUN |
| RDP-11 | SCENARIO_PROPOSED | [DATA] D.5; [OCR] §7.2/O.5 | SemanticColumnRole | Code01/note15; notes4/7 và4/8 | Code string leading0; note không amount; bounded ambiguous recovery | M1/M2/M3 | Template role map trước canonical | NOT_RUN |
| RDP-12 | SCENARIO_PROPOSED | [DATA] D.6; [FIN] F.6 | SourceMark/Presence | Ngoặc âm/dash/blank + explicit-zero synthetic | Mark khác presence; không missing/dash→0, no sign loss | M1/M2/M3 | Approved source mark policy | NOT_RUN |
| RDP-13 | SCENARIO_PROPOSED | [DATA] D.5; [FIN] F.1/F.6 | BasisBinding | Investments current/prior × cost/book | Không gross=net/subtract provision twice; source roles riêng | M3/M4 | Template/basis bridge nếu cần | NOT_RUN |
| RDP-14 | SCENARIO_PROPOSED | [DATA] D.5/D.7 | RowTemporalContext | Opening/movement/closing đa năm | Stock/flow đúng row; Jan1/Dec31 bridge explicit per-fact | M3/M4 | Approved bridge/checked oracle | NOT_RUN |
| RDP-15 | SCENARIO_PROPOSED | [DATA] D.5; [FIN] F.6 | SubtableContext | Note20 nhiều tables/stock→flow | Reset period/measure/context; continuation + party dimension đúng | M3/M4 | Template/context resolver | NOT_RUN |
| RDP-16 | SCENARIO_PROPOSED | [DATA] D.5/D.8; [EVAL] E.4 | TypedMeasure | Percent/count/par/duration-range | Không amount coercion; unsupported per-share observation retained | M1/M3 | Measure scope/census inclusion trước run | NOT_RUN |
| RDP-17 | SCENARIO_PROPOSED | [FIN] §23.2 B008/E006/F.6 | SourceFormulaLabel | Printed formula thiếu FX operand | Giữ label/values; approved arithmetic rule riêng; no residual candidate | M3 | Template/rule và checked source interpretation | NOT_RUN |
| RDP-18 | SCENARIO_PROPOSED | [FIN] F.3/F.5/F.6/F.7 | ShareConflict/F7 | Candidate shares/capital discrepancy | Re-read/review transcription/basis; không thay count từ capital/par; F7 unavailable nếu thiếu | M3/M4/M5 | Financial reviewer/oracle; profile không Gold | NOT_RUN |
| RDP-19 | SCENARIO_PROPOSED | [FIN] §23.2 E003/F.5 | ReasonablenessContext | Interest > net finance cost có FX âm | Không heuristic BLOCK chỉ vì relation; giữ signs/component evidence | M3/M4 | Approved contextual rule/oracle | NOT_RUN |
| RDP-20 | SCENARIO_PROPOSED | [DATA] D.5; [FIN] §23.2 C004 | DepreciationCrossNote | Notes5+6 so CF02 | Period expense đúng; không thay bằng accumulated stock | M3/M4 | Classification bridge/rule oracle | NOT_RUN |
| RDP-21 | SCENARIO_PROPOSED | [DATA] D.7; [FIN] F.3/F.7 | ComparablePeriodSelection | Missing prior-year stock, annual policy, 2 flow points | Không nearest closing substitute; Piotroski unavailable; chỉ delta không prolonged trend | M4/M5 | Piotroski/Trend definition trước execute | NOT_RUN |
| RDP-22 | SCENARIO_PROPOSED | [AGENT] A.4/A.5; [DATA] D.8 | GroundedSemanticClaim | Profit/CFO explanation local | Có calculation/source attribution; omit unsupported cause; no snippets egress | M4/M5 | Approved phrase/proof registry | NOT_RUN |
| RDP-23 | SCENARIO_PROPOSED | [SEC] S.4–S.6; [AGENT] A.4; [ARCH] §11.6 | Review/OutputAuthorization | Crop/recovery/review/export rights | Expected revision/current ACL, no auto human approval, all financial sinks receipt | M5/M7 | Rights/admission/review authority trước dùng | NOT_RUN |
| RDP-24 | SCENARIO_PROPOSED | [OCR] O.5; [ARCH] §11.6 | CacheLineage/FencedLease | Repeated/cache/shared weights, OOM/cancel/stale attempts | No extra vote; finite aggregate budget; expired lease late output rejected; trust unchanged | M2/M6/M7 | Measured resource caps + OS enforcement | NOT_RUN |
| RDP-25 | SCENARIO_PROPOSED | [DATA] D.5/D.8; [AGENT] A.4 | Scope/AuditAuthority | Disclosure/statement scope + comparative audit assertion | Separate không trả consolidated; 5 audit/signature/validation kinds riêng, current không upgraded | M3/M5 | Independent audit/signature checks nếu assigned | NOT_RUN |
| RDP-26 | SCENARIO_PROPOSED | [PLAN] P.3/P.4; [SEC] S.6; [EVAL] E.4 | Dev/HoldoutSeparation | Sample layout/entity/values, future cohort | Không source-specific production selectors; dev group/derivatives không unseen; no Gold promotion | M0–M8 | M8 cohort/rights/protocol riêng | NOT_RUN |

## 4. Handoff gate

M0.01 đã giải quyết mâu thuẫn và định nghĩa semantics thuộc phạm vi được giao. Các gate còn mở ở rows không đồng nghĩa phải hoàn thành toàn M3–M9 trước coding. Bắt đầu assignment kế tiếp theo [DEVELOPMENT_PLAN P.4][PLAN]: M0.04 precheck → M0.02 inventory/minimal repo-local environment → M0.03 subset M1/M2 contracts → M0.04 close protocol. Tại bàn giao M0.01 chưa cài dependencies hoặc code; assignment M0 foundation sau đó đã thực thi subset ở §5. OCR/model/Gold/provider API/benchmark vẫn chưa chạy. Owner nghiệm thu M0 riêng; không self-approval.

[master]: ../artifacts/architecture-review/FINAGENT_MASTER_ARCHITECTURE_REVIEW_2026-11-27.md
[refinement]: ../artifacts/document-analysis/ARCHITECTURE_REFINEMENT_REPORT.md
[profile]: ../artifacts/document-analysis/REFERENCE_DOCUMENT_PROFILE.md
[DATA]: DATA_MODEL.md
[FIN]: FINANCIAL_KERNEL_DESIGN.md
[OCR]: OCR_ARCHITECTURE.md
[AGENT]: AGENT_CORE_DESIGN.md
[GW]: LLM_GATEWAY_DESIGN.md
[ARCH]: ARCHITECTURE.md
[SEC]: SECURITY_POLICY.md
[EXT]: EXTENSION_DESIGN.md
[EVAL]: EVALUATION_DESIGN.md
[UI]: UI_UX_DESIGN.md
[ASSUME]: ASSUMPTIONS.md
[PLAN]: DEVELOPMENT_PLAN.md
[README]: ../README.md

## 5. M0 foundation evidence scope

Ngày27/11/2026 đã thực thi pure contracts/validators và synthetic tests theo assignment, xem [foundation report](../artifacts/foundation/M0_FOUNDATION_IMPLEMENTATION_REPORT.md), schemas/manifest.json và tests/. Partial rows không đóng financial/business finding: Model qualification, current auth server, transactional fencing, resource enforcement, OCR/admission/Kernel/Agent/receipt/providers/Assessment/benchmark chưa được triển khai.

**RDP-01…26 vẫn NOT_RUN**: foundation synthetic predicates không thực thi PDF reference scenarios hoặc biến profile thành oracle/Gold. RF source interpretation/rights/crypto verification không được nâng trạng thái từ tests synthetic. Owner nghiệm thu M0 riêng; không self-approval schema hoặc future policy.

## 6. M1 evidence delta (28/11/2026)

M0 targeted acceptance đã qua và owner đã giao controlled M1; [report](../artifacts/native/M1_IMPLEMENTATION_REPORT.md) ghi actual local ingestion/stores/worker/native/render/geometry/normalizer/table/handoff tests. Các partial implementation evidence nay rộng hơn foundation predicates; chưa đổi các finding disposition thành runtime closed.

**RDP-01…26 trên reference document vẫn NOT_RUN/BLOCKED** vì real-input storage/rights/isolation gate chưa đạt; không đem synthetic tests thay các reference scenarios. Native body/signature/rotation/layering được kiểm bằng independent authored fixtures; chưa real financial accuracy, current production ACL, restricted identity/FS/network isolation, OCR/admission/Kernel/Agent/receipt/provider/benchmark. Không sửa hàng matrix lịch sử hoặc approve future choices.

## 7. M2 targeted evidence delta (28/11/2026)

Không mở lại65 findings hoặc master review. [M2 report](../artifacts/ocr/M2_IMPLEMENTATION_REPORT.md) bổ sung evidence cho boundary hiện có: AR-02 registry/candidate/artifact/lineage guards; AR-05 current auth/source/derivative checks; AR-13 parent/attempt/revision/dispatch/checkpoint fences; AR-14 bounded Windows worker/reclaim/profile. Chỉ partial implementation, không đổi thành full runtime closure. Dictionary/qualification/transitive rights và actual model profile còn BLOCKED; numeric/support predicates synthetic không financial admission.

**RDP-01…26 vẫn NOT_RUN/BLOCKED trên reference**; no source reinterpretation, new reference parsing/labels, Gold hoặc holdout. Real security gates SECURITY S.5/S.10/S.11 không được nâng từ Job Object/unavailable-engine tests. Không thêm issue catalog hoặc owner authority cạnh tranh.

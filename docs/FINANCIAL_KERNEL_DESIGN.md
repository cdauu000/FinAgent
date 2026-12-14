# Financial Understanding, Validation và Analytics Kernel

**Phiên bản:** Master Design Package 3.0 / standalone draft · **Ngày:** 27/11/2026 · **Trạng thái:** đặc tả khởi tạo đề xuất, chưa triển khai.

## 11. Template Registry và Validation Rule Registry

Template nhận diện family, authority/effective period, version, code mapping, aliases, headers, period/unit patterns, signed parent rollups, memo exclusion, required/optional rows, completeness proofs, rule refs và approved status. Không dùng một mapping đơn lẻ cho mọi BCTC Việt Nam. Mẫu biểu và quy định áp dụng cần kiểm văn bản chính thống, effective date và báo cáo thực; không kết luận chỉ từ tên thông tư. Registry loader kiểm schema/reference/version/hash/approval; unknown template → review/ABSTAIN hoặc chỉ extract raw. Không nhúng mã Python trong template.

Rule groups A–F: A format/geometry/role/lineage; B nội bộ từng statement; C liên báo cáo và thuyết minh; D liên kỳ/restated; E reasonableness và source anomalies; F entity/scope/period/measure/completeness. Mỗi rule ghi preconditions, input selectors, typed AST, tolerance, severity, affected facts, result status, version, test cases. Mẫu cụ thể trong phụ lục 23.2. Đề xuất exact VND tolerance 0; rounded ±1 đơn vị hiển thị chỉ khi rule được duyệt (cần review nếu phép cộng nhiều thành phần làm tròn); không dùng % tolerance tùy tiện. Chênh khác phân loại chỉ WARN khi có bridge evidence được duyệt. Memo không cộng hai lần; code/note/value đúng role. Missing không là 0 hoặc PASS. `NOT_APPLICABLE` khác `NOT_EVALUATED`.

DSL an toàn: typed AST gồm fact selectors, literals, + - * /, sum, avg, abs, min/max, comparison, boolean, conditional; bounded conditional aggregate trên dimensions khai báo. Không eval/exec/network/OS. Kiểm units/time/scope/basis ở compile/execute; division by zero là domain outcome. Đề xuất giới hạn depth32, nodes1024 (hai vế chung budget), width100 aggregate; vượt báo lỗi/chờ duyệt, không truncate. Registry mới phải có schema conformance, mutation tests và fixture template khác mã cùng concept.

---

### 23.2 Catalog quy tắc kế toán tối thiểu

| Rule ID | Nhóm / phép kiểm | Mức và hành vi |
| --- | --- | --- |
| A001 | Ký tự/group3/locale, dấu âm,0/missing | BLOCK normalization ô lỗi; lưu raw |
| A002 | Role cột code/note/value, số lượng cột, merged/header match | BLOCK ô lệch cột; không đọc4/7 thành amount |
| A003 | Currency/unit/scale rõ và nhất quán theo bảng | BLOCK unit ambiguous; bảng giải trình triệu là secondary |
| A004 | Bbox/lineage/period/code mapping hợp lệ | BLOCK không provenance/template mapping |
| B001 | `100=110+120+130+140+150+160` theo đúng rows của template | BLOCK; row optional chỉ bỏ theo completeness proof của template, không missing=0 |
| B002 | Mọi total/parent signed children ở100/130/140/160/200/210/220/221/227/250/260/270/300/310/330/400/420 và total khác template | BLOCK; mỗi direct child một lần, dự phòng âm đúng dấu, memo không cộng thêm |
| B003 | `280=100+200`; `440=300+400`; `280=440` | Core BLOCK của B01; fail/unresolved →REJECTED B01 revision, propagation theo F.6; không reject độc lập B02/B03 |
| B004 | B02 `10=01−02`, `20=10−11` | BLOCK theo template |
| B005 | B02 mẫu minh họa `30=20+22−23−25−26`;24 là memo | BLOCK; template dùng mã21 không tự dùng mapping22 |
| B006 | B02 `40=31−32`, `50=30+40`, `60=50−51−52` | BLOCK |
| B007 | B03 indirect `08=sum(01..06)` theo signed mapping;20/30/40 tổng dòng theo template | BLOCK, không ép dòng cash out từ âm thành dương |
| B008 | B03 `50=20+30+40`, `70=50+60+61` | BLOCK số học; nhãn công thức in thiếu61 xử lý riêng ở E006 |
| C001 | CF70=B01-110 tại đúng end date/scope | BLOCK exact; thiếu B01 kỳ so sánh →NOT_EVALUATED |
| C002 | B02-60=B01-420b=TM14 profit trong kỳ | BLOCK chỉ khi accounting period của420b đúng flow được đối chiếu; không so annual420b vớiQ1 |
| C003 | B02-50=CF01 (indirect) | BLOCK; direct CF không áp |
| C004 | TM5+TM6 depreciation=CF02, note roll-forward đúng kỳ | BLOCK hoặc WARN với bridge khác phân loại được duyệt |
| C005 | Beginning note balance=previous closing cùng concept | BLOCK trong một bundle đầy đủ; liên document xem D001 |
| C006 | Cross-note detail tổng/roll-forward=main statement cùng basis | BLOCK khi cùng nghĩa, WARN nếu documented classification bridge; không ép gross=net |
| D001 | Opening balance current vs closing prior admitted revision | WARN/restated/CONFLICTING_SOURCES; không overwrite |
| D002 | Prior-year flow/ytd comparative vs report prior cùng interval | WARN/restated, không tráo31/12 với31/03 |
| D003 | Q1/YTD alias và quarter derivation không chồng | BLOCK nếu nhầm/cộng đôi period; differing comparison figures phải có conflict |
| E001 | Revenue/assets sign và contra-account exceptions | WARN hợp lý, không sửa dấu tự động |
| E002 | Capital/par_value=issued shares, treasury shares distinction | WARN `SOURCE_INCONSISTENCY`; giữ số gốc và gắn cờ |
| E003 | Interest cost≤finance cost | WARN; có thể do net FX nếu được chứng minh; không D chỉ vì heuristic |
| E004 | Effective tax reasonableness/declared reconciliations | WARN theo context; không hard-code luật thuế chưa xác minh |
| E005 | Holdings/dividend/related-party concentration evidence | WARN/applicability flags, không thay amount |
| E006 | Nhãn công thức in không đầy đủ nhưng các ô khớp phương trình đúng | INFO `SOURCE_FORMULA_LABEL_INCOMPLETE`; giữ nhãn và số nguồn, không sửa theo nhãn thiếu |
| F001 | Entity/scope/family/template compatibility trong bundle/calculation | BLOCK; hỏi consolidated trên separate→SCOPE_MISMATCH |
| F002 | Flow interval/stock dates/fiscal calendar/basis join | BLOCK khi mismatch; missing period thành unavailable |
| F003 | Normalize unit/currency before combining; value type match | BLOCK; không cộng count với VND |
| F004 | Required B01/B02/B03/notes and comparisons completeness | Report requirements/missing; block tác vụ cần phần thiếu, không cấm phần độc lập |

Rule registry phải enumerate **mọi total của template đã hỗ trợ**, không chỉ các ví dụ trên. Policy tolerance phải được duyệt theo template/precision: exact VND0, rounded±1 display unit mới là proposals, giá trị nguồn lưu như đã đọc không sửa theo tolerance. Warn không tự chuyển đúng OCR sang D. Confidence có native/format/consensus/equation/human components, không giả xác suất thống kê trước calibration. Repair chỉ sau rule result, không được thay nhãn vàng.

---

## 12. Analytics Kernel và tài chính chuyên sâu

### 12.1 Nguồn số và cấu trúc kernel

Pure functions nhận `CanonicalSnapshot` đã lọc, RatioDefinition/Policy/Pack pinned, trả `RatioResult`, `Calculation`, `Warning` và input lineage. Không gọi LLM, không đọc raw OCR hoặc mạng. 15 chỉ số core theo catalog công thức (phụ lục 23.3); variantes có IDs riêng, không đổi công thức theo mode/provider/pack. Đầu ra phân biệt AVAILABLE/N_A/MISSING/BLOCKED và APPLICABLE/NOT_MEANINGFUL/NOT_APPLICABLE/UNKNOWN. Mẫu số không hợp lệ theo từng định nghĩa → N/A, không 0 hoặc vô cực; numerator âm có thể hợp lệ. Trust của ratio lấy theo input yếu nhất; C/D không dùng tính ratio mặc định theo policy admission.

### 12.2 Chính sách đặc thù phải giữ

- Cash Ratio strict 110/310, expanded thêm 120 có ID/flag riêng. Không coi tiền gửi kỳ hạn là tiền ngay mà không caveat.
- Receivables mặc định 131. Dùng 130 khi thiếu thực sự 131 hoặc người dùng chủ động chọn biến thể 130, cùng basis ở hai mốc; explicit 0 không fallback mặc định. Cảnh báo 130 nguyên văn phải lấy từ warning registry được duyệt (không tự viết lại). Thiếu opening dùng closing variant nếu policy cho phép, gắn caveat.
- Debt Ratio và D/E dùng tổng nợ 300; interest-bearing borrowing là reference metrics, không biến 15 thành 17 core. Lease/bond/borrowings không trùng components; missing không thành zero.
- ROA/ROE mặc định closing, average là variant. Consolidated ROE dùng parent profit/parent equity cùng quyền lợi, thiếu → unavailable. Không tự thay 400 theo trí nhớ.
- Per-period mặc định. Annualized riêng theo policy annualization (quarter×4, half-year×2, YTD×12/months nếu đủ điều kiện); không annualize margins/ICR/stock ratios; cảnh báo mùa vụ. TTM đủ bốn quý không chồng; không dùng số Q1 YTD hai lần. Ngưỡng năm chỉ dùng đúng basis.
- Holding/special family và inventory immaterial cần evidence theo applicability policy. Tính được nhưng NOT_MEANINGFUL không được xếp hạng, giải thích vì sao. Không hard-code doanh nghiệp hoặc mặc định ngành theo ticker.

### 12.3 Piotroski, xu hướng và assessment

Piotroski 9 thành phần F1–F9: ROA dương, CFO dương, ROA tăng, CFO > NI, leverage giảm, current ratio tăng, không phát hành thêm, gross margin tăng, asset turnover tăng. Mỗi thành phần 1/0/UNAVAILABLE. Annual default, same-quarter YoY hoặc TTM explicit. Output point present + unavailable + interval [score, score+unavailable], basis và evidence. Strict chỉ label nếu đủ 9 và policy label được duyệt; Useful >=7 và label policy approved. F7 dùng equity/capital roll-forward và evidence phù hợp, không suy cổ phiếu từ bảng nguồn đang conflict. Các định nghĩa basis F1/F3/F5 cần chốt theo PiotroskiPolicy trước release.

Trend/compare: hai kỳ comparable → change/delta; dưới 3 điểm không gọi xu hướng kéo dài. Series phải đúng interval/basis/scope/template/definition/revisions; không so quarter với YTD/year; restated bridge khi cần. Chỉ giải thích nguyên nhân biến động khi có note/context evidence; không suy quan hệ nhân quả từ tương quan. Derived values có calculation IDs.

Assessment giữ **POLICY_UNAPPROVED**: score, grade, bands, caps và aggregation không hoạt động; Ratio Kernel/Trend/Piotroski và Agent local vẫn phát triển độc lập. OCF14 chỉ có scoring membership tại Cash Flow; Liquidity display-only. OCF âm một kỳ không là âm kéo dài. Quy tắc triển khai duy nhất ở F.7; các số ngưỡng dưới đây chỉ là historical proposals chưa duyệt.

---

### 23.3 15 công thức và biến thể

| ID | Biểu thức chính (mã minh họa template minh họa) | Biến thể/cờ bắt buộc |
| --- | --- | --- |
| current_ratio | B01-100/B01-310 | denominator≤0→N/A |
| quick_ratio | (100−140)/310 | variant phụ `(110+120+130)/310` phải có ID riêng, không coi hai công thức luôn bằng |
| cash_ratio |110/310 | expanded `(110+120)/310`, warning120 không hoàn toàn cashlike |
| debt_ratio |300/280 | reference interest-bearing_debt/280, không chấm |
| debt_to_equity |300/400 | equity≤0→N/A+risk; reference borrowing/400 |
| interest_coverage |(B02-50+B02-24)/B02-24 | zero interest→NO_INTEREST_EXPENSE, không∞; có thể EBIT âm, không chặn numerator âm; holding dividend warning |
| inventory_turnover |B02-11/avg(B01-140 opening,closing) | inventory immaterial+evidence→N/A; raw calculation không được diễn giải như applicable |
| receivables_turnover |B02-10/avg(B01-131 opening,closing) | mặc định 131; 130 khi thiếu thật sự hoặc chọn variant tường minh; 131explicit0→N/A mặc định; 130 warning exact; intragroup services→NOT_MEANINGFUL |
| asset_turnover |B02-10/avg(B01-280 opening,closing) | holding→NOT_MEANINGFUL |
| gross_margin |B02-20/B02-10 | %display, không annualize |
| net_margin |B02-60/B02-10 | holding→NOT_MEANINGFUL, dividend flag |
| roa |B02-60/B01-280 closing | average biến thể riêng; quý chưa annualize không so ngưỡng năm |
| roe |B02-60/B01-400 closing (separate) | consolidated parent profit/parent equity từ template; average variant riêng |
| ocf_current_liabilities |CF20/B01-310 closing | giữ âm, period threshold matching, cổ tức CF investing warning |
| ocf_total_assets |CF20/B01-280 closing | giữ âm; %display |

---

### 7.2 Kho ngưỡng và phần chưa chốt

Threshold schema: `ratio_id`, definition/basis/period applicability, boundary decimal+inclusive flags, label/direction, source section, benchmark sample/date?, status=draft/approved, conflict notes. Không chấm chỉ số theo ngưỡng sai period, N/A, NOT_MEANINGFUL hoặc unapproved band.

| Ratio | Ngưỡng có trong file chỉ số | Vấn đề phải giữ rõ |
| --- | --- | --- |
| Current |<1 yếu;>1 đủ;1,5–2,5 “tốt nhất” | exactly1,>2,5 và mapping3band chưa đủ |
| Quick |<1 thiếu;>1 đủ | exactly1 chưa định nghĩa good/medium đầy đủ |
| Cash |<1 chưa đủ tiền ngay;>1 đủ | không có3band, không được gán cash<1 luôn mất khả năng thanh toán |
| Debt |0,5 cutoff rủi ro;0,4–0,6 “lý tưởng” | CONFLICTING; UNCLASSIFIED tại vùng chồng/hở theo score policy; chuyên gia duyệt |
| D/E |<1 an toàn;>1 rủi ro;1–2,5 “lý tưởng” | CONFLICTING; không áp ngành riêng hoặc ngưỡng ngân hàng |
| ICR |<1,5 yếu;1,5–3 vừa;>3 tốt | “<2 xem xét” là advisory,3–5 tối ưu không đổi3band |
| Inventory turnover |<3/năm thấp;>5 cao | khoảng[3,5] đề xuất medium, cần duyệt |
| Receivables turnover |<4 thấp;>7 cao;5–7 hợp lý | khoảng[4,5) chưa rõ, cần duyệt |
| Asset turnover |<1 thấp;>1,5 cao;1,2–2 tối ưu | khoảng và chồng không được tự thống nhất |
| Gross margin |<20% thấp;>40% cao;25–50% trung bình | overlap40–50, gap20–25 |
| Net margin |<5% yếu;5–15% vừa;>15% tốt | tương đối đầy đủ, inclusive endpoints explicit |
| ROA |<5%;5–10%;>10% | chỉ cùng time basis, không áp trực tiếp quý |
| ROE |<10%;10–15%;>15% | như ROA |
| OCF/current liabilities |<0,5;0,5–1;>1 | nguồn không nói annualization; cần approve matching policy |
| OCF/assets |<0,1;0,1–0,2;>0,2 | cuối file10–20% “tối ưu” khác>20% “mạnh” |

**Historical generic v0 proposal, không executable:** good100/medium50/weak0, trụ20%, band75/50, coverage ceil(2n/3)/3 trụ, equity cap, OCF/ICR cap từng được đề xuất nhưng chưa được phê duyệt. Không tạo active config từ các số này. Nguồn “file chỉ số” chưa có tài liệu authority kiểm chứng trong repository; catalog chỉ phục vụ review. F.7 là gate duy nhất trước activation.

### 7.3 Piotroski, trend, Assessment

`PiotroskiPolicy`: annual default/same_quarter_yoy/TTM; ROA basis; debt basis; comparable-period selector; label thresholds; min available9strict/7useful. `ComponentResult`: F1..F9, condition,0/1/UNAVAILABLE, reason,input IDs/formula, current/comparative values, confidence. Kết quả: earned score, available/unavailable count, min/max, label nullable, mode/basis, flags. F1 ROA>0; F2 CFO>0; F3 ΔROA>0; F4 CFO>NI; F5 long-term leverage giảm; F6 CR tăng; F7 không phát hành; F8 GM tăng; F9 ATO tăng. Không dùng31/12/2025 thay31/03/2025 cho F3/5/6/9 cùng-quý. F7 dùng capital roll-forward và giữ source-conflict warning nếu có.

`TrendResult`: comparable points with revisions/trust/gaps/restatements, period-to-period absolute/relative changes, direction/method/confidence+reasons; <3point không label trend; zero/negative baseline không ra percent growth gây hiểu sai, trả absolute change+N/A relative. Suggestion of cause phải có source fact/span, không causality từ tương quan.

`AssessmentResult`: contract trạng thái và contribution ledger theo F.7. Khi POLICY_UNAPPROVED: score/grade/caps=null, no bands/aggregation; Piotroski/Trend là output riêng. OCF14 contribution chỉ tại Cash Flow, Liquidity là display reference không điểm/weight. Không giả confidence là xác suất.

---

## F. Chính sách chính xác và case kiểm thử

### F.1 Mapping và variants

Mã trong catalog là minh họa template minh họa, không phải quy định chung cho mọi năm. Catalog thực cần authority/version/effective date/source evidence đã review. `TemplateRegistry` có required rows, signed children, no-code handling; `RuleRegistry` khai báo preconditions và tolerance từng rule, no executable config. Tính 15 core và hai reference leverage nếu đủ input; reference không tính score. Ratio ID/version và basis pinned.

Vòng quay phải thu: mặc định 131; có 131 explicit zero thì N/A, không fallback. Khi thiếu 131 thực sự hoặc người dùng **chủ động yêu cầu** variant 130 và policy cho phép thì dùng 130 với basis đồng nhất. 131 không đọc được/C/D không đồng nghĩa thiếu dòng có thể fallback; phải recovery hoặc unavailable. Cảnh báo `RECEIVABLES_BASIS_130` bắt buộc nguyên văn trong result, answer và export:

> Chỉ số vòng quay đang được tính dựa trên Tổng các khoản phải thu (130) thay vì Phải thu khách hàng (131)

Cash Ratio expanded 110+120 cảnh báo thành phần không hoàn toàn cashlike. ROA/ROE closing mặc định, average riêng; annualization tách variant. Holding criterion đề xuất khởi điểm: riêng + evidence phí nội bộ/đầu tư + cổ tức >50% LNTT dương; inventory/assets <0,1% cùng evidence dịch vụ mới xem xét immaterial. Không tự áp threshold nếu không đủ evidence. Generic profile chưa được phép phát hành grade, `POLICY_UNAPPROVED` cho tới corpus-run duyệt.

### F.2 Ví dụ oracle tổng hợp (synthetic, không là báo cáo thật)

| Input | Expected |
|---|---|
| 100=300, 310=150, 140=60, 110=45, 120=30 | current=2; quick=1.6; cash=0.3, expanded=0.5 (caveat) |
| 280=1000, 300=600, 400=400 | debt_ratio=0.6, D/E=1.5; reference borrowing unavailable nếu thiếu |
| NI=100, assets closing=1000 | ROA closing=0.1; không gắn annual band cho quý |
| Revenue=200, 131 closing=0, 130 closing=80 | default receivables N/A, không thay 130 |
| 131 missing cả basis, 130 opening=40 closing=60, revenue=200 | fallback=4 lần kỳ thực, warning nguyên văn |
| A=1000, L=600, E=350 | validation FAIL; không tự tạo E=400 |
| A=1000, L=650, E=350 (hai candidate đọc sai bù trừ) | cân đối PASS không chứng minh đúng; cần độc lập nguồn |

### F.3 Piotroski và Trend

F1–F9 công thức phải version theo basis; F1 ROA dương, F2 CFO dương, F3 ROA tăng, F4 CFO>NI, F5 leverage giảm, F6 current ratio tăng, F7 không phát hành thêm, F8 gross margin tăng, F9 asset turnover tăng. Chốt chi tiết ROA/F5/basis bằng oracle trước release; annual default, same-quarter YoY/TTM explicit. Không quy missing thành 0. Strict cần đủ 9; useful ít nhất 7 thì hiển thị interval và coverage, không gán band chưa duyệt. F7 chỉ dùng evidence vốn góp/share roll-forward phù hợp; giữ cảnh báo mâu thuẫn cổ phiếu. Trend cần ≥3 điểm comparable mới gọi xu hướng, 2 điểm chỉ delta; giải thích nguyên nhân có evidence, không suy diễn. Assessment separate confidence vs score, không chấm N/A/NOT_MEANINGFUL/unclassified/C/D, no double count OCF14; giữ modifiers Piotroski/Trend=0 tới review.

### F.4 Tests và nghiệm thu

Test từng ratio, zero/negative/missing/basis/precision/large numbers; no external call và không raw OCR; property test duplicate memo, sign, stock-flow join, quarter derivation/YTD, audit flag không suy từ verified. Mutation tests thay từng chữ số, swapped columns, hai lỗi bù trừ, missing operands, rounding, malformed template. Test source inconsistency không sửa nguồn. Test đổi mode/provider/pack không đổi kết quả cùng definition. Oracle synthetic là dev test; báo cáo thật tính tay do người có thẩm quyền xác nhận trước benchmark. Các công thức nghiệp vụ chưa được chuyên gia duyệt không tự gắn status approved.

## F.5 Kịch bản regression nghiệp vụ

| Kịch bản fixture | Kết quả kỳ vọng |
|---|---|
| Bảng giải trình triệu đồng, bảng chính VND | Unit context riêng theo bảng; scope và kỳ đúng |
| Công thức in thiếu toán hạng tỷ giá | Áp dụng rule đã duyệt theo template; giữ nhãn nguồn, INFO |
| Chi phí lãi vay lớn hơn chi phí tài chính do net FX | WARN; không ép dấu hoặc tự sửa |
| Số cổ phiếu mâu thuẫn vốn góp | Giữ source conflict; F7 cần capital roll-forward độc lập |
| Opening và comparative khác ngày hoặc basis | Không join khi chưa có bridge |
| Một chữ số sai ở ô nợ phải trả | Đọc lại đúng ô; phân biệt reading error và source inconsistency |

Các ca là kịch bản tổng hợp, không phải số liệu doanh nghiệp thật. Oracle phải độc lập với implementation.

### F.6 Admission predicate và dependency-aware validation

Nguồn canonical của **eligibility decision**; shape EvidenceSupportSet/ContextBinding ở DATA_MODEL D.5. Observation bất biến ghi engine/source; NormalizedCandidate là giả thuyết typed; AdmittedFact chỉ được tạo qua predicate bên dưới; DerivedCalculation chỉ từ admitted dependencies + approved definition. CandidateRepair không có quyền admit hoặc tạo source value.

Cho candidate c, admission yêu cầu đồng thời: current authorization + source integrity; ContextBinding RESOLVED và geometry/coverage đủ; numeric profile hợp lệ; selected support path đủ; applicable mandatory rules được đánh giá PASS hoặc WARN không-blocking theo approved rule; không unresolved BLOCK trong dependency closure; grade A/B được policy đã duyệt cấp. Accounting equality chỉ constraint sau reading, không thay support. C/D không Kernel hoặc official financial claim trong mọi mode; C chỉ source viewer/review, D quarantine/review theo quyền.

| Support path | Predicate tối thiểu |
|---|---|
| Clean native | Glyph/text source provenance + valid encoding + financial body/geometry/semantic proof; signature/admin text hoặc hidden OCR overlay không tự đủ. Overlay có ancestry thì áp OCR path |
| Independent OCR | Ít nhất hai origin readings từ recognizer weight ancestry độc lập hỗ trợ **chính candidate đã chọn**, cùng typed value/sign/source mark và resolved source/context binding. Rerun/backend/plane/resample/cache cùng ancestry không thêm independent vote; registry ancestry unknown → independence unproven |
| Authorized human evidence | Review action chỉ rõ value/sign/mark/binding/source region, reviewer authority, expected revision, reason + source refs; append-only và revalidation. Đây là path riêng, không OCR vote. Chỉ enable nếu human admission policy được owner duyệt; tự approve, chỉ xác nhận equality hoặc inherited consensus không đủ |

A/B phân hạng/calibration chi tiết còn draft, không gán A chỉ do PASS equation. Human confirm reading không xóa source inconsistency hoặc biến BLOCK thành PASS. Grade cùng support không miễn current authorization hay other rules.

Rule run ghi preconditions, input refs, `affected_scope`, output/dependency edges, mandatory-for-task, outcome + reason. Preconditions thiếu → NOT_EVALUATED; NOT_APPLICABLE cần proof applicability (không dùng để né thiếu dữ liệu). Với task t, tính closure từ requested outputs qua formula inputs, context/binding và required rule nodes; rule BLOCK fail/NOT_EVALUATED bắt buộc trong closure → block chính output đó và transitive dependents. WARN không-blocking giữ evidence/caveat; không tự phá fact khác.

| Tình huống | Publication và propagation bắt buộc |
|---|---|
| A001–A004/F001–F003 fail | Quarantine candidate/cell hoặc incompatible join; block các fact/outputs phụ thuộc, không toàn document nếu có closure tách biệt |
| B001/B002/B004–B008 fail hoặc mandatory chưa evaluated | Block involved total/children và outputs được template khai báo phụ thuộc accounting group; registry phải enumerate scope, không mặc định chỉ block total |
| B003 fail/unresolved | REJECTED B01 revision thuộc entity/scope/period đó; không analytics từ B01 này. B02/B03 độc lập có thể PARTIAL, nhưng cross-rule cần B01 không đủ |
| C001 thiếu B01 comparative | NOT_EVALUATED cho exact date/scope pair, block cash reconciliation/outputs yêu cầu cross-proof; không tự reject current B01 hoặc độc lập B02 |
| C002 hoặc other cross-rule | Scope là matched facts + period pair; annual/Q1 mismatch không áp equality. Cross-rule conflict block dependent outputs, không tự gán REJECTED mọi statement |
| D001/D002 conflict/restatement | Giữ revisions/conflict; selection policy ở DATA_MODEL D.7. Không cho selector chọn ngầm bản thuận lợi |
| F004 missing | Missing requirements theo task; independent admitted closure vẫn publish PARTIAL. Full task thiếu essential → unavailable/ABSTAIN |
| Unknown affected scope/graph cycle | Không publish group bị ảnh hưởng; invalid rule/config fail-closed, không suy scope rỗng để pass |

VERIFIED chỉ khi mọi applicable mandatory BLOCK trong **declared publication scope** có đủ input và PASS; PARTIAL ghi admitted subset + blocked/missing closure; REJECTED scope không analytics. Publish facts/issues/support/rule results/revision/outbox atomic theo DATA_MODEL D.3. Rule Registry phải có impact/dependency table reviewed theo template trước M3, với cases B003/C001/missing notes và hai lỗi bù trừ. Toàn bộ runtime verification NOT_RUN.

### F.7 Financial policy gates và Assessment readiness

M4 thực thi catalog §23.3 dưới policy synthetic. Kernel dùng manifest pin, version công thức, miền numeric được ghim và bằng chứng từng input. F1/F3/F5/F7 vẫn chờ chốt policy. Assessment trả `POLICY_UNAPPROVED` với score/grade/caps/aggregation rỗng. [Kết quả kiểm chứng M4](../artifacts/m4/M4_IMPLEMENTATION_REPORT.md)

**Cập nhật thực thi F.6 trong M3 synthetic (28/11/2026).** Các case đã chạy, template/rule subset, synthetic-human grant và hạn chế nguồn thật được ghi trong [hồ sơ M3](../artifacts/m3/M3_IMPLEMENTATION_REPORT.md). Đánh giá trên mẫu kế toán thực và grading calibration vẫn chờ expert/owner.

**As-Reported B01 v1.0.** F.6 yêu cầu đủ sáu ô quan sát được trong đúng một kỳ đã cấp quyền, hai checkpoint OCR đã commit, literal trùng khớp với lineage độc lập và exact VAS template/rule/numeric/definition pins. B003 đối soát đúng `270=100+200`, `440=300+400` và `270=440` trên số in với tolerance 0. `300` là tổng nợ phải trả trong công thức `debt_ratio`. Snapshot, phép tính và receipt ghi basis theo báo cáo cùng uncertainty trước khi trình bày. Lượt có giá trị xung đột, thiếu toán hạng hoặc tổng sai dừng trước publication. [Consumer F.6](../src/finagent/financial_validation.py) · [Kiểm thử](../tests/test_as_reported.py)

15 IDs ở §23.3 là design catalog; trước M4 mỗi executable definition phải có concept selectors/template authority, variant ID/version, period/scope/beneficial-interest basis, units, completeness/missing/zero/negative-denominator semantics, rounding/profile, applicability và independent checked oracle. Chưa chốt definition → chỉ disable definition/variant đó, không chặn foundation. F1/F3 ROA basis, F5 numerator/denominator leverage và F7 issuance/treasury/split/bonus/roll-forward rules chưa approved → component UNAVAILABLE/POLICY_UNAPPROVED với reason; không giả 0 hoặc dùng core ROA default làm policy Piotroski. Label policy riêng chưa approved → label=null.

Assessment có hai readiness độc lập: structural pack hợp lệ và scoring policy được duyệt. Generic pack structural tồn tại không cho phép phát grade; không phụ thuộc ngược từ Kernel/Trend/Agent sang Assessment. Khi policy chưa approved, trả POLICY_UNAPPROVED với ratio evidence nếu được yêu cầu, score/grade/caps/aggregation=null. Không tính ngầm score nội bộ rồi ẩn grade.

OCF14 membership có khóa unique (policy, ratio, scoring owner): Cash Flow duy nhất; Liquidity chỉ display reference, weight=not-applicable, không numerator/denominator scoring contribution. Export ledger chỉ ghi một scoring contribution và reference display khác. Một kỳ OCF âm chỉ risk flag có period; “kéo dài” cần Trend ≥3 comparable periods và approved duration predicate, chưa có thì không phát assertion/cap đó. ICR1.5 và mọi band/cap/coverage/weight ở historical proposal không active.

Trước M8 activation owner/expert phải duyệt: membership từng trụ, handling N/A/NOT_MEANINGFUL/missing/unclassified, fixed coverage denominator, renormalization, weights/bands/tie boundaries, cap preconditions + priority, aggregate formula, modifiers và checked oracles/corpus evaluation scope. Thiếu một phần → Assessment feature disabled; không chặn ratios/Trend/local Agent. Template/threshold nguồn hiện chưa kiểm chứng: không gọi catalog này là chuẩn kế toán/đánh giá đã xác nhận (ASSUMPTIONS R08/R09).

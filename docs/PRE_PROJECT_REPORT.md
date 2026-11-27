# FINAGENT
## Báo cáo tiền dự án và đặc tả kiến trúc định hướng triển khai v3.0

**Tên hệ thống:** FinAgent — Evidence-first Autonomous Financial Intelligence Agent  
**Ngày:** 27/11/2026  
**Trạng thái:** Master Design Package 3.0 — định hướng greenfield đã chọn; M0.01 design resolution; kỹ thuật chi tiết còn PROPOSED theo gate
**Phạm vi:** Backend, OCR chồng OCR thích ứng, tài chính định lượng, truy xuất chứng cứ, Agent tự điều phối công cụ, bảo mật, kiểm thử và mở rộng.  
**Mục đích:** Tổng quan sản phẩm và rationale; canonical contracts tại tài liệu chuyên trách theo README. M0.01 design resolution dùng review đã có, không yêu cầu review tổng thể lặp lại. Không phải báo cáo đã triển khai hoặc đã đạt KPI.

> **Định hướng sản phẩm:** FinAgent sử dụng OCR mã nguồn mở đa tầng, kiểm chứng độc lập và tối ưu toàn hệ thống. Phát triển theo năng lực với fixture và mẫu dev được kiểm; benchmark độc lập bắt buộc trước công bố chất lượng. Không tự huấn luyện OCR từ đầu nếu chưa chứng minh nhu cầu.


> **Quy tắc áp dụng:** Báo cáo tổng hợp không ghi đè tài liệu chuyên trách. Xem [README](../README.md) để xác định chủ sở hữu hợp đồng và [ASSUMPTIONS](ASSUMPTIONS.md) để biết quyết định còn mở. M0–M9 là lộ trình phát triển.

### Quy ước đọc

- **[ĐỊNH HƯỚNG]**: mục tiêu sản phẩm đã xác định.
- **[ĐỀ XUẤT]**: lựa chọn mới của báo cáo này, chưa phải phê duyệt kỹ thuật.
- **[CẦN XÁC MINH]**: chưa có chứng cứ, source code, dữ liệu thật, giấy phép, số đo hoặc phê duyệt đủ để kết luận.
- **MUST / SHOULD / MAY**: bắt buộc đối với baseline đề xuất / khuyến nghị / tùy chọn; chỉ trở thành cam kết dự án sau phê duyệt. Các số mục tiêu là target, không phải kết quả.

## Mục lục

1. Tóm tắt điều hành và triết lý sản phẩm
2. Phạm vi thiết kế và quyết định khởi tạo
3. Phạm vi, đối tượng, yêu cầu và tiêu chí thành công
4. Kiến trúc tổng thể và ranh giới trách nhiệm
5. Kiến trúc OCR chồng OCR thích ứng
6. Lựa chọn engine và chiến lược tích hợp
7. Pipeline đọc tài liệu và bảng tài chính
8. Điều phối, tối ưu tài nguyên, caching và khả năng chịu lỗi
9. Kiểm chứng OCR, sửa ứng viên và human-in-the-loop
10. Canonical model, persistence và quản trị revision
11. Template Registry, Validation Rule Registry và ngữ nghĩa kế toán
12. Analytics Kernel, Ratio Registry, Piotroski, Trend và Assessment
13. Retrieval, RAG và Evidence Store
14. Agent Core: công cụ, planning, tự kiểm tra và trạng thái
15. Evidence Gate, AnswerSet và Output Verifier
16. LLM Gateway và riêng tư
17. API, job orchestration, CLI và UI tương lai
18. Bảo mật, dữ liệu, license, hạ tầng và deployment
19. Kiểm thử, benchmark độc lập và tiêu chuẩn nghiệm thu
20. Lộ trình phát triển, gate phát triển, backlog và Definition of Done
21. Mở rộng theo ngành và Multi-agent
22. Rủi ro, vận hành, các ADR cần phê duyệt và kết luận
23. Phụ lục hợp đồng, quy tắc và dữ liệu

---

## 1. Tóm tắt điều hành và triết lý sản phẩm

FinAgent là hệ thống Agent phân tích báo cáo tài chính doanh nghiệp, tập trung vào doanh nghiệp Việt Nam. Hệ thống nhận tài liệu (ban đầu PDF native/scan/lai, sau đó Excel, Word, text và URL có kiểm soát), nhận diện cấu trúc và số liệu, hiểu kỳ/đơn vị/phạm vi, đối chiếu quy tắc kế toán, lưu dữ liệu chuẩn cùng bằng chứng, tính toán tất định, tìm chứng cứ và trả lời câu hỏi có kiểm chứng. Từ một câu hỏi, Agent được quyền chọn công cụ đọc, kiểm tra, tính toán và truy xuất trong phạm vi chính sách; không được tự điền số thiếu, tự sửa nguồn, hay tự cho phép mình bỏ qua bộ kiểm tra.

Điểm khác biệt không phải một OCR mới, cũng không phải một chatbot được nối với PDF. Tài sản công nghệ riêng gồm: (1) OCR Orchestrator điều phối các engine cục bộ, (2) hiểu cấu trúc tài chính và định danh từng fact, (3) tự phát hiện và xử lý xung đột bằng bằng chứng, (4) Ratio/Analytics Kernel tất định, (5) Agent Core có giới hạn hành động và (6) Evidence Gate + Output Verifier. OCR là công cụ đọc; bằng chứng, canonical và kernel là nguồn số; Agent chịu trách nhiệm lập kế hoạch và giải thích.

**OCR chồng OCR** được định nghĩa là nhiều đường đọc cùng một vùng nguồn hoặc các vùng liên quan, với các vai trò khác nhau: đọc chính, đối chiếu độc lập, hiểu cấu trúc, đọc lại vùng nghi vấn và xác thực. Không phải chuyển chuỗi OCR đầu tiên vào OCR tiếp theo; không phải bắt tất cả engine chạy cho tất cả trang. Mỗi đường đọc phải bắt đầu từ tài liệu/ảnh nguồn (hoặc biến thể tiền xử lý có lineage), lưu ứng viên riêng và lý do chọn. Kết quả cuối chỉ được sử dụng khi đủ bằng chứng theo chính sách.

Bản v3 đề xuất hai vòng phát triển tách biệt: **build capability** bằng fixtures, tài liệu phát triển thật có quyền và kiểm thử nhỏ; **prove capability** bằng benchmark độc lập đã khóa cohort, nhãn đối chiếu và quy trình chấm trước khi đo. Việc trì hoãn Gold quy mô lớn không miễn kiểm thử, không chuyển candidate thành truth, không làm dữ liệu từ OCR tự xác nhận chính nó.

### 1.1 Các bất biến cốt lõi

| ID | Bất biến | Hệ quả thiết kế |
|---|---|---|
| INV-01 | Mỗi số tài chính xuất ra gắn fact_id hoặc calculation_id và đúng entity, kỳ, scope, measure, unit, basis | Không lấy số từ trí nhớ LLM hoặc văn bản sinh |
| INV-02 | Không tự sửa số để cân đẳng thức | Chỉ chọn ứng viên thực sự quan sát từ nguồn, hoặc review có audit |
| INV-03 | Thiếu chứng cứ thiết yếu → fail-closed | CAVEATS cho phần có nguồn, ABSTAIN phần không đủ |
| INV-04 | Số liệu/ảnh/văn bản báo cáo runtime ở cục bộ | OCR/VLM/embedding/rerank không ra provider API |
| INV-05 | Phân biệt reading, structure, semantic, source inconsistency, policy failure | Không gộp mọi lỗi vào OCR confidence |
| INV-06 | Mọi tool dùng context do server cấp; mọi sink qua Verifier | Không có đường tắt qua UI, export, CLI hoặc SSE |
| INV-07 | Tài chính dùng integer/Decimal; zero/dash/blank/missing/derived tách biệt | Không float, không ép thiếu thành 0 |
| INV-08 | Revision append-only, snapshot cố định, tenant và tier kế thừa | Truy vết tái lập, chống lẫn dữ liệu và ghi đè |
| INV-09 | Model-agnostic, CPU-first, GPU-optional, local-first | Thay engine không đổi canonical/ratio semantics |
| INV-10 | Không tuyên bố năng lực chỉ từ fixture, agreement hoặc accounting pass | Đo trên dữ liệu độc lập; công bố coverage và lỗi không cờ |
| INV-11 | Mode, provider, sector pack, tin tức không đổi số đã tính theo cùng định nghĩa | Chỉ đổi lựa chọn hợp lệ/diễn giải/độ phủ và đánh giá |
| INV-12 | Mọi vòng gọi công cụ/OCR có budget và điều kiện dừng | Hết tài nguyên → trạng thái thiếu hoặc review, không giảm chuẩn để trả số |

## 2. Phạm vi thiết kế và quyết định khởi tạo

### 2.1 Nguyên tắc phát triển

FinAgent là dự án độc lập. Phát triển theo vertical slice, từ tài liệu đến fact có provenance, phép tính tất định và câu trả lời được kiểm chứng. Native extraction ưu tiên khi đạt kiểm tra chất lượng; OCR đa tầng dùng theo nhu cầu, không chạy tất cả engine cho mọi trang. CPU-first, GPU-optional, local-first, model-agnostic. Agent lập kế hoạch nghiệp vụ; OCR Orchestrator điều phối engine và tài nguyên.

### 2.2 Quản trị đặc tả

Đặc tả chuyên trách có thẩm quyền theo README. M0 xác nhận phạm vi, contracts, registry, cấu hình, threat model và kế hoạch kiểm thử. Tham số tài nguyên, model, ngưỡng confidence, công thức/biến thể và phạm vi mẫu biểu cần kiểm chứng tương ứng. Thay đổi bất biến, công thức, bảo mật hoặc schema qua ADR và phê duyệt.

### 2.3 Trạng thái khởi tạo

Đã có review/profile Development Reference, M0.01 design resolution và M0.02–04 foundation contracts/validators/tests thực. Chưa có OCR/financial admission/Kernel/Agent, qualified model artifact, benchmark/performance hoặc OS worker proof. [PROGRESS](../PROGRESS.md) và [foundation report](../artifacts/foundation/M0_FOUNDATION_IMPLEMENTATION_REPORT.md) ghi implementation scope, schema status và owner gate. Các KPI là mục tiêu, không phải kết quả. Build/dev/regression/holdout tách biệt; không yêu cầu corpus lớn trước khi viết code, nhưng không được bỏ kiểm thử hoặc công bố chất lượng trước nghiệm thu độc lập.

## 3. Phạm vi và tiêu chí sản phẩm

### 3.1 Persona và use case

Người dùng ban đầu: nhà phân tích, nhà nghiên cứu hoặc người học tài chính cần đọc BCTC, tính chỉ số, so sánh nhiều kỳ cùng doanh nghiệp, xem nguồn, biết thiếu dữ liệu và phát hiện bất nhất. Admin thiết lập quyền/giới hạn, reviewer xử lý ô nghi vấn, operator theo dõi job. Một người có thể giữ nhiều vai trò trong nghiên cứu nội bộ, nhưng quyền nghiệp vụ vẫn tách.

| Priority | Use case | Đầu ra đúng |
|---|---|---|
| P0 | Nạp PDF native/scan/lai | job_id, trạng thái từng trang, nguồn và lỗi rõ |
| P0 | Đọc B01/B02/B03 đúng template, scope, kỳ, đơn vị | CanonicalSnapshot hoặc PARTIAL/REJECTED, fact provenance |
| P0 | Tính 15 ratio, Piotroski, so sánh kỳ | Công thức, input IDs, basis, availability, warning |
| P0 | Hỏi số liệu, đối chiếu số người dùng nêu | ANSWER/CAVEATS/ABSTAIN và dẫn chứng |
| P0 | Agent đọc lại ô nghi vấn, truy source crop | RepairProposal hoặc ReviewCase; không ghi đè nguồn |
| P0 | Hoạt động khi không có API LLM | Local intent/template, kết quả cùng kernel và gate |
| P1 | Thuyết minh B09, hỏi đáp trích xuất, cross-note | Source spans và note refs; không coi mọi số trong chunk là fact |
| P1 | Excel/Word, URL chính thức, text, export JSON/MD/XLSX | Cùng normalization, validation, quyền và Verifier |
| P1 | Assessment generic khi policy đã được duyệt | Score contributions + coverage + confidence + disclaimer |
| P2 | Gói ngành, peer benchmark, local VLM, multi-agent, UI hoàn chỉnh | Sau core, qua extension points và gate riêng |

### 3.2 Không thuộc core

Ngân hàng/chứng khoán/bảo hiểm/IFRS đầy đủ, doanh nghiệp nhỏ với mẫu chưa xác minh, dự báo giá, khuyến nghị mua bán, định giá dựa giá thị trường, free SQL/code tools, crawling tự do, huấn luyện trên dữ liệu riêng tư, multi-agent runtime và remote OCR. Nhận diện họ báo cáo không hỗ trợ rồi từ chối hoặc cảnh báo, không ép sang mẫu corporate. Tài liệu hỗ trợ phân tích, không thay kiểm toán hoặc tư vấn đầu tư.

### 3.3 Yêu cầu phi chức năng

- Đúng trước nhanh: tối ưu trên Pareto accuracy/coverage/silent-error/resource/latency, không lấy speed để hạ trust.
- Kiểm toán: source hash, physical page và printed label, bbox, transform, candidates, engine version, policy/version, rule run, snapshot, tool trace, receipt. Không log suy nghĩ nội bộ LLM.
- Reproducibility: pin engine/weights/config/locale, deterministic seeds cho sampling, test fixtures, môi trường và kết quả.
- Portability: Windows CPU là đường đầu; Linux container theo contract, không gọi là supported trước smoke/integration thật; GPU optional.
- Failure transparency: nêu lỗi, thiếu dữ liệu, budget, source conflict; không silent truncate, silent downgrade hoặc auto-publish.
- Extensibility: ports, registry khai báo, bounded AST, schema-first, không import vòng.

## 4. Kiến trúc tổng thể

[ARCHITECTURE](ARCHITECTURE.md) A/§4/§5: module ports/import boundaries và modular monolith + isolated workers; hai orchestrator có trách nhiệm riêng. §11.6 là canonical job/attempt/cancel contract.

## 5. OCR chồng OCR thích ứng

[OCR_ARCHITECTURE](OCR_ARCHITECTURE.md) §5: T0–T5 theo năng lực, native body coverage, independent reading và finite recovery. Không chạy mọi tier cho mọi trang.

## 6. Engine selection và qualification

[OCR_ARCHITECTURE](OCR_ARCHITECTURE.md) §6/O.5: pretrained candidates, artifact/weights ancestry, candidate khác qualified, OS/backend/resource evidence. Paddle Mobile/Tesseract chưa qualified.

## 7. Pipeline tài liệu và bảng

[OCR_ARCHITECTURE](OCR_ARCHITECTURE.md) §7/O.4: composed rendering, planes/clip/dims/DPI; [DATA_MODEL](DATA_MODEL.md) D.2/D.5: geometry và ContextBinding cấp document→row/column/subtable.

## 8. Resource scheduling, cache và failure

[OCR_ARCHITECTURE](OCR_ARCHITECTURE.md) §8/O.5: aggregate envelope/leases/search; [ARCHITECTURE](ARCHITECTURE.md) §11.6: fence và cancel. Cache/resample/plane/backend cùng weights không tạo votes.

## 9. Verification, repair và human review

[FINANCIAL_KERNEL_DESIGN](FINANCIAL_KERNEL_DESIGN.md) F.6 là **nguồn duy nhất của admission predicate/rule impact**; [OCR_ARCHITECTURE](OCR_ARCHITECTURE.md) §9 mô tả quality/recovery. Equality không sinh giá trị; C chỉ viewer/review, C/D không financial output dù Useful; human evidence path riêng.

## 10. Canonical model và persistence

[DATA_MODEL](DATA_MODEL.md) §10/D: Observation/Candidate/AdmittedFact/Calculation, finite numeric D.6, snapshot manifest D.7, assertions/precision D.8. D.3 atomic revision/publication/outbox; không trộn kỳ/measure/scope/source revisions.

## 11. Templates, rules và accounting semantics

[FINANCIAL_KERNEL_DESIGN](FINANCIAL_KERNEL_DESIGN.md) §11/§23.2/F.6: template authority/effective dates, signed rollups/memo/completeness, dependency-aware BLOCK và NOT_EVALUATED. Catalog minh họa không tự là approved template.

## 12. Financial Kernel, Piotroski, Trend và Assessment

[FINANCIAL_KERNEL_DESIGN](FINANCIAL_KERNEL_DESIGN.md) §12/§23.3/F.1–F.7 giữ 15 IDs/variants và cảnh báo nguyên văn. Assessment POLICY_UNAPPROVED không score/bands/caps/aggregation, không chặn core; OCF14 chỉ Cash Flow score, Liquidity display-only. Một kỳ âm không prolonged.

## 13. Retrieval và evidence

[AGENT_CORE_DESIGN](AGENT_CORE_DESIGN.md) §13/A.2 và [DATA_MODEL](DATA_MODEL.md) D.8: structured numeric lookup/BM25 local, typed text eligibility, raw numeric quote không né admission.

## 14. Agent planning, tools và recovery

[AGENT_CORE_DESIGN](AGENT_CORE_DESIGN.md) §14/A.1/A.5: local state machine, typed tools, shared parent budget, verify_user_claim local, no-progress stop và snapshot recompute. Terminal run không bị late job sửa.

## 15. Evidence Gate và verified outputs

[AGENT_CORE_DESIGN](AGENT_CORE_DESIGN.md) §15/A.4: Typed Semantic Claims, Closed Draft Grammar, mandatory offline OutputValidator/local renderer/final verifier, authoritative server receipt; mọi financial sink kể cả direct structured endpoints/export.

## 16. External LLM Gateway

[LLM_GATEWAY_DESIGN](LLM_GATEWAY_DESIGN.md) §16/G.5: hai task intent/compose mù giá trị, typed whitelist, account-scoped atomic quota/uncertain usage ledger, local fallback. Provider live gate M7; không SDK dependency của pure core.

## 17. API, jobs, CLI và UI

[ARCHITECTURE](ARCHITECTURE.md) §17/§23.5/§11.2–11.6/C; [UI_UX_DESIGN](UI_UX_DESIGN.md) §3–4: current ACL, verified financial artifact, distinct raw viewer/review. Office formula-cache policy ở ARCHITECTURE A.4, deferred M7.

## 18. Security, rights và deployment

[SECURITY_POLICY](SECURITY_POLICY.md) §18/S.4–S.6: current auth khác pinned calculation policy, OS-level restrictions, inert source/citations, purpose-specific rights/derivatives. Chưa có runtime enforcement/production-ready evidence.

## 19. Testing và independent benchmark

[EVALUATION_DESIGN](EVALUATION_DESIGN.md) §19/E.4: tiny checked build/dev fixtures, independent holdout M8, one-to-one census và frozen status/value denominators, autonomous/assisted riêng. [RESOLUTION_MATRIX](RESOLUTION_MATRIX.md) giữ RDP scenarios NOT_RUN.

## 20. Roadmap và DoD

[DEVELOPMENT_PLAN](DEVELOPMENT_PLAN.md) §20/P giữ work IDs; P.3 giữ reference use-plan; P.4 giao tiếp scope M0.02–04, subset common contracts và acceptance. M3 atomic/outbox, M5 offline validator, M7 hardening; owner nghiệm thu M0 riêng.

## 21. Extensions

[EXTENSION_DESIGN](EXTENSION_DESIGN.md) §21/X: EP1–EP14 và D1–D14 là future capability catalog. Structural generic readiness riêng approved scoring; không thêm framework/model/training requirement M0/M1/M2.

## 22. Risks và decisions

[ASSUMPTIONS](ASSUMPTIONS.md) §1/§3/§22.1 giữ decision/risk register duy nhất; [ADR index](adr/README.md) tách owner-confirmed direction với PROPOSED execution details; [Resolution Matrix](RESOLUTION_MATRIX.md) giữ disposition/acceptance/gates. Mọi runtime verification NOT_RUN, không tự approve/release.

## 23. Phụ lục kỹ thuật — canonical catalogs

M0.01 bỏ bản sao bảng hợp đồng trong báo cáo tổng hợp; nội dung chi tiết giữ tại các chủ sở hữu dưới đây, tránh drift. Các catalog vẫn là design proposals/illustrations theo approval status tại nguồn, không tự thành schema/policy executable.

| Mục | Nguồn duy nhất |
|---|---|
| 23.1 Schema catalog | [DATA_MODEL §23.1/D.4](DATA_MODEL.md); subset M0.03 tại [DEVELOPMENT_PLAN P.4.2](DEVELOPMENT_PLAN.md) |
| 23.2 Accounting rules | [FINANCIAL_KERNEL_DESIGN §23.2/F.6](FINANCIAL_KERNEL_DESIGN.md) |
| 23.3 Fifteen formulas/variants | [FINANCIAL_KERNEL_DESIGN §23.3/F.1/F.7](FINANCIAL_KERNEL_DESIGN.md) |
| 23.4 Sixteen tools + local verify operation | [AGENT_CORE_DESIGN §23.4/A.5](AGENT_CORE_DESIGN.md) |
| 23.5 HTTP/jobs/events | [ARCHITECTURE §23.5/§11.6](ARCHITECTURE.md) |
| 23.6 EP1–EP14 và D1–D14 | [EXTENSION_DESIGN §23.6/X](EXTENSION_DESIGN.md) |
| 23.7 Ownership/authority | [README §2](../README.md) |

### 23.8 Nguồn kỹ thuật ngoài — historical references, chưa xác minh lại

Các URL sau có sẵn trong baseline đầu vào. Phiên M0.01 này **không gọi external API/web**, không xác minh capability hiện hành, license, version hoặc accuracy từ các links này. Khi chọn actual dependencies/artifacts ở milestone tương ứng cần evidence hiện hành; không dùng tên engine/URL làm qualification.

- [PaddleOCR PP-OCRv5 multilingual recognition](https://www.paddleocr.ai/main/en/version3.x/algorithm/PP-OCRv5/PP-OCRv5_multi_languages.html)
- [PaddleOCR local OCR deployment](https://www.paddleocr.ai/latest/en/version3.x/inference_deployment/local_inference/cpp/OCR.html)
- [PaddleOCR PP-StructureV3](https://www.paddleocr.ai/latest/en/version3.x/pipeline_usage/PP-StructureV3.html)
- [RapidOCR repository](https://github.com/rapidai/rapidocr)
- [RapidOCR model license manifest](https://github.com/RapidAI/RapidOCR/blob/main/python/MODEL_LICENSES.md)
- [Docling model catalog](https://github.com/docling-project/docling/blob/main/docs/usage/model_catalog.md)
- [Docling OCR configuration](https://github.com/docling-project/docling/blob/main/docs/concepts/OCR.md)
- [Tesseract code license](https://github.com/tesseract-ocr/tesseract/blob/main/LICENSE)

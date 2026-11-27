# FINAGENT
## Báo cáo tiền dự án và đặc tả kiến trúc định hướng triển khai v3.0

**Tên hệ thống:** FinAgent — Evidence-first Autonomous Financial Intelligence Agent  
**Ngày:** 27/11/2026  
**Trạng thái:** Master Design Package 3.0 — định hướng greenfield đã chọn; baseline kỹ thuật chờ duyệt tại M0  
**Phạm vi:** Backend, OCR chồng OCR thích ứng, tài chính định lượng, truy xuất chứng cứ, Agent tự điều phối công cụ, bảo mật, kiểm thử và mở rộng.  
**Mục đích:** Tài liệu gốc để thiết kế repo mới, chia milestone, giao việc cho coding agent, review kiến trúc và nghiệm thu. Không phải báo cáo đã triển khai hoặc đã đạt KPI.

> Quyết định định hướng mới: xây dựng FinAgent từ đầu về mặt hiện thực, kế thừa những thiết kế tốt đã có; dùng OCR mã nguồn mở theo nhiều tầng, nhiều đường đọc có kiểm chứng và tối ưu toàn hệ thống. Không lấy việc hoàn thành nhãn vàng quy mô lớn làm điều kiện bắt đầu viết Agent. Không chuyển source code, database, Git history, môi trường, candidate hoặc frozen manifests cũ sang repo mới. Không hạ tiêu chuẩn xác thực tài chính, không tự nhận đã vượt GO0 cũ, không thay thế benchmark độc lập bằng tự kiểm tra.


> **Quy tắc áp dụng trong package:** Đây là tài liệu tổng hợp, không phải một đặc tả độc lập có quyền ghi đè các file chuyên trách. Đọc [README](../README.md) để biết chủ sở hữu từng hợp đồng và [ASSUMPTIONS](ASSUMPTIONS.md) để biết quyết định/giả định còn mở. Các từ GO0, Phase0–6, A-ID và frozen/1 trong phần đối chiếu chỉ là lịch sử nguồn, không phải cổng hoặc file hiện có của repo mới. Không nhập lại code, database, fixture gold, hay schema manifest cũ. M0–M9 là lộ trình duy nhất của v3.0.

### Quy ước đọc

- **[KẾ THỪA]**: quyết định/thiết kế đã ghi trong hồ sơ nguồn; ưu tiên hồ sơ điều chỉnh mới hơn khi có mâu thuẫn.
- **[ĐỊNH HƯỚNG MỚI]**: yêu cầu mới nhất của chủ dự án trong trao đổi về xây dựng lại và OCR đa tầng.
- **[ĐỀ XUẤT]**: lựa chọn mới của báo cáo này, chưa phải phê duyệt kỹ thuật.
- **[CẦN XÁC MINH]**: chưa có chứng cứ, source code, dữ liệu thật, giấy phép, số đo hoặc phê duyệt đủ để kết luận.
- **MUST / SHOULD / MAY**: bắt buộc đối với baseline đề xuất / khuyến nghị / tùy chọn; chỉ trở thành cam kết dự án sau phê duyệt. Các số mục tiêu là target, không phải kết quả.

## Mục lục

1. Tóm tắt điều hành và triết lý sản phẩm
2. Cơ sở tài liệu, quyết định giữ lại và xung đột phải giải quyết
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
20. Lộ trình rebuild, gate phát triển, backlog và Definition of Done
21. Mở rộng theo ngành và Multi-agent
22. Rủi ro, vận hành, các ADR cần phê duyệt và kết luận
23. Phụ lục hợp đồng, quy tắc, dữ liệu và đối chiếu tài liệu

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

## 2. Cơ sở tài liệu và xử lý xung đột

### 2.1 Nguồn tài liệu đã đọc

| Mã | Tài liệu | Vai trò |
|---|---|---|
| S1 | Báo cáo tiền dự án FinAgent – Hệ thống Agent phân tích báo cáo tài chính.md, v2.0, 28/10/2026 | Mục tiêu, S0–S10, tài chính, Agent, KPI, roadmap |
| S2 | Báo cáo 2 Hướng phát triển FinAgent sau khi hoàn thành core.md, 28/10/2026 | EP1–EP12, D1–D14, ngành và multi-agent |
| S3 | ARCHITECTURE.md, core-design/1, gồm bổ sung Phase1a và Gold/3 | Hợp đồng backend, 14 schema frozen, API, trạng thái và hiện thực ghi nhận |
| S4 | ASSUMPTIONS.md, A01–A90 có khoảng trống theo ID, D-GW, D-SCH, D-DATA, bổ sung tới 06/11/2026 | Quyết định duyệt, giả định mở, xung đột, gate GO0 |
| S5 | LLM_GATEWAY_DESIGN.md, 01/11/2026, §§0–20 | Thiết kế provider Gateway, lỗi, quota, egress, fallback và đề xuất |
| S6 | Định hướng chủ dự án trong trao đổi hiện tại (27/11/2026) | Rebuild, OCR chồng OCR mã nguồn mở, tối ưu, capability-first rồi benchmark |

Thứ tự ưu tiên: yêu cầu định hướng mới nhất đối với phạm vi rebuild; quyết định đã duyệt tại S4/S3 đối với nghiệp vụ và bảo mật; S1/S2/S5 đối với phần chưa bị thay thế. Nếu yêu cầu mới ảnh hưởng bất biến hoặc gate cũ, lập ADR và xin duyệt, không diễn giải mặc nhiên đã thay toàn bộ chính sách. Hồ sơ nguồn giữ nguyên. Các trích yếu ở báo cáo này dùng số mục và A-ID để truy lại.

### 2.2 Những gì nên giữ, thay hoặc chưa quyết

| Chủ đề | Hồ sơ cũ | Baseline v3 đề xuất |
|---|---|---|
| OCR | S1 §5 native-first, OCR đa engine, >=2 lượt độc lập cho ô OCR | Giữ nguyên độ chặt, thêm route động theo vùng, resource scheduler, lineage group, lazy load và giới hạn escalation |
| Tự huấn luyện | S1 §24.7 dự kiến huấn luyện thành phần nhỏ | Chưa huấn luyện OCR từ đầu; fine-tune chỉ khi số đo dev/benchmark chỉ ra nút thắt; không dùng holdout để tune |
| GO0 | S4 §§13–20 yêu cầu corpus/Gold trước Phase1, trạng thái NO_GO | ADR mới tách gate phát triển khỏi gate phát hành/benchmark. Không gọi GO0 cũ PASS; vẫn giữ nguyên nhãn và hồ sơ |
| Hai lượt độc lập | A07: ô OCR phải hai engine/đường đọc độc lập | Không bỏ lượt thứ hai khi chuẩn bị dùng fact OCR A/B; có thể batch/đọc theo yêu cầu, C/D giữ hạn chế |
| Confidence | S1 mức A có text sạch hoặc một đẳng thức; A06–A08 sửa cách hiểu | Không có bằng chứng độc lập thì không dùng đẳng thức để nâng C/D thành A/B; kiểm metadata, alignment, conflict trước |
| Dash | S1 coi gạch ngang là 0 hiển thị; S3/S4 yêu cầu đúng ngữ cảnh | Bảo toàn source mark, chỉ normalize thành explicit_zero nếu template/ý nghĩa ô xác nhận; EPS/N/A không ép 0 |
| VLM | Runtime ngoài bị cấm; local VLM tắt theo A47 | Optional local VLM ở milestone sau, cần ADR/cờ, chỉ đề xuất cấu trúc/ứng viên có nguồn; không làm trọng tài duy nhất |
| API LLM | S1 từng cho kết quả cuối ra ngoài; S5 có đề xuất with_values | D-GW-1/2/3 đã thay thế: chỉ value-blind, không with_values; không gửi đáp số, tài liệu, history mặc định |
| Agentic | S3 local state machine; 16 tools, không feedback tool raw vào model ngoài | Giữ single. Bổ sung recovery tools nội bộ qua orchestration; external intent không điều khiển OCR raw. Nếu muốn LLM local planner, thêm cờ và hợp đồng riêng sau khi baseline chạy |
| Ngưỡng tài chính | Generic v0 được duyệt cơ sở, A25–28 chờ corpus-run approval | Giữ POLICY_UNAPPROVED đến khi duyệt, không chế điểm hay ngưỡng mới |
| Schema | 14 nhóm frozen; canonical window có điều kiện | Repo mới thiết kế lại contract từ nghĩa nghiệp vụ; không nhập freeze/manifest cũ. Sau freeze mới, breaking qua ADR, version và migration nếu có dữ liệu thật |
| Quyền dữ liệu | D-DATA-USE-20261106 nội bộ phi thương mại | Giữ scope hẹp; không cấp quyền công bố, thương mại, egress hay tải nguồn mới |
| Phạm vi | Corporate, generic@1, backend/API/CLI trước | Giữ, mở rộng theo S2 sau core; UI tối thiểu phục vụ review khi cần, không ưu tiên trang trí |

### 2.3 Trạng thái lịch sử và điều không biết

S3/S4 ghi nhận đã freeze 14 schema, Phase0/GO0 còn NO_GO; Phase1a có native parser/renderer, normalizer và tooling review ở phạm vi giới hạn; Gold/3 chỉ tooling. Hồ sơ ngày 06/11 ghi A84-G3/A85-SOURCE/A90 được duyệt với quy trình một reviewer, nhưng không xác nhận completed review. Không lấy các bản ghi cũ làm trạng thái source code ngày hôm nay. Không có repo, PDF mẫu FPT, source crops, PLAN, TEST_PLAN, manifest frozen, dependency lock, kết quả chạy hoặc cấu hình máy trong năm file đính kèm. Không thể xác minh implementation, runtime, hashes của corpus hay số liệu FPT độc lập. Không sửa, xóa hoặc migrate dữ liệu cũ trong báo cáo này. Các file tham chiếu bên trong nguồn không tự được coi là đã đọc.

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

### 4.1 Kiến trúc logic

```mermaid
flowchart TD
    U[API CLI và UI tương lai] --> SEC[Auth Policy Resolver]
    SEC --> ING[Ingestion Gateway Job Coordinator]
    ING --> INS[Document Inspector và Page Router]
    INS --> N[Native PDF Office Text]
    INS --> O[Adaptive OCR Orchestrator]
    O --> WK[Local OCR Worker Pool]
    WK --> O
    N --> F[Observations và Layout Table Fusion]
    O --> F
    F --> M[Statement Understanding S6 S7]
    M --> V[Validator Reconciliation S8]
    V --> R[Bounded Recovery S9]
    R --> O
    R --> V
    V --> H[Review Service S10]
    H --> V
    V --> A[Canonical Admission]
    A --> C[Canonical Store Snapshots]
    F --> IDX[Local Document Index]
    A --> IDX
    C --> K[Analytics Kernel]
    IDX --> E[Hybrid Retrieval]
    SEC --> AG[Single Agent Core]
    AG --> T[Tool Registry]
    T --> K
    T --> E
    T --> RC[Recovery Controller]
    RC --> O
    AG --> G[Evidence Gate]
    G --> AS[Local AnswerSet]
    AS --> COMP[Template hoặc Value-blind Composer]
    COMP --> OV[OutputValidator]
    OV --> LR[Local Renderer]
    LR --> VER[Final Verifier]
    VER --> OUT[Verified Result Export]
    AG -. intent .-> GW[External LLM Gateway]
    COMP -. value blind .-> GW
    GW --> EG[EgressGuard]
    EG --> P[Allowed Providers]
```

Hai control plane tách biệt: **Agent Orchestrator** chọn mục tiêu nghiệp vụ/tool và quản lý evidence; **OCR Orchestrator** chọn engine, crop, preprocessing và tài nguyên. Agent không tải trực tiếp model, không gọi subprocess tùy ý. Job Coordinator là bên điều phối vòng validation/review/re-OCR và publish; tránh vòng import. Các đường đọc mới trả observations, không chọc thẳng vào canonical store.

### 4.2 Phân lớp và ranh giới

| Lớp | Module | Trách nhiệm |
|---|---|---|
| L0 | policy, security, contracts | ExecutionContext, PolicySnapshot, ACL, schema, EgressGuard, enums |
| L1 | ingestion, jobs, media | Nhận file, hash, kiểm tra an toàn, render, job/checkpoint |
| L2 | router, extraction, ocr | Page/cell routing, native extraction, OCR adapters, table structure, provenance |
| L3 | statements, validation, review | Period/scope/unit, template mapping, rules, candidate repair, human review |
| L4 | store, evidence, retrieval | Immutable facts/revisions, snapshot, local blobs, BM25/vector |
| L5 | analytics | Pure Decimal ratios, Piotroski, trends, assessment |
| L6 | agent, tools, evidence_gate | Goal, plan, tool loop, recovery, Gate, AnswerSet, verify |
| L7 | llm_gateway, local_models | External intent/compose duy nhất; local inference riêng |
| L8 | api, cli, export | Entrypoints, verified output, authorized user actions |
| X | observability, eval, corpus, config | Trace, benchmark, policy registry, offline diagnostics |

**Import direction:** contracts/domain ports → domain services → adapters → bootstrap/composition root theo quan hệ phụ thuộc (services import contracts, adapters implement ports). Analytics không import OCR, provider, HTTP hoặc store implementation. Gateway không import AnswerSet/store/tools/teacher; local OCR và LLM cục bộ không qua external Gateway. Không package orchestration framework đa-agent trong core. Mọi registry từ disk/DB phải đi qua validation gate `registry.bundle` hoặc cổng versioned tương đương có ADR.

### 4.3 Kiến trúc deployment

Ban đầu modular monolith + worker processes có IPC typed, không microservices phân tán. API/CLI và local services ở process ứng dụng; OCR workers biệt lập theo engine hoặc runtime dependencies; DB local dev và PostgreSQL authoritative khi persistence thật; Redis optional ở dev, cần coordination atomic khi đa worker. Local CPU worker ưu tiên, GPU worker khi có. Các artifacts cục bộ có tenant ACL, không đặt trong public static path. Model bundle cài chủ động tại build/setup, không tải ngầm ở runtime.

## 5. OCR chồng OCR: thiết kế nhiều tầng thích ứng

### 5.1 Tầng theo năng lực, không theo số lần chạy

| Tầng | Mục tiêu | Engine ứng viên | Điều kiện sử dụng |
|---|---|---|---|
| T0 Native | Đọc glyph/text/geometry trực tiếp, không inference | pdfplumber/pdfminer + PDFium renderer | Native text có chất lượng và geometry; PDF lai chỉ đọc vùng phù hợp |
| T1 Lightweight primary | Text detection/recognition, đọc ô scan | PaddleOCR mobile, Latin recognition; RapidOCR backend thay thế | Scan/lai hoặc native không đáng tin |
| T2 Structural intelligence | Xác định lưới, header, column role, nối bảng | Geometry rules + PP-StructureV3 hoặc Docling | Bảng không kẻ, header nhiều tầng, lệch cột, mất dòng |
| T3 Independent verification | Đọc cùng vùng bằng engine khác lineage | Tesseract vie/eng, VietOCR khi cần | Mọi ô OCR trước khi đạt A/B cần đường đọc độc lập; batch theo vùng |
| T4 Escalation | Đọc lại crop, DPI/ảnh thay thế, engine mạnh hơn | PaddleOCR server, alternative table parser; local PaddleOCR-VL tùy chọn | Xung đột, chữ nhỏ, nhiễu, cấu trúc khó; chỉ theo budget |
| T5 Financial evidence and review | Định dạng, mapping, rules, candidate selection, human review | FinAgent custom | Mọi fact, native lẫn OCR |

Độc lập là thuộc tính **lineage của mô hình + đường đọc**, không phải tên package. RapidOCR sử dụng lại trọng số Paddle thì thuộc cùng nhóm, không tính thành hai phiếu. PP-Structure/Docling có thể gọi lại cùng recognizer. Preprocessing khác hoặc chạy lại cùng engine là repeatability evidence, không là independent consensus. Tesseract đọc khác kiến trúc nhưng vẫn chia sẻ ảnh và lỗi crop, nên không bảo đảm độc lập thống kê. Kết quả hai engine giống nhau chỉ tăng bằng chứng, không chứng minh đúng tuyệt đối.

### 5.2 Quy trình chồng OCR trên một ô

1. Source cell được xác định bằng page/region/grid và role. Lưu original crop ref + transform.
2. Đọc A từ ảnh gốc hoặc preprocessed image, ghi raw string, confidence, engine/version, bounding region; giữ cả raw trước normalization.
3. Nếu ô là amount/count/per-share cần dùng cho tài chính, đọc B từ cùng vùng nguồn bằng lineage khác. Với native sạch, parser + geometry/metadata check là đường riêng, không bắt mọi native cell chạy OCR; native nghi vấn mới chuyển hybrid.
4. Chuẩn hóa từng observation riêng, kiểm dấu, unit, role, period. So sánh typed candidate và source mark; không so số đã format mất thông tin.
5. Nếu consensus đủ, tiếp tục rules. Nếu khác, phân loại xung đột chữ số/dấu/đơn vị/cột/kỳ/hàng hoặc nguồn. Xung đột cấu trúc thì re-detect header/row/neighbor context trước khi crop nhỏ hơn.
6. Escalate có giới hạn: crop lại từ raster, thay render DPI, thử ảnh gốc không lọc, engine độc lập hoặc parser khác; giữ tất cả candidates và lịch sử.
7. CandidateRepair chỉ xét các ứng viên quan sát được của đúng cell, cùng semantic binding. Nếu đủ chứng cứ và các BLOCK liên quan đạt, ghi lý do; nếu chưa đủ, tạo ReviewCase hoặc PARTIAL/REJECTED. Không tự tạo số bằng tổng trừ.
8. Publish fact được phép; fact bị block giữ trong quarantine, không cho Analytics lấy nhầm.

### 5.3 Routing theo trang, vùng, ô và mục tiêu câu hỏi

| Tín hiệu | Route mặc định | Không được làm |
|---|---|---|
| Native glyph đầy đủ, Unicode/geometry/header hợp lệ | T0, kiểm layout và rule | Tin text layer chỉ vì có ký tự |
| OCR overlay lệch ảnh hoặc chữ ký-only | Hybrid hoặc T1 theo vùng | Phân loại cả file là native |
| Scan rõ, bảng đơn giản | T1 + T3 cho numeric cells + T5 | Chấp nhận single OCR rồi tính ratio |
| Header nhiều kỳ, bảng không kẻ, mất mã | T2 + đối chiếu geometry + OCR cần thiết | Lấy cột trái/phải theo thứ tự tùy tiện |
| Hai ứng viên xung đột | T4 trên vùng và context lân cận, sau đó T5 | Lấy majority mù hoặc confidence cao nhất |
| Sai cân đối nhưng không xác định ô | Trace graph tới facts liên quan, re-read có ưu tiên | Bịa residual để khớp tổng |
| Bảng ngoài scope câu hỏi | Có thể trì hoãn xử lý chi tiết; ghi chưa xử lý | Gọi toàn bộ report VERIFIED khi chưa kiểm đầy đủ |
| Không có model/tài nguyên | Worker fallback đủ chuẩn hoặc explicit partial/review | Hạ chuẩn admission để có câu trả lời |

### 5.4 Hai mode xử lý tài liệu

**Full ingestion**: lập inventory và coverage, ưu tiên B01/B02/B03, sau đó B09; phù hợp lưu kho, benchmark. **Targeted extraction** (đề xuất sau MVP): đọc phần cần cho câu hỏi, dependency closure của rules, so sánh và evidence; kết quả gắn `coverage`, không giả rằng đã trích xuất đủ. Background workers trong sản phẩm phải có job thật, checkpoint và cancellation; không phải vòng gọi LLM vô hạn.

### 5.5 Mô hình trạng thái của recovery (nội bộ, đề xuất)

`OBSERVED → STRUCTURE_BOUND → SEMANTIC_BOUND → VALIDATED → ELIGIBLE` hoặc `NEEDS_RECHECK → RECHECKED → VALIDATED` / `NEEDS_REVIEW → REVIEWED → VALIDATED`. `BLOCKED` là trạng thái không cho analytics, `BUDGET_EXHAUSTED` là lý do dừng, không phải grade. Những tên này mô tả internal workflow; không thêm vào finite enum frozen mà không review version. Không tự xác minh bằng self-vote. Tất cả attempt ghi vào lineage; nguồn gốc không thay đổi.

## 6. Lựa chọn OCR mã nguồn mở và phương án tích hợp

### 6.1 Stack đề xuất cho bản đầu tiên

| Thành phần | Lựa chọn ban đầu | Ghi chú |
|---|---|---|
| PDF parsing | pdfplumber/pdfminer.six | Kế thừa A65–A66; native text/geometry |
| PDF raster | PDFium qua pypdfium2/Pillow; OpenCV khi cần | Cần pin package/license thật; không dùng PyMuPDF mặc định do quyết định cũ |
| OCR chính | PaddleOCR PP-OCR mobile với model Latin có tiếng Việt | Candidate mặc định dev; không kết luận tốt nhất trước đo |
| OCR thứ hai | Tesseract `vie`/`eng`, numeric crop profile | Lineage khác; thực nghiệm numeric-only và nhãn tiếng Việt |
| Table baseline | Geometry/anchor rules + PP-StructureV3 theo yêu cầu | Không bắt toàn pipeline heavy chạy ở mỗi trang |
| Parser thay thế | Docling | Tích hợp sau khi baseline có lỗi structure cần giải quyết; tránh trùng OCR backend |
| CPU alternate | RapidOCR/ONNX Runtime | A/B cùng weights để đo latency, RAM; không tính phiếu độc lập |
| Vietnamese alternative | VietOCR | Nhãn khó, text crop; cần detector/geometry khác; đánh giá model license |
| Advanced local OCR | PaddleOCR server; local PaddleOCR-VL khi được phép | Optional bundle, GPU nếu có; VLM không làm nguồn số duy nhất |
| Parser thử nghiệm | MinerU, Surya, Table Transformer | Chưa nằm trong minimal install; chỉ đưa vào khi có lỗi và license/cost phù hợp |

Kiểm tra tài liệu công khai ngày lập báo cáo: PaddleOCR có PP-OCRv5 multilingual Latin gồm tiếng Việt và đường triển khai local; PP-StructureV3 có pipeline phân tích tài liệu; RapidOCR có nhiều inference backend; Docling cho cấu hình OCR/layout/table structure riêng. Các điểm này xác nhận tính khả thi về năng lực, không chứng minh accuracy tài chính hay RAM của FinAgent. Nguồn kỹ thuật ở phụ lục. Không chốt release/model mới nhất, không mặc định giấy phép code bao phủ weights và transitive data.

### 6.2 Engine selection là quyết định thực nghiệm, không theo marketing

Baseline dev: pdfplumber + PDFium + Paddle mobile + Tesseract + geometry. Thêm PP-Structure khi geometry không đủ. Mỗi engine thêm cần so với baseline trên cùng dev set, cùng input quality, cùng máy, cold/warm, điều kiện acceptance giống nhau. Đo không chỉ CER mà exact numeric cell, mapping period/scope, silent errors, coverage, latency, peak RSS/VRAM và số lần review. Không giữ engine nếu chỉ tăng footprint mà không tăng năng lực/giảm chi phí có ý nghĩa.

### 6.3 Registry cho model cục bộ (đề xuất)

Tách `OcrEngineRegistry` khỏi `model-registry/1` của Gateway để không làm provider model registry gánh runtime OCR. Registry ghi engine_id, adapter_version, architecture/lineage group, model artifact SHA256, task capabilities (det/rec/layout/table), languages, supported device/backend, license/evidence, validated config, cold load profile, measured peak RSS/VRAM, supported OS, status candidate/qualified/disabled, test refs. Các status mới là schema nội bộ đề xuất, không thêm enum frozen cũ. Pin weights trong manifest, cấm remote model code mặc định, no auto-download khi xử lý hồ sơ. Model file không tin cậy cần định dạng an toàn và kiểm hash.

## 7. Pipeline đọc tài liệu và bảng tài chính (S0–S10 cập nhật)

| Stage | Input → Output | Điều kiện hoàn tất/quality checks |
|---|---|---|
| S0 Document triage | DocumentRef → PagePlan[] | File type, page count, native glyph coverage, image fraction, orientation, script, page class; route từng vùng, lý do và unknown |
| S1 Prepare image | PageRef + RenderPolicy → PreparedPage | Raster gốc/clean, DPI thực, cropbox/mediabox, rotation/deskew và affine thuận nghịch; ảnh gốc không mất |
| S2 Layout | PreparedPage/native words → LayoutResult | Vùng table/header/footer/note/signature; không dùng chữ ký làm body; loại hành chính khỏi numeric index |
| S3 Table | Layout + words → GridTable | Header, row/column roles, merged cells, code/note/value, multi-line label, continuation, confidence từng cấu trúc |
| S4 OCR | CellBatch → CellReading[] | Nhiều lineage khi cần, raw, crop/source ref, per-reading quality, missing/unreadable explicit |
| S5 Normalize | RawNumericCell + Locale/UnitContext → NormalizationResult | Locale vi-VN hoặc đã nhận diện; integer VND/Decimal per measure; no float; unit evidence; không sửa raw |
| S6 Assemble | GridTable + metadata → DraftStatementBundle | B01 stock vs B02/B03 flow; nối trang; current/prior, Q/YTD, note linking; completeness |
| S7 Semantic map | Draft + TemplateRegistry → mapped observations | versioned code mapping, aliases, parent, is_memo, measure/dimensions; code trùng/thiếu không đoán |
| S8 Validate | Draft + RuleSet → ValidatedBundle | PASS/FAIL/NOT_EVALUATED/NOT_APPLICABLE theo rule, dependency-aware severity, grade và admission |
| S9 Recover | Issues + source readings → RepairProposal / retry | Re-crop, table context, observed candidates only, budget và no silent overwrite |
| S10 Review | ReviewCase + human decision → revision candidate | Source reading vs source truth, reviewer/expected revision/reason/hash; revalidate trước publish |

### 7.1 Tiền xử lý ảnh thích ứng

- Render theo page geometry; lưu kích thước raster thật, physical index, printed label, coordinate space; không gán bbox pixel theo nominal DPI một cách ngầm. Thử 300–400 DPI theo S1 cũ như cấu hình dev, đo trên phần cứng; DPI cao chỉ khi vùng nhỏ/ký tự cần, raster cap bảo vệ RAM.
- Phát hiện rotation 0/90/180/270, deskew có giới hạn và evidence. Không tự chọn 180° khi thiếu tín hiệu; ghi review. Giữ bản gốc, grayscale/threshold/denoise là biến thể không phá hủy. Tách mực đỏ/xanh hoặc mask chữ ký nếu giảm nhiễu, không xóa dấu/chữ số thật; đối chiếu ảnh gốc khi nghi ngờ.
- Crop ưu tiên row/column context nếu nghi lệch semantic; crop từng ô khi structure đã ổn. Padding ghi lại; tránh crop mất ngoặc âm/dấu đầu/cuối. Cùng source cell có thể có nhiều crop variant, tất cả phải ánh xạ lại vùng nguồn.
- Native PDF: kiểm ToUnicode/cid, glyph ngoài trang, baseline matrix, overlay, font tiếng Việt, số ký tự body; kiểm quality thực, không suy từ tên file. Geometry anchor theo normalized page frame; dùng inverse transform khi hiển thị citation.

### 7.2 Financial Table Understanding

Bảng BCTC có thể không kẻ ô, dùng thụt lề, số dòng nhiều chữ, code có leading zero/hậu tố, note number dạng 4/7, các bảng nhiều trang. Dùng x-clustering, row baseline, header spans và template anchors; model structure là một observation, geometry là kiểm chứng. Column binding gồm header evidence, typed PeriodKey, column role, unit context, scope, table variant. Mỗi mapping phải có reason. Nếu nhiều mapping hợp lý, giữ conflict và không tự chọn cột.

Nối trang bằng statement family/template, tiêu đề tiếp theo, page order, column roles/geometry, mã và subtotal rules; không nối chỉ vì code liên tục. Không bỏ lặp header hay row duplicate nếu chưa phân xử. Dòng “Trong đó” giữ `is_memo=true`, không cộng lại. Q1 quarter và YTD cùng interval/value có thể alias một fact nhưng source positions vẫn độc lập; Q2 flow chỉ derived từ YTD6m trừ Q1 khi đủ lineage và comparable, không tự làm nếu thiếu bridge.

### 7.3 Number normalization và source marks

| Raw | Kết quả minh họa | Lưu ý |
|---|---|---|
| `1.234.567` | 1234567 ở locale vi-VN, scale 1 | Định dạng nhóm 3, lưu raw |
| `(1.234.567)` | -1234567 | Dấu âm là thông tin thiết yếu |
| `0` | explicit_zero | Đúng ô, đúng measure |
| `-` / `—` | source mark DASH, có thể explicit_zero | Chỉ khi template/semantics cho phép; không mặc định mọi dash là số 0 |
| ô trắng | EMPTY hoặc MISSING, value null | Không tự suy 0 |
| `4/7` trong cột TM | note reference | Không parse amount |
| `01` trong cột code | string 01 | Không convert int |
| `12,5` EPS/per-share | Decimal nếu schema/measure cho phép | Nếu chưa supported giữ observation, không ép VND integer |

Mỗi bảng có currency/unit/scale riêng; bảng giải trình triệu đồng khác main report đồng. Chỉ normalize khi có unit evidence; currency khác VND không tự chuyển. Chuẩn hóa value bằng integer/Decimal; không rounding trước validation. Định dạng tiếng Anh hoặc tài liệu song ngữ dùng locale đã xác định, không đoán dấu phân cách theo một số riêng lẻ.

### 7.4 Case nguồn FPT và HPG để thiết kế regression

S1 §3 mô tả FPT riêng Q1/2026: scan, trang xoay ngang, cột current/prior, quý/lũy kế, mã TM, unit khác ở giải trình, holding và cổ tức, source conflict số cổ phiếu. S4 A50–A51 đính chính số đọc B02-23 và chênh tỷ giá; không lấy số cũ từ báo cáo chính thay số đã sửa trong hồ sơ. S4 §§19–20 mô tả HPG opening 01/01/2026 so với 31/12/2025, phân loại lại và reading error tại B01-320. Giữ literal ngày nguồn và basis; chỉ join fact khi bridge được duyệt. Các ca này là visible regression, không dùng để tune/calibrate hoặc coi là holdout. Không có PDF gốc trong lượt lập báo cáo nên chưa đối chiếu lại.

## 8. Tối ưu tài nguyên và OCR Orchestrator

### 8.1 Các module điều phối

| Module | Hợp đồng đề xuất | Trách nhiệm |
|---|---|---|
| DocumentInspector | inspect(page,ctx) → PageFeatures | Native quality, image/layout, orientation, document signals |
| OcrRouter | plan(features,requirements,policy) → OcrPlan | Chọn route, lineage tối thiểu, constraints, reasons |
| EngineRegistry | resolve(capability,policy) → EngineSpec[] | Chọn engine đủ quyền, version, device, weights |
| ResourceManager | reserve(ResourceRequest,ctx) → Lease hoặc Denied | Atomic budgets về memory/device/CPU/queue, tenant fairness |
| WorkerPool | execute(OcrTask,Lease,ctx) → AttemptResult | Lazy load, warm pool, isolated workers, timeout/cancel |
| QualityEvaluator | evaluate(observations,context) → QualityVector | Đánh giá format, geometry, consensus, conflicts, rule results |
| EscalationPlanner | next(issues,attempt_history,budget) → RecoveryPlan | Chọn scope/crop/model kế tiếp, không lặp nguyên kế hoạch |
| CacheManager | get/put/invalidate(versioned key) | Cache observations/geometry/crops; không coi cache là truth |
| EvidenceTracker | record(observations,transforms,attempts) → refs | Append-only lineage, provenance source |
| PerformanceMonitor | record(metrics) | Time, peak resources, queue, failures, review rate |

### 8.2 Scheduling và resource admission

**CPU-first:** một worker OCR primary và một worker verify có thể chạy tuần tự trên máy hạn chế. Cấp concurrency theo đo peak memory và cấu hình máy, không theo số core CPU đơn thuần. Tránh oversubscription của BLAS/OpenMP/ONNX/Paddle; pin thread limits từng worker. CPU/GPU profile độc lập. Trên GPU có lease theo device và memory headroom, không để OCR cạnh tranh không kiểm soát với local embedding/LLM. Memory reservation là estimate bảo thủ, không đảm bảo inference không OOM; theo dõi process thực, xử lý fault và rollback.

**Lazy loading + warm pooling:** nạp engine khi job đủ quyền và có lease. Giữ nóng engine primary/verify khi còn nhu cầu và RAM đủ; unload engine hiếm dùng theo idle TTL/LRU và pressure. Native library có thể giữ allocator cache dù Python object đã xóa; nếu cần reclaim chắc chắn thì kết thúc worker process có kiểm soát. Không unload sau mọi cell (cold start sẽ tăng latency). Giữ isolation bằng job context rõ, không giữ private image trong reusable buffers sau tác vụ.

**Bounded processing:** giới hạn file/page/pixel, batch size, number of concurrent workers, attempts per cell/region, escalation levels, elapsed time, queue length và job total. Khi hết lease/deadline, cancel/chốt trạng thái; retry transient trong budget, không retry lỗi schema/ACL/license/unsupported. Kill worker treo theo deadline, thu hồi lease, giữ checkpoint; không publish nửa job. Điều phối OCR recovery tương tác ưu tiên hơn batch, có fairness không bỏ đói batch. Giới hạn worker, CPU affinity và thread count là tham số cần đo.

**Budget đề xuất thử ở dev:** tối đa 2 đường đọc ban đầu cho mỗi nhóm cell, 1–2 biến thể đọc lại có mục đích trên cell/region xung đột, 1 lần đổi structural path trước review; ưu tiên tổng/hàng ảnh hưởng requested claims. Đây là giới hạn thử nghiệm không phải ngưỡng nhận dữ liệu. Không dùng để bỏ qua lượt kiểm tra độc lập; hết budget thì PARTIAL/C/D theo chính sách. Bulk pipeline và interaction có budget riêng. Nếu một job 300 trang không thể hoàn thành trong deadline tương tác, trả status/result thiếu bằng chứng và cho phép job xử lý tài liệu qua API, không tự chờ vô hạn.

### 8.3 Kỹ thuật tối ưu và kiểm soát tác dụng phụ

| Kỹ thuật | Lợi ích | Guardrail |
|---|---|---|
| Native-first + region routing | Giảm inference | Native quality/metadata gate trước khi admission |
| Crop-first re-OCR | Không chạy cả trang lần nữa | Cần context đủ để xác định đúng ô; giữ bbox nguồn |
| Adaptive DPI | Tăng chi tiết nơi cần | Không resize toàn tài liệu vô hạn; pixel cap |
| Batch cell recognition | Giảm overhead | Mapping batch item IDs bất biến, kết quả lỗi theo từng ô |
| Shared preprocessing | Giảm render và copy | Source hash + transform; không trộn ảnh từ tenant khác |
| ONNX/backend tuning | Giảm latency/RAM tùy máy | Parity exact-value và sign/format, không suy độc lập |
| Quantization | Có thể giảm memory/inference | A/B so raw numeric accuracy, calibration dev, pin artifact; không dùng nếu regression |
| Selective escalation | Giảm heavy model usage | Escalation theo hard conflicts/coverage; không threshold confidence đơn độc |
| Early exit | Dừng khi đủ bằng chứng | Chỉ sau minimum verification + rules + semantic binding |
| Worker isolation | Giới hạn lỗi dependency/OOM | IPC có schema, no secrets/no outbound, restart bounded |
| Cache immutable | Tránh OCR lại cùng crop | ACL/version/lineage/retention, không reuse across tenant |
| Lazy feature bundles | Cài tối thiểu | Startup/readiness biết capability thiếu, không download ngầm |

### 8.4 Cache, idempotency và invalidation

Cache key tối thiểu gồm tenant_id, effective tier, document SHA256 + source revision, physical page/region/crop, original geometry + preprocess transform/version, DPI thực, engine/weights hash/adapter/backend/options, pipeline stage version. Artifact chuẩn hóa thêm locale, unit and column binding, template version; validation thêm ruleset; analytics thêm snapshot + ratio definition/policy/pack/options; retrieval thêm index version/ACL. Cache hit vẫn kiểm permission/tier và source revision, không nâng trust. OCR output cache chỉ là observations, không tự động approved facts. LRU/size quota riêng cho raster, model cache, result cache. Giữ raw evidence cần cho provenance, không purge cache nhầm thành xóa tài liệu nguồn. Review/restatement làm invalidation downstream theo refs, giữ run cũ bất biến. Purge tombstone chặn cả cache stale.

### 8.5 Chế độ triển khai (profile, không phải trust mode)

| Profile | Engine khả dụng | Cách chạy |
|---|---|---|
| CPU minimal | Native, mobile OCR, Tesseract, geometry | Một job hoặc concurrency thấp, batch, local parser/template |
| CPU balanced | Thêm PP-Structure hoặc Docling theo nhu cầu | Warm primary, lazy structural; nhiều RAM nếu đo cho phép |
| GPU enhanced | Thêm server OCR, local VLM nếu duyệt | GPU lease, CPU fallback đủ chuẩn, optional bundle |

Ba profile dùng chung chính sách trust, rule, Ratio Kernel và Verifier. Profile CPU minimal không được tự trả số khi thiếu engine thứ hai. Không có cấu hình máy thực nên không cam kết RAM tối thiểu, VRAM hoặc tốc độ. Bước đầu chạy profiler end-to-end và theo worker, ghi OS, CPU cores/threads, RAM, GPU/driver, disk, model bundle size và tải song song. Model file size không bằng peak runtime RAM.

### 8.6 Pseudocode điều phối (minh họa, không phải source code)

```python
# ctx/policy/snapshot do server cung cấp; mọi output là typed DTO.
for page in inspected_document.pages:
    plan = router.plan(page, requirements, policy)
    observations = execute_bounded(plan, resource_manager, cache, ctx)
    draft = bind_structure_and_semantics(observations, templates, ctx)
    for required_cell in draft.ocr_numeric_cells:
        ensure_independent_evidence_or_mark_unavailable(required_cell, ctx)
    result = validator.validate(draft, rules, ctx)
    while result.has_recoverable_issues and budget.remaining():
        retry = recovery.next(result.issues, attempt_history, budget, ctx)
        if not retry or retry.already_attempted:
            break
        new_obs = execute_bounded(retry, resource_manager, cache, ctx)
        draft = merge_observations_without_overwrite(draft, new_obs, ctx)
        result = validator.validate(draft, rules, ctx)
    checkpoint(result)
# Validate across pages/statements before publishing.
bundle = reconcile_document_and_comparisons(all_checkpoints, ctx)
review.enqueue_unresolved(bundle, ctx)
canonical.publish_only_eligible(bundle, expected_revision, ctx)
```

## 9. Kiểm chứng OCR và quản lý sai sót

### 9.1 Quality vector và hạng bằng chứng

Không cộng một weighted score tùy ý rồi cho pass. QualityVector giữ độc lập: source integrity, geometry/column quality, raw format, unit/period/scope binding, engine confidence theo từng lineage, consensus, applicable rule outcomes, completeness, source conflicts, human review. Confidence của engine là tín hiệu ML, không là xác suất fact đúng. Chưa calibration thì giữ raw scores và reason, không báo “99% chắc chắn”.

| Hạng | Điều kiện đề xuất thận trọng | Eligibility |
|---|---|---|
| A | Native sạch có structure/semantic proof, hoặc OCR có đường độc lập và kiểm chứng kế toán/nguồn mạnh, hoặc review có evidence; mọi BLOCK liên quan đã đạt, không conflict chưa giải quyết | Eligible theo fact + policy; không đồng nghĩa audited |
| B | >=2 đường OCR độc lập khớp typed value/source semantics; format/geometry/metadata đạt, không BLOCK hoặc conflict; có thể chưa có đẳng thức áp dụng | Eligible khi dependency đủ và mode cho phép |
| C | Single source/thiếu corroboration; format có thể hợp lệ nhưng chưa đủ evidence | Strict chặn; Useful chỉ hiện raw chưa xác minh, không ratio/score |
| D | Xung đột chưa phân xử, format/metadata sai, BLOCK, thiếu evidence thiết yếu | Chặn tất cả mode |

Định nghĩa này cụ thể hóa A06–A08. Nếu có conflict source đã chứng minh đúng là bất nhất của tài liệu, giữ source values và issue; chỉ cho sử dụng fact ở task không phụ thuộc conflict khi rule/policy cho phép. Không coi human_verified là xác nhận chất lượng kế toán.

### 9.2 Phân loại lỗi và cách recovery

| Lỗi | Ví dụ | Hành vi |
|---|---|---|
| READING | 8 thành 3; mất ngoặc | Crop/context, engine độc lập, observed candidate only |
| GEOMETRY | Dính hai cột; crop mất số cuối | Re-segment row/table, original bbox |
| SEMANTIC | Nhầm mã 24 memo vào tổng; prior thành current | Template/header binding; không sửa số để bù |
| PERIOD/SCOPE/UNIT | Q1 vs YTD6m; riêng vs hợp nhất; triệu vs đồng | Hard block join/normalization; hỏi/đọc nguồn |
| SOURCE | Hai bảng nguồn in mâu thuẫn, restatement | Giữ nguyên số, source conflict/bridge, no auto repair |
| RESOURCE | OOM, timeout, missing model | Bounded retry/fallback hoặc review/partial |
| POLICY/SECURITY | Không quyền crop, tenant mismatch, outbound denied | Fail-closed, không retry đường lách |
| UNKNOWN | Chưa đủ bằng chứng phân loại | Không kết luận source sai; review |

### 9.3 Constrained repair

Tập ứng viên cho mỗi cell chỉ từ observed raw values có source provenance. Candidate repair graph gồm fact nodes, constraint edges và dependencies. Ưu tiên đọc lại ô có bất đồng, confidence thấp, geometry rủi ro, nhiều constraint liên quan và impact lớn. Bounded enumeration/constraint solver chỉ chọn giữa candidates thật; mỗi proposal ghi affected IDs, prior/after, rule runs, search completeness và uniqueness. Nếu search bị cắt vì budget thì không tuyên bố nghiệm duy nhất. Tất cả BLOCK applicable phải đạt; metadata và evidence không được thiếu. Hai ứng viên cùng khớp hoặc không ứng viên khớp → review. Đẳng thức chỉ là constraint, không tự tạo candidate từ residual. Hai lỗi bù trừ vẫn có thể làm cân đối đúng; test mutation bắt buộc. Nếu rule sai template/period/sign, sửa rule qua review version, không sửa dữ liệu để pass.

Ví dụ giả lập (đơn vị thống nhất): total assets A=10.500, liabilities=6.200, equity=4.100. Agent phát hiện lệch 200. OCR lại đúng vùng equity và totals từ ảnh gốc; nếu không đọc được 4.300 từ nguồn thì không được tạo số 4.300. Nếu nguồn thực in 4.100, giữ source inconsistency và chặn task phụ thuộc. Nếu hai đường đọc độc lập xác nhận một candidate khác thực sự có trên ảnh và mọi constraint/metadata đúng, đề xuất sửa reading với lineage. Đây không phải số liệu doanh nghiệp thật.

### 9.4 Human review và canonical publication

ReviewCase hiển thị source crop, trang gốc, header/neighbor cells, raw readings, engine versions, unit/period, rule issues, reason. Quyết định confirm_reading, correct_reading, acknowledge_source_conflict hoặc yêu cầu bổ sung evidence; không tự bấm hộ người duyệt. Ghi reviewer principal, timestamp, reason, expected revision, decision digest/idempotency. Hai concurrent review khác revision → conflict/409. Sau review, validator chạy lại và tạo revision append-only, không sửa trực tiếp snapshot cũ. Human correction xác nhận “đọc đúng nguồn”, không biến source inconsistency thành PASS. Nếu không có người duyệt thì giữ WAITING_REVIEW/PARTIAL, Agent trả thiếu dữ liệu. Gold reviewer và runtime reviewer là hai workflow khác; runtime corrections chỉ là candidate cho benchmark, không tự thành Gold.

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

## 11. Template Registry và Validation Rule Registry

Template nhận diện family, authority/effective period, version, code mapping, aliases, headers, period/unit patterns, signed parent rollups, memo exclusion, required/optional rows, completeness proofs, rule refs và approved status. Không dùng một mapping FPT cho mọi BCTC Việt Nam. Mẫu 2026 và quy định áp dụng cần kiểm văn bản chính thống, effective date và báo cáo thực; không kết luận chỉ từ tên TT trong file cũ. Registry loader kiểm schema/reference/version/hash/approval; unknown template → review/ABSTAIN hoặc chỉ extract raw. Không nhúng mã Python trong template.

Rule groups A–F: A format/geometry/role/lineage; B nội bộ từng statement; C liên báo cáo và thuyết minh; D liên kỳ/restated; E reasonableness và source anomalies; F entity/scope/period/measure/completeness. Mỗi rule ghi preconditions, input selectors, typed AST, tolerance, severity, affected facts, result status, version, test cases. Mẫu cụ thể trong phụ lục 23.2. Exact VND tolerance 0; rounded ±1 đơn vị hiển thị theo rule cũ (cần review nếu phép cộng nhiều thành phần làm tròn); không dùng % tolerance tùy tiện. Chênh khác phân loại chỉ WARN khi có bridge evidence được duyệt. Memo không cộng hai lần; code/note/value đúng role. Missing không là 0 hoặc PASS. `NOT_APPLICABLE` khác `NOT_EVALUATED`.

DSL an toàn: typed AST gồm fact selectors, literals, + - * /, sum, avg, abs, min/max, comparison, boolean, conditional; bounded conditional aggregate trên dimensions khai báo. Không eval/exec/network/OS. Kiểm units/time/scope/basis ở compile/execute; division by zero là domain outcome. A61 giữ depth32, nodes1024 (hai vế chung budget), width100 aggregate; vượt báo lỗi/chờ duyệt, không truncate. Registry mới phải có schema conformance, mutation tests và fixture template khác mã cùng concept.

## 12. Analytics Kernel và tài chính chuyên sâu

### 12.1 Nguồn số và cấu trúc kernel

Pure functions nhận `CanonicalSnapshot` đã lọc, RatioDefinition/Policy/Pack pinned, trả `RatioResult`, `Calculation`, `Warning` và input lineage. Không gọi LLM, không đọc raw OCR hoặc mạng. 15 chỉ số core giữ đúng định nghĩa S3 §7.1 (phụ lục 23.3); variantes có IDs riêng, không đổi công thức theo mode/provider/pack. Đầu ra phân biệt AVAILABLE/N_A/MISSING/BLOCKED và APPLICABLE/NOT_MEANINGFUL/NOT_APPLICABLE/UNKNOWN. Mẫu số không hợp lệ theo từng định nghĩa → N/A, không 0 hoặc vô cực; numerator âm có thể hợp lệ. Trust của ratio lấy theo input yếu nhất; C/D không dùng tính ratio mặc định theo A22.

### 12.2 Chính sách đặc thù phải giữ

- Cash Ratio strict 110/310, expanded thêm 120 có ID/flag riêng. Không coi tiền gửi kỳ hạn là tiền ngay mà không caveat.
- Receivables mặc định 131. Dùng 130 khi thiếu thực sự 131 hoặc người dùng chủ động chọn biến thể 130 được policy cho phép, cùng basis ở hai mốc; explicit 0 không fallback mặc định. Cảnh báo 130 nguyên văn phải lấy từ warning registry nguồn đã duyệt (không tự viết lại). Thiếu opening dùng closing variant nếu policy cho phép, gắn caveat.
- Debt Ratio và D/E dùng tổng nợ 300; interest-bearing borrowing là reference metrics, không biến 15 thành 17 core. Lease/bond/borrowings không trùng components; missing không thành zero.
- ROA/ROE mặc định closing, average là variant. Consolidated ROE dùng parent profit/parent equity cùng quyền lợi, thiếu → unavailable. Không tự thay 400 theo trí nhớ.
- Per-period mặc định. Annualized riêng theo A21 (quarter×4, half-year×2, YTD×12/months nếu đủ điều kiện); không annualize margins/ICR/stock ratios; cảnh báo mùa vụ. TTM đủ bốn quý không chồng; không dùng số Q1 YTD hai lần. Ngưỡng năm chỉ dùng đúng basis.
- Holding/special family và inventory immaterial cần evidence theo A20. Tính được nhưng NOT_MEANINGFUL không được xếp hạng, giải thích vì sao. Không hard-code tên FPT hoặc mặc định ngành theo ticker.

### 12.3 Piotroski, xu hướng và assessment

Piotroski 9 thành phần F1–F9: ROA dương, CFO dương, ROA tăng, CFO > NI, leverage giảm, current ratio tăng, không phát hành thêm, gross margin tăng, asset turnover tăng. Mỗi thành phần 1/0/UNAVAILABLE. Annual default, same-quarter YoY hoặc TTM explicit. Output point present + unavailable + interval [score, score+unavailable], basis và evidence. Strict chỉ label nếu đủ 9 và policy label được duyệt; Useful >=7 và label policy approved. F7 dùng equity/capital roll-forward và evidence phù hợp, không suy cổ phiếu từ bảng nguồn đang conflict. Các định nghĩa basis F1/F3/F5 cần chốt theo A29 trước release.

Trend/compare: hai kỳ comparable → change/delta; dưới 3 điểm không gọi xu hướng kéo dài. Series phải đúng interval/basis/scope/template/definition/revisions; không so quarter với YTD/year; restated bridge khi cần. Chỉ giải thích nguyên nhân biến động khi có note/context evidence; không suy quan hệ nhân quả từ tương quan. Derived values có calculation IDs.

Assessment generic v0: quy ước tốt 100/trung bình 50/yếu 0, 5 trụ mỗi 20%, chỉ score ratio applicable đủ trust/threshold; band chồng/hở UNCLASSIFIED. OCF/current liabilities có thể hiện ở hai trụ nhưng chỉ score ở cashflow. N/A bỏ denominator membership; NOT_MEANINGFUL/C/unknown band làm giảm coverage; >=ceil(2n/3) trong trụ, >=3 trụ mới tính tổng, caps theo A26. Equity âm cap yếu; OCF kỳ âm và ICR <1,5 cap trung bình; chưa VERIFIED/coverage thiếu không grade. Trend/Piotroski modifiers =0 cho tới khi duyệt lại. **POLICY_UNAPPROVED** giữ đến khi corpus run được chủ dự án phê duyệt. Không gọi đây là rating đã kiểm chứng, không khuyến nghị đầu tư. Core có thể trả phân tích sâu bằng ratios, trends và caveats trước khi scoring được duyệt.

## 13. Evidence Store, Retrieval và RAG

Tách **numeric structured retrieval** (SQL canonical selection, exact fact/calculation) và **text evidence retrieval** (local spans). Không dùng vector similarity để chọn giá trị của chỉ tiêu nếu structured key đã có. Query planner xác định entity/scope/period/template/trust/tier trước rank, nếu nhiều đáp án thì clarification. Local BM25 + embedding + rank fusion, rerank local optional. Chunk theo heading/note/table, giữ source location, numeric links khi verified; cover/toc/signature loại khỏi numeric index; page text có số chưa admission vẫn là source_quote, không tự là fact. Search on rejected/raw chỉ khi công cụ review có quyền, không nhập AnswerSet numeric.

Pipeline: parse intent → identify requirements → hard-filter → structured lookup + local search → rank → coverage/conflicts → evidence assembly. `EvidenceSet` giữ ranked refs, source spans cục bộ, coverage map, missing/conflicts; không gửi spans ra external provider. Tin tức/bối cảnh ngành qua approved connectors, date/quality/trust/citations; không làm nguồn thay thế BCTC hoặc thay financial score. URL BCTC chính thức phải qua ingestion, news chỉ context. Khi index trễ sau revision, kiểm snapshot ref và không dùng stale results; tìm lại hoặc caveat.

Đo retrieval Recall@k, Precision@k, citation exact page/region, entity/period/scope match, numeric link correctness, duplicate contamination, retrieval time. Top-k strict5/useful10 là đề xuất cũ chưa calibration; thay khi có dev evidence, không tự mở filter để tăng recall. Embedding model artifact có license/hash, offline. Baseline BM25 + structured query hoạt động cả khi chưa cài embedding.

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

## 16. LLM Gateway: mô hình ngôn ngữ không phải nguồn số

### 16.1 Hai task duy nhất khi runtime

| Task | Payload được phép | Không được gửi |
|---|---|---|
| intent_parse | Sanitized query, run-random entity/number tokens, typed period/scope/session selection, action schema | Raw tài liệu, ảnh, số user gõ, tên, answers/history/tool results |
| answer_compose | Claim ID/concept/status/band đã tính cục bộ, qualitative relation, warning codes, period/scope codes và schema | Financial values, tables, snippets, provenance, identity map, AnswerSet raw |

D-GW-1–8 và A53–A60 đã thay thế các đề xuất mâu thuẫn cũ. Không triển khai `with_values`, không streaming, không hedging. Query guard phát hiện số/tên/đoạn report/injection/mơ hồ → mask hoặc local-only. Năm/quý chỉ giữ khi typed rõ; verify_user_claim refer placeholder, compare tại local. Token ngẫu nhiên theo run, không stable cross-run mặc định; collision checks theo A61. History mặc định rỗng. Local inference qua `LocalModelPort`, không qua external Gateway; OCR worker không giữ provider secrets.

### 16.2 Provider, privacy và route

Groq/Gemini là ứng viên ưu tiên theo thiết kế nguồn; OpenAI/DeepSeek paid fallback mặc định false; mock phục vụ CI. Route intent Groq→Gemini và compose Gemini→Groq là cấu hình đề xuất cũ, chưa cam kết; chọn sau probe và account terms/quota thật. Tắt toàn bộ provider vẫn local parser/template hoạt động. Registry năng lực gồm model id/version, task/schema strategy, endpoint/region, terms evidence + checked_at, `training_use`, `retention`, account_scope, quota source, price source, status. Không lấy quota/terms từ S5 §20 làm cấu hình live; các số trong đó là lịch sử tham khảo.

| Data tier | External intent/compose |
|---|---|
| public | Chỉ sanitized/value-blind, policy và provider eligibility; public document cũng không gửi raw |
| private | Mặc định local, chỉ opt-in và training_use=none_verified + verified retention <= tenant bound, terms còn hiệu lực; missing/unknown→local |
| strict_private | Cấm external, không override |
| mixed | Kế thừa tier nghiêm nhất xuống mọi derivative |

Public classification cần evidence/admin, ticker không đủ. Scoped internal GO0 rights không nâng public tier. `EgressPermit` one-use bind payload hash/task/provider/model/tenant/tier/deadline/token budget; retry cấp permit mới, denial→local, không route vòng để lách. Connector/webhook cũng phải có permission riêng. Không teacher/dev runtime import; không remote telemetry raw.

### 16.3 Quota, retry, fallback

Quota account_scope tổ chức/dự án theo evidence, không nhân quota bằng nhiều key. Atomic reserve/reconcile RPM/TPM/RPD và các chiều provider đã xác minh; Redis khi multi-worker; fair queue weights/burst theo tenant, account quota và deadline. Budget tháng/job/user/tenant hard cap; unknown price không free; paid disabled thì zero paid calls. Secret env/secret manager, runtime/dev keys tách và không dùng dev job ăn quota runtime. Không tự chạy probe khi chưa được cấp quyền/key.

Transient timeout/5xx/network: backoff+jitter bounded; 429 dùng reset hint, route đủ quota hoặc local; auth error không retry, circuit theo key; policy/budget denial local; schema invalid retry một lần hoặc fallback; model unavailable disable registry entry; uncertain upstream acceptance không blind resend (không hứa exactly-once billing). Circuit breaker tham số S5 (5 lỗi/60s/30s) và timeout 5s intent/8s compose chỉ đề xuất, cần đo. Cache tenant/tier/task/policy/model/schema/prompt hashes; composer no cross-run reuse trước safe remapping; cache hit recheck rights/terms/refs. Log hashes/usage/latency/reason, không raw prompt/tool output.

### 16.4 Kiểm thử Gateway

Contract suite chung mock và adapters; schema strategy ladder native JSON schema→tool-call schema→JSON validated→ineligible. Probe synthetic only; token exact-copy, schema, intent accuracy, cost/latency, fallback và rejection. K19=invalid drafts / responses validated theo model (first/all attempts), K20=external-routed requests cuối dùng template / external-routed requests; tách forced-local và renderer faults, không đặt threshold trước baseline. Canary số user, raw document, names, cross-run tokens, private denied, no streaming, no hedging, quota concurrency, stale terms, cache revalidation, no provider direct import. Account/live test NOT_RUN tới khi đủ quyền.

## 17. API, jobs, CLI và UI

Giữ `/v1` contract mục 11 S3 (phụ lục 23.5). API chỉ gọi services qua auth/policy, không dùng đường tắt cho review/crop/export. `POST /documents` trả receipt 202; job state QUEUED/RUNNING/S0–S10/COMPLETED/PARTIAL/WAITING_REVIEW/FAILED; retry/checkpoint/idempotency. WAITING_REVIEW không tính completed verified. `POST /agent/run` trả run_id, GET result chỉ sau verified; SSE progress events + result_ref, authorization mỗi replay, no raw answer/tool result/token stream. New OCR status fields thêm optional DTO qua compat review; nếu cần endpoint reprocess/recovery thì auth, budget, idempotency và schema version riêng, chưa mở tự do cho model.

CLI backend-first: ingest, job status/watch, review export/import (crop/manifest/hash), analyze ratios/piotroski/trend/assessment, agent run, export, evaluate, config validate. CLI permissions tương đương API; no arbitrary path/expression. CLI dev harness có thể đọc fixture nhưng phải phân biệt dev artifacts với admitted facts. Export JSON/MD/XLSX có formula lineage, warnings, effective mode/tier; spreadsheet injection defense cho text và codes/số lớn không mất precision. HTTP errors 401/403/404/409/422/429/503, typed business ABSTAIN không biến thành 500.

UI sau backend hoặc minimal review workbench khi workflow cần: Upload + document status, page/region viewer, table grid + source crop side-by-side, OCR observations/compare, issues/review queue, Q&A citations, ratio/trend/Piotroski panels, settings profile CPU/GPU và mode, admin. Dễ dùng, không trang trí quá mức. Hiển thị khác nhau “đọc đúng nguồn”, “đã qua validation”, “đã kiểm toán”, “chưa xác minh”. Không hiển thị raw confidence như % đúng. Không có UI action “approve all” không review authority. Không hiển thị Grade nếu POLICY_UNAPPROVED.

## 18. Security, dữ liệu, license và hạ tầng

### 18.1 Threat model

| Threat | Control |
|---|---|
| Prompt injection trong PDF/Word/URL/query | Nội dung là dữ liệu, whitelist tool schema, no tool policy from docs, query guard |
| Malicious PDF/archive/macro/XXE | MIME thật, page/file/expansion/entry limits, safe parsers, isolated workers, no macros/external links |
| SSRF/redirect/DNS rebinding | HTTP(S), resolve+connect bound IP, chặn reserved/private/metadata IPv4/6, kiểm redirect, time/body caps, no auth forwarding |
| Cross-tenant evidence/cache/crop | Composite tenant keys + ACL trên mọi read/write, tombstone purge, tests IDOR |
| Data exfiltration qua model/telemetry | Network deny worker, permit-only adapters, no raw logs, canary network capture |
| Model/dependency supply-chain | Pin hashes + SBOM + license review + trusted source, no arbitrary remote model code, offline runtime artifacts |
| Resource exhaustion | Quotas, bounded DPI/pixels, queue/concurrency, per-worker timeout/kill, cancellation |
| Tamper số liệu và review | Append-only revisions, expected_revision, audit, verify output hash, backups |
| Spreadsheet injection | Text escaping, controlled formulas, preserve canonical numeric strings |
| Policy bypass | Registry gate, startup validation, permission ctx server, architecture AST/import tests |

### 18.2 Data governance

Hồ sơ D-DATA-USE-20261106 cho phép xét scope nghiên cứu/thử nghiệm/huấn luyện nội bộ phi thương mại trên tập hash đã review; không mặc định là quyền thương mại, phân phối, public classification, API ngoài hoặc nguồn mới. Báo cáo này ghi nhận quyết định cũ, không phải ý kiến pháp lý cập nhật. Khi thay nguồn, mục đích hoặc thương mại, phải đánh giá lại quyền và điều khoản bằng nguồn chính thống/chuyên gia. Không gửi PDF/crop/dataset ngoài; không private training mặc định. Dataset card ghi source, acquisition date, hash, rights scope, access restrictions, permitted uses, approval refs, retention và deletion rights. A89 thời hạn lưu pháp định còn chưa xác minh; không đồng nhất với 30 ngày private operational artifacts A46.

Phân biệt code license, model weights, training dataset, third-party runtime/dependency, export/distribution terms. Duyệt từng pinned artifact, không coi toàn stack permissive vì repo code MIT/Apache. Giữ NOTICE/SBOM, build lock và vulnerability review. PyMuPDF bị loại mặc định theo S4 A65–A66, chỉ thay khi review license/ADR. MinerU/Surya/local VLM optional vì cần kiểm terms/model license và footprint. Không tự cài global, hook, plugin, không thay Git global config/quyền hệ thống; virtualenv/container repo-local.

### 18.3 Stack và profiles

| Thành phần | Baseline |
|---|---|
| Python / validation | Python 3.11+ theo nguồn, Pydantic v2, Protocol/ABC, extra=forbid; pin sau compatibility smoke test |
| API/CLI | FastAPI + CLI, OpenAPI schema, structured errors |
| Storage | PostgreSQL + pgvector; local BM25; local blob dev, object store port về sau |
| Queue | Memory dev/test; Redis + DB checkpoint/outbox khi production/concurrent |
| Native/vision | PDFium/Pillow, pdfplumber, optional OpenCV, PaddleOCR/Tesseract adapters |
| Office | openpyxl/python-docx, cached formulas provenance, no execution |
| Analytics | Decimal/integer, safe DSL, no LLM arithmetic |
| Agent | Local state machine + typed registry, no heavy framework bắt buộc |
| Observability | Structured logs/traces, local metrics, no raw report/prompt in logs |
| Eval/CI | pytest unit/property/contract/integration/security, pinned manifests, resource profiles |

Không thêm OpenSearch/Qdrant/Celery mặc định (A37). Linux/Windows support cần chạy thật; không báo Linux verified từ fixtures Windows. Production profile phải có TLS, encryption at rest, scanner nếu policy yêu cầu, secret management, backups/restore test, data retention/purge, readiness checks, atomic quotas và isolation. Nếu thiếu → not ready, không gắn production label. A38 baseline file 50MiB/300 trang, URL 20MiB/3 redirects/15s, archive expansion ratio100/200MiB là giới hạn cũ đã duyệt cơ sở; rà soát khi gặp nguồn thật, không silently truncate. OCR memory/pixel/timeout caps xác định theo máy dev. Source data, crops, embeddings, caches, traces, exports và backups có ACL/retention/purge plan; audit metadata cần lưu theo policy hợp lệ.

## 19. Kiểm thử và benchmark độc lập

### 19.1 Tách build, dev calibration và final evaluation

**Build set**: synthetic fixtures có đáp án tự xây, ca mutation, tài liệu thật có quyền dùng và một số kiểm tra tay nhỏ. Mục đích phát triển/test hợp đồng, không tính KPI chính thức. **Dev/calibration**: báo cáo thật đa dạng, có phần ground truth do người kiểm; dùng chọn route, model/backend, preprocessing, thresholds. **Regression**: FPT đã biết đáp án và các lỗi HPG/HDG/GMD trong hồ sơ, không gọi unseen. **Holdout/benchmark**: doanh nghiệp/nhóm doanh nghiệp khác dev và dữ liệu tune, khóa manifest/hash/version, source scope, expected census, question cohort, scoring protocol trước chạy. Không lấy output OCR/LLM làm ground truth, không chọn lại cohort/denominator sau kết quả. Nếu sửa sau holdout, ghi đây là evaluation vòng mới, cần holdout mới hoặc phân biệt regression.

Tạm hoãn việc thủ công toàn bộ 150 mã và gold quota cũ là đề xuất về **thời điểm**. Không tuyên bố 150 mã là rubric của S3/S4; đây là kế hoạch rộng hơn trong trao đổi dự án. S4 §13 từng quy định >=30 manifests, >=10 B/C gồm >=4 C (>=2 text, >=2 scan), C-only K02/K04/K18 numeric; S4 §20 đã điều chỉnh census selected-core và temporal re-entry một reviewer. Hồ sơ S1 còn target Phase6 >=100 gold trong kế hoạch cũ. Giữ tất cả là baseline lịch sử, không tự sửa/đếm lại. ADR R01 ghi nhận gate v3 thay cho việc dùng GO0 cũ để chặn build. Khi benchmark, mẫu đủ đại diện, quy mô do owner chốt trước, công bố denominator/CI và phạm vi; ưu tiên subset benchmark độc lập có nhãn đủ hơn dataset lớn toàn candidate.

### 19.2 Dataset tiers và truth

Gold A (totals), B (A + detail sample theo seed/pool), C (complete scoped numeric census được duyệt) là tiers của nhãn, không phải trust A–D của runtime. Scope selected-core C không tương đương toàn mọi ô tài liệu; báo đủ included/excluded reason trước đo. Gold/3 tooling bảo toàn source marks/EPS/duplicate codes/uncoded rows; không bỏ ô khó để tăng accuracy. Một reviewer tự gõ lại theo thời gian 10–20% tập B theo quyết định cuối S4 §20, không gọi inter-annotator agreement. Nếu có reviewer thứ hai độc lập ở benchmark v3 thì đó là đề xuất tăng chất lượng, không giả đã có. Mọi approval gắn actual reviewer, source hash, census, timestamp, decision digest. Candidate/silver/fixture/native consensus không tính gold. Không dùng VLM teacher ngoài khi chưa có quyền riêng; runtime không import teacher.

### 19.3 Metric definitions và target

| Metric | Mẫu số / định nghĩa | Target kế thừa hoặc đề xuất |
|---|---|---|
| Numeric cell exact accuracy (native/scan riêng) | #correct typed value + sign/measure/unit/semantic key / expected numeric cells trong scoped gold; missing/wrong/extra báo riêng | S1 target native >=99,5%, scan >=98,5%; không kết luận đạt trước benchmark |
| Cell detection & mapping | TP/FP/FN theo source position và semantic key, missing rows/period/scope errors | Báo precision/recall/F1; target sau baseline |
| Silent error rate | #wrong expected cells được pipeline cho qua không cờ / expected labeled cells; báo thêm #wrong admitted / #admitted | S1 <=0,1% trên bộ vàng, báo cả coverage để tránh lách bằng block hết |
| Admitted coverage | #eligible expected facts / #expected facts | Chưa có ngưỡng đo; pin target trước release |
| Accounting rule coverage | applicable evaluated / expected applicable; pass/fail/not_evaluated | 100% totals applicable có kết quả hoặc flag, pass không = accuracy |
| Flag recall | #wrong cells flagged / #wrong cells | Đề xuất theo dõi, target sau dev |
| False flag rate | #correct cells flagged / #correct cells | Theo dõi chi phí review, không hạ gate để tối ưu |
| Recovery success | #wrong baseline cells sửa đúng có evidence / #wrong baseline cells targeted | Báo regressions (correct→wrong), unresolved và số attempts |
| Ratio/Piotroski correctness | #correct typed calculation results / #expected answerable calculations (missing/NA cũng chấm theo status) | S1/S3 lớp N không sai không cờ; unit/property deterministic 100% oracle cases |
| Numeric answer silent errors | #wrong unsupported/unflagged numeric claims / expected/evaluated claims, gồm binding sai | 0 trên cohort, không tuyên bố zero risk ngoài mẫu |
| Citation correctness | #citations đúng document/revision/page/region/claim / #citations evaluated | >=95% target S1 |
| Abstain recall | #unanswerable claims correctly refused / #unanswerable claims | >=95% target S1 |
| False abstain | #answerable requests bị từ chối không cần / #answerable requests | strict <=15%, useful <=5% target S1 |
| Supported Q claims | #atomic supported assertions / #assertions (assumptions riêng, không che unsupported) | strict >=99%, useful >=95% target |
| Useful coverage | #requests answered/caveats theo protocol / fixed in-domain cohort; báo answerable-only | >=90% target S1 |
| Performance | p50/p95/max wall time, cold/warm, CPU/GPU separately; docs 25 pages, query on ingested data | S1 native <30s; scan <3min; Q&A p95 <15s; chưa đo |
| Resource | peak total process-tree RSS/PSS nếu khả dụng, GPU peak, CPU time, disk model/cache, concurrency/OOM | Chốt theo hardware; không thay Python tracemalloc cho toàn RSS |
| Review effort | #review cells/doc, minutes/doc, %unresolved | Dev baseline rồi tối ưu |
| Security | forbidden egress count, ACL/side-effect bypass, invalid receipt escapes | 0 trong suite và canaries; bất kỳ lỗi nào là release blocker |
| Gateway | intent accuracy, K19/K20, quota/cost/fallback p50/p95 | Đo khi có quyền, threshold pending approval |

Accuracy native/scan/hybrid tách riêng, từng template/family, quality/resolution, language, period column, statement type, totals/details/sign/zero, before/after human review. C-only numeric KPI theo rubric cũ trừ ADR thay cohort; denominator không bỏ blocked/missing để tăng accuracy. Báo confusion matrix trạng thái raw mark, false admissions, unscored extras. Wilson 95% cho proportion và bootstrap theo document/entity khi đủ cụm (S4 A42); small sample n ghi rõ CI, không gọi “đạt 99,5%” nếu chưa đủ chứng minh. Số đo zero observed errors không đồng nghĩa bảo đảm zero error.

### 19.4 Benchmark ablation để chứng minh giá trị OCR chồng OCR

| Run | Cấu hình | Câu hỏi đánh giá |
|---|---|---|
| B0 | Native-only trên native eligible; primary OCR-only trên scan (observations, không cho admission trái trust policy) | Baseline reading quality/resources |
| B1 | Primary + independent verification | Consensus phát hiện bao nhiêu lỗi, giá resource/coverage |
| B2 | B1 + table structure/geometry fusion | Giảm misalignment, wrong period/code? |
| B3 | B2 + accounting validation + constrained repair | Giảm silent errors, không tăng wrong corrections? |
| B4 | B3 + adaptive route/crop/cache/lazy worker | Cùng policy, latency/RAM/VRAM giảm thế nào? |
| B5 | B4 + optional advanced/local VLM | Có ích đủ để giữ model nặng? |
| A0/A1 | Fixed tool sequence vs adaptive local Agent recovery, cùng admitted rules | Agent có tăng answerability, citation và recovery mà không giảm an toàn? |

B0/B1 là offline observations hoặc shadow runs; không bypass runtime policy để lấy score. Dev set dùng chọn cấu hình; final selected pipeline và frozen comparisons chạy holdout theo plan đã chốt. Cùng files/weights/settings/hardware/concurrency; clear cache cho cold, warm defined; báo load/unload time, resource budgets, route histogram, independent-reading coverage, retries, model calls avoided, false recovery, output errors. Không khẳng định chồng nhiều OCR luôn tốt hơn. Giữ engine mới khi cải thiện metric có ý nghĩa trên dev và không vi phạm accuracy/security/coverage guardrails; nếu không giữ minimal stack.

### 19.5 Test matrix bắt buộc

| Layer | Case tối thiểu |
|---|---|
| Schema/registry | safe integer boundary 2^53, Decimal fraction/scale, closed enums, AST depth/nodes/width, unknown fields/refs, version rollback, no bypass |
| Ingestion/security | MIME mismatch, oversized PDF, zip bomb, malicious XML, encrypted/corrupt PDF, redirect/DNS rebinding, unauthorized docs |
| Geometry/native | 0/90/180/270, skew, CropBox/MediaBox, PDF overlay, Unicode/cid, signature-only, bbox round-trip, native+scan mixed page |
| OCR | sign/dash/blank, missing/extra digits, engine disagreement, shared weights not independent, crop mismatch, cell joins, timeout/OOM/disabled model |
| Table semantics | 2/4 columns, Q/YTD alias, TM roles, continuation, merged header, duplicate/no-code, source unit vs summary unit, template changes |
| Validation | one-digit error, two compensating errors, memo double count, no unique repair, truncated candidate search, source conflict, missing→NOT_EVALUATED |
| Canonical/revision | private/public merge, stale review409, rejected not published, partial fact dependency, restatement conflicts, transaction rollback/retry/purge |
| Ratio | every 15 + variants, zero/missing/negative denominator, period mismatch, rounding, large VND, holding, parent equity, no C/D input |
| Piotroski/Trend/Assessment | UNAVAILABLE not0, wrong comparison year, F7 conflicting source, <3 trend, score policy unapproved, OCF14 no double score |
| Retrieval | entity/scope/period wrong with high similarity, stale index, no cross-tenant, exact citations, raw text not numeric fact |
| Agent | misleading user number, ambiguous period, missing consolidated, tool not allowed, loop budget, recovery no evidence, no unauthorized side effects |
| Output | swap ROE/ROA, period, sign, unit, omitted caveat, fake source, Unicode/word digits, local renderer fault, template fallback, export receipt |
| Gateway | mock matrix, no raw egress, no history, no streaming/hedging, stale terms, quotas atomic, provider off, paid off, token collisions |
| Resource/load | cold/warm, concurrent queue, worker crash/OOM, cancel, partial checkpoint, fairness, measured peak memory, recover lease |

## 20. Lộ trình xây dựng lại FinAgent

### 20.1 Nguyên tắc triển khai theo vertical slice

Không viết toàn bộ module rồi mới nối. Tạo đường chạy tối thiểu từ một PDF đến một fact có evidence, một ratio và một câu trả lời local verified. Mở rộng từng lớp với contract tests. Agent phải chạy ngay trên fixture canonical có oracle trước khi OCR hoàn thiện để hai phần phát triển không chặn nhau. OCR observations và financial validation có test độc lập. Không mock kết quả cuối để báo hoàn thành. Gate build khác gate benchmark/production. Thời gian thực hiện phụ thuộc đội ngũ/máy; báo cáo cũ S1 §15 ước tính 30 tuần nhóm 3–4 người, không dùng làm cam kết mới.

### 20.2 Milestones đề xuất và gate

| Milestone | Nội dung và deliverables | Exit gate (dev, không phải KPI tổng quát) |
|---|---|---|
| M0 Rebaseline | Repo mới, source references/hashes, ADR R01–R05, scope, contracts, CI, hardware/license inventory, small fixture datasets, configuration, threat model | Owner approve baseline/gate; schema/registry/AST/import tests; no data loss; source paths/version manifest; no fake GO0 pass |
| M1 Vertical slice native | Safe ingestion, local blob, document/page route, PDFium/pdfplumber, number normalization, simple table/metadata, template fixture, provenance/crop | Native sample + synthetic edge cases round-trip, errors typed; scan route recognized not pretended OCR |
| M2 OCR-on-OCR MVP | Paddle mobile, Tesseract adapters, OCR registry/lineage, cell batching, geometry, worker isolation, baseline resource profiler | Real offline smoke per adapter, independent numeric reading tests, conflict/dash/sign handling, no raw egress; no full benchmark claim |
| M3 Financial understanding | B01/B02/B03 mappings, period/unit/scope, S8 rules, repair candidates, review API/CLI, append-only store/publish, snapshot | Fixture/real dev checked cases, mutations and missing/block semantics, store atomic; review trace; no auto-gold |
| M4 Analytics + retrieval | 15 ratio, variants, Piotroski/trend, applicability, BM25/structured retrieval, local evidence, B09 support incrementally | Exact manual/fixture oracles, kernel pure, scope/period filters, provenance; Assessment gated |
| M5 Agent core | Single local planner/ToolRegistry, evidence requirements, recovery orchestration, Gate, template composer, renderer/Verifier, structured output | End-to-end PDF→fact→ratio→answer; unanswerable tests; no external APIs needed; all sinks verified |
| M6 Adaptive optimization | Structural engine on demand, cache/worker warm pool, lease scheduler, adaptive crop/DPI, fault recovery; Docling/advanced as justified | Dev ablation resource + accuracy/coverage, tests no trust downgrade; optional features disabled if no benefit |
| M7 Gateway + API hardening | Mock then provider adapters subject to keys, value-blind, egress, quota, fairness, local fallback, /v1 job/events, export, Office/URL/text, minimal review UI if needed | Contract/security suite, live tests separately NOT_RUN when no keys; no raw egress; restart/retry; feature scopes explicit |
| M8 Independent benchmark | Freeze rights-reviewed holdout, independent labels/questions, run selected pipeline and ablation, report metrics and CI | KPI evidence and owner acceptance; report failures honestly; no tuning holdout; evaluate Assessment separately |
| M9 Release & extensions | Production readiness/security/retention, accepted supported templates/hardware, documented limitations, UI professional, sector packs later | No critical security/data issues, release approval; internal research use remains until commercial rights review |

M1–M5 can develop partly in parallel by using ports and fixtures. M2 engine candidates may be integrated after M0 approves the greenfield baseline and artifact rights; M8 benchmark is mandatory before verified product claims, not before first code. Use a tiny checked dev set from rights-cleared reports as soon as available, not zero labels. M6 optimization from measured bottlenecks; do not integrate eight models at once. M7 optional providers need not block core local, but report provider functionality unverified. M9 deployment release not automatic from benchmark score.

### 20.3 Suggested repository structure

```text
finagent/
  contracts/             # shared immutable DTOs, IDs, policy context, ports
  policy/                # versioned registry.bundle and PolicyResolver
  security/              # auth, ACL, egress, limits, safe fetch
  ingestion/             # upload, source metadata, file safety
  jobs/                  # coordinator, leases, checkpoint, outbox ports
  router/                # document/page classification
  extraction/
    media/               # PDFium/Pillow, transforms/crop
    pdf_text/            # native words/glyphs
    office/              # Excel/Word later
    ocr_layout/          # image preprocessing, layout, table fusion
    numbers/             # raw → typed candidate
  ocr/
    contracts/           # proposed local OCR DTOs, lineage, task specs
    adapters/            # paddle_mobile, tesseract, structure, optional adapters
    registry/            # pinned local artifacts and capabilities
    routing/             # plan/escalation rules
    workers/             # process isolation, engine lifecycle
    resources/           # lease, scheduler, profiler
    cache/               # immutable observation cache
  statements/            # templates, period/scope/unit, semantic mapping
  validation/            # typed rule DSL, graph, repair proposals
  review/                # human workflow/authorization
  store/                 # canonical, blob, snapshots, PostgreSQL adapters
  retrieval/             # structured query, BM25, local vectors
  analytics/             # ratio, piotroski, trend, industry, assessment
  agent/                 # planner, single strategy, recovery controller, tools
  evidence_gate/         # evidence requirements, Gate, output verifier
  llm_gateway/           # external intent/compose ONLY
  local_models/          # local model port and local inference
  sector_packs/          # generic@1 baseline
  api/                   # composition root, FastAPI, CLI
  export/                # verified output JSON/MD/XLSX
  observability/         # structured trace, metrics, profiler
  corpus/                # manifests/rights/labels (dev tooling isolated)
config/                  # policy, templates, rules, ratios, local OCR profile
schemas/                 # versions/frozen or proposed snapshots, manifest
models/                  # manifest only in git; controlled artifact location
tests/                  # unit/property/contract/integration/security/golden
eval/                   # benchmark harness + frozen cohort manifests
docs/                   # ADR, architecture, contracts, runbook, progress
data/                   # gitignored, ACL protected, no public static
```

Tên thư mục là đề xuất; không tạo implementation trùng lặp của registry/ports. Use composition root to inject adapters. Không chuyển hoặc tái sử dụng mã nguồn cũ; chỉ tham khảo đặc tả và bài học thiết kế. Keep old artifacts immutable outside new runtime data. Separate model bundle optional installs from application dependencies; reproducible locks, no secrets in repo.

### 20.4 Work item template for coding Agent (Claude Code or other)

Mỗi tác vụ phải ghi: ID/milestone, mục tiêu, tham chiếu nguồn và giả định, phạm vi được phép/bị cấm, hợp đồng input/output, file được sửa, quyền dữ liệu, bộ test, tiêu chí nghiệm thu, xử lý lỗi, phụ thuộc và artifact evidence. Before code: read current baseline/ADR/schema/registry and inspect repo; report conflicts. Implement smallest coherent slice, run targeted and regression tests, report commands/exits and changed files. No modifying gold/expected results to pass. No changing financial semantics or frozen schema without ADR. No installing global packages or sending files outside. If missing permission/key/model/data, mark NOT_RUN/BLOCKED, not PASS. Update `PROGRESS.md`, test plan and docs; include known limitations, unresolved cases and next dependent work. Only owner can approve baseline, gold, gate, policy, data usage and release.

**Definition of Done per module:** typed contract + implementation + error paths + unit/property/contract tests + integration where dependent + resource/security checks as applicable + trace/metrics + versioned config + docs + evidence of actual execution. Mock-only != module complete. **Definition of Done per milestone:** all mandatory items done or explicit accepted scope exception with reason; no unresolved critical data/security errors; regression passes; artifact manifest and owner gate decision. Mark test `PASS/FAIL/NOT_RUN/BLOCKED` separately from module/milestone status.

## 21. Phát triển sau core

Giữ EP1–EP12 của S2/S3, dùng thực từ ngày đầu qua generic@1, template/rule registry, classifier, tool/role registry, external Gateway/local ports, feature flags và versioned API. Extension không được đổi số core theo cùng formula, không bỏ Verifier, không nới D/ACL/privacy. Generic pack có schema validation, approved status; nếu thiếu pack hợp lệ fail readiness, không hard-code fallback. Phụ lục 23.6 chứa EP và D1–D14 từ nguồn.

| Đợt | Nội dung | Điều kiện |
|---|---|---|
| E1 | Auto industry classification + Công nghệ pack + extended metrics (DSO/DIO/DPO, CCC, EBITDA/FCF) | Core stable, rights-cleared industry labels, expert-reviewed definitions, regression |
| E2 | Logistics asset-heavy/light, peer benchmark, UI hoàn chỉnh | Comparable scope/period/basis, industry sample/date, no score distortion |
| E3 | Bank family, NIM/CIR/NPL/CASA/LDR/coverage/capital | Verify A1–A7 S2, official template/regulations and expert, not default generic ratios |
| E4 | Supervisor + Financial Analyst + Sector Specialist, Reconciliation/QA/Risk later | A/B beats single on supported claims and domain quality, latency/cost target ~<=2× as old proposal; keep single if not |
| E5 | SME/IFRS/English, securities/insurance, local VLM/on-prem, context/summarization | Individual policy/license/schema review; no private training without opt-in |

Financial extensions not automatically in core: Altman Z″/Beneish thresholds need validation; P/E/P/B need market price/shares entities and connectors, ADR. Bank core may reuse canonical family/dimensions/DSL but not guaranteed; source and calculations must be demonstrated, not inferred from fields. Public snippet external summarization conflicts with current no-raw-egress invariant; keep disabled; any change requires explicit policy redesign, not merely feature flag. Multi-agent shares evidence refs, no free-text numeric transfer, bounded role messages and budget; Verifier remains final deterministic service.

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

### 22.2 Decision register mới (chờ phê duyệt)

| ADR | Vấn đề | Đề xuất | Status |
|---|---|---|---|
| R01 | Gate GO0 cũ chặn phát triển | Rebaseline capability-first, keep historical NO_GO, new M0 build gate and M8 independent benchmark gate | DIRECTION_CONFIRMED; baseline M0 pending |
| R02 | Xây lại vs giữ frozen contracts | Giữ nguồn cũ bên ngoài; thiết kế contract mới, không mang freeze cũ; sau freeze mới áp dụng review/version/migration | PROPOSED |
| R03 | Multi-tier OCR policy | Native first, Paddle mobile candidate + independent Tesseract; structure/escalation on demand; no same-weight double votes | PROPOSED |
| R04 | Local OCR contracts/registry and Agent recovery | Separate local registry + typed ports, no changes to external intent by default; side effects controlled | PROPOSED |
| R05 | Resource profiles and dev budgets | CPU-first, lazy pool, measured limits, optional GPU; no admission downgrade | PROPOSED |
| R06 | Local VLM | Disabled until justified/license-reviewed/local-only; no sole numeric authority | PROPOSED for later |
| R07 | Benchmark plan | Freeze independent cohort and labels/question protocol, targets and denominator; rights review and owner signoff | PROPOSED |
| R08 | Template support 2026 | Verify signed authoritative regulations and actual report templates; bridge mapping per fact | OPEN |
| R09 | Assessment policies | Keep generic v0 and POLICY_UNAPPROVED until expert/owner corpus run; no auto bands | KẾ THỪA / approval pending |
| R10 | Commercialization | Retain internal non-commercial scope; review legal/data/model rights before distribution | KẾ THỪA / later decision |

### 22.3 Cách duy trì kiến trúc và báo cáo

Duy trì `ARCHITECTURE.md` mới, `ASSUMPTIONS.md` (ID/status/evidence/verification owner), `LLM_GATEWAY_DESIGN.md` kế thừa D-GW, `OCR_ARCHITECTURE.md`, `DEVELOPMENT_PLAN.md`, `EVALUATION_DESIGN.md`, `PROGRESS.md`, schema manifest, dependency/SBOM, data card/rights register và ADRs. Bộ thiết kế hiện đã được soạn; manifest schema, ADR thực thi, SBOM và runbook vận hành sẽ được tạo ở milestone tương ứng. Đổi config có version/hash, tests và rollback. Review status theo milestone và evidence; không nới acceptance vì deadline. Nếu source mâu thuẫn, owner adjudicate, ghi ADR và cập nhật cross-reference. Tài liệu cũ giữ ngoài repository mới như hồ sơ lịch sử.

### 22.4 Kết luận

FinAgent v3 nên ưu tiên một pipeline tối thiểu hoạt động thực tế: native PDF → OCR primary + independent reading → cấu trúc bảng → ngữ nghĩa → validator/recovery → canonical → ratio kernel → single Agent → gate/renderer/verifier. Tối ưu bằng route theo vùng, lazy loading, cache, batching, worker isolation và budget. Đầu tư vào khả năng tự tìm bằng chứng và biết khi không thể kết luận thay vì xây mô hình OCR từ đầu hoặc chạy mọi model cùng lúc. Benchmark độc lập là điều kiện chứng minh năng lực, không phải điều kiện để bắt đầu xây phần mềm. Giữ toàn bộ quyết định an toàn, phân biệt đề xuất với phê duyệt và không đánh đồng tốc độ với chất lượng.

---

## 23. Phụ lục kỹ thuật và đối chiếu nguồn

Các bảng kế thừa bên dưới dùng tra cứu; không phải schema JSON mới hoặc bản frozen. File chuyên trách trong package có thẩm quyền theo README; nguồn cũ chỉ để truy vết. Các ID và công thức gắn template/version; không áp vào mọi mẫu một cách ngầm định. Khi có khác biệt, nội dung điều chỉnh tại mục 2 và A-ID có thẩm quyền hơn đoạn lịch sử.

### 23.1 Danh sách 14 schema frozen trong hồ sơ cũ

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

### 23.2 Catalog quy tắc kế toán tối thiểu (S3 §6.2)

| Rule ID | Nhóm / phép kiểm | Mức và hành vi |
| --- | --- | --- |
| A001 | Ký tự/group3/locale, dấu âm,0/missing | BLOCK normalization ô lỗi; lưu raw |
| A002 | Role cột code/note/value, số lượng cột, merged/header match | BLOCK ô lệch cột; không đọc4/7 thành amount |
| A003 | Currency/unit/scale rõ và nhất quán theo bảng | BLOCK unit ambiguous; bảng giải trình triệu là secondary |
| A004 | Bbox/lineage/period/code mapping hợp lệ | BLOCK không provenance/template mapping |
| B001 | `100=110+120+130+140+150+160` theo đúng rows của template | BLOCK; row optional chỉ bỏ theo completeness proof của template, không missing=0 |
| B002 | Mọi total/parent signed children ở100/130/140/160/200/210/220/221/227/250/260/270/300/310/330/400/420 và total khác template | BLOCK; mỗi direct child một lần, dự phòng âm đúng dấu, memo không cộng thêm |
| B003 | `280=100+200`; `440=300+400`; `280=440` | Core BLOCK; fail không sửa duy nhất →REJECTED |
| B004 | B02 `10=01−02`, `20=10−11` | BLOCK theo template |
| B005 | B02 mẫu FPT `30=20+22−23−25−26`;24 là memo | BLOCK; template cũ21 không tự dùng mapping22 |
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
| E002 | Capital/par_value=issued shares, treasury shares distinction | WARN `SOURCE_INCONSISTENCY`; FPT31/12/2025 giữ số gốc |
| E003 | Interest cost≤finance cost | WARN; FPT giải thích bởi net FX trong TM18; không D chỉ vì heuristic |
| E004 | Effective tax reasonableness/declared reconciliations | WARN theo context; không hard-code luật thuế chưa xác minh |
| E005 | Holdings/dividend/related-party concentration evidence | WARN/applicability flags, không thay amount |
| E006 | Nhãn công thức in không đầy đủ nhưng các ô khớp phương trình đúng | INFO `SOURCE_FORMULA_LABEL_INCOMPLETE`; giữ nhãn và số nguồn, không sửa theo nhãn thiếu |
| F001 | Entity/scope/family/template compatibility trong bundle/calculation | BLOCK; hỏi consolidated trên separate→SCOPE_MISMATCH |
| F002 | Flow interval/stock dates/fiscal calendar/basis join | BLOCK khi mismatch; missing period thành unavailable |
| F003 | Normalize unit/currency before combining; value type match | BLOCK; không cộng count với VND |
| F004 | Required B01/B02/B03/notes and comparisons completeness | Report requirements/missing; block tác vụ cần phần thiếu, không cấm phần độc lập |

Rule registry phải enumerate **mọi total của template đã hỗ trợ**, không chỉ các ví dụ trên. Đánh giá exact VND tolerance0; nguồn rounded±1 display unit bằng VND tương ứng, giá trị nguồn lưu như đã đọc không sửa theo tolerance. Warn không tự chuyển đúng OCR sang D. Confidence có native/format/consensus/equation/human components, không giả xác suất thống kê trước calibration. Repair chỉ sau rule result, không được thay nhãn vàng.

### 23.3 15 công thức và biến thể (S3 §7.1)

| ID | Biểu thức chính (mã minh họa template FPT) | Biến thể/cờ bắt buộc |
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

### 23.5 Hợp đồng HTTP /v1 (S3 §11.1)

| Endpoint | Request/response chính và quyền |
| --- | --- |
| `POST /v1/documents` | multipart file+metadata+requested tier/mode;202 IngestionReceipt; document:write; Idempotency-Key |
| `POST /v1/documents/url`, `/text` | URL/text schema typed+metadata;202receipt; URL guard trước network |
| `GET /v1/documents`, `/{id}`, `/{id}/status` | pagination/summary/status; document:read |
| `GET /v1/documents/{id}/statements` | Statement summaries/versions with filters; statement:read |
| `GET /v1/statements/{id}`, `/{id}/validation` | Admitted typed values or validation issues; statement:read |
| `GET /v1/companies/{id}/periods`, `/ratios`, `/trend`, `/piotroski`, `/assessment` | Same schemas/tools, Selection query; assessment force strict |
| `GET /v1/documents/{id}/notes/{number}` | NoteTableView/extractive span refs; no egress |
| `GET /v1/reviews`, `/{id}`, `/{id}/crop` | ReviewCase with original bbox/transform/candidates; review:read; crop stream authenticated |
| `POST /v1/reviews/{id}/resolve` | ReviewDecision+expected_revision+Idempotency-Key; review:resolve/admin;409stale |
| `GET /v1/jobs/{id}`, `/{id}/events` | JobStatus và SSE/replay; job:read scoped tenant |
| `POST /v1/agent/run` | question+optional typed selection,mode,tier upper bound;202run_id; agent:run |
| `GET /v1/agent/runs/{id}`, `/{id}/events` | AgentResult hoàn chỉnh qua GET; SSE chỉ progress và result_ref sau Verifier, không answer chunks; agent:read |
| `GET /v1/agent/runs/{id}/export?format=json` (hoặc md/xlsx), `purpose=...` | Verified export với mode/tier/policy metadata; export:create |
| `GET/POST /v1/admin/keys`, revoke endpoint | Admin only, secret tạo trả một lần, chỉ hash lưu; không tự tạo user credentials trong M0 |
| `GET/PUT /v1/admin/config` | VersionedConfig+optimistic version, allowed flags/limits, admin only, audit; không nhận arbitrary code |
| `PUT /v1/documents/{id}/privacy` | TierChange with reason/public evidence, nâng theo quyền/hạ admin; invalidate derived ACL/cache |
| `DELETE /v1/documents/{id}` | Explicit authorized retention/purge job + PurgeReport; không coi delete một row là xóa hết derivatives/backups |
| `POST /v1/admin/webhook-subscriptions` | Opt-in approved HTTPS target+event types, scope, secret ref; default disabled, minimal id/status payload |
| `GET /health`, `/health/ready`, `/openapi.json` | Liveness không lộ secrets; readiness checks deps/policy/security config; `/v1` được phản ánh trong OpenAPI nghiệp vụ |

Mọi mutating request có idempotency key bind tenant+route+body hash; reuse khác body→409, key expiry configurable. Pagination cursor stable, bounded limit. Auth401/permission403/notfound404/invalid422/conflict409/rate429/dependency503 dùng cùng error schema. i18n key vi/en; effective mode/tier trong responses; public health metadata dùng deployment defaults, không lấy tier do client tự khai làm sự thật.

### 23.6 Điểm mở rộng và các hướng phát triển (S2 §§3–4)

Bảng này đối chiếu với mục 22 của Báo cáo chính.

| EP | Điểm mở rộng | Thêm gì | Cách thêm |
| --- | --- | --- | --- |
| EP1 | Ratio Registry | Chỉ số mới, biến thể công thức | Viết định nghĩa khai báo + ca tính tay; trạng thái experimental → extended |
| EP2 | Sector Pack Interface v1 | Gói ngành: trọng số, ngưỡng, cờ đỏ, luật áp dụng, chỉ số bổ sung | Thêm tệp gói đúng schema; nạp và kiểm tra khi khởi động |
| EP3 | Kho mẫu biểu (Statement Template Registry) | Mẫu biểu mới (ngân hàng, doanh nghiệp nhỏ và vừa, IFRS…) | Thêm ánh xạ mã số → mã chuẩn, nhận diện mẫu, nhãn tiếng Việt/Anh |
| EP4 | Kho quy tắc kiểm tra (Validation Rule Registry) | Đẳng thức và quy tắc hợp lý riêng cho mẫu biểu | Thêm quy tắc khai báo gắn với template\_id |
| EP5 | Luật áp dụng (Applicability Rules) | Điều kiện N/A hoặc NOT\_MEANINGFUL theo loại doanh nghiệp | Khai báo trong Registry hoặc trong gói ngành |
| EP6 | Classifier plug-in | Bộ phân loại trang, ngành, mẫu biểu | Thêm mô hình tuân theo giao diện: đầu vào tài liệu, đầu ra nhãn + độ tin cậy + bằng chứng |
| EP7 | Agent Role Registry và chiến lược điều phối | Vai trò agent mới; chuyển từ `single` sang `supervisor` | Khai báo vai trò: công cụ được phép, tuyến model, schema vào/ra, ngân sách |
| EP8 | Tool Registry | Công cụ mới cho Agent | Khai báo công cụ có schema và quyền; kernel hoặc truy vấn phía sau |
| EP9 | LLM Gateway: adapter và tuyến tác vụ | Nhà cung cấp, model, loại tác vụ mới | Thêm adapter, cập nhật registry năng lực và chuỗi định tuyến |
| EP10 | Evidence Source Connector | Nguồn mới cho bối cảnh ngành và tin tức | Thêm connector có điểm tin cậy nguồn |
| EP11 | Cờ tính năng (feature flags) | Bật hoặc tắt khả năng theo tầng dữ liệu và tenant | Khai báo cờ, mặc định tắt, ràng buộc theo tầng |
| EP12 | Hợp đồng API và sự kiện | Giao diện người dùng, tích hợp ngoài | Dùng API /v1 và luồng sự kiện sẵn có |

#### Bảng tổng hợp các hướng phát triển

| # | Hướng | Cần gì | Core có đổi không | Thêm bằng cách nào | Ưu tiên |
| --- | --- | --- | --- | --- | --- |
| D1 | Sector Pack Công nghệ | Chuyên gia tài chính, kho báo cáo ngành, thuật ngữ | Không | EP2, EP1, EP5 | Cao (nhẹ nhất) |
| D2 | Sector Pack Logistics | Như D1, thêm hồ sơ con nặng/nhẹ tài sản | Không | EP2, EP1, EP5 | Cao |
| D3 | Ngân hàng | Mẫu biểu tổ chức tín dụng, báo cáo mẫu, nguồn NPL/CAR, chuyên gia | Dự kiến không (xem mục 6.4) | EP3, EP4, EP1, EP2, EP5 | Cao, nặng nhất |
| D4 | Tự phân loại ngành | Kho báo cáo có nhãn ngành, huấn luyện | Không | EP6 | Cao (cần cho D1 đến D3) |
| D5 | Multi-agent | Gói ngành, định nghĩa vai trò, ngân sách gọi model | Không | EP7, EP8, EP9 | Trung bình |
| D6 | Chỉ số mở rộng | Định nghĩa, ca tính tay, duyệt chuyên gia | Không | EP1 | Cao, làm liên tục |
| D7 | Chứng khoán, bảo hiểm | Như D3 cho từng loại | Dự kiến không | EP3, EP4, EP1, EP2 | Thấp |
| D8 | Doanh nghiệp nhỏ và vừa, dữ liệu riêng tư | Mẫu biểu riêng, Excel và ảnh chụp, đồng ý dữ liệu, pilot | Không (có thể thêm bước tiền xử lý ảnh) | EP3, EP4, EP6 | Trung bình |
| D9 | Tóm tắt bằng model cho văn bản báo cáo công khai | Quyết định bật, kiểm soát tầng | Không | EP11, EP9 | Thấp |
| D10 | Tóm tắt bối cảnh ngành bằng model | Nguồn tin cậy, kiểm tra trích dẫn | Không | EP10, EP11, EP9 | Thấp |
| D11 | Giao diện người dùng | Thiết kế UI, API ổn định | Không | EP12 | Cao sau core |
| D12 | Hạ tầng: GPU, triển khai tại chỗ, VLM nội bộ | Máy, mô hình trọng số mở | Không (adapter) | EP9, EP6 | Theo nhu cầu |
| D13 | So sánh nhiều doanh nghiệp, benchmark ngành | Kho đủ lớn, định nghĩa nhóm so sánh | Không | EP8, kho chuẩn | Trung bình |
| D14 | Báo cáo IFRS hoặc tiếng Anh | Mẫu biểu, nhãn | Không | EP3 | Thấp |

### 23.7 Traceability matrix

| Phần v3 | Căn cứ chính | Thay đổi đề xuất |
|---|---|---|
| 1–3 | S1 §§1–4, S3 §§1–2, S4 §§9–20 | Build-first với benchmark độc lập, không gọi GO0 pass |
| 4–8 | S1 §§4–5, S3 §§2,5,14, S4 A06–A10/A64–A67 | OCR orchestrator, lineage, worker/resource, model registry riêng |
| 9–11 | S1 §§5–7, S3 §§4–6, S4 A11–A18/A49–52/A84–85 | Quality vector, bounded recovery và typed observation |
| 12 | S1 §§9,20, S3 §7, S4 A19–A30 | Giữ 15, variants, assessment gated |
| 13–15 | S1 §§8,10,19, S3 §§8–9, S4 A31–A36/A53/A60 | Agent adaptive recovery cục bộ, no external tool results |
| 16 | S5 §§0–20, S4 D-GW-1–8/A43–A44/A47/A53–60, S3 §10 | Value-blind, no with_values; provider routing pending |
| 17–18 | S1 §§12,18,23–24, S3 §11, S4 A37–A39/A45–A46/A88–89 | CPU-first profiles, dependency isolation, quyền nội bộ giữ nguyên |
| 19–20 | S1 §§13,15,21, S4 A40–A42/§§13–20 | Rebuild milestones, dev-vs-holdout, gate R01 pending |
| 21 | S2 §§2–12, S3 §12, S4 A48 | Extension points, single trước multi-agent |
| 22 | S3 §13, S4 D-SCH/A61–A63, S2 §11 | ADR, versioning, release readiness |

### 23.8 Nguồn kỹ thuật ngoài được kiểm tra bổ sung

Chỉ dùng để xác nhận khả năng chung của các engine ứng viên, không thay source design, không phải benchmark hoặc phê duyệt license. Đọc ngày 27/11/2026.

- [PaddleOCR PP-OCRv5 multilingual recognition](https://www.paddleocr.ai/main/en/version3.x/algorithm/PP-OCRv5/PP-OCRv5_multi_languages.html)
- [PaddleOCR local OCR deployment](https://www.paddleocr.ai/latest/en/version3.x/inference_deployment/local_inference/cpp/OCR.html)
- [PaddleOCR PP-StructureV3](https://www.paddleocr.ai/latest/en/version3.x/pipeline_usage/PP-StructureV3.html)
- [RapidOCR repository](https://github.com/rapidai/rapidocr)
- [RapidOCR model license manifest](https://github.com/RapidAI/RapidOCR/blob/main/python/MODEL_LICENSES.md)
- [Docling model catalog](https://github.com/docling-project/docling/blob/main/docs/usage/model_catalog.md)
- [Docling OCR configuration](https://github.com/docling-project/docling/blob/main/docs/concepts/OCR.md)
- [Tesseract code license](https://github.com/tesseract-ocr/tesseract/blob/main/LICENSE)

### 23.9 Manifest năm file nguồn đã đọc

SHA256 tính từ bytes file đính kèm, không phải hash corpus, schema frozen hoặc source repo.

| Tài liệu | Số dòng | SHA256 |
|---|---:|---|
| Báo cáo tiền dự án FinAgent – Hệ thống Agent phân tích báo cáo tài chính.md | 1109 | `05dcdbeba777c8d83f4e8461631a13443379248ae55fb56ea58a5567671afe64` |
| Báo cáo 2 Hướng phát triển FinAgent sau khi hoàn thành core.md | 377 | `44705e2e933bb40a6d9052e6dbf1a231109f6d6ab3541b90a5e7424d5145a570` |
| ARCHITECTURE.md | 608 | `7b1eca6205d12bc267529be7536695f2b2da4f833b6e565a8c882f681bf1fa33` |
| ASSUMPTIONS.md | 291 | `b60edefef58b9a643c65934d36af4640084b4ed3010df56c7e0db24b78814725` |
| LLM_GATEWAY_DESIGN.md | 482 | `e0ffbca7a92323cc519b9c2e6a0d47edd7482b502e25a3c6934f19e084cc6df3` |

**Kết thúc báo cáo.** Đây là đặc tả greenfield, không phải trạng thái repo cũ hay kết quả triển khai. Định hướng không chuyển code/data/Git cũ đã được chủ dự án lựa chọn; M0 vẫn cần phê duyệt đặc tả và thông số kỹ thuật.

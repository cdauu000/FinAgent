# Extension Architecture — sector packs và năng lực sau core

**Phiên bản:** Master Design Package 3.0 / standalone draft · **Ngày:** 27/11/2026 · **Trạng thái:** đặc tả khởi tạo đề xuất, chưa triển khai.

## 21. Phát triển sau core

Thiết kế EP1–EP12, dùng thực từ ngày đầu qua generic@1, template/rule registry, classifier, tool/role registry, external Gateway/local ports, feature flags và versioned API. Extension không được đổi số core theo cùng formula, không bỏ Verifier, không nới D/ACL/privacy. Generic pack structural có schema validation/version; scoring readiness độc lập theo FINANCIAL F.7. Chỉ feature cần pack fail readiness khi thiếu; không chặn ingestion/Kernel/Trend/Agent vì Assessment chưa approved. Phụ lục 23.6 chứa EP và D1–D14 từ nguồn.

| Đợt | Nội dung | Điều kiện |
|---|---|---|
| E1 | Auto industry classification + Công nghệ pack + extended metrics (DSO/DIO/DPO, CCC, EBITDA/FCF) | Core stable, rights-cleared industry labels, expert-reviewed definitions, regression |
| E2 | Logistics asset-heavy/light, peer benchmark, UI hoàn chỉnh | Comparable scope/period/basis, industry sample/date, no score distortion |
| E3 | Bank family, NIM/CIR/NPL/CASA/LDR/coverage/capital | Verify banking assumptions, official template/regulations and expert, not default generic ratios |
| E4 | Supervisor + Financial Analyst + Sector Specialist, Reconciliation/QA/Risk later | A/B beats single on supported claims and domain quality, latency/cost target ~<=2× as proposed; keep single if not |
| E5 | SME/IFRS/English, securities/insurance, local VLM/on-prem, context/summarization | Individual policy/license/schema review; no private training without opt-in |

Financial extensions not automatically in core: Altman Z″/Beneish thresholds need validation; P/E/P/B need market price/shares entities and connectors, ADR. Bank core may reuse canonical family/dimensions/DSL but not guaranteed; source and calculations must be demonstrated, not inferred from fields. Public snippet external summarization conflicts with current no-raw-egress invariant; keep disabled; any change requires explicit policy redesign, not merely feature flag. Multi-agent shares evidence refs, no free-text numeric transfer, bounded role messages and budget; Verifier remains final deterministic service.

---

### 23.6 Điểm mở rộng và các hướng phát triển

Catalog đề xuất; chưa triển khai.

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

---

## X. Quy tắc điểm mở rộng

EP1–EP12 giữ theo bảng trên nhưng chỉ là logical extension points, không tuyên bố đã hiện thực. Bổ sung EP13 OCR Adapter/Registry và EP14 Recovery policy/resource profile (đề xuất): local-only typed ports, same canonical/trust semantics, licensed/pinned artifacts, conformance and ablation. `generic@1` là structural baseline khi feature cần pack; không hard-code fallback, không đòi approved scoring để chạy pure Kernel/Trend/local Agent. Registry loader validates version/refs/schema/approved scope/test artifacts. Pack không thay ratio AST hoặc nới admission/Gate/ACL.

### X.1 Sector Pack logical contract

pack_id/version, interface_version, status, compatible core versions, industry labels/hints, required template refs, canonical extensions, ratio refs/roles, pillar memberships and weights, thresholds with sample/source/date, applicability overrides, red flags, Piotroski policy, interpretation constraints, mandatory test refs, approval and source. Test pack changes only score/status/explanation, not calculated value under same definition; fixture generic uses same loader as sector packs. Industry classifier local, evidence + confidence, fallback generic when uncertain, user override authorized.

### X.2 Roadmap ngành và điều kiện

| Hướng | Năng lực cần thêm | Gate riêng |
|---|---|---|
| Công nghệ | sector pack, service/inventory applicability, related-party/holding | chuyên gia duyệt ngưỡng; phân biệt software và distribution |
| Logistics | heavy/light assets, capex/leases, DSO/EBITDA/FCF extensions | phân nhóm và data mapping, peer cohort |
| Ngân hàng | bank templates, NIM/CIR/NPL/coverage/LDR/CASA, CAR nếu có nguồn | xác minh nguồn và formula với chuyên gia; corporate ratios N/A khi không phù hợp |
| Chứng khoán/bảo hiểm | family-specific mapping và ratios | survey/report corpus riêng |
| SME/IFRS | templates, currency/measure/concept bridge | versioned authority, unsupported concepts explicit |
| Market data P/E/P/B | price/time/shares and source entity | ADR new data domain, not implicitly available |
| Multi-agent | supervisor strategy + typed role messages/evidence refs | A/B vượt single về supported claims/sector suitability và cost/latency acceptable |
| Local model enhancements | local planner/VLM/new OCR | artifact review, offline boundary, dev ablation, no numeric authority |
| Public summaries/context | local extractive baseline | external document snippets remain forbidden; any change needs separate privacy policy review |

Giả định cần khảo sát về ngân hàng: template khác, dữ liệu NIM/CIR/NPL/coverage/LDR/CASA/credit cost, CAR ngoài báo cáo, nhóm nợ xấu, Piotroski N/A, riêng/hợp nhất khung tương đồng, công thức cần chuyên gia. Đây là giả thuyết cần khảo sát, không tính ngay bằng công thức corporate. Các extension vượt typed measures/dimensions/DSL/message contract phải ADR/version/migration, hồi quy toàn bộ 15 chỉ số.

### X.3 Multi-agent protocol và tiêu chí giữ

Supervisor/Financial Analyst/Sector Specialist/Reconciliation/Extraction QA/Risk/Context/Composer: mỗi role scoped tools/budget, shared evidence IDs, no free-text number transfer. Verifier vẫn deterministic final authority, không thành agent sinh số. Single baseline trước; chỉ bật supervisor flag nếu đo lợi ích, chi phí/độ trễ giới hạn do owner duyệt (nguồn đề xuất khoảng 2x, chưa duyệt). Fallback về single/local, không cho role override tier. No implementation until M9 extension authorization.


## X.4 Danh mục đầy đủ D1–D14 (đề xuất)

| # | Hướng | Cần gì | Core có đổi không | Thêm bằng cách nào | Ưu tiên |
| --- | --- | --- | --- | --- | --- |
| D1 | Sector Pack Công nghệ | Chuyên gia tài chính, kho báo cáo ngành, thuật ngữ | Không | EP2, EP1, EP5 | Cao (nhẹ nhất) |
| D2 | Sector Pack Logistics | Như D1, thêm hồ sơ con nặng/nhẹ tài sản | Không | EP2, EP1, EP5 | Cao |
| D3 | Ngân hàng | Mẫu biểu tổ chức tín dụng, báo cáo mẫu, nguồn NPL/CAR, chuyên gia | Dự kiến không, cần khảo sát | EP3, EP4, EP1, EP2, EP5 | Cao, nặng nhất |
| D4 | Tự phân loại ngành | Kho báo cáo có nhãn ngành, huấn luyện | Không | EP6 | Cao (cần cho D1 đến D3) |
| D5 | Multi-agent | Gói ngành, định nghĩa vai trò, ngân sách gọi model | Không | EP7, EP8, EP9 | Trung bình |
| D6 | Chỉ số mở rộng | Định nghĩa, ca tính tay, duyệt chuyên gia | Không | EP1 | Cao, làm liên tục |
| D7 | Chứng khoán, bảo hiểm | Như D3 cho từng loại | Dự kiến không | EP3, EP4, EP1, EP2 | Thấp |
| D8 | Doanh nghiệp nhỏ và vừa, dữ liệu riêng tư | Mẫu biểu riêng, Excel và ảnh chụp, đồng ý dữ liệu, pilot | Không (có thể thêm bước tiền xử lý ảnh) | EP3, EP4, EP6 | Trung bình |
| D9 | Tóm tắt bằng model cho văn bản báo cáo công khai | Quyết định bật, kiểm soát tầng | Cần review riêng về privacy nếu đổi egress | EP11, EP9 | Thấp |
| D10 | Tóm tắt bối cảnh ngành bằng model cục bộ | Nguồn có quyền, kiểm tra trích dẫn; external snippets disabled | Không | EP10, EP11, EP9 | Thấp |
| D11 | Giao diện người dùng | Thiết kế UI, API ổn định | Không | EP12 | Cao sau core |
| D12 | Hạ tầng: GPU, triển khai tại chỗ, VLM nội bộ | Máy, mô hình trọng số mở | Không (adapter) | EP9, EP6 | Theo nhu cầu |
| D13 | So sánh nhiều doanh nghiệp, benchmark ngành | Kho đủ lớn, định nghĩa nhóm so sánh | Không | EP8, kho chuẩn | Trung bình |
| D14 | Báo cáo IFRS hoặc tiếng Anh | Mẫu biểu, nhãn | Không | EP3 | Thấp |

### X.5 Dependency gate

Pack structural schema và score-policy approval là hai trạng thái riêng. Core definitions/selection không import Assessment implementation; bootstrap chỉ cấp approved applicability/definition refs cần cho tác vụ. Scoring membership/weights/bands/caps chỉ FINANCIAL F.7 sở hữu; OCF14 Liquidity là display-only. Future classifier training/multi-agent/new source connector không là M0–M2 dependency. Không tạo registry/framework/module chỉ để giải quyết một layout của dev PDF.

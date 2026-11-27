# Source register và traceability

**Phiên bản:** Master Design Package 3.0 / draft 1 · **Ngày:** 27/11/2026 · **Trạng thái:** đặc tả greenfield đề xuất, chưa triển khai.

## 1. Nguồn và phạm vi sử dụng

Các file sau đã được mở từ bản đính kèm trong cuộc trao đổi. Chúng không nằm trong ZIP, không phải dependency runtime, và không được mang sang repository mới. Hash là SHA256 bytes hiện đọc, không phải manifest schema/corpus. V3 là bản báo cáo tổng hợp trước lượt này. Các tài liệu mới sử dụng trích yếu/section catalog để giữ nghĩa; các phần thêm là đề xuất triển khai greenfield. Không có PDF gốc, schema JSON, source code, model binaries, account credentials hoặc kết quả test thực để xác minh claims lịch sử.

| ID | File gốc | Dòng | SHA256 |
|---|---|---:|---|
| V3 | FinAgent_PreProject_v3_Proposed.md | 1155 | `7d0b57fb6425e77a6e93e05fb22daeff9a6ab4a53758e7c126e872abf9c15aea` |
| S1 | Báo cáo tiền dự án FinAgent – Hệ thống Agent phân tích báo cáo tài chính.md | 1109 | `05dcdbeba777c8d83f4e8461631a13443379248ae55fb56ea58a5567671afe64` |
| S2 | Báo cáo 2 Hướng phát triển FinAgent sau khi hoàn thành core.md | 377 | `44705e2e933bb40a6d9052e6dbf1a231109f6d6ab3541b90a5e7424d5145a570` |
| S3 | ARCHITECTURE.md | 608 | `7b1eca6205d12bc267529be7536695f2b2da4f833b6e565a8c882f681bf1fa33` |
| S4 | ASSUMPTIONS.md | 291 | `b60edefef58b9a643c65934d36af4640084b4ed3010df56c7e0db24b78814725` |
| S5 | LLM_GATEWAY_DESIGN.md | 482 | `e0ffbca7a92323cc519b9c2e6a0d47edd7482b502e25a3c6934f19e084cc6df3` |

## 2. Mapping thiết kế mới tới nguồn

| Tài liệu mới | Căn cứ chính | Phần bổ sung |
|---|---|---|
| PRE_PROJECT_REPORT | V3; S1–S5 | greenfield, no old approval state |
| ARCHITECTURE | V3 §§4,17,23.5; S3 §§2,5,11 | dependency DAG, recovery API proposal |
| OCR_ARCHITECTURE | V3 §§5–9; S1 §5; S4 A06–A10 | adapter/lease lifecycle, routing/stop/acceptance |
| DATA_MODEL | V3 §10; S3 §§3–4; S4 A61/A84/A85 | storage keys, geometry, lifecycle, schema freeze new |
| FINANCIAL_KERNEL_DESIGN | V3 §§11–12,23.2–3; S3 §§6–7; S1 §20 | exact warning, variants, synthetic oracles |
| AGENT_CORE_DESIGN | V3 §§13–15,23.4; S3 §§8–9 | local DAG/recovery and claim checks |
| LLM_GATEWAY_DESIGN | V3 §16; S5; S4 D-GW/A53–60 | safe typed DTOs, new configs, approved boundary |
| SECURITY_POLICY | V3 §18; S3 §11.4; S4 A37–39/A45–46/A88–89 | ACL, threat, source/model artifact review |
| EVALUATION_DESIGN | V3 §19; S1 §§13,19,21; S4 A40–42/A84–90 | metrics denominators, manifests and acceptance |
| DEVELOPMENT_PLAN | V3 §20 | M0–M9 work items and gate criteria |
| ASSUMPTIONS | V3 §22; S4 and latest user direction | new R01–R12, parameter register |
| EXTENSION_DESIGN | V3 §21; S2; S3 §12 | EP13/14 proposed, extension release gates |
| UI_UX_DESIGN | V3 §17; S1 §23; S2 D11 | professional workflow and states |

## 3. Verification limitations

No external source, current regulation, package version, provider quota, license terms or hardware benchmark was verified anew for this package. Existing URL references in PRE_PROJECT_REPORT are historical candidates/source links, not proof of current eligibility. Financial templates and historical sample facts need original documents/approved reviewer before implementation or test truth. No old GO0 report, old candidate label or freeze manifest is copied. This package does not authorize use of any source bytes, OCR weights, network/API or commercial launch. Decisions pending M0 are in ASSUMPTIONS. Refer to original files outside the new repo if auditing source history; do not make those files active specifications.

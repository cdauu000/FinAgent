# ADR-0001 — Định hướng và ranh giới đã được chủ dự án xác nhận

- Date: 2026-11-27.
- Status: **ACCEPTED cho đúng phạm vi xác nhận dưới đây**; không phải nghiệm thu M0.
- Decider: Chủ dự án.
- Decision evidence: yêu cầu “FINAGENT — COMPLETE M0.01 AND RESOLVE ARCHITECTURE BASELINE”, §3–§5 và §8–§10, giao ngày 27/11/2026. Agent chỉ ghi lại quyết định đã có, không tự approve chi tiết kỹ thuật.

## Context

Review AR-01…27 và khảo sát RF-01…12 đã có; owner yêu cầu trực tiếp resolve baseline thay vì review tổng thể tiếp. Repository chỉ có tài liệu; product/runtime/model/provider/benchmark chưa được kiểm thử. [Resolution Matrix](../RESOLUTION_MATRIX.md) giữ disposition và acceptance, không thay canonical contracts.

## Decision — confirmed scope

FinAgent độc lập, xây từ đầu, evidence-first autonomous financial intelligence, Adaptive OCR-on-OCR T0–T5; CPU-first, GPU-optional, local-first, model-agnostic. Agent và OCR có orchestrator riêng; modular monolith + isolated workers. Ưu tiên pretrained open-source OCR, không train OCR từ đầu. Paddle Mobile và Tesseract là ứng viên MVP, **chưa qualified artifacts**; structural/advanced engines chỉ khi có nhu cầu và evidence.

Phát triển vertical slices; không large corpus/Gold prerequisite trước coding. Independent benchmark chứng minh capability trước công bố, không là prerequisite bắt đầu build. Reference trong proof/ là dev, no Gold/no independent holdout, giữ bytes/hash và bảo vệ derivatives, không hard-code sample hoặc external document egress.

Các safety requirements được owner chỉ định trong cùng yêu cầu áp dụng: C chỉ viewer/review và C/D không financial claims/Kernel; support gắn candidate/value/sign/mark/geometry/context/lineage, human path riêng, equality không thay independent reading; current authorization độc lập pinned calculation semantics; closed draft + local renderer/final verifier + authoritative server receipt; shared account quota; OCF14 chỉ scoring tại Cash Flow, Liquidity display-only, một kỳ âm không prolonged; Assessment POLICY_UNAPPROVED không bands/caps/aggregation và không chặn core.

**Không nằm trong approval này:** exact license/provider/package/model artifact, formula/template/threshold/scoring policy, resource/numeric caps, wire schema/encoding/state enum/phrase registry, OS enforcement hoặc runtime capability. Chi tiết đề xuất ở [ADR-0002](0002-proposed-execution-contracts.md), approval timing ở [ASSUMPTIONS §3](../ASSUMPTIONS.md).

## Alternatives và rationale

Tăng số model, thêm microservices/multi-agent hoặc chờ benchmark/Gold lớn không được chọn làm baseline build. Owner chọn minimal vertical slice để có implementation thực, giữ các feature tương lai disabled có gate. Không tạo model/module chỉ vì một layout của PDF mẫu.

## Consequences và verification

Canonical owners theo [README §2](../../README.md); không thêm master design cạnh tranh. M0.01 được phép cập nhật Markdown/ADR, chưa code/install/model/API/Gold/benchmark/commit/push và chưa nghiệm thu M0. M0.02–04 cần assignment thực thi tiếp, scope ở [DEVELOPMENT_PLAN P.4](../DEVELOPMENT_PLAN.md). Tất cả runtime verification **NOT_RUN**; direction accepted không chứng minh software hoạt động hoặc rights hợp lệ.

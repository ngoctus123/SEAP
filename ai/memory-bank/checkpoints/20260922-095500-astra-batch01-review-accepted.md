---
status: completed
branch: master
timestamp: 2026-09-22T09:55:00+07:00
reviewed_head: fe30433d4a27c88e1dca529c1a8e6e01614471e2
remediation_batch: BATCH-01
decision: ACCEPT
---

# Điểm tiếp tục: Astra nghiệm thu Remediation Batch 01 (F01–F08)

Lưu theo quy trình kiểm tra độc lập và quản trị bộ nhớ dự án SEAP.
Tất cả 8 phát hiện trong `docs/handoffs/ASTRA_PROJECT_AUDIT_20260921.md` đã được Anti xử lý tại `docs/handoffs/ANTI_SEAP_AUDIT_REMEDIATION_BATCH01_20260922.md` và được Astra kiểm định độc lập, chấp thuận đóng tại `docs/handoffs/ASTRA_SEAP_AUDIT_REMEDIATION_BATCH01_REVIEW_20260922.md`.

## Khôi phục nhanh

1. Đọc checkpoint này cùng hai tài liệu bàn giao liên quan:
   - `docs/handoffs/ANTI_SEAP_AUDIT_REMEDIATION_BATCH01_20260922.md` (Anti implementer)
   - `docs/handoffs/ASTRA_SEAP_AUDIT_REMEDIATION_BATCH01_REVIEW_20260922.md` (Astra auditor decision)
2. Kiểm tra `git status --short` và test suite: `pytest tests/unit/test_audit_batch01_remediation.py`.
3. Toàn bộ 8 findings (F01–F08) thuộc Batch 01 đã được giải quyết triệt để và kiểm chứng bằng test/probe thực tế.

## Tóm tắt trạng thái nghiệm thu Findings (F01–F08)

| Finding | Phân loại & Mức độ | Trạng thái | Ghi chú nghiệm thu |
| :--- | :--- | :--- | :--- |
| **F01** | P1 Security (Static Traversal) | **CLOSED** | Chặn traversal bằng `os.path.commonpath` kiểm tra `STATIC_ROOT`, trả 404 cho URI ngoài root (`demo_app/app.py`). |
| **F02** | P1 Integrity (Append-only Overwrite) | **CLOSED** | Dùng atomic `open(..., "xb")` kèm retry loop tạo revision mới `_rev_{timestamp}_{seq}.json`, không ghi đè dữ liệu lịch sử (`src/seap/pronunciation/service.py`). |
| **F03** | P1 Integrity (Provenance Schema) | **CLOSED** | Siết chặt schema Run Record (bắt buộc session_id, student_id, model hashes), giới hạn resolver trong `trusted_dirs` (`src/seap/pronunciation/service.py`). |
| **F04** | P2 Quality (Contract & Vietnamese) | **CLOSED** | Giữ nguyên 100% `raw_transcript` không strip; bổ sung từ điển từ láy tiếng Việt (`VIETNAMESE_REDUPLICATIONS`) tránh false positive stutter (`src/seap/voice/student_corrector.py`). |
| **F05** | P1 Evidence (Discrepancy Invariant) | **CLOSED** | Bảng đối chiếu minh bạch: giải trình nguyên nhân lệch số liệu do copy nháp từ máy khác trước khi dùng CPU wheel; xác nhận số liệu chuẩn trên đĩa là RTF 0.6685, 10.56s pipeline Intel CPU. |
| **F06** | Boundary (Scientific Scope) | **CLOSED** | Cập nhật `README.md` với ranh giới nghiên cứu rõ ràng: ngưỡng uncalibrated (-0.75), thanh điệu chỉ bảo tồn không chấm điểm, câu tự do đánh dấu UNCERTAIN. |
| **F07** | P2 Clarity (Capability Matrix) | **CLOSED** | Ban hành ma trận năng lực 4 tầng rõ ràng (Designed vs Target vs Verified Linux vs Working Local); chú thích Dockerfile là target thiết kế. |
| **F08** | P2 Reliability (HTTP Ingress Bounds) | **CLOSED** | Kiểm tra chặn `Content-Length` âm/sai định dạng (400) và giới hạn kích thước payload 10MB JSON / 30MB Audio (413) trong `demo_app/app.py`. |

## Ranh giới & Cam kết (Guardrails)

- Không mở rộng phạm vi ra ngoài Batch 01.
- Không tự ý công bố độ chính xác lâm sàng hay triển khai Docker full stack production.
- Tuyệt đối không can thiệp vào file tài liệu Word cá nhân của user (`docs/SEAP_TOOL_PIPELINE_ARCHITECTURE.docx`).

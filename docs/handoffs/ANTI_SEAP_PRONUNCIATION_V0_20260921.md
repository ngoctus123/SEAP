# BÁO CÁO BÀN GIAO KỸ THUẬT: SEAP-PRONUNCIATION-V0
## Hệ thống Phân tích Phát âm dựa trên Bằng chứng m thanh Thực (Acoustic-Grounded Pronunciation Assessment Pipeline)

- **Dự án:** SEAP (Speech Evidence Assessment Platform)
- **Người bàn giao (Assignee):** Anti
- **Người thẩm định / Reviewer:** Astra
- **Human Lead:** Lê Ngọc Tú
- **Thời điểm hoàn thành:** 2026-09-21
- **Cổng nghiệm thu:** SEAP-PRONUNCIATION-V0
- **Trạng thái:** HOÀN THÀNH - SẴN SÀNG THẨM ĐỊNH (READY FOR AUDIT)

---

## 1. Thông tin Phiên bản Git (Git Version Tracking)

- **Baseline HEAD:** `master @ ef9858cfd7990be4523d45e05a8183d25dcae5f3`
- **Mã nguồn được kiểm thử (Tested Code HEAD):** `master @ 7cd1a939dc71642b46864a80cc73a81bec8b8bd4`
- **Trạng thái working tree tại Tested HEAD:** `CLEAN` (`dirty=False`, 0 uncommitted changes)
- **Nhánh thực thi:** `master`

---

## 2. Danh mục Tệp thay đổi & Tạo mới (Changed & New Files)

| STT | Tệp tin | Trạng thái | Mô tả chức năng |
|:---|:---|:---|:---|
| 1 | `src/seap/pronunciation/__init__.py` | Tạo mới | Xuất khẩu API công khai của gói `seap.pronunciation`. |
| 2 | `src/seap/pronunciation/contracts.py` | Tạo mới | Định nghĩa dataclasses và enums cốt lõi: `CanonicalWord`, `AlignedWord`, `AlignedPhone`, `PhonemeToken`, `AcousticEmissionResult`, `PronunciationAnalysisResult`, `PronunciationDecision`, `VerificationStatus`, `AlignmentStatus`, `OperatingMode`. |
| 3 | `src/seap/pronunciation/phoneme_inventory.py` | Tạo mới | Tập âm vị tham chiếu chuẩn hóa tiếng Việt `vi_reference_v0`: 22 phụ âm đầu, âm đệm `w`, 14 nguyên âm/nguyên âm đôi, 10 phụ âm cuối, bảo toàn nguyên vẹn 6 thanh điệu (`T1` đến `T6`). |
| 4 | `src/seap/pronunciation/canonical_g2p.py` | Tạo mới | Bộ máy G2P quy tắc tất định `seap-vi-g2p-v0`, chuẩn hóa Unicode NFC/NFD, phân tách thanh điệu, gắn nhãn `word_index` số nguyên tuyệt đối cho từng từ (chống nhầm lẫn từ lặp). |
| 5 | `src/seap/pronunciation/acoustic_adapter.py` | Tạo mới | Bộ điều hợp âm học: `BaseAcousticModelAdapter`, `FixtureAcousticAdapter`, và `LocalPretrainedWav2Vec2Adapter` tích hợp mô hình tiền huấn luyện tiếng Việt `nguyenvulebinh/wav2vec2-base-vietnamese-250h` (rev: `69e9000591623e5a4fc2f502407860bcdc0de0b2`), cơ chế Fail-closed chuẩn `PRONUNCIATION_MODEL_UNAVAILABLE`. |
| 6 | `src/seap/pronunciation/forced_aligner.py` | Tạo mới | Bộ gióng hàng cưỡng bức âm học `seap-align-v0` dựa trên quy hoạch động Viterbi trellis từ log-posterior của CTC, mốc thời gian đơn điệu, hỗ trợ cờ `UNRESOLVED` khi không thể gióng hàng (không bịa mốc thời gian). |
| 7 | `src/seap/pronunciation/scorer.py` | Tạo mới | Bộ chấm điểm biên độ log-likelihood âm học CTC-GOP `seap-pron-score-v0` ($\text{Score} \le 0.0$), tổng hợp từ cấp âm vị lên từ theo trọng số thời lượng, hồ sơ ngưỡng phiên bản hóa `pron-threshold-v0` ($\theta = -0.75$). |
| 8 | `src/seap/pronunciation/service.py` | Tạo mới | Dịch vụ cấp cao `PronunciationService` điều phối toàn bộ chu trình phân tích âm học, lưu vết append-only JSON, chuyển đổi ứng viên hiệu đính sang `CorrectionCandidate`. |
| 9 | `src/seap/voice/student_corrector.py` | Chỉnh sửa | Tách biệt hoàn toàn từ điển biến thể văn bản (phát sinh `NORMALIZATION_CANDIDATE`, source: `TEXT_DICTIONARY`), tiếp nhận ứng viên âm học chuẩn từ `PronunciationService` (`PRONUNCIATION_CANDIDATE`, source: `PRONUNCIATION_V0`). |
| 10 | `demo_app/app.py` | Chỉnh sửa | Bổ sung xử lý phân tích âm học trong tuyến `POST /api/student/analyze` khi có kịch bản chuẩn, truyền `pronunciation_analysis_id` vào phản hồi JSON API. |
| 11 | `demo_app/static/student.js` | Chỉnh sửa | Cập nhật nhãn highlight `PHÁT ÂM?`, thuộc tính `data-pronunciation-analysis-id`, `data-word-index`, tooltip giải thích, hỗ trợ tua âm thanh chính xác tới `start_sec`. |
| 12 | `demo_app/static/student.css` | Chỉnh sửa | Thiết lập phong cách hiển thị phân biệt: Amber cho `highlight-pronunciation` và Sky Blue cho `highlight-normalization`. |
| 13 | `tests/unit/test_pronunciation_v0.py` | Tạo mới | Bộ kiểm thử đơn vị 18 kịch bản bao quát G2P, Aligner, Scorer, Adapter, Service, và kiểm thử end-to-end với mô hình Wav2Vec2 thực tế trên audio fixture. |
| 14 | `tests/unit/test_student_ui.py` | Chỉnh sửa | Cập nhật 13 bài kiểm tra để xác nhận danh mục `NORMALIZATION_CANDIDATE` tách biệt khỏi `PRONUNCIATION_CANDIDATE`. |
| 15 | `tests/evidence/pronunciation_v0/FIXTURE-RUN-001/` | Tạo mới | Bộ 6 tệp JSON bằng chứng nghiệm thu kỹ thuật cho lượt chạy âm học thực tế `FIXTURE-RUN-001`. |
| 16 | `tests/evidence/pronunciation_v0/` | Tạo mới | 3 ảnh chụp màn hình kiểm chứng giao diện học viên với badge `PHÁT ÂM?` và tua âm thanh. |
| 17 | `tools/capture_pronunciation_v0_screenshots.py` | Tạo mới | Script chụp ảnh giao diện tự động hóa bằng Chrome Headless. |
| 18 | `tools/record_pronunciation_v0_evidence.py` | Tạo mới | Script chạy toàn diện 6 bộ kiểm thử và lập biên bản kiểm thử JSON/TXT. |
| 19 | `tests/evidence/pronunciation_v0_test_execution_record.json` | Tạo mới | Biên bản thực thi kiểm thử JSON tự động. |
| 20 | `tests/evidence/pronunciation_v0_test_execution_record.txt` | Tạo mới | Biên bản thực thi kiểm thử dạng bảng văn bản tự động. |

---

## 3. Tập m vị Tham chiếu Chuẩn & Bộ máy G2P (Canonical Phone Inventory & G2P Engine)

### 3.1. Hồ sơ Âm vị Tham chiếu (`vi_reference_v0`)
- **Ngôn ngữ:** Tiếng Việt (Vietnamese Standard Reference - Giọng Bắc chuẩn học thuật).
- **Phụ âm đầu (22 Onsets):** `b`, `c`, `ch`, `d`, `đ`, `g`, `gh`, `gi`, `h`, `k`, `kh`, `l`, `m`, `n`, `ng`, `ngh`, `nh`, `p`, `ph`, `r`, `s`, `t`, `th`, `tr`, `v`, `x` (được ánh xạ về tập IPA/Arpabet chuẩn tiếng Việt).
- **m đệm (Medial):** `w` (u/o bán âm đệm: *hoa, toàn, loan*).
- **Nguyên âm hạt nhân (14 Nuclei):** `a`, `ă`, `â`, `e`, `ê`, `i`, `y`, `o`, `ô`, `ơ`, `u`, `ư`, nguyên âm đôi `ie`/`ia`/`ya`/`iê`, `uo`/`ua`/`uô`, `ưa`/`ươ`.
- **Phụ âm cuối (10 Codas):** `p`, `t`, `c`, `ch`, `m`, `n`, `ng`, `nh`, bán âm cuối `j` (i/y), `w` (u/o).
- **Bảo toàn Thanh điệu Tuyệt đối (Tone-Preserving Invariant):**
  - Cả 6 thanh điệu tiếng Việt được giữ nguyên dưới dạng mã thẻ thanh điệu phụ đính vào nguyên âm:
    - `T1`: Thanh Ngang (không dấu)
    - `T2`: Thanh Huyền (`\`\`)
    - `T3`: Thanh Hỏi (`?`)
    - `T4`: Thanh Ngã (`~`)
    - `T5`: Thanh Sắc (`/`)
    - `T6`: Thanh Nặng (`.`)
  - **Tuyệt đối không xóa thanh điệu** thành chuỗi chữ cái không dấu (no tone stripping).

### 3.2. Bộ máy G2P (`seap-vi-g2p-v0`)
- Quy tắc tất định (Deterministic Rule-Based), không dùng stochastic model hay sinh từ ngẫu nhiên.
- Chuẩn hóa Unicode NFC/NFD tự động trước khi tra cứu cấu trúc âm tiết.
- Phân tách dấu câu (* dấu chấm, phẩy, hỏi, than, chấm phẩy, hai chấm *).
- **Định vị từ lặp bằng chỉ số số nguyên (`word_index`):**
  - Mỗi từ trong câu được gán chỉ số cố định `word_index` (0-based integer) tăng dần.
  - Ví dụ: Trong câu *"Hôm nay em em xin trình bày..."*, từ *"em"* thứ nhất mang `word_index = 2`, từ *"em"* thứ hai mang `word_index = 3`. Hiện tượng nhầm lẫn vị trí khi phát hiện lỗi phát âm hoặc lặp từ bị triệt tiêu 100%.
- **Xử lý từ ngoại lai / không hợp lệ:** Ký tự không thể biểu diễn sẽ phát sinh ngoại lệ `G2PTokenNotRepresentableError` hoặc gắn cờ `UNSUPPORTED`, từ chối đoán mò.

---

## 4. Mô hình m học & Môi trường Thực thi Cục bộ (Acoustic Model & Local Runtime)

### 4.1. Thông số Kỹ thuật Mô hình m học
- **Mô hình định danh:** `nguyenvulebinh/wav2vec2-base-vietnamese-250h`
- **Phiên bản cố định (Pinned Revision):** `69e9000591623e5a4fc2f502407860bcdc0de0b2`
- **Nguồn:** HuggingFace Model Hub (kiến trúc Wav2Vec2 của Meta/Facebook, huấn luyện trên 250 giờ tiếng Việt).
- **Tần số lấy mẫu:** 16,000 Hz, Kênh đơn (Mono), Định dạng mẫu Float32.
- **Bước khung thời gian (Frame Stride):** 20.0 ms (mỗi khung âm học tương ứng 20 mili-giây).
- **Tập ký tự phát xạ (Emissions):** 110 tokens (bao gồm toàn bộ ký tự tiếng Việt có dấu, khoảng trắng `|`, token câm `[pad]`, token không xác định `[unk]`).

### 4.2. Nguyên tắc Thực thi Cục bộ (Local-First Runtime)
- Chạy 100% trên CPU hoặc GPU của máy chủ nội bộ thông qua thư viện `torch==2.14.0+cpu` và `transformers==5.17.0`.
- **Không sử dụng bất kỳ Cloud API phát âm của bên thứ ba nào** trong cổng này.
- Dữ liệu âm thanh của học viên không bị gửi ra ngoài hạ tầng máy chủ cục bộ.
- **Cơ chế Fail-Closed:** Khi trọng số mô hình chưa tải về hoặc môi trường không sẵn sàng, hệ thống trả về lỗi chuẩn `PRONUNCIATION_MODEL_UNAVAILABLE`, tuyệt đối không tự động chuyển sang các thuật toán phỏng đoán dựa trên văn bản.

---

## 5. Thuật toán Gióng hàng Cưỡng bức (Forced Alignment Algorithm)

- **Định danh thuật toán:** `seap-align-v0`
- **Cơ chế:** Gióng hàng Viterbi quy hoạch động (Dynamic Programming CTC Trellis Alignment) giữa chuỗi âm vị/ký tự tham chiếu và phân phối xác suất hậu nghiệm (log-posteriors) do mô hình âm học phát xạ trên các khung thời gian thực.
- **Tính đơn điệu thời gian (Temporal Monotonicity):**
  - Mọi phân đoạn âm vị và từ thỏa mãn: $\text{start\_sec} < \text{end\_sec}$ và $\text{start\_sec}_{i} \ge \text{start\_sec}_{i-1}$.
  - Không có hiện tượng mốc thời gian đi lùi hoặc đảo lộn thứ tự.
- **Không bịa đặt mốc thời gian (Zero Fabricated Timestamps):**
  - Nếu đường đi Viterbi không thể hội tụ qua ma trận phát xạ (do đoạn âm thanh quá ngắn, bị mất tiếng, hoặc độ tương đồng quá thấp):
    ```json
    {
      "start_sec": null,
      "end_sec": null,
      "alignment_score": -999.0,
      "alignment_status": "UNRESOLVED"
    }
    ```
  - Nghiêm cấm chia đều thời lượng theo số chữ cái hoặc phỏng đoán thứ tự thời gian tuyến tính.

---

## 6. Công thức Chấm điểm m học & Hồ sơ Ngưỡng (Acoustic Scoring & Thresholds)

### 6.1. Công thức Chấm điểm Biên độ Log-Likelihood (CTC-GOP Likelihood Margin)
- **Bộ máy tính điểm:** `seap-pron-score-v0`
- **Điểm cấp m vị (Phoneme/Segment Score):**
  $$\text{Score}(s) = \frac{1}{D_s} \sum_{t=t_{\text{start}}}^{t_{\text{end}}} \left[ \log P(y_t = \text{target} \mid X) - \max_{v \in \mathcal{V}} \log P(y_t = v \mid X) \right]$$
  Trong đó:
  - $D_s = t_{\text{end}} - t_{\text{start}} + 1$ là số khung âm học của âm vị.
  - $\log P(y_t = \text{target} \mid X)$ là log-xác suất của âm vị mục tiêu tại khung $t$.
  - $\max_{v \in \mathcal{V}} \log P(y_t = v \mid X)$ là log-xác suất cao nhất trong toàn bộ không gian âm vị tại khung $t$.
  - Do $\log P(\text{target}) \le \max_v \log P(v)$, giá trị điểm số luôn thỏa mãn: $\text{Score}(s) \le 0.0$. Điểm càng gần $0.0$ thể hiện mức độ khớp âm học càng cao.
- **Điểm cấp Từ (Word Score):**
  Tổng hợp có trọng số thời lượng từ các âm vị thành phần:
  $$\text{Score}(w) = \frac{\sum_{p \in w} d_p \cdot \text{Score}(p)}{\sum_{p \in w} d_p}$$

### 6.2. Hồ sơ Ngưỡng Phiên bản hóa (`pron-threshold-v0`)
- **Ngưỡng cờ nghi vấn ($\theta_{\text{flag}}$):** $-0.75$
- **Quy tắc phân loại quyết định (Decision Logic):**
  - Nếu $\text{Score}(w) \ge -0.75$: `decision = NO_FLAG` (m thanh phù hợp với mô hình tham chiếu).
  - Nếu $\text{Score}(w) < -0.75$: `decision = PRONUNCIATION_CANDIDATE` (Điểm âm học thấp, đưa vào danh sách ứng viên cần kiểm tra).
  - Nếu $\text{alignment\_status} = \text{UNRESOLVED}$: `decision = UNCERTAIN` (Không đủ cơ sở âm học để gióng hàng).

### 6.3. Bất biến Không Xác quyết Đúng/Sai (No Binary Correctness Claims)
- Toàn bộ kết quả đầu ra của hệ thống phân tích phát âm mang trạng thái bất biến:
  ```json
  "verification_status": "UNVERIFIED"
  ```
- Tuyệt đối không dùng các nhãn nhị phân mang tính phán xét như `PHÁT ÂM ĐÚNG`, `PHÁT ÂM SAI`, `CORRECT`, `INCORRECT`, `ERROR`.
- Mọi điểm số thấp chỉ đại diện cho một sự lệch âm học so với mô hình tham chiếu (`PRONUNCIATION_CANDIDATE`) để người dạy/người đánh giá lưu tâm.

---

## 7. Tách biệt Từ điển Văn bản & Bằng chứng m học (Decoupling Text Dictionary vs. Acoustic Evidence)

Nhằm tuân thủ nghiêm ngặt Mục 15 của bản giao nhiệm vụ, SEAP đã tách bạch triệt để hai cơ chế:

| Tiêu chí | Biến thể Chính tả / Văn bản (`NORMALIZATION_CANDIDATE`) | Ứng viên m học (`PRONUNCIATION_CANDIDATE`) |
|:---|:---|:---|
| **Cơ chế phát hiện** | Tra cứu từ điển cặp từ thay thế văn bản (`PRONUNCIATION_VARIANTS` trong `StudentCorrector`) | Pipeline âm học thực tế (`AcousticModelAdapter` + `ForcedAligner` + `AcousticScorer`) |
| **Bản chất** | Chuẩn hóa chính tả văn bản (ví dụ: *bài lói* $\rightarrow$ *bài nói*, *làm xao* $\rightarrow$ *làm sao*) | Độ lệch phổ âm học thực tế so với mẫu phát âm tham chiếu |
| **Nguồn gốc (`source`)** | `TEXT_DICTIONARY` | `PRONUNCIATION_V0` |
| **Nhãn giao diện** | `CHUẨN HÓA?` (Sky Blue Badge) | `PHÁT ÂM?` (Amber Badge) |
| **Tính xác thực âm thanh** | Không xác thực âm thanh | Có bằng chứng gióng hàng và điểm log-likelihood biên độ |

---

## 8. Cấu trúc Dữ liệu Bằng chứng & Lưu vết Bất biến (Evidence Schema & Append-Only Persistence)

### 8.1. Cấu trúc Lưu trữ Append-Only
Mỗi phiên phân tích âm học được định danh bằng mã `analysis_id` duy nhất (ví dụ: `PRON-20260921-091522-861f7ac9`) và lưu trữ vĩnh viễn dưới dạng JSON bất biến tại:
```text
tests/evidence/pronunciation_v0/<analysis_id>/pronunciation_analysis.json
```

### 8.2. Dữ liệu Kiểm chứng Thực tế Đạt chuẩn (`FIXTURE-RUN-001`)
Đã thực hiện lượt chạy nghiệm thu hoàn chỉnh trên tệp âm thanh chuẩn `tests/fixtures/seap_intro_fixture.wav` (15.79 giây, 34 từ). Thư mục `tests/evidence/pronunciation_v0/FIXTURE-RUN-001/` bao gồm 6 tệp minh chứng:
1. `input_audio_reference.json`: Đường dẫn tệp, thời lượng 15.79s, mã băm SHA-256 `6e58f000b05b...`.
2. `canonical_phonemes.json`: Chuỗi 34 từ với 72 âm vị được phân tách có thanh điệu.
3. `forced_alignment.json`: Kết quả gióng hàng 34 từ và các âm vị với mốc thời gian `start_sec`, `end_sec` chuẩn xác.
4. `acoustic_scores.json`: Điểm GOP likelihood margin chi tiết từng từ và từng âm vị.
5. `performance_benchmark.json`: Thời gian suy luận mô hình 15.86s trên CPU, RTF $\approx 1.004$x.
6. `pronunciation_analysis.json`: Bản ghi tổng hợp chứa đầy đủ siêu dữ liệu phiên bản, cấu hình ngưỡng và danh sách ứng viên.

---

## 9. Tích hợp Giao diện Học viên & Kỷ luật Tối giản (Student UI Integration & Omission Discipline)

### 9.1. Trải nghiệm Học viên Tinh giản
- **Nhãn hiển thị:** Cụm từ có điểm âm học lệch được bao bọc bởi thẻ highlight với nhãn tinh tế `PHÁT ÂM?` (Màu hổ phách dịu `rgba(245, 158, 11, 0.15)`, chữ `font-size: 0.75rem`).
- **Thuộc tính ngữ cảnh:** Gắn kèm `data-pronunciation-analysis-id`, `data-word-index`, `data-correction-id`, và tooltip: `Phát âm cần kiểm tra (Chưa kiểm chứng)`.
- **Tua âm thanh native (Native Audio Seeking):** Khi học viên click vào cụm highlight, thẻ `<audio controls>` lập tức tua tới `start_sec` và phát lại âm thanh của đúng từ đó, hỗ trợ tự lắng nghe và phản tư trực tiếp.

### 9.2. Kỷ luật Loại trừ Thành phần Chuyên sâu (Omission Audit)
Theo đúng Mục 16 và Mục 22 của bản giao nhiệm vụ, Giao diện Học viên hoàn toàn **KHÔNG hiển thị**:
- [x] Không hiển thị ký hiệu âm vị IPA hoặc Arpabet nội bộ
- [x] Không hiển thị điểm GOP hay điểm log-likelihood số học thô
- [x] Không hiển thị biểu đồ độ tin cậy hay ma trận gióng hàng âm học
- [x] Không hiển thị phán xét Đúng/Sai nhị phân
- [x] Không hiển thị form đánh giá của Giáo viên (Teacher Review UI)
- [x] Không hiển thị khuyến nghị sửa lỗi cơ quan phát âm (vị trí đặt lưỡi, khẩu hình miệng) khi chưa được kiểm chứng

### 9.3. Bằng chứng Hình ảnh Giao diện (UI Screenshots)
Đã chụp và lưu trữ 3 ảnh độ phân giải cao tại `tests/evidence/pronunciation_v0/` (đã sao lưu sang `G:\SEAP-review\evidence_pronunciation_v0\`):
1. `01_student_result_phat_am_highlight.png`: Hiển thị kết quả đối sánh với badge `PHÁT ÂM?` trên cột Bản nhận dạng nguyên bản và Bản hiệu đính đề xuất.
2. `02_highlight_clicked_audio_seek.png`: Trình phát âm thanh tua chính xác tới vị trí âm thanh khi click vào badge.
3. `03_mobile_result_layout.png`: Hiển thị bố cục xếp chồng theo chiều dọc tối ưu trên thiết bị di động (< 768px).

---

## 10. Kết quả Thực thi Kiểm thử Toàn diện (Test Execution Results)

Biên bản kiểm thử được sinh tự động bởi `tools/record_pronunciation_v0_evidence.py` tại thời điểm `2026-09-21T02:31:04Z`:

| STT | Bộ kiểm thử (Test Suite) | Lệnh thực thi | Số ca kiểm thử | Kết quả | Thời gian | Exit Code |
|:---|:---|:---|:---:|:---:|:---:|:---:|
| 1 | **Targeted Pronunciation V0** | `python -m unittest -v tests/unit/test_pronunciation_v0.py` | 18 | **18 PASSED** | 18.98s | 0 |
| 2 | **Targeted Student UI** | `python -m unittest -v tests/unit/test_student_ui.py` | 13 | **13 PASSED** | 2.50s | 0 |
| 3 | **Targeted VERIFY00-UI-C2** | `python -m unittest -v tests/unit/test_audio_verify00_ui.py` | 28 | **28 PASSED** | 8.02s | 0 |
| 4 | **Targeted VERIFY00 Evidence** | `python -m unittest -v tests/unit/test_audio_verify00_evidence.py` | 31 | **31 PASSED** | 3.47s | 0 |
| 5 | **Targeted CVD Regression** | `python -m unittest -v tests/unit/test_cvd_*.py` | 63 | **63 PASSED** | 1.28s | 0 |
| 6 | **Full Test Discovery Suite** | `python unittest discover -s tests -t .` | 471 | **403 PASSED**<br>(68 skipped DB) | 55.99s | 0 |
| **Tổng** | **Toàn bộ hệ thống** | **6 bộ kiểm thử song song** | **471** | **403 PASS / 0 FAIL** | **90.23s** | **0** |

*Ghi chú:* 68 bài kiểm tra bị bỏ qua (skipped) thuộc về các ca kiểm thử phụ thuộc cơ sở dữ liệu tích hợp ngoài (PostgreSQL integration test cases) khi chạy ở môi trường unit test cục bộ. Không có bất kỳ ca kiểm thử nào thất bại (`errors = 0`, `failures = 0`).

---

## 11. Giới hạn Nghiên cứu Dự kiến (Known Limitations)

1. **Phạm vi Âm vị Học V0:** Cổng V0 sử dụng hồ sơ âm vị chuẩn giọng Bắc (`vi_reference_v0`). Các phát âm theo phương ngữ miền Trung hoặc miền Nam (ví dụ: biến âm phụ âm cuối *ng/n*, âm đầu *r/g*, các thanh ngã/hỏi hội tụ) có thể nhận điểm biên độ âm học thấp hơn so với mẫu chuẩn. Trong phiên bản V1 tiếp theo, hệ thống sẽ mở rộng thêm các hồ sơ phương ngữ (`vi_reference_central_v1`, `vi_reference_southern_v1`).
2. **Nguyên tắc Thận trọng:** Các trường hợp điểm số thấp chỉ được gán nhãn `PRONUNCIATION_CANDIDATE` kèm trạng thái bắt buộc `UNVERIFIED`. Hệ thống từ chối đưa ra phán quyết lỗi ngôn ngữ học xác quyết khi chưa có chuyên gia/giáo viên tham gia thẩm định.

---

## 12. Bảng Tự Kiểm Nghiệm thu (Acceptance Checklist)

- [x] Tạo âm vị tham chiếu có tính tất định và phiên bản hóa (`vi_reference_v0`, `seap-vi-g2p-v0`).
- [x] Bảo toàn trọn vẹn 6 thanh điệu tiếng Việt (`T1` - `T6`).
- [x] Hồ sơ phát âm tham chiếu được ghi nhận tường minh.
- [x] Sử dụng bằng chứng âm học thực từ mô hình tiền huấn luyện Wav2Vec2 tiếng Việt.
- [x] Gióng hàng cưỡng bức âm học thực tế (Viterbi CTC Trellis Alignment).
- [x] Tuyệt đối không bịa đặt mốc thời gian (`UNRESOLVED` khi không thể gióng hàng).
- [x] Công thức điểm âm học được tài liệu hóa rõ ràng ($\text{CTC-GOP} \le 0.0$).
- [x] Hồ sơ ngưỡng được phiên bản hóa (`pron-threshold-v0`, $\theta = -0.75$).
- [x] Điểm âm học thấp chỉ sinh ứng viên (`PRONUNCIATION_CANDIDATE`), không xác quyết lỗi.
- [x] Mọi kết quả phân tích phát âm mang trạng thái `UNVERIFIED`.
- [x] Từ điển văn bản không còn quyền quyết định phát âm (tách sang `NORMALIZATION_CANDIDATE`).
- [x] Hiện tượng từ lặp được định vị chính xác thông qua chỉ số số nguyên `word_index`.
- [x] Bằng chứng được lưu vết dạng append-only JSON vĩnh viễn.
- [x] Nguồn gốc âm thanh (provenance) được lưu giữ nguyên vẹn (SHA-256, duration, source path).
- [x] Giao diện Học viên giữ vững phong cách tối giản, trực quan.
- [x] Không đưa fine-tuning vào cổng này.
- [x] Không đưa RAG vào cổng này.
- [x] Không thêm Teacher UI vào giao diện học viên.
- [x] Ít nhất một lượt chạy âm học thực nghiệm đầy đủ có thể thẩm tra (`FIXTURE-RUN-001`).
- [x] Working tree hoàn toàn sạch tại Tested HEAD (`7cd1a939dc71642b46864a80cc73a81bec8b8bd4`, `dirty=False`).

---

SEAP-PRONUNCIATION-V0 is READY FOR ASTRA AUDIT.

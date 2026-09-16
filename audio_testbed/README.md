# BỘ KỊCH BẢN THU ÂM THỰC NGHIỆM ĐO LƯỜNG SỐ LIỆU AI (SEAP TESTBED)
**Dự án**: Speech Evidence Assessment Platform (SEAP)  
**Mục đích**: Thu thập 5 mẫu audio có nhãn chuẩn (*Ground Truth*) để đo lường $WER$, $CER$, Độ chính xác từ đệm ($F_1\text{-Fillers}$), Phát hiện khoảng lặng ($F_1\text{-Pauses}$) và Nhận dạng thuật ngữ chuyên ngành.  
**Thư mục lưu file audio khi thu xong**: `C:\Users\WINDOWS\Documents\NCKH_SEAP\audio_testbed\audios\`

---

## HƯỚNG DẪN THU ÂM NHANH (BẰNG ĐIỆN THOẠI HOẶC MÁY TÍNH)

1. **Công cụ thu**: Dùng ứng dụng **Ghi âm** trên điện thoại (Voice Memos / Ghi âm) hoặc ứng dụng **Sound Recorder** có sẵn trên Windows.
2. **Cách đặt tên file**:
   * Mẫu 1 lưu tên: `S01.wav` (hoặc `S01.m4a`, `S01.mp3`)
   * Mẫu 2 lưu tên: `S02.wav`
   * Mẫu 3 lưu tên: `S03.wav`
   * Mẫu 4 lưu tên: `S04.wav`
   * Mẫu 5 lưu tên: `S05.wav`
3. **Thao tác**: Đọc lần lượt 5 đoạn văn bản dưới đây theo đúng hướng dẫn cảm xúc và nhịp điệu của từng mẫu.

---

## CHI TIẾT 5 KỊCH BẢN THU ÂM CHUẨN

### 🎙️ MẪU S01: NHÓM ĐỐI CHỨNG (BASELINE - GIỌNG CHUẨN)
* **Tên file cần lưu**: `S01.wav`
* **Thời lượng ước tính**: ~1 phút (Khoảng 140 từ).
* **Cách đọc**: Đọc rõ ràng, mạch lạc, tốc độ vừa phải (~130–140 từ/phút), ngắt nghỉ đúng dấu chấm, dấu phẩy. Không chêm từ đệm.

> **KỊCH BẢN ĐỌC (S01):**  
> *"Kính chào thầy cô và các bạn sinh viên. Hôm nay, nhóm nghiên cứu chúng em xin trình bày đề tài Speech Evidence Assessment Platform. Đề tài tập trung vào việc giải quyết bài toán đánh giá kỹ năng thuyết trình theo chuẩn Rubric, bằng cách ứng dụng công nghệ nhận dạng tiếng nói tự động. Mục tiêu cốt lõi của chúng em là tạo ra một nền tảng bóc tách minh chứng minh bạch, giúp giảng viên tiết kiệm thời gian chấm bài và nâng cao tính khách quan trong giáo dục đại học. Xin cảm ơn sự chú ý lắng nghe của quý thầy cô."*

* **Ground Truth Metrics (S01)**:
  * Tổng số từ: 88 từ
  * Số từ đệm mong đợi: 0 từ
  * Số khoảng lặng bất thường: 0

---

### 🎙️ MẪU S02: NHÓM TỪ ĐỆM (FILLER-HEAVY - NHIỀU VẤP)
* **Tên file cần lưu**: `S02.wav`
* **Thời lượng ước tính**: ~1 phút 15 giây.
* **Cách đọc**: Đọc theo phong cách sinh viên đang lúng túng hoặc chưa thuộc bài, **cố tình đọc to và rõ các từ đệm trong ngoặc vuông `[ừm]`, `[à]`, `[thì]`, `[là]`, `[kiểu như]`**.

> **KỊCH BẢN ĐỌC (S02):**  
> *"Dạ [ừm] kính chào thầy cô [à] hôm nay nhóm em xin trình bày về [ơ] đề tài nghiên cứu của nhóm. [thì] cái hệ thống này [là] nó giúp giáo viên chấm điểm thuyết trình nhanh hơn. [kiểu như] bình thường thầy cô phải nghe đi nghe lại bài nói rất là mất thời gian [mà] [ý là] sinh viên thì không biết mình bị trừ điểm ở chỗ nào. [ừm] vì vậy nhóm em phát triển nền tảng này [à] để tự động tìm ra các lỗi ngập ngừng và [như kiểu] giúp việc đánh giá trở nên rõ ràng hơn."*

* **Ground Truth Metrics (S02)**:
  * Tổng số từ: 85 từ
  * **Chính xác 10 từ đệm được chèn có chủ đích**: `ừm`, `à`, `ơ`, `thì`, `là`, `kiểu như`, `mà`, `ý là`, `ừm`, `à`, `như kiểu` (11 vị trí từ đệm).
  * Mục tiêu kiểm chứng: Đo xem Whisper Large-v3-Turbo bắt được bao nhiêu từ đệm trong số 11 từ này.

---

### 🎙️ MẪU S03: NHÓM TỐC ĐỘ VÀ KHOẢNG LẶNG (PACING & SILENCE PAUSES)
* **Tên file cần lưu**: `S03.wav`
* **Thời lượng ước tính**: ~1 phút 20 giây.
* **Cách đọc**: Có đoạn đọc dồn dập rất nhanh ($>180$ từ/phút) và có **3 vị trí cố tình im lặng hoàn toàn (ngậm miệng không nói gì) đủ số giây đếm nhẩm trong đầu**.

> **KỊCH BẢN ĐỌC (S03):**  
> *(Đoạn 1 - Nói rất nhanh):*  
> *"Hệ thống của chúng em được xây dựng trên nền tảng kiến trúc năm tầng phân tách rành mạch đảm bảo khả năng mở rộng và chịu tải cao phục vụ hàng nghìn bài nộp cùng lúc."*  
> **👉 [IM LẶNG ĐẾM NHẨM ĐÚNG 3.5 GIÂY - 1, 2, 3, 4]**  
> *(Đoạn 2 - Nói bình thường):*  
> *"Tiếp theo, em xin giải thích về thuật toán phân tích đặc trưng âm học và ngữ nghĩa."*  
> **👉 [IM LẶNG ĐẾM NHẨM ĐÚNG 4.0 GIÂY - 1, 2, 3, 4]**  
> *(Đoạn 3 - Nói chậm rãi):*  
> *"Cuối cùng, cơ chế lưu vết kiểm toán sẽ ghi lại toàn bộ lịch sử thao tác của hội đồng."*  
> **👉 [IM LẶNG ĐẾM NHẨM ĐÚNG 3.0 GIÂY - 1, 2, 3]**  
> *"Em xin kết thúc phần trình bày."*

* **Ground Truth Metrics (S03)**:
  * Tổng số từ: 72 từ
  * **Chính xác 3 khoảng lặng dài**: Pauses = [3.5s, 4.0s, 3.0s].
  * Mục tiêu kiểm chứng: Kiểm tra thuật toán VAD phát hiện 3 mốc ngắt nghỉ và kiểm tra xem Whisper Turbo có bị lỗi lặp từ trong khoảng im lặng không.

---

### 🎙️ MẪU S04: NHÓM THUẬT NGỮ CHUYÊN NGÀNH LAI TIẾNG ANH (CODE-SWITCHING)
* **Tên file cần lưu**: `S04.wav`
* **Thời lượng ước tính**: ~1 phút.
* **Cách đọc**: Đọc tự nhiên theo phong cách dân IT/Kinh tế, phát âm chuẩn các từ tiếng Anh chuyên ngành in hoa.

> **KỊCH BẢN ĐỌC (S04):**  
> *"Về mặt kiến trúc kỹ thuật, hệ thống sử dụng **API Gateway** để điều phối các luồng dữ liệu giữa **Frontend** và **Backend**. Cơ sở dữ liệu chính được vận hành trên **PostgreSQL**, kết hợp với **Object Storage** để lưu trữ các tệp âm thanh. Lõi xử lý AI tích hợp mô hình **Whisper Large v3 Turbo** chạy qua thư viện **faster-whisper** nhằm tối ưu hóa **Latency**. Toàn bộ dịch vụ được đóng gói bằng **Docker** và triển khai theo mô hình **B2B SaaS**, giúp tối ưu hóa tổng chi phí sở hữu **TCO** và đảm bảo **ROI** cho khách hàng."*

* **Ground Truth Metrics (S04)**:
  * Tổng số từ: 92 từ
  * **Chính xác 12 thuật ngữ tiếng Anh**: `API Gateway`, `Frontend`, `Backend`, `PostgreSQL`, `Object Storage`, `Whisper Large v3 Turbo`, `faster-whisper`, `Latency`, `Docker`, `B2B SaaS`, `TCO`, `ROI`.
  * Mục tiêu kiểm chứng: Đo $WER$ trên tập từ khóa tiếng Anh lai tiếng Việt.

---

### 🎙️ MẪU S05: NHÓM MÔI TRƯỜNG TẠP ÂM (NOISY / REAL-WORLD ACOUSTIC)
* **Tên file cần lưu**: `S05.wav`
* **Thời lượng ước tính**: ~1 phút.
* **Cách đọc**: Bật quạt gió nhẹ thổi bên cạnh hoặc ngồi trong phòng có tiếng ồn nền nhẹ, đọc với giọng bình thường.

> **KỊCH BẢN ĐỌC (S05):**  
> *"Trong môi trường lớp học thực tế, chất lượng thu âm thường bị ảnh hưởng bởi tiếng quạt gió hoặc tiếng ồn xung quanh. Do đó, hệ thống SEAP thiết lập cổng kiểm định chất lượng âm thanh Audio QA Gate (`AudioQualityChecker`). Cổng sử dụng phương pháp ước lượng năng lượng phân vị khung âm thanh (`frame_energy_percentile_v1`, revision 1.0) nhằm dự phóng mức tín hiệu trên nhiễu `estimated_snr_db` trước khi gửi sang ASR, hỗ trợ phát hiện sớm nguy cơ suy giảm chất lượng nhận dạng."*

* **Ground Truth Metrics (S05)**:
  * Tổng số từ: 85 từ
  * **Mục tiêu kiểm chứng kịch bản (Scenario Demo)**: Đánh giá khả năng hoạt động của Audio QA Gate trong tình huống thực địa có tạp âm nền (mô phỏng tiếng quạt/phòng học).
  * **Cảnh báo phương pháp luận khoa học (Methodological Note)**: **Không sử dụng so sánh S01-vs-S05 để quy kết định lượng nhân quả (causal delta) cho tác động của tạp âm lên $WER$/$CER$**, vì S01 và S05 có nội dung văn bản nói khác nhau. Tác động của tạp âm lên nhận dạng ASR phải được đánh giá thông qua bộ thực nghiệm có kiểm soát cặp đối chứng cùng ngữ liệu (*Paired Controlled Benchmark* trong `audio_testbed/run_benchmark.py --paired`).
  * **Giới hạn ước lượng tỷ số tín hiệu trên nhiễu (SNR Proxy Disclaimer)**: Đại lượng `estimated_snr_db` là chỉ số proxy thống kê không hiệu chuẩn dựa trên chênh lệch phân vị năng lượng khung âm thanh (10th vs 90th percentile dynamic range gap, `frame_energy_percentile_v1`), không phải phép đo mức áp suất âm vật lý (SPL) hiệu chuẩn phòng lab. Đại lượng này hiện chưa qua nghiên cứu hiệu chuẩn sai số (uncalibrated proxy), do đó không gán cận sai số $\pm 2.0\text{ dB}$ khi chưa có bộ dữ liệu hiệu chuẩn chuẩn hoá.

---

## BƯỚC TIẾP THEO:
1. Bạn có thể mở điện thoại hoặc máy tính thu âm 5 đoạn trên (mỗi đoạn chỉ mất khoảng 1 phút).
2. Lưu các file `S01.wav`, `S02.wav`, `S03.wav`, `S04.wav`, `S05.wav` (hoặc định dạng `.mp3`, `.m4a`) vào thư mục:  
   `C:\Users\WINDOWS\Documents\NCKH_SEAP\audio_testbed\audios\`
3. Khi bạn bỏ file vào xong, chỉ cần nhắn *"Đã có file"* là tôi sẽ kích hoạt script tự động chạy đo toàn bộ số liệu $WER$, $CER$, $F_1\text{-Fillers}$, $F_1\text{-Pauses}$ và xuất bảng biểu cho bạn ngay!

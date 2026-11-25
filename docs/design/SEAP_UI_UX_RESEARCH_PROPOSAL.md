# SEAP — Đề xuất Nghiên cứu & Thiết kế UI/UX Hợp nhất (*Academic Reading Room*)

> **Trạng thái văn bản:** Đề xuất Nghiên cứu & Kiến trúc Giao diện (Chưa triển khai mã nguồn frontend)  
> **Đối tượng phê duyệt:** Chủ dự án (Final Decision-Maker) & ChatGPT (Independent UI/UX Design Reviewer)  
> **Thẩm định nội bộ:** Đã kiểm tra chéo và ký duyệt bởi Independent Critic (`critic-verifier`) với kết luận **`PASS WITH NOTES`** (`0 P0`, `0 P1` mâu thuẫn tồn đọng sau 1 vòng hiệu chỉnh đồng bộ; `59/59` cặp OKLCH–Hex chính xác, `53/53` cặp tương phản WCAG 2.2 đạt chuẩn).  
> **Workspace mục tiêu:** `G:\NCKH_SEAP` *(giữ nguyên 100% logic nghiệp vụ `BR-01..BR-15`, API contract, Zero-XSS và cô lập kiểm thử `test_student_ui.py` / `demo_app/`)*.

---

## Tóm tắt Quyết định Thiết kế Đã Chốt (Approved Design Lock)

Toàn bộ đề xuất dưới đây tuân thủ nghiêm ngặt 7 quyết định đã được Chủ dự án thông qua:

| Trục quyết định | Quy chuẩn đã chốt |
|---|---|
| **Hướng thẩm mỹ** | **Academic Reading Room** — nền giấy lưu trữ ấm (*mineral-limestone archival paper* `#EEEDE7` / `#FBFAF6`) kết hợp thanh điều hướng/hàng đợi **xanh rừng sâu lì** (`#253A28`) và nhấn chính **xanh rừng học thuật** (`#1C4B29`), mực than rừng tương phản cao (`#111A13`). |
| **Hệ chữ viết (Typography)** | **Serif (`Source Serif 4`)** chỉ dùng cho tiêu đề tài liệu/trang cấp cao + **`Be Vietnam Pro`** cho toàn bộ UI & văn bản transcript + **`JetBrains Mono`** (`tabular-nums`) cho điểm số, thời gian, revision và mã kiểm toán. |
| **Bố cục `/reviewer`** | **Layout A1** — Thanh hàng đợi trái `264px` (thu gọn còn `56px`), vùng giữa **Transcript liền mạch tích hợp Audio Dock ghim cố định**, cột phải **Rubric & Quyết định HITL (`416px`)**. |
| **Triết lý thiết kế** | **Impeccable** (*Product Register*) — loại bỏ hoàn toàn side-stripe (`border-left/right > 1px`), eyebrow viết hoa lặp lại, card lồng card, font display trong nút/nhãn/dữ liệu, `clamp()` trên UI sản phẩm, modal không cần thiết và hiệu ứng trang trí. |
| **Trang `/report`** | **100% tiếng Việt** toàn bộ giao diện, bảng tiêu chí và siêu dữ liệu, **bảo toàn nguyên vẹn 10 nhãn kiểm toán được bảo vệ**: `IS_LATEST`, `ARCHIVED (Not Latest)`, `Hash verified`, `content_sha256`, `run_id`, `rubric_revision_id`, `input_revision`, `storage_ref`, `published_by`, `published_at`. |
| **Ràng buộc kỹ thuật** | Zero-XSS (`createEl`, `textContent`, `DOMParser` chỉ đọc), bảo toàn DOM ID & luồng HTTP hiện hữu, không chỉnh sửa mã nguồn trong pha nghiên cứu này. |

---

## 1. Tài liệu Tham chiếu Thực tế (Research References)

> **Minh bạch bằng chứng:** Toàn bộ 18 sản phẩm thực tế thuộc 5 nhóm dưới đây được đối chiếu từ **tài liệu sản phẩm chính thức & trung tâm hỗ trợ** xác minh qua tìm kiếm trực tiếp (không bịa đặt URL hay nhận vơ ảnh chụp màn hình bên ngoài). Kiểm chứng thị giác trực tiếp chỉ áp dụng cho hai hiện vật nội bộ: ảnh gợi cảm hứng ([media_1795553957703_ca81081d.jpg](file:///C:/Users/WINDOWS/.gemini/antigravity/brain/edd2fe9d-c84a-4151-8998-84b78128d0bd/.user_uploaded/media_1795553957703_ca81081d.jpg)) và ảnh chụp baseline `/reviewer` live trên port `8001` ([final_step_63.png](file:///C:/Users/WINDOWS/.gemini/antigravity/brain/edd2fe9d-c84a-4151-8998-84b78128d0bd/browser_evidence/de26d4dd-15a2-4fa2-a26b-16c3a9e303e3/final_step_63.png)).

### 1.1. Phân tích Ảnh gợi cảm hứng (*Sherwood Island* Moodboard) & Baseline Hiện tại (`final_step_63.png`)

- **Rút trích từ Moodboard (`media_1795553957703_ca81081d.jpg`):**
  - **Kế thừa:** (1) Tương phản cực tính giữa **thanh điều hướng dọc xanh rừng sâu lì (`#253A28`)** làm mỏ neo cố định bên trái với **viên chọn màu giấy ngà (`#F9F8F4`)**; (2) Hệ bề mặt phân lớp dịu mắt giữa nền desk và tờ đọc giấy ấm giảm mỏi mắt khi làm việc nhiều giờ; (3) Tiêu đề mang sắc thái biên tập nhẹ nhàng kết hợp danh sách dữ liệu ngay hàng.
  - **Loại bỏ 100%:** Mọi yếu tố minh họa game (bảng gỗ, linh vật, nhân vật góc trái, cây cỏ trang trí), banner phong cảnh tốn ~160px chiều cao đầu trang, sao đánh giá vui nhộn và lưới 6 card bento phân tán sự chú ý.
- **5 lỗi thị giác & thao tác quan sát trực tiếp trên SEAP baseline (`final_step_63.png`):**
  1. **Hiệu ứng "ô chữ Scrabble" ở Transcript:** `.transcript-token` bọc từng từ đơn tiếng Việt (`Xin`, `chào`, `thầy`, `cô`) thành nút xám tách rời có `margin: 2px`, cắt đứt từ ghép tiếng Việt (`kiến trúc`, `độc lập`) và làm mỏi mắt nhanh chóng.
  2. **Trình phát Audio & dãy timestamp nằm nhầm chỗ:** `<audio>` và hàng chục nút raw `0:15.000`, `0:20.000`, `0:04.500` bị nhét ở đáy cột trái `320px`, khiến nút tốc độ `1.25×` rớt dòng và buộc mắt giảng viên phải nhảy ngang liên tục khi đối chiếu âm thanh–văn bản.
  3. **Scaffolding AI-slop:** Eyebrow viết hoa (`INBOX`, `TRANSCRIPT & EVIDENCE`, `HUMAN IN THE LOOP`) lặp ở đầu cả 3 cột; `.panel` lồng `.audio-card`, `.subpanel`, `.rubric-card` tạo viền kép rối rắm; side-stripe `3px–4px` trên `.conflict-banner`, `.provenance`, `.notice`.
  4. **Lỗi điều khiển & chip vô nghĩa:** `<select>` rớt mũi tên `▼` xuống dòng dưới; 7+ thẻ evidence ở cột phải giống hệt nhau đều in `"SPAN_DIRECT · evidence"` không có trích đoạn hay mốc giờ; nút `Chạy lại pipeline` (`#reprocessRunBtn`) lẽ ra `hidden` vẫn hiện lộ liễu dưới hộp transcript vì `.btn { display: inline-flex }` thắng `[hidden]`.
  5. **Lệch ngôn ngữ & sai dữ liệu:** `/report` viết gần như hoàn toàn bằng tiếng Anh; `lv.description` bị rỗng do DB lưu `lv.descriptor`; trang trí màu Slate/Indigo đại trà thiếu bản sắc học thuật.

### 1.2. Tổng hợp 18 Sản phẩm Tham chiếu Thực tế (5 Nhóm)

| Nhóm | Sản phẩm & Nguồn chính thức | Loại bằng chứng | Mẫu thiết kế ÁP DỤNG cho SEAP | Mẫu thiết kế TỪ CHỐI |
|---|---|---|---|---|
| **1. Chấm điểm học thuật** | **Gradescope** — [guides.gradescope.com](https://guides.gradescope.com/hc/en-us/articles/360052824334-Grading-submissions-with-rubrics) | Tài liệu chính thức | Chia rành mạch bài làm (trái/giữa) ↔ rubric (phải); chọn mức điểm nhanh + ghi đè có lý do; phím tắt di chuyển hàng đợi; cảnh báo xung đột phiên bản (`409`). | Trừ điểm ngược từ điểm tối đa; sửa định nghĩa rubric hồi tố giữa lúc chấm (vi phạm `rubric_revision_id` bất biến). |
| 1 | **Canvas SpeedGrader** — [community.canvaslms.com](https://community.canvaslms.com/t5/Canvas-Instructor-Guide/How-do-I-use-a-rubric-to-grade-submissions-in-SpeedGrader/ta-p/3834) | Tài liệu chính thức | *Enhanced Rubrics*: ô nhận xét/lý do gắn sát từng tiêu chí + bước xác nhận lưu trước khi chốt điểm; giữ trạng thái rail khi chuyển bài. | Bảng rubric rộng bắt cuộn ngang; giấu rubric sau nút mở drawer; tự điền điểm tối đa của khoảng một cách âm thầm. |
| 1 | **Turnitin Feedback Studio** — [help.turnitin.com](https://help.turnitin.com/Feedback-Studio/Instructor/Grading/Rubrics-and-Grading-Forms/Rubrics-and-Grading-Forms.htm) | Tài liệu chính thức | Liên kết tường minh mỗi minh chứng trên văn bản với tiêu chí rubric tương ứng; click đoạn đánh dấu mở thông tin ngay ngữ cảnh. | Lớp phủ highlight đa sắc cầu vồng chồng chéo làm nhiễu chữ đọc; nút bánh răng cấu hình hệ thống xen lẫn lúc chấm. |
| 1 | **FeedbackFruits** — [help.feedbackfruits.com](https://help.feedbackfruits.com/en/articles/10502280-interactive-study-material-discussion-grading) | Tài liệu chính thức | Gắn audio theo mốc thời gian với thanh tiến độ hoàn thành từng tiêu chí rubric; tách bạch nhận xét chất lượng khỏi điểm số rubric. | Đặt rubric bên trái (SEAP đã chốt Layout A1); popup "AI Coach" chen ngang quyết định của giảng viên. |
| **2. Đọc biên tập** | **Readwise Reader** — [docs.readwise.io](https://docs.readwise.io/reader/features/highlights-tags-notes) | Tài liệu chính thức | Phím `[` / `]` thu gọn thanh bên mở rộng vùng đọc `65–72ch`; cột phải gom danh sách trích dẫn kèm đoạn chữ; thao tác nhanh ngay khi quét chọn text. | Tự động lưu highlight ngay khi thả chuột (SEAP cần bảng tạo minh chứng xác nhận tiêu chí để đảm bảo kiểm toán). |
| 2 | **Claude.ai / Anthropic** — [support.anthropic.com](https://support.anthropic.com/en/articles/9487310-what-are-artifacts-and-how-do-i-use-them) | Tài liệu chính thức | Bảng màu giấy ấm nhẹ dịu mắt + viền mảnh `1px` thay bóng dày; kết hợp Serif ở tiêu đề tài liệu với Sans sạch ở giao diện; thông báo nền ấm viền kín `1px`. | Ẩn dụ khung chat hội thoại; dùng màu đất nung làm màu chủ đạo (SEAP chốt xanh rừng làm chủ đạo, đất nung chỉ để neo trích dẫn). |
| 2 | **iA Writer** — [ia.net/writer](https://ia.net/writer/how-to/write-with-focus), [GitHub Templates](https://github.com/ia-net/iA-Writer-Templates) | Tài liệu chính thức | Độ rộng dòng đọc `65–72ch` + `line-height` thoáng cho dấu tiếng Việt; tách biệt giao diện làm việc và mẫu in tài liệu chuẩn Serif trên `/report`. | Dùng font Monospace cho toàn văn bản (dấu chồng tiếng Việt khó quét hơn `Be Vietnam Pro`); ẩn hết thanh công cụ kiểm soát audio. |
| 2 | **Substack** — [support.substack.com](https://support.substack.com/hc/en-us/articles/6536098042516-How-can-I-customize-my-Substack) | Tài liệu chính thức | Trình bày hồ sơ `/report` như một tờ ấn phẩm một cột thanh lịch với dòng metadata yên tĩnh ngay dưới tiêu đề Serif. | Banner trang trí cỡ lớn, nút phản hồi mạng xã hội hoặc pop-up kêu gọi hành động. |
| **3. Âm thanh & Chú giải** | **Descript** — [help.descript.com](https://help.descript.com/hc/en-us/articles/360045470872-Playback-and-navigation) | Tài liệu chính thức | Văn xuôi liên tục không chia ô từng từ; playhead chạy sáng theo từ đang phát; tách con trỏ phát audio khỏi con trỏ hiệu chỉnh chữ; phím `Space`. | Xóa/sửa chữ làm cắt file âm thanh gốc (trong SEAP audio là **chứng cứ gốc bất biến**, sửa transcript chỉ sinh `input_revision` mới — `BR-11`). |
| 3 | **Trint** — [support.trint.com](https://support.trint.com/en/articles/playback-how-do-i-playback-my-transcript), [markers](https://support.trint.com/en/articles/markers) | Tài liệu chính thức | **Scrubber bar ghim ngay vùng transcript** có vạch mốc minh chứng đặt theo % thời lượng & hover hiện `[mm:ss]`; tự tạm dừng phát khi nhập sửa văn bản. | Bộ tô màu 5 màu rực rỡ; cửa sổ video nổi che góc màn hình; thay bằng Audio Dock thanh mảnh. |
| 3 | **Hypothesis** — [web.hypothes.is](https://web.hypothes.is/help/annotation-basics/) | Tài liệu chính thức | Neo trích dẫn theo chuỗi văn bản ↔ thẻ minh chứng ở cột phải có hiển thị đoạn trích + liên kết sáng 2 chiều khi click/hover. | Sidebar đè lên mặt văn bản (Layout A1 dành cột riêng không chồng lấn); luồng bình luận xã hội mở. |
| 3 | **Otter.ai** — [help.otter.ai](https://help.otter.ai/hc/en-us/articles/360049755453-Add-highlights-to-your-conversation) | Tài liệu chính thức | Bộ lọc nhanh transcript ("Tất cả" / "Chỉ đoạn có minh chứng") cho hậu kiểm; phân đoạn theo nhịp nói kèm mốc giờ `tabular-nums`. | Thẻ tóm tắt AI đặt trên đầu thay thế cho việc đọc trực tiếp nguyên văn bằng chứng (`BR-06`). |
| **4. Công cụ năng suất** | **Linear** — [linear.app/docs](https://linear.app/docs), [triage](https://linear.app/docs/triage) | Tài liệu chính thức | Hàng đợi Triage gọn gàng (chấm trạng thái + mã sinh viên + thời gian, không hiện UUID 36 ký tự); điều hướng `J`/`K` + thu gọn rail `[` / `Ctrl+B`; bảng phím tắt. | Giao diện nền tối mặc định và nhịp thao tác vội vã kiểu xử lý ticket dev. |
| 4 | **Things 3** — [culturedcode.com](https://culturedcode.com/things/support/articles/2785159/) | Tài liệu chính thức | Sự tĩnh lặng không gian kiểu tờ giấy trắng ấm; mở rộng nội dung ngay trong luồng (inline progressive disclosure) thay cho hộp thoại modal. | Biểu tượng ô tích hoàn thành nhị phân cho rubric (SEAP cần điểm liên tục, thang mức và `ABSTAINED`). |
| 4 | **Notion** — [notion.com/help](https://www.notion.com/help/comments-mentions-and-reactions) | Tài liệu chính thức | Nút `[«]` thu gọn thanh bên trái lấy thêm diện tích đọc cho màn hình `1280px`; đánh dấu trích dẫn thanh mảnh không làm nhảy dòng văn bản. | Khối soạn thảo `/` tự do, banner bìa hay icon emoji trang trí. |
| **5. Dữ liệu & Lưu trữ** | **Stripe Dashboard / Workbench** — [docs.stripe.com](https://docs.stripe.com/workbench/how-workbench-works) | Tài liệu chính thức | `JetBrains Mono` + `tabular-nums` cho mọi điểm số, mili-giây, SHA-256; dải log/provenance tách rõ trạng thái tóm tắt và cặp key-value kèm nút sao chép. | Giao diện JSON/terminal thô xuất hiện ở màn hình sinh viên hay vùng đọc transcript. |
| 5 | **GOV.UK Design System** — [design-system.service.gov.uk](https://design-system.service.gov.uk/components/summary-list/), [typography](https://design-system.service.gov.uk/styles/typography/) | Tài liệu chính thức | Thành phần `<dl>` Summary List với vạch kẻ mảnh cho provenance `/report`; `@media print` A4 nền trắng mực đen rõ nét; dùng câu văn tự nhiên (Sentence case) & tiếng Việt dễ hiểu cho `/student`. | Thanh tiêu đề đen dày đặc trưng cơ quan công quyền Anh và ép font GDS Transport. |
| 5 | **GitHub PR Review** — [docs.github.com](https://docs.github.com/en/pull-requests/collaborating-with-pull-requests/reviewing-changes-in-pull-requests/commenting-on-a-pull-request) | Tài liệu chính thức | Đối chiếu `Bản gốc` vs `Bản hiệu chỉnh`; nút `+` kích hoạt tạo nhận xét gắn trực tiếp vào vùng chữ đang bôi đen; chốt xác nhận gộp sau khi rà từng phần. | Nền diff xanh/đỏ phủ kín văn bản và đánh số dòng kiểu mã nguồn cho bài nói tiếng Việt. |

---

## 2. Phân tích Cạnh tranh & Danh mục Vấn đề Khả dụng (Competitive Analysis & Usability Audit)

### 2.1. Ma trận So sánh 6 Năng lực Cốt lõi

Ký hiệu: **Mạnh** *(năng lực chuẩn mực gốc)* · **Trung bình** *(có hỗ trợ nhưng còn ma sát)* · **Yếu/Thiếu**

| Nhóm / Sản phẩm | 1. Đọc Transcript | 2. Đồng bộ Audio | 3. Neo Minh chứng | 4. Chấm Rubric | 5. Provenance & In | 6. Thẩm mỹ Giấy ấm |
|---|---|---|---|---|---|---|
| **Gradescope** *(Học thuật)* | Yếu/Thiếu *(PDF/code)* | Yếu/Thiếu | Trung bình *(khung PDF)* | **Mạnh** | Trung bình | Yếu/Thiếu *(trắng/teal)* |
| **Canvas SpeedGrader** | Trung bình | Trung bình *(không sync từ)* | Trung bình | **Mạnh** | Trung bình | Yếu/Thiếu |
| **Turnitin Feedback Studio** | Trung bình *(nhiều lớp màu)* | Trung bình | **Mạnh** | **Mạnh** | Trung bình | Yếu/Thiếu |
| **FeedbackFruits** | Trung bình | **Mạnh** | Trung bình | **Mạnh** | Trung bình | Yếu/Thiếu |
| **Readwise Reader** *(Biên tập)* | **Mạnh** | Trung bình | **Mạnh** | Yếu/Thiếu | Trung bình | **Mạnh** |
| **Claude.ai / Anthropic** | **Mạnh** | Yếu/Thiếu | Trung bình | Yếu/Thiếu | Trung bình | **Mạnh** |
| **iA Writer** | **Mạnh** | Yếu/Thiếu | Yếu/Thiếu | Yếu/Thiếu | **Mạnh** *(mẫu in)* | **Mạnh** |
| **Descript** *(Âm thanh)* | **Mạnh** | **Mạnh** | Trung bình *(cắt audio)* | Yếu/Thiếu | Yếu/Thiếu | Yếu/Thiếu |
| **Trint** | **Mạnh** | **Mạnh** | Trung bình *(đa sắc)* | Yếu/Thiếu | Trung bình | Yếu/Thiếu |
| **Hypothesis** | Trung bình *(đè overlay)* | Yếu/Thiếu | **Mạnh** *(quote + sync)* | Yếu/Thiếu | Trung bình | Yếu/Thiếu |
| **Linear** *(Năng suất)* | Trung bình | Yếu/Thiếu | Yếu/Thiếu | Trung bình *(triage)* | Trung bình | Trung bình *(ưu tiên tối)* |
| **GOV.UK + Stripe** *(Dữ liệu)* | **Mạnh** *(rõ chữ)* | Yếu/Thiếu | Yếu/Thiếu | Trung bình | **Mạnh** *(`<dl>` + Print + `tnum`)* | Trung bình |
| **GitHub PR Review** | Trung bình *(diff code)* | Yếu/Thiếu | **Mạnh** *(chọn đoạn -> tạo)* | **Mạnh** | **Mạnh** | Yếu/Thiếu |
| **SEAP Hiện tại** *(`final_step_63.png`)* | **Yếu** *(nút ô từ rời)* | **Trung bình** *(chôn cột trái)* | **Yếu** *(`SPAN_DIRECT·evidence`)* | **Trung bình** *(bị form QA đè)* | **Trung bình** *(tiếng Anh + `3px` stripe)* | **Yếu** *(Slate/Indigo + card lồng)* |
| **SEAP Mục tiêu (Layout A1)** | **Mạnh** *(văn xuôi `Be Vietnam Pro` `68ch`)* | **Mạnh** *(Audio Dock giữa + ticks `BR-06`)* | **Mạnh** *(liên kết 2 chiều + trích đoạn)* | **Mạnh** *(inline HITL + `ABSTAINED` guard)* | **Mạnh** *(`/report` Việt + 10 nhãn audit + A4 Print)* | **Mạnh** *(Reading Room + Impeccable)* |

### 2.2. Danh mục 13 Lỗi Khả dụng & Hợp đồng Code Phát hiện Thực tế (`UX-01..UX-13`)

Kiểm tra trực tiếp `src/seap/adapters/http/static/*`, `routers/*`, `report_renderer.py`, `seap_schema_full.sql` và `final_step_63.png` đã phát hiện **6 lỗi P0 và 7 vấn đề P1** buộc phải giải quyết:

#### Mức P0 — Lỗi hiển thị dữ liệu sai & cản trở tác vụ chính
1. **`UX-01` · Mô tả thang điểm Rubric trắng trơn (`/reviewer`):** `reviewer.js:34` đọc `lv.description`, trong khi PostgreSQL `rubric_levels` (`seap_schema_full.sql:677`) và `seed_rubric_v1.py:172` trả về **`lv.descriptor`**. Trên màn hình thực tế chỉ hiện `EXCELLENT · 8.50–10.00 ·` rồi bỏ trống.
2. **`UX-02` · Văn bản kiểu bàn cờ Scrabble (`/reviewer`):** Mỗi từ trong `transcript.words` bị bọc trong nút `<button class="transcript-token">` có viền nền rời rạc, cắt vụn từ ghép tiếng Việt và chỉ bắt được 1 từ đơn khi click (không bôi đen được cả cụm câu nói).
3. **`UX-03` · Trình phát audio chôn góc dưới trái & vương vãi mốc giờ vô danh:** `.audio-card` nằm dưới danh sách hàng đợi `320px` làm nút tốc độ rớt dòng; `#waveformMarkers` in ra hàng loạt nút `0:15.000`, `0:20.000` thiếu trục thời gian và thiếu tiêu chí gắn kèm (`ABS` gọi `seekMs(null)` không phản hồi).
4. **`UX-04` · Chip minh chứng vô nghĩa & ẩn mất lý do AI (`ScoreProposal`):** 7 chip cùng hiện `"SPAN_DIRECT · evidence"` vì `coverage_scope` trên `SPAN_DIRECT` thường `null`; trường `ScoreProposal.rationale`, `confidence`, `proposal_revision` bị bỏ qua hoàn toàn; chuỗi `Quyết định: ACCEPT · Điểm cuối: 7.75 ·` dư dấu chấm lửng khi `dec.reason` trống.
5. **`UX-05` · Toàn bộ `/report` viết bằng tiếng Anh & bộ chọn hiện UUID:** Thanh công cụ, tiêu đề bảng, thông báo `BR-15`,provenance đều dùng tiếng Anh; `#submissionPicker` in nguyên UUID 36 ký tự do item `GET /submissions` không có `title`/`name`; `report.js:97` làm phẳng danh sách `<li>` trích dẫn thành 1 dòng chữ dính liền.
6. **`UX-06` · Biểu mẫu tạo minh chứng nhận dữ liệu rồi... vứt bỏ thầm lặng:** `reviewer.html:38,40,42` cho giảng viên chọn `rule_id`, `text_span`, `note` (và `CreateEvidenceRequest` nhận vào), **nhưng** `evidence.py:60-76` & `evidence_repo.py:103-128` không lưu 3 cột này vào bảng `evidence` (`003:80-95`) — tải lại trang là mất sạch! Ngoài ra `evidence.py:62` biến `criterion_id=None` thành `"None"` gây lỗi UUID `422`.

#### Mức P1 — Ma sát thao tác & vi phạm triết lý Impeccable
7. **`UX-07` · Cột hàng đợi quá nặng kỹ thuật & không thu gọn được:** Mọi dòng lộ UUID 36 ký tự, dùng chữ enum tiếng Anh (`READY_FOR_REVIEW`, `FINALIZED`), thiếu số tiêu chí đã chấm, cố định `320px`.
8. **`UX-08` · Mất đồng bộ âm thanh ở `Bản hiệu chỉnh` & `SEGMENT_ONLY`:** Chuyển tab `Bản hiệu chỉnh` hoặc gặp bài `SEGMENT_ONLY` rơi về văn bản tĩnh hoàn toàn, bỏ qua `transcript.corrections`, `transcript.uncertainty` và `segments` từ `v{rev}.json`.
9. **`UX-09` · Biểu mẫu 7 trường `#evidenceForm` luôn mở & dropdown quy tắc lỗi:** Chiếm nửa dưới màn hình làm khuất khu vực đọc; `evidenceRuleSelect` đọc `name`/`description` không tồn tại trên `observable_rules` (`seap_schema_full.sql:691-701`), chỉ hiện `OBS-RULE-01`.
10. **`UX-10` · Khối quyết định & Hậu kiểm QA tách rời, thiếu bảo vệ vai trò:** `#decisionForm` đặt tít dưới danh sách rubric; `#finalValueInput` đặt `step="0.1"` làm điểm hợp lệ như `8.75`/`9.25` bị trình duyệt báo lỗi; `#reloadLatestBtn` sau `409 Conflict` truyền `{clean: true}` làm xóa mất bản nháp đang gõ; `feedbackStage` và `feedbackErrorType` thiếu một nửa enum (`feedback.py:21-51`); `INSTRUCTOR` thấy sẵn option `ADJUDICATED`/`EXCLUDED` vốn luôn bị backend từ chối `403`.
11. **`UX-11` · `/student` thiếu minh bạch tiến trình & nghe lại:** `pollRun` hiển thị một câu `"Đang xử lý…"` cố định suốt 180s thay vì 5 chặng `stages` thực tế; danh sách bài nộp cắt UUID (`Bài nộp 89d8f8cf`); thiếu phát nghe lại audio vừa ghi âm trước khi đồng ý gửi; transcript ở chi tiết bài chưa click để tua audio.
12. **`UX-12` · `/login` phơi trường UUID thô & lỗi 404 thiếu giải thích:** Lộ 4 ô `Tenant ID`, `Subject`, `Email`, `User ID` cùng lúc ngay màn hình chính; chưa xử lý rõ khi `SEAP_ENABLE_DEV_AUTH=false` (`404`).
13. **`UX-13` · Phân mảnh CSS & vi phạm Impeccable:** Inline `<style>` trong `student.html`, `reviewer.html`, `report.html` đè biến màu, đè padding `<select>` làm mũi tên rớt dòng, dùng `clamp()` trên heading `/student`; thiếu `[hidden]{display:none!important}` khiến `#reprocessRunBtn` lộ khi không STALE; `border-left: 3px/4px` trên `.conflict-banner`, `.provenance`, `.notice`; lặp 3 eyebrow `INBOX` / `TRANSCRIPT & EVIDENCE` / `HUMAN IN THE LOOP`; card lồng card; `@import` Google Fonts chặn render.

---

## 3. Hướng Thẩm mỹ Được Khuyến nghị & Kỷ luật *Impeccable* (Recommended Visual Direction)

### 3.1. Tinh thần *"Academic Reading Room"* — Giấy Lưu trữ Khoáng Thạch & Xanh Rừng Sâu
Thay vì mặc định xám-tím SaaS hay kiểu kem vàng nhạt dễ trôi chữ ("beige AI-slop"), SEAP định vị mình như **Phòng Đọc & Thẩm định Hồ sơ Đại học**:
1. **Nền Desk Khoáng Thạch (`#EEEDE7`) & Tờ Đọc Sợi Bông (`#FBFAF6`):** Giữ chroma cực thấp (`0.005–0.011`, góc sắc `96–108`) nên sáng ráo, dịu mắt khi chấm 30–50 bài nói liên tiếp mà không ngả vàng đục.
2. **Thanh Neo Xanh Rừng Sâu Lì (`#253A28`):** Giữ nguyên tinh hoa cực tính từ moodboard — cột trái `264px` tối lì sang trọng giúp hàng đợi sinh viên tách bạch tuyệt đối khỏi tờ đọc transcript ở giữa, với bài đang chọn nổi bật bằng thẻ giấy `#F9F8F4`.
3. **Mực Than Rừng (`#111A13`) & Hệ Nhấn Tiết Chế (`<= 10%` diện tích):** Độ tương phản chính lên tới **17.03:1**; xanh rừng học thuật `#1C4B29` dành riêng cho hành động chính & focus; màu đất nung trầm `#9C3C21` chỉ dùng để neo trích đoạn minh chứng và dấu hiệu biên tập.

### 3.2. Danh sách Cấm Tuyệt đối theo Triết lý *Impeccable (Product Register)*
- **Cấm viền sọc cạnh (Side-stripe borders):** Bỏ toàn bộ `border-left` / `border-right` > `1px` trên `.conflict-banner`, `.provenance`, `.notice`. Thay bằng viền kín `1px`, nền nhuộm nhẹ và chấm/icon dẫn đầu.
- **Cấm Eyebrow viết hoa rập khuôn:** Xóa `INBOX`, `TRANSCRIPT & EVIDENCE`, `HUMAN IN THE LOOP` phía trên mỗi khối. Dùng tiêu đề tiếng Việt tự nhiên (**Sentence case**).
- **Cấm Card lồng Card:** Tách Audio Dock, thanh chọn chế độ, khu vực hiệu chỉnh transcript, thẻ rubric và khung xác nhận công bố bằng đường kẻ tóc `1px` hoặc chuyển sắc bề mặt (`--surface-recessed`) — không lồng khung bo tròn con trong khung mẹ.
- **Cấm Serif trong điều khiển & dữ liệu:** `Source Serif 4` chỉ đặt ở tiêu đề trang/tài liệu lớn; toàn bộ nút, label, danh sách hàng đợi, bảng điểm, badge giữ bằng `Be Vietnam Pro` / `JetBrains Mono`.
- **Cấm `clamp()` trên UI sản phẩm:** Áp dụng thang `rem` cố định với tỷ lệ `1.125–1.2`.
- **Cấm Modal là giải pháp mặc định:** Dùng **progressive disclosure** (khay gập/mở ngay tại dòng) cho Tạo minh chứng, Hiệu chỉnh transcript, Thang điểm 4 mức và Xác nhận công bố.
- **Cấm hoạt ảnh trang trí & layout thrashing:** Không animate `grid-template-columns`, `width`, `height`; chỉ transition `opacity`, `color`, `background-color`, `border-color`, `transform` trong `150–200ms` và tôn trọng `prefers-reduced-motion`.

---

## 4. Kiến trúc Thông tin (Information Architecture)

### 4.1. Sơ đồ Điều hướng & Cô lập Quyền hạn (`BR-14`)

```text
/ (HTTP 307) ──▶ /login  [Cổng xác thực vai trò phát triển]
                   │
                   ├── [STUDENT] ─────▶ /student  [Bài nộp của tôi — Tuyệt đối ẩn thuật ngữ chấm điểm]
                   │                      └──▶ /report?submission_id={sid}&version={v}  (Bài của chính SV; ← /student)
                   │
                   ├── [INSTRUCTOR] ──▶ /reviewer  [Bàn chấm Layout A1 — Chỉ bài được phân công]
                   │                      └──▶ /report?submission_id={sid}&version={v}  (← /reviewer)
                   │
                   └── [ADMIN] ───────▶ /reviewer  [Toàn bộ bài trong Tenant + quyền ADJUDICATED / EXCLUDED]
                                          ├──▶ /report?submission_id={sid}&version={v}  (← /reviewer)
                                          └──▶ (Có thể truy cập /student theo requireRole)
```

### 4.2. Ma trận Khả năng Theo Vai trò & Bất biến URL
- **Ẩn danh / Hết phiên (`401`):** Chuyển hướng về `/login?reason=expired` và dọn sạch `sessionStorage`.
- **Sai vai trò:** `requireRole()` điều hướng tức thì về đúng trang chủ vai trò (`STUDENT` ↔ `/student`; `INSTRUCTOR` ↔ `/reviewer`).
- **Xuyên Tenant (`Cross-tenant`):** Backend trả `404 RESOURCE_NOT_FOUND` (che giấu sự tồn tại tài nguyên), giao diện hiển thị thông báo không tìm thấy bài nộp một cách an toàn.
- **Chuẩn hóa nhãn tiếng Việt trên toàn hệ thống (không làm mất mã kỹ thuật khi cần tra cứu):**

| Mã Backend | Nhãn Tiếng Việt (/reviewer, /report) | Nhãn cho Sinh viên (/student — `BR-14` an toàn) |
|---|---|---|
| `READY_FOR_REVIEW` | `Chờ chấm` | `Đã xử lý · Chờ giảng viên xem xét` |
| `IN_REVIEW` | `Đang chấm` | `Đang được giảng viên xem xét` |
| `NEEDS_MANUAL_ALIGNMENT` | `Cần căn chỉnh thủ công` | `Chờ đối chiếu thủ công` |
| `FINALIZED` | `Đã công bố` | `Đã có báo cáo` |
| `PROCESSING` | `Đang xử lý` | `Đang xử lý bài nói…` |
| `FAILED` | `Xử lý lỗi` | `Chưa hoàn tất kiểm tra âm thanh` |
| `WORD_TIMING` | `Đồng bộ từng từ` (`WORD_TIMING`) | `Đồng bộ từng từ` |
| `SEGMENT_ONLY` | `Đồng bộ theo đoạn` (`SEGMENT_ONLY`) | `Đồng bộ theo đoạn` |
| `SPAN_DIRECT` | `Trích đoạn trực tiếp` | *(Ẩn hoàn toàn khỏi `/student`)* |
| `ABSENCE_OBSERVED` | `Ghi nhận thiếu sót` | *(Ẩn hoàn toàn khỏi `/student`)* |
| `ABSTAINED` | `AI chưa đủ căn cứ (ABSTAINED)` | *(Ẩn hoàn toàn khỏi `/student`)* |

---

## 5. Khung Phác thảo Bàn chấm Giảng viên — `/reviewer` (Wireframe Layout A1)

### 5.1. Trạng thái Mở rộng Chuẩn (`>= 1280px`: `264px | minmax(0, 1fr) | 416px`)

```text
┌────────────────────────────────────────────────────────────────────────────────────────────────────────────────┐
│ TOPBAR (52px, sticky, viền dưới 1px)                                                                           │
│ SEAP · Đánh giá | S01 · [Chờ chấm] · Rev 1 | [Pronunciation V0B: UNVERIFIED (Không tính điểm)]                 │
│                 | [ASR Mô phỏng]*          | instructor@seap.local · [Mở báo cáo]* · [Đăng xuất]               │
├────────────────────────────────────────────────────────────────────────────────────────────────────────────────┤
│ [!] #conflictBanner (ẩn mặc định — chỉ hiện khi HTTP 409; nền hồng nhạt + viền kín 1px):                       │
│     Dữ liệu trên máy chủ đã thay đổi (409). Bản nháp chưa lưu của bạn vẫn được giữ nguyên. [Tải bản mới]       │
├──────────────────────┬───────────────────────────────────────────────────┬─────────────────────────────────────┤
│ RAIL TRÁI (264px)    │ VÙNG GIỮA: AUDIO + TRANSCRIPT (minmax(0, 1fr))    │ CỘT PHẢI: RUBRIC PANEL (416px)      │
│ Nền Xanh Rừng #253A28│ Nền Tờ đọc Giấy Ấm #FBFAF6                        │ Nền Giấy Ấm #FBFAF6 (vạch dọc 1px)  │
│                      │                                                   │                                     │
│ Hàng đợi    [↻] [«]  │ === EMBEDDED AUDIO DOCK (sticky, nền #E6E6DD) === │ [ Đánh giá Rubric (2) ] [ Hậu kiểm ]│
│ ──────────────────── │ [▶]  00:12.400 / 00:45.000   [0.75×][1×][1.25×]   │ ─────────────────────────────────── │
│ [Tìm mã SV...      ] │ ──|====●========[E1]=============[E2]========|──  │ Tiến độ: 1/2 tiêu chí · Rev 1       │
│ [Trạng thái: Tất cả▾]│   0:00       0:15            0:30         0:45    │                                     │
│ 4 bài · 2 chờ chấm   │ Chú giải: [E] Minh chứng  [?] Điểm chưa rõ ASR   │ ═══ TIÊU CHÍ 1 (đường kẻ tóc 1px) ═ │
│ ──────────────────── │ BR-06: Marker hỗ trợ rà soát, không quyết định    │ CRIT-01 · Trọng số 50%  [PROPOSED]  │
│ ╭──────────────────╮ │ ───────────────────────────────────────────────── │ Độ trôi chảy & Phong thái Trình bày │
│ │ ● S01 · Chờ chấm │ │ Nội dung trình bày (Serif H1)   [WORD_TIMING] Rev1│ AI đề xuất: 7.75 / 10 (Tin cậy: 88%)│
│ │   Chạm vào đây   │ │ ───────────────────────────────────────────────── │ Lý do AI: Tốc độ ổn định... [Xem]   │
│ │   25/11 · 04:20  │ │ [Bản gốc] [Bản hiệu chỉnh]  [Hiệu chỉnh text]     │ ▸ Thang điểm 4 mức (0.00–10.00)     │
│ ╰──────────────────╯ │                             [+ Tạo minh chứng]    │                                     │
│                      │                                                   │ Minh chứng (2):                     │
│   ○ S02 · Đang chấm  │ [!] #staleWarning + #reprocessRunBtn (CHỈ HIỆN    │ • [Trích đoạn] 00:20.000–00:23.000  │
│     1/2 · 25/11 03:55│     KHI state.stale === true — `BR-11`):          │   "…theo tenant và dùng…"           │
│                      │     Transcript ở Rev 2, đề xuất cũ STALE.         │ • [Trích đoạn] 00:04.500–00:04.800  │
│   ✓ S03 · Đã công bố │     [↻ Chạy lại pipeline]                         │   "ừm" *(từ word overlap)*          │
│     25/11 · Hôm qua  │                                                   │                                     │
│                      │ [Khay #transcriptEditPanel — ẩn cho tới khi bấm]  │ Quyết định giảng viên (#decisionForm│
│   ! S04 · Xử lý lỗi  │                                                   │ đồng bộ ngay tiêu chí đang chọn):   │
│     24/11 · VERIFY   │ --- Văn bản liên tục (68ch, Be Vietnam Pro) ---   │  (•) Chấp nhận  ( ) Ghi đè  ( ) Từ  │
│                      │                                                   │  [ Lưu quyết định ]                 │
│                      │ Xin chào thầy cô, hôm nay em xin trình bày về     │                                     │
│                      │ kiến trúc microservices ừm thứ nhất hệ thống chia │ ═══ TIÊU CHÍ 2 (đường kẻ tóc 1px) ═ │
│                      │ ━━━━━━━━━━━ (đoạn có minh chứng)  ^^^ (chưa rõ)   │ CRIT-02 · Trọng số 50%  [ABSTAINED] │
│                      │ ứng dụng thành các dịch vụ độc lập và giao tiếp   │ Cấu trúc & Thuật ngữ Chuyên ngành   │
│                      │ qua API. Tiếp theo PostgreSQL lưu trữ dữ liệu...  │ AI chưa đủ căn cứ để đề xuất điểm   │
│                      │                                                   │ • [Vắng mặt] closing_70_to_100pct   │
│                      │ [Pop-up chọn text: "+ Gắn minh chứng (SPAN_DIR)"] │  (x) Chấp nhận [khóa vì ABSTAINED]  │
│                      │                                                   │  (•) Ghi đè  Điểm (0–10): [8.50]    │
│                      │ [Khay #evidenceForm — ẩn mặc định, mở khi chọn]   │  Lý do (*): [Đủ 3 phần rõ ràng]     │
│                      │ │ Tạo minh chứng · [SPAN_DIRECT | ABSENCE_OBS]    │  [ Lưu quyết định ]                 │
│                      │ │ Trích đoạn chọn: "kiến trúc..." 2880–4150 ms    │ ─────────────────────────────────── │
│                      │ │ Tiêu chí (*): [CRIT-01 v] | Phạm vi: [________] │ Sẵn sàng công bố:                   │
│                      │ │                        [Huỷ] [Lưu minh chứng]   │ [✓] Không còn dữ liệu STALE         │
│                      │                                                   │ [✓] 2/2 tiêu chí đã chốt            │
│                      │                                                   │ [ Công bố kết quả ]   [Mở lại]*     │
└──────────────────────┴───────────────────────────────────────────────────┴─────────────────────────────────────┘
```

### 5.2. Trạng thái Thu gọn Rail Trái (`56px`: `[data-rail-collapsed="true"]` → `56px | minmax(0, 1fr) | 416px`)
- Nút `[«]` ở đầu rail (hoặc phím `[` / `Ctrl+B`) thu gọn rail từ `264px` xuống **`56px`** ngay lập tức *(không animate `grid-template-columns`)*.
- Khi thu gọn: ẩn ô tìm kiếm, bộ lọc và văn bản dài bằng thuộc tính `hidden`; giữ nút mở rộng `[»]` (`44×44px`), bộ đếm tổng số bài (`tabular-nums`), và dãy nút tắt viết tắt mã sinh viên (`S01`, `S02`...) kèm chấm trạng thái + tooltip chi tiết; mở rộng vùng đọc trung tâm thêm `+208px` (vẫn giữ bề rộng dòng prose ở `68ch–72ch` căn giữa cân đối trên tờ giấy đọc).
- Ghi nhớ trạng thái thu gọn vào `localStorage` qua key `seap_reviewer_rail_collapsed` (bọc `try/catch`).

---

## 6. Định hướng Giao diện Sinh viên (`/student`)

1. **Cô lập tuyệt đối thuật ngữ giảng viên (`BR-14`):** Bảo đảm zero chuỗi nhạy cảm (`Rubric`, `Score Proposal`, `Human Verbatim`, `SPEAKER_ERROR`, `ASR_ERROR`, `OVERRIDE`, `Bảng Điểm`, `SHA-256`) trong toàn bộ `student.html` (kể cả chú thích HTML), kiểm chứng tự động qua `StudentUiContractTests`.
2. **Thiết kế 2 cột bất đối xứng nhẹ nhàng (`minmax(0, 1.15fr) minmax(300px, 0.85fr)`):**
   - **Cột trái — Tải/Ghi âm & Xác nhận đồng ý (`BR-01`):** Vùng kéo-thả/chọn tệp kết hợp ghi âm trực tiếp có bộ đếm thời gian `mm:ss` và **trình nghe thử audio tại chỗ** trước khi gửi; giải thích bằng tiếng Việt sáng rõ việc lưu riêng tệp gốc bất biến và bản chuẩn hóa `16kHz Mono PCM WAV`; hộp kiểm `#consentCheckbox` **tuyệt đối không tích sẵn**, đặt cạnh nút `Không đồng ý` giữ file an toàn tại máy.
   - **Tiến trình 5 chặng trung thực:** Thay câu `"Đang xử lý…"` chung chung bằng thanh trạng thái đọc trực tiếp từ `GET /runs/{run_id}` (`Kiểm tra âm thanh` → `Chuẩn hóa` → `Nhận dạng giọng nói` → `Phân tích diễn đạt` → `Hoàn tất chuẩn bị`).
   - **Cột phải — Lịch sử bài nộp:** Hiển thị ngày giờ nộp (`dd/MM HH:mm`) và trạng thái tiếng Việt dễ hiểu (loại bỏ cắt UUID `Bài nộp 89d8f8cf` và không giả lập số thứ tự `#1` vì API không trả `total`), gán `aria-current="true"` theo `data-submission-id`.
   - **Khung chi tiết `#submissionDetail` bên dưới:** Tích hợp `Audio Dock` gọn (click từng từ/đoạn để nghe lại khi có `WORD_TIMING`/`SEGMENT_ONLY`), đặt song song `Nội dung nhận dạng ban đầu` và `Nội dung đã chỉnh sửa` ở độ dài dòng `68ch`, và dãy liên kết tới các phiên bản báo cáo đã công bố.

---

## 7. Định hướng Giao diện Báo cáo Bất biến (`/report`)

### 7.1. Nguyên tắc "Đóng băng Snapshot Nguồn — Việt hóa Bề mặt Hiển thị"
- **Bảo toàn 100% tính toàn vẹn bất biến & mã băm `SHA-256`:** Trong Phase 1–4, **`report_renderer.py` được giữ nguyên đóng băng**. Nhờ vậy, mọi snapshot cũ và mới (`v1`, `v2`) giữ nguyên byte gốc, `X-Report-SHA256` luôn khớp tuyệt đối `content_sha256`, `activeSnapshot` tải xuống qua `#downloadHtmlBtn` là nguyên bản xác thực, và kiểm định tích hợp `"BR-15" in html1.text` luôn PASS.
- **Việt hóa 100% giao diện `/report` qua `report.html` (`<html lang="vi">`) + `report.js` (`report_parser.js`):** Trích xuất cấu trúc read-only qua `DOMParser` (dùng `textContent`, khắc phục luôn lỗi `report.js:97` làm bẹp danh sách `<li>` trích dẫn thành 1 dòng chữ và tách phần `"Reviewer:"` thành `"Nhận xét giảng viên:"`).
- **Bảo toàn nguyên trạng 10 nhãn kiểm toán được bảo vệ:**
  - Trên toolbar & tiêu đề phiên bản: `IS_LATEST`, `ARCHIVED (Not Latest)`, `Hash verified`
  - Trong bảng Provenance `<dl>`: `content_sha256`, `run_id`, `rubric_revision_id`, `input_revision`, `storage_ref`, `published_by`, `published_at`

### 7.2. Trình bày Dạng "Biên bản Hồ sơ Khổ A4" (Archival Dossier)
- **Toolbar thao tác (`.no-print`):** Nút `← Quay lại không gian làm việc` (tự động về `/student` hoặc `/reviewer` theo role), bộ chọn bài nộp hiện `"S01 · dd/MM/yyyy"` (thay vì UUID), bộ chuyển phiên bản `Phiên bản v1`, `Phiên bản v2`, hai huy hiệu bảo vệ `IS_LATEST` / `ARCHIVED (Not Latest)` và `Hash verified` (bổ sung đối chiếu `crypto.subtle.digest("SHA-256", ...)` nếu có HTTPS/localhost), nút `Tải HTML gốc` và `In / Xuất PDF (A4)`.
- **Cảnh báo phiên bản lưu trữ:** Khi xem bản cũ (`!row.is_latest`), hiện thông báo đầu trang kèm nút nhảy nhanh `Chuyển tới phiên bản mới nhất (v2)`.
- **Tờ `.sheet` (820–960px giữa màn hình):** Tiêu đề Serif `Báo cáo Đánh giá Thuyết trình`, bảng metadata 2 cột kiểu GOV.UK Summary List, hộp thông báo `BR-15` viền kín `1px` (thay side-stripe `3px`), bảng `Đánh giá theo tiêu chí` (`tabular-nums` cho cột Điểm cuối & Đề xuất AI, giữ nguyên danh sách trích dẫn `<ul><li>`), khối transcript `68ch` đọc sạch, và bảng `<dl>` `Nguồn gốc bản chụp bất biến (Provenance)` với nút `Sao chép SHA-256`.

---

## 8. Đặc tả Hệ thống Design Token (`Academic Reading Room`)

### 8.1. Hệ màu OKLCH & Hex (Đã kiểm chứng 100% nằm trong dải sRGB)

| Vai trò | Biến CSS | OKLCH | Hex | Công dụng chuẩn xác |
|---|---|---|---|---|
| Desk Canvas | `--surface-canvas` | `oklch(0.946 0.009 100)` | `#EEEDE7` | Nền giấy khoáng thạch chung toàn ứng dụng |
| Reading Sheet | `--surface-sheet` | `oklch(0.985 0.005 96)` | `#FBFAF6` | Tờ Transcript, cột Rubric, tờ Báo cáo A4, hộp Login |
| Elevated Control | `--surface-elevated` | `oklch(0.996 0.002 96)` | `#FEFEFC` | Ô nhập liệu, `<select>`, tab đang chọn |
| Recessed Inset | `--surface-recessed` | `oklch(0.922 0.011 104)` | `#E6E6DD` | Audio Dock, `<th>` bảng, tab chờ, vùng kéo thả |
| Neutral Hover | `--surface-hover` | `oklch(0.900 0.013 112)` | `#DEDFD5` | Hover nút phụ / hàng bảng |
| Matte Forest Rail | `--surface-rail` | `oklch(0.325 0.042 148)` | `#253A28` | Nền cột trái Hàng đợi `/reviewer` |
| Rail Hover / Well / Active | `--surface-rail-hover` / `-well` / `-active` | `oklch(0.375 0.045 148)` / `oklch(0.270 0.036 148)` / `oklch(0.980 0.006 98)` | `#304833` / `#1A2B1C` / `#F9F8F4` | Tương tác & thẻ bài đang chọn trong rail |
| Hairline & Control Borders | `--border-hairline` / `--border-control` / `--border-control-hover` | `oklch(0.868 0.011 108)` / `oklch(0.590 0.016 128)` / `oklch(0.490 0.020 138)` | `#D4D4CC` / `#7A7F75` / `#5B6358` | Vạch ngăn `1px` & viền điều khiển đạt `>= 3:1` |
| Rail Borders | `--border-rail` / `--border-rail-control` | `oklch(0.415 0.038 148)` / `oklch(0.660 0.032 145)` | `#3E5240` / `#879886` | Vạch ngăn & viền ô tìm kiếm trong rail |
| Mực sáng (Light Inks) | `--ink-primary` / `-secondary` / `-muted` / `-placeholder` | `oklch(0.205 0.018 150)` / `0.360` / `0.460` / `0.500` | `#111A13` / `#374038` / `#535B53` / `#5E665E` | Tất cả chữ & placeholder đạt `>= 4.5:1` |
| Mực rail (Rail Inks) | `--ink-rail-primary` / `-muted` / `-placeholder` | `oklch(0.968 0.007 100)` / `0.845` / `0.805` | `#F5F5EF` / `#CACEC2` / `#BDC1B4` | Chữ trên nền xanh rừng sâu (`7.65–13.65:1`) |
| Forest Primary Accent | `--accent-forest` / `-hover` / `-active` / `-subtle` | `oklch(0.370 0.078 150)` / `0.310` / `0.265` / `0.938` | `#1C4B29` / `#0E3A1C` / `#072E13` / `#E0EFE2` | 1 CTA chính, tiêu chí chọn, focus ring (`#FDFCFA` on `#1C4B29`: **9.81:1**) |
| Editorial Terracotta | `--accent-editorial` / `-wash` | `oklch(0.485 0.135 36)` / `oklch(0.946 0.024 38)` | `#9C3C21` / `#FDE8E2` | Gạch chân trích đoạn minh chứng & marker timeline |
| Danger & Focus Rings | `--danger-solid` / `--focus-ring` / `--focus-ring-rail` | `oklch(0.445 0.158 20)` / `0.370` / `oklch(0.920 0.045 145)` | `#981C2D` / `#1C4B29` / `#D3EDD3` | Hành động từ chối & vòng focus 2px |

**Token Trạng thái Ngữ nghĩa & Transcript (Xuất literal `color: #HEX;` trong CSS để tương thích hợp đồng test):**

| Vai trò | Selector CSS | Nền (`Hex`) | Viền `1px` (`Hex`) | Chữ (`Hex`) | Tương phản |
|---|---|---|---|---|---|
| Verified / Latest | `.b-verified` | `#DAEFE0` | `#80B291` | `#0D3E24` | **10.05:1 (AAA)** |
| Accepted | `.b-accepted` | `#E2F2E0` | `#93B68F` | `#21441D` | **9.43:1 (AAA)** |
| Proposed / In Review | `.b-proposed` | `#D9EEF7` | `#80B3C9` | `#064256` | **9.12:1 (AAA)** |
| Overridden / Warning | `.b-overridden`, `.amber-warning` | `#FCEACE` | `#D3A766` | `#633C11` | **8.15:1 (AAA)** |
| Stale / Rejected / Failed / 409 | `.b-stale`, `.b-rejected`, `.conflict-banner` | `#FEE3E4` | `#DD9195` | `#811628` | **8.33:1 (AAA)** |
| Abstained / Archived / Uncertain | `.b-uncertain`, `.b-abstained` | `#E3E6DF` | `#A4A89D` | `#3A4139` | **8.35:1 (AAA)** |
| Playhead Highlight | `.transcript-token.active-token` | `#FAE6AC` | đáy `2px #936619` | `#111A13` | **14.38:1 (AAA)** |
| Evidence Underline | `.transcript-token.has-evidence` | `#FDE8E2` (khi chọn) | gạch chân `2px #9C3C21` | `#111A13` | **15.09:1 (AAA)** |
| `DEMO / SIMULATED ASR` & V0B | `#asrModeBadge`, `#pronSimulationBadge` | `#FDE9CA` | `#CD9756` | `#5F3712` | **8.66:1 (AAA)** |

### 8.2. Hệ Kiểu chữ Cố định `rem` (Tối ưu Tiếng Việt & Tải không chặn CSS)
Gỡ `@import` trong `seap_ui.css`; nạp qua `<link rel="preconnect">` + `<link rel="stylesheet" ... &display=swap&subset=vietnamese,latin>` trong `<head>` của cả 4 trang HTML để không bao giờ treo khi mạng phòng lab mất kết nối:
- **Serif (`--font-serif`):** `'Source Serif 4', 'Noto Serif', Georgia, serif` — **CHỈ dùng** cho `h1.login-title`, `/student` `h1.page-title`, `/reviewer` `h1.document-title` (`Nội dung trình bày`), và `/report` `.report-sheet h1, h2`.
- **Sans (`--font-sans`):** `'Be Vietnam Pro', system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif` — UI chrome, nhãn form, nút, tiêu đề rail/panel (`Hàng đợi`, `Đánh giá rubric`), và toàn bộ văn bản transcript (`68ch`, `line-height: 1.70`).
- **Mono (`--font-mono`):** `'JetBrains Mono', ui-monospace, Consolas, monospace` + `font-variant-numeric: tabular-nums` — mọi điểm số, timestamp, revision, ID, và SHA-256.
- **Thang `rem` cố định (zero `clamp()`):** `--text-xs: 0.75rem (12px)` · `--text-sm: 0.875rem (14px)` · `--text-base: 1rem (16px)` *(ngăn tự zoom input trên iOS/Android)* · `--text-prose: 1.0625rem (17px)` · `--text-lg: 1.125rem (18px)` · `--text-xl: 1.375rem (22px, Serif)` · `--text-2xl: 1.625rem (26px, Serif)`. Áp dụng `text-wrap: balance` cho `h1–h3` và `text-wrap: pretty` cho đoạn văn.

### 8.3. Lưới Khoảng cách (`4px/8px`), Độ nổi & Z-Index
- **Khoảng cách:** `--space-1` (`4px`) → `--space-2` (`8px`) → `--space-3` (`12px` — mật độ dày cho queue/rubric/bảng) → `--space-4` (`16px`) → `--space-5` (`20px`) → `--space-6` (`24px` — thoáng cho vùng đọc) → `--space-8` (`32px`) → `--space-12` (`48px`).
- **Phân tầng bề mặt không lồng card:** Tách khối bằng `1px solid var(--border-hairline)` và chuyển bề mặt (`--surface-canvas` → `--surface-sheet` → `--surface-recessed`); bỏ `box-shadow` nặng trên các panel nối liền của Layout A1 (chỉ giữ `--shadow-sheet: 0 1px 3px rgba(17, 26, 19, 0.06)` cho tờ rời `/login` và `/report`).
- **Z-index ngữ nghĩa:** `--z-base: 0` → `--z-raised: 10` → `--z-sticky: 20` → `--z-drawer: 30` → `--z-popover: 40` → `--z-toast: 50` → `--z-tooltip: 60`.
- **1 file CSS duy nhất (`seap_ui.css`):** Xóa hết `<style>` nội tuyến trong `student.html`, `reviewer.html`, `report.html`, và bổ sung `[hidden] { display: none !important; }` ngay đầu lớp Reset *(giữ nguyên CSS nội tuyến độc lập trong `report_renderer.py` cho file HTML tải về)*.

---

## 9. Đặc tả Tương tác & Trạng thái (Interaction Specifications)

### 9.1. Luồng Nghiệp vụ Trọng tâm (`/reviewer`)
1. **Queue thông minh:** Hiển thị `student_id`, nhãn trạng thái tiếng Việt, ngày giờ; khi người dùng mở 1 bài (hoặc khi backend bổ sung view tóm tắt), hiển thị `decided/total tiêu chí` và huy hiệu chú ý `STALE` / `ABSTAINED`. Không hiện UUID 36 ký tự ở hàng danh sách.
2. **Embedded Audio Dock (`preload="none"` Seek Queue & Honest Fallback):**
   - Khắc phục race-condition khi bấm từ trước lúc audio nạp metadata: lưu `pendingSeekMs`; nếu `audio.readyState < 1`, gọi `audio.load()` rồi nhảy `currentTime` trong sự kiện `loadedmetadata`.
   - Khi `Number.isFinite(audio.duration) && audio.duration > 0`: vẽ vạch thời gian theo tỷ lệ phần trăm cho `workspace.evidences` (`SPAN_DIRECT`) và điểm `transcript.uncertainty`/`corrections`. Nếu thời lượng chưa tải (`Infinity`/`NaN`): hiển thị `"Thời lượng chưa xác định"` và danh sách chip mốc giờ phẳng (không bịa trục %).
   - Minh chứng `ABSENCE_OBSERVED` (`audio_start_ms === null`) tuyệt đối không đặt lên trục mili-giây; hiển thị thành huy hiệu phạm vi riêng (`"Quan sát vắng mặt (N)"`). Giữ nguyên thông báo `BR-06`.
   - Phản hồi thoái biến trung thực theo `BR-04`: `WORD_TIMING` (tô từng từ), `SEGMENT_ONLY` (highlight cả đoạn, cấm nội suy từ), `NEEDS_MANUAL_ALIGNMENT` (tắt click-to-seek, cho nhập `ms` thủ công).
3. **Chọn đoạn văn bản liên tục & Gắn minh chứng hai chiều:**
   - Văn bản hiển thị bằng `display: inline` (`max-width: 68ch`); hỗ trợ kéo bôi đen chuột (`window.getSelection()` + `range.intersectsNode`) và `Shift+Click` mở rộng dải từ (chặn sự kiện click đơn ghi đè khi selection chưa thu gọn).
   - Khi chọn dải hợp lệ (`endMs > startMs`): hiện thanh công cụ nhỏ tại chỗ `"+ Gắn minh chứng (SPAN_DIRECT)"` mở `#evidenceForm` (vốn ẩn mặc định) đã điền sẵn `[start_ms, end_ms]` và trích đoạn xem trước từ các từ giao nhau.
   - Bắt buộc chọn `#evidenceCriterionSelect` khác rỗng (`evidence.py:62` guard); khi chọn `ABSENCE_OBSERVED`, khóa & xóa `start_ms`/`end_ms`/`text_span`, yêu cầu nhập `coverage_scope`. Vì `evidence.py:60-76` chưa lưu `rule_id` và `note`, **hai trường này được lược bỏ/tạm khóa có chú thích rõ trong Phase 1–4** (`UX-06`) để không đánh lừa giảng viên.
   - Click hoặc rê chuột qua minh chứng ở cột phải ↔ làm sáng nhóm từ có `[start_ms, end_ms]` giao nhau trong transcript + cuộn mượt + tua audio đến `audio_start_ms` (và ngược lại).
4. **Hiệu chỉnh Transcript (`BR-11`) & Kiểm soát `ABSTAINED` / `409 Conflict` / `QA`:**
   - Mở `#transcriptEditPanel` inline kèm cảnh báo `BR-11` (viền kín `1px`, không side-stripe); vô hiệu hóa nút lưu nếu nội dung trống hoặc không đổi. Khi `state.stale === true`, hiện `#staleWarning` và `#reprocessRunBtn` (mặc định hoàn toàn `hidden` nhờ `[hidden]{display:none!important}`).
   - Bấm `#reprocessRunBtn` chạy polling 5 chặng từ `GET /runs/{run_id}` tới khi kết thúc hoặc `DEAD_LETTERED`.
   - Đánh giá Rubric: giữ `#decisionForm` đồng bộ hai chiều với nút hành động ngay tại tiêu chí đang chọn và `state.draftsByProposal[proposalId]`; đặt `step="0.01"` trên `#finalValueInput` và khóa nút `Chấp nhận` khi `ABSTAINED` (`BR-08`) hoặc `STALE` hoặc bài đã `FINALIZED`/`PROCESSING`/`FAILED`.
   - Hậu kiểm QA dời vào tab phụ `Hậu kiểm QA` bên cột phải: sửa list dropdown hiện ngữ cảnh tiêu chí + điểm AI/GV, nạp đủ **10** giá trị `FeedbackStage` & `FeedbackErrorType` (`feedback.py`), và **khóa `ADJUDICATED` / `EXCLUDED` đối với `INSTRUCTOR`** (`ADMIN` mới được phép).
   - Khi dính `409 Conflict`: hiện `#conflictBanner`, bấm `#reloadLatestBtn` tải lại workspace **nhưng giữ nguyên** bản nháp trong `state.draftsByProposal` để đối chiếu.
   - Xác nhận công bố `#finalizeConfirmPanel` mở inline (không modal), chuẩn hóa trọng số `w <= 1 ? w : w / 100` khi tính thử điểm xem trước và nhấn mạnh thao tác sinh bản chụp bất biến `SHA-256`.

### 9.2. Phím tắt Giảng viên (`/reviewer`, chỉ chạy khi focus ngoài `input/textarea/select`)
- `Space` / `K`: Phát / Tạm dừng Audio Dock.
- `J` / `L` hoặc `Alt + ArrowLeft` / `Alt + ArrowRight`: Tua `-5s` / `+5s`.
- `[` hoặc `Ctrl + B`: Thu gọn / Mở rộng Rail hàng đợi trái (`264px ↔ 56px`).
- `Shift + Click` trên từ transcript: Mở rộng vùng chọn minh chứng nhiều từ.
- `E`: Mở nhanh `#evidenceForm` theo đoạn đang chọn.
- `R`: Chuyển qua lại `Bản gốc` ↔ `Bản hiệu chỉnh`.
- `ArrowUp` / `ArrowDown` trong `#queueList`: Chuyển bài nộp (có giữ cảnh báo nếu đang có bản nháp chưa lưu).
- `Escape`: Đóng khay mở hiện tại (`#evidenceForm`, `#transcriptEditPanel`, `#finalizeConfirmPanel`) và trả focus về nút kích hoạt.

### 9.3. Độ phủ Trạng thái Đầy đủ (7 Trạng thái Component + 11 Trạng thái Nghiệp vụ)
- Mọi nút/input/hàng danh sách/khối rubric/audio dock triển khai đủ **7 trạng thái**: `Default`, `Hover`, `Focus (:focus-visible)`, `Active/Selected`, `Disabled` *(luôn kèm chú thích lý do bị khóa ngay cạnh)*, `Loading / Skeleton` *(khối xương tĩnh `1.4s` tôn trọng reduced-motion)*, và `Error` *(gắn `role="alert"` / `[aria-invalid="true"]`)*.
- Bao phủ **11 tình huống SEAP**: `Loading/Skeleton`, `Empty có hướng dẫn + nút [Xóa bộ lọc]`, `Network/401/403/404/422/503`, `Success (aria-live="polite")`, `Disabled có giải thích`, `BR-11 STALE`, `BR-08 ABSTAINED`, `409 Conflict giữ nháp`, `DEMO / SIMULATED ASR & BR-15`, `BR-04 Timing Degradation`, và `Report Version IS_LATEST / ARCHIVED + SHA-256 Verify`.
- **Chuyển động:** Chỉ transition `opacity`, `background-color`, `border-color`, `color`, `transform` (`150–200ms cubic-bezier(0.22, 1, 0.36, 1)`); **tuyệt đối cấm animate `grid-template-columns` hay `width`/`height`**.

---

## 10. Hành vi Đáp ứng & In ấn (Responsive & Print Behavior)

| Breakpoint | Lưới CSS `/reviewer` | Cấu trúc & Tương tác tương ứng |
|---|---|---|
| **Desktop chuẩn (`>= 1280px`)** | `264px minmax(0, 1fr) 416px` (`[data-rail-collapsed="true"]` → `56px minmax(0, 1fr) 416px`) | 3 vùng tách bằng `1px solid var(--border-hairline)`, chiều cao `calc(100dvh - 52px)`, cuộn độc lập từng vùng; không tràn ngang. |
| **Laptop gọn (`1025px–1279px`)** | `56px minmax(0, 1fr) 368px` (rail mặc định thu `56px`) | Bảo đảm vùng đọc Transcript giữ tối thiểu `>= 600px` (`~65ch`); bấm mở rail sẽ trượt drawer `264px` ở lớp `--z-drawer: 30`. |
| **Tablet rộng (`900px–1024px`, giữ `@media (max-width: 1024px)`)** | `minmax(0, 1fr) 360px` | Duy trì đúng rule `@media (max-width: 1024px)` cho contract test; rail hàng đợi chuyển thành drawer trượt + scrim từ nút trên topbar. |
| **Tablet hẹp (`768px–899px`)** | `1fr` (xếp chồng 1 cột) | Gỡ khóa chiều cao `100dvh`; vùng Transcript + Audio Dock sticky đặt phía trên khối Rubric để tránh cột đọc hẹp `< 50ch`. |
| **Mobile (`< 768px`) & Zoom `200%` (`1280px -> 640px CSS`)** | `1fr` (xếp chồng 1 cột) | Rail mở drawer `min(86vw, 300px)`; toàn bộ nút/tab/hàng tối thiểu `44×44px` (`min-height: 44px`); `.field-pair` gộp 1 cột; `/student` & `/report` xếp dọc không tràn ngang. |
| **In ấn A4 (`@media print`)** | `display: block; size: A4 portrait; margin: 14mm 16mm` | Nền `#FFFFFF`, chữ `#000000`, ẩn toàn bộ `.topbar`, `.queue-rail`, `.audio-dock`, `.no-print`, button; `.badge` dùng viền `1px solid #333` rõ nét kể cả khi máy in tắt in nền; giữ `thead` lặp lại đầu trang và `break-inside: avoid` trên từng dòng rubric/provenance. |

---

## 11. Yêu cầu Khả năng Tiếp cận (Accessibility Requirements — WCAG 2.2 AA/AAA)

- **Độ tương phản đã chứng minh bằng Python:** Toàn bộ `53/53` cặp màu đạt chuẩn: chữ chính trên tờ đọc **17.03:1 (AAA)**, chữ trên rail xanh rừng **11.19:1 (AAA)**, toàn bộ nhãn trạng thái **8.15–10.05:1 (AAA)**, chữ gợi ý `--ink-placeholder` sửa từ `2.56:1` lên **5.88:1 / 4.73:1 (AA+)**, và viền/focus ring **3.27–9.81:1 (WCAG 1.4.11 PASS)**.
- **Mã hóa 3 kênh chống mù màu (WCAG 1.4.1):** Mọi trạng thái luôn kết hợp **(1) màu nền + viền `1px`**, **(2) ký hiệu hình học dẫn đầu (`✓`, `●`, `✎`, `!`, `⏸`, `△`)**, và **(3) nhãn văn bản**. Vạch playhead có đường gạch dưới `2px`; đoạn minh chứng dùng gạch chân cố định `2px` chứ không chỉ tô màu nền.
- **Vòng lặp bàn phím & Landmark ARIA:** Liên kết `Bỏ qua tới nội dung chính` (`.skip-link`); đúng vai trò `<header>`, `<aside>`, `<main>`, `<section aria-labelledby>`; `:focus-visible` khác màu theo bề mặt sáng (`#1C4B29`) vs rail tối (`#D3EDD3`, `outline-offset: -2px` chống cắt bởi thanh cuộn); thông báo tiến độ đặt `aria-live="polite"` *(không gắn lên đồng hồ phát audio để tránh làm nhiễu screen reader)*; lỗi & xung đột `409` dùng `role="alert"`; `[hidden]{display:none!important}` bảo đảm phần tử ẩn biến mất đồng bộ khỏi cả DOM thị giác lẫn cây truy cập; hỗ trợ `@media (forced-colors: active)` và `@media (prefers-reduced-motion: reduce)`.

---

## 12. Kế hoạch Triển khai Kỹ thuật (Technical Implementation Plan — Chờ Phê duyệt)

### 12.1. Lộ trình Từng pha & Bản đồ Thay đổi Tệp (`0` đụng chạm `demo_app/`, `migrations/`, `groq_adapter.py`)

| Pha | Phạm vi Tệp | Nội dung Thực thi Chi tiết | Cổng Kiểm định |
|---|---|---|---|
| **Pha 1: Token, CSS & Formatters** | `static/favicon.svg` *(mới)*, `static/seap_ui.css`, `static/api_client.js`, `static/lib/formatters.js` *(mới)* | Xóa `@import` chặn render; định nghĩa hệ token *Academic Reading Room* (`OKLCH` + `Hex`) với literal `color: #HEX` trong từng rule `.b-*` (thêm `.b-rejected`); thêm `[hidden]{display:none!important}`; thay side-stripe bằng viền kín `1px`; dựng lưới Layout A1 `264px minmax(0, 1fr) 416px`, `[data-rail-collapsed="true"]` (`56px`), `1025–1279px` (`368px`), `@media (max-width: 1024px)`, `@media print` A4 và `prefers-reduced-motion`; tách `formatters.js` + bổ sung `"rejected"` vào `badgeClassFor`. | `StaticSecurityContractTests`, `UiRouteContractTests`. |
| **Pha 2: Component ES Modules (Zero-XSS)** | `static/components/audio_dock.js`, `static/components/transcript_viewer.js`, `static/components/report_parser.js` *(mới)* | Đóng gói Audio Dock (hàng đợi `pendingSeekMs` cho `preload="none"`, scrubber marker theo `audio.duration` hoặc fallback chữ khi `Infinity`/`NaN`, `beforeunload` cleanup); Transcript Viewer văn xuôi (`window.getSelection` + `Shift+Click`, chặn click đơn khi kéo chọn, `SEGMENT_ONLY` / `NEEDS_MANUAL_ALIGNMENT`, highlight 2 chiều theo giao khoảng `ms`); Report Parser `DOMParser` tiếng Việt bảo toàn `<li>` & 10 nhãn audit. | `StaticSecurityContractTests` *(tự động quét đệ quy toàn bộ `static/**/*.js`)*. |
| **Pha 3: `/login` & `/student`** | `static/login.html`, `static/login.js`, `static/student.html`, `static/student.js` | Nạp Google Fonts `<link>` + `/static/favicon.svg`; xóa sạch `<style>` ở `student.html` & `style=` ở `login.html`; bỏ `clamp()` ở `/student`; gọn các ô UUID vào `<details>` ở `/login` nhưng giữ nguyên 10 ID DOM; gắn Audio Dock & 5-stage progress vào `student.js`; bảo toàn `#consentCheckbox` chưa tích & từ vựng sạch `BR-14`. | `StudentUiContractTests`, `StaticSecurityContractTests`. |
| **Pha 4: `/reviewer` (Layout A1) & `/report` (Việt hóa)** | `static/reviewer.html`, `static/reviewer.js`, `static/report.html`, `static/report.js` | Xóa `<style>` và `<p class="eyebrow">`; dời Audio Dock ra vùng giữa; bật rail thu gọn `264px`/`56px` qua `[data-rail-collapsed="true"]` + `localStorage` (`seap_reviewer_rail_collapsed`); ẩn `#evidenceForm` / `#transcriptEditPanel` / `#reprocessRunBtn` theo ngữ cảnh; sửa `lv.descriptor`, `observable_rules`, `step="0.01"`, `feedback_events` & 10 enum `FeedbackStage`/`ErrorType` + khóa `ADMIN` cho `ADJUDICATED`/`EXCLUDED`; sửa `#reloadLatestBtn` giữ nháp `state.draftsByProposal` khi `409`; Việt hóa `/report` (giữ `report_renderer.py` đóng băng & 10 nhãn audit nguyên vẹn + kiểm tra SHA-256 payload). | `ReviewerAndReportContractTests`, `StaticSecurityContractTests`. |
| **Pha 5: Metadata Phụ trợ, Cập nhật Test Contract & Regression** | `tests/unit/test_frontend_ui_contracts.py`; *(tùy chọn nếu duyệt mở rộng nhẹ backend)* `app.py` (`/favicon.ico`), `submissions.py` (`asr_mode`), `evidence.py` (`"None"` & `duration_ms`) | Cập nhật đồng bộ các hằng số hex mới (`#EEEDE7`, `#FBFAF6`, `#E6E6DD`, `#111A13`, `#D4D4CC`, `#1C4B29`, `#253A28`, màu badge `.b-*`) và regex `264px minmax(0, 1fr) 416px` trong `DesignSystemContractTests` *(giữ nguyên toàn bộ test bảo mật, test route và test `BR-06/11/14/15`)*. Chạy đầy đủ unit + PG16 integration + live browser E2E trên các viewport `1440×900`, `1280×800`, `1024×768`, `390×844` (và kiểm tra khi chặn `fonts.googleapis.com`). | Toàn bộ 27 module regression + Live browser matrix (0 console errors, 0 failed HTTP bao gồm `/favicon.ico`). |

### 12.2. Bảo toàn Hợp đồng DOM & Kiểm thử Chính thức
- **96 ID DOM hiện có trên 4 trang đều được giữ nguyên tên** (`#consentCheckbox`, `#pronSimulationBadge`, `#staleWarning`, `#conflictBanner`, `#finalizeBtn`, `#reviewerAudio`, `#reprocessRunBtn`, `#latestStatusBadge`, `#hashVerifiedBadge`, `#evidenceForm`, `#decisionForm`, `#feedbackForm`, v.v.) để toàn bộ luồng JS, test tích hợp và kịch bản kiểm thử trình duyệt chạy thông suốt.
- **Lưu ý bắt buộc về `tests/unit/test_frontend_ui_contracts.py` (dòng 63–105):** Bản Wave 3 hiện tại kiểm tra cứng 6 mã hex cũ (`#F8FAFC`, `#FFFFFF`, `#F1F5F9`, `#0F172A`, `#E2E8F0`, `#4F46E5`) và chuỗi `320px minmax(0, 1fr) 420px`. Do đó khi chuyển sang *Academic Reading Room* & Layout A1 ở Pha 5, cần **cập nhật đồng bộ (lockstep update)** đúng hai bộ literal này và đặt mã hex chữ trực tiếp bên trong từng selector `.b-*` độc lập, tuyệt đối không nới lỏng bất kỳ test bảo mật hay nghiệp vụ nào.

---

## 13. Rủi ro Tồn đọng & Biên bản Phản biện Độc lập (`Outstanding Risks & Critic Review`)

### 13.1. 6 Rủi ro Kỹ thuật Cần Quản trị Rõ Ràng
1. **Thiếu cờ `asr_mode` / `dev-fixture` từ Backend (Ảnh hưởng huy hiệu `DEMO / SIMULATED ASR`):** `GET /api/v1/submissions/{id}/workspace` (`submissions.py:136-143`) và file transcript JSON (`pipeline_executor.py:308-317`) hiện **không trả ra** thông tin đang chạy `DevFixtureASRProvider` hay `GroqAdapter` thật. **Quyết định thiết kế an toàn:** Giao diện đặt `#asrModeBadge` ở trạng thái `hidden` mặc định và **tuyệt đối không dùng mẹo đoán chuỗi transcript để giả lập huy hiệu**; nếu muốn tự động hiện nhãn `ASR Mô phỏng · Demo Fixture`, cần phê duyệt bổ sung 1 trường tùy chọn không phá contract (`asr_mode`) ở Pha 5.
2. **Lỗi `duration_ms = 1000` cho tệp âm thanh ngoài WAV (`submissions.py:216-221`):** Với `.mp3`, `.m4a`, `.ogg`, `.webm`, backend đang gán cứng `duration_ms = 1000` trong `audio_assets`, có thể khiến `POST /evidence` trả `422` nếu reviewer tạo minh chứng dài quá 1 giây (`evidence.py:67-68`). Frontend khắc phục một phần bằng ưu tiên đọc `<audio>.duration` thực để vẽ timeline và cảnh báo trước người dùng, nhưng sửa triệt để cần xử lý ở backend sau này.
3. **Trường `rule_id`, `text_span`, `note` của Evidence và `word_id` của Transcript chưa lưu DB (`UX-06`):** Do `evidence.py:60-76` loại bỏ 3 trường này và `words` không có `word_id`, Phase 1–4 chỉ neo và highlight minh chứng bằng giao khoảng `[audio_start_ms, audio_end_ms]` trên `WORD_TIMING`, đồng thời tạm ẩn/hoãn nhập `rule_id`/`note` (hoặc cần xác nhận mở rộng nhẹ backend nếu giảng viên bắt buộc ghi chú chi tiết ngay).
4. **Dạng hiển thị `ScoreProposal.rationale` thô (`evidence_rubric_mapper.py:345-350`):** `rationale` hiện chứa chuỗi dict Python (`{'speech_rate_global': ...}`). Frontend Phase 1–4 hiển thị an toàn qua `textContent` kèm nút thu gọn/mở rộng để tránh rối cột rubric.
5. **Trùng lặp caching của `StaticFiles` khi tách nhiều ES module:** Cần bảo đảm trình duyệt tải mới toàn bộ `.css`/`.js` khi cập nhật (bằng query version ngắn hoặc hard-refresh / `no-store` dev nếu cần) để tránh lệch phiên bản giữa `reviewer.js` và `static/components/*.js`.
6. **Phạm vi Việt hóa `report_renderer.py`:** Vì Pha 1–4 đóng băng `report_renderer.py`, tệp `.html` tải về máy bằng nút `Tải HTML` vẫn là bản snapshot gốc do server tạo (phục vụ kiểm chứng `content_sha256` khớp tuyệt đối), còn toàn bộ màn hình xem và in `/report` trên web đã là **100% tiếng Việt** giữ nguyên 10 nhãn audit.

### 13.2. Tóm tắt Kết quả Phản biện Độc lập (`critic-verifier` — Pass 1 → Pass 2)
Trong quá trình kiểm tra chéo giữa 4 worker, `critic-verifier` đã bắt được **10 lỗi/mâu thuẫn P1** và buộc các worker vá dứt điểm trước khi hợp nhất:
- **`[P1-VS-1..4]` (Đã xử lý):** Loại bỏ animation trên `grid-template-columns`; giữ `@media (max-width: 1024px)` cho test contract và khóa literal `#HEX` trên từng rule `.b-*` (kể cả `.b-rejected`); mở `--font-serif` cho `h1.document-title` trên `/reviewer`; sửa sai lệch Hex `#5E665B` → `#5B6358`.
- **`[P1-FA-1..2]` (Đã xử lý):** Đồng nhất hoàn toàn kích thước `264px / 56px / 416px` (`368px` cho `1025–1279px`), key `seap_reviewer_rail_collapsed` trong `localStorage`, `[data-rail-collapsed="true"]`, tên biến `--surface-*`/`--ink-*` và đóng băng `report_renderer.py` trong Pha 1–4.
- **`[P1-UX-1..4]` & `[P2-UX-5]` (Đã xử lý):** Gỡ các marker `[P]`/`[F]` chưa có từ `/workspace` về nhóm tùy chọn tương lai; giải quyết mâu thuẫn `UX-06` ở `#evidenceForm`; chỉnh `step="0.01"` cho điểm thập phân; sửa tất cả label viết hoa, eyebrow lặp ở `/report`, thay emoji bằng SVG đơn sắc, đổi `Bài nộp #1` sang ngày giờ thực, và chuẩn hóa công thức tính thử trọng số.
- **Kết luận thẩm định cuối cùng:** **`PASS WITH NOTES`** — hồ sơ sẵn sàng trình **Chủ dự án** và **ChatGPT Reviewer** phê duyệt trước khi mở Pha 1 triển khai mã nguồn.

---

## Cổng Phê duyệt Trước Khi Viết Code

Mời **Chủ dự án** và **ChatGPT Reviewer** rà soát bản đề xuất trên (toàn bộ file dự án & server live `http://127.0.0.1:8001` vẫn nguyên trạng) và xác nhận 3 điểm chốt cuối để bắt đầu Pha 1–5:
1. **Phê duyệt triển khai Pha 1–4 trên frontend** theo đúng đặc tả token, Typography, Layout A1, UX và lộ trình Việt hóa `/report` (giữ `report_renderer.py` đóng băng).
2. **Quyết định đối với 3 mở rộng nhỏ tùy chọn (Backend Additive Helpers ở Pha 5):** Có muốn bổ sung ngay trong đợt triển khai này hay giữ nguyên frontend-only cho Phase 1–4?
   - **(a)** Thêm `asr_mode` (read-only, zero secrets) vào `GET /workspace` để `#asrModeBadge` (`DEMO / SIMULATED ASR`) tự động bật chính xác khi chạy `--asr-mode dev-fixture`.
   - **(b)** Khắc phục `evidence.py:62` (`criterion_id="None"`) và cân nhắc giữ/hoãn `rule_id` + `note` trên `#evidenceForm`.
   - **(c)** Cập nhật `DesignSystemContractTests` trong `tests/unit/test_frontend_ui_contracts.py` theo bảng màu *Academic Reading Room* & Layout A1 `264px`.

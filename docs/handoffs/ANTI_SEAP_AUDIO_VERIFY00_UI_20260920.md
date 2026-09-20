# ANTI HANDOFF REPORT
## SEAP-AUDIO-VERIFY00-UI — Paired Speech Evidence Verification Dashboard

- **Gate:** `SEAP-AUDIO-VERIFY00-UI`
- **Date:** 2026-09-20
- **Author:** Anti (Frontend Developer & Voice AI Integration Specialist)
- **Reviewer:** Astra
- **Human Lead:** Lê Ngọc Tú
- **Assignment:** [`ASTRA_VERIFY00E_CLOSURE_AND_VERIFY00_UI_ASSIGNMENT_20260920.md`](file:///G:/SEAP-review/ASTRA_VERIFY00E_CLOSURE_AND_VERIFY00_UI_ASSIGNMENT_20260920.md)
- **Baseline HEAD Observed by Astra:** `82315c6`
- **Tested Code HEAD (H_CODE):** `18a188c5e8dbe178afc6455aaae3235a1c9fe1a4` (tested clean, `tested_git_dirty = false`, `git_status_at_test = ""`)
- **Branch:** `master`
- **Final Working Tree:** Clean (`git status --short` -> empty)

---

### 1. Baseline HEAD

```text
Baseline HEAD Observed by Astra: 82315c6 (Closure of SEAP-AUDIO-VERIFY00E)
Repository: G:\NCKH_SEAP
Branch: master
Status at Start: Clean
```

---

### 2. Final Code HEAD (H_CODE)

```text
Tested Code HEAD (H_CODE): 18a188c5e8dbe178afc6455aaae3235a1c9fe1a4
Git Dirty Status at Test: false (tree was completely clean)
Git Status Short at Test: ""
Commit Message: feat(verify00-ui): complete paired speech verification dashboard and REST endpoints
```

Changes contained in `H_CODE`:
1. `src/seap/voice/audio_verify_store.py`: Added `get_case_data(case_id)` to bundle case manifest, phase runs, verbatims, feedbacks, comparison, and dynamic workflow status; added `list_cases()`; added automatic audio saving (`phase_dir / "audio.wav"`) during `store_phase_run`.
2. `demo_app/app.py`: Implemented 8 REST endpoints for case listing, case retrieval, case creation, phase execution, audio serving, human verbatim revisions, reviewer feedback revisions, and paired comparison generation. Integrated fail-closed transport controls, local loopback validation, and AudioVerifyStore delegation.
3. `demo_app/static/index.html`: Implemented Astra's 7-section layout (Sections A through G) plus Case Navigation, 5-step Workflow Stepper, and New Case Modal.
4. `demo_app/static/style.css`: Applied the user's `impeccable` design system in Light Modern Tech style (`#FFFFFF` cards, `#F8FAFC` slate canvas, `#E2E8F0` borders, `#0F172A` graphite text, `#4F46E5` Indigo, `#059669` Emerald, `#D97706` Amber).
5. `demo_app/static/app.js`: Built complete interactive client-side state machine (`initVerify00Dashboard`) while preserving 100% of legacy static analysis contracts for `test_g0_integrity.py`. Enforced safe text rendering (`textContent`) throughout.
6. `tests/unit/test_audio_verify00_ui.py`: Implemented comprehensive 9-test unit suite validating case lifecycle, phase runs, verbatim immutability, reviewer classification, comparison generation, safe rendering, retakes, and unconsented live transport fail-closed behavior.
7. `tools/setup_simulated_ui_case.py`: Generator for realistic simulation case `CASE-SIM-001` with genuine acoustic fixtures and target span outcomes.
8. `tools/capture_ui_screenshots.py` & `tools/crop_ui_screenshots.py`: Automated headless Chrome screenshot capture and FFmpeg cropping pipeline.
9. `tools/record_verify00_ui_evidence.py`: Test execution recorder binding all dynamic test results directly to clean `H_CODE`.
10. `tests/evidence/audio_verify00/CASE-SIM-001/`: Persisted verification case evidence for UI verification.
11. `tests/evidence/ui/`: High-resolution UI screenshots (00 to 05) captured via Google Chrome Headless.

---

### 3. UI Architecture & Information Design

The user interface strictly implements the Information Architecture required in Section 7 of Astra's assignment, adopting the `impeccable` design system in Light Modern Tech style:

```text
┌──────────────────────────────────────────────────────────────────────────────────┐
│                             SEAP VERIFY00 DASHBOARD                              │
│         Bảng Thẩm định Bằng chứng Giọng nói Đối chứng (Whisper Large-v3-Turbo)   │
├──────────────────────────────────────────────────────────────────────────────────┤
│ Ca Thẩm định: [ CASE-SIM-001 (COMPARISON READY) ▼ ] [ + Khởi tạo Ca Mới ]       │
│ Trạng thái Luồng: [ COMPARISON READY ]                                           │
│ Stepper: (1) Văn bản chuẩn ── (2) Lần 1 (BEFORE) ── (3) Đánh giá ── (4) Lần 2 ── (5) So sánh │
├──────────────────────────────────────────────────────────────────────────────────┤
│ Section A • Văn bản chuẩn (Intended Script) [Mã ca: CASE-SIM-001] [Nhóm: PILOT-A]│
│ "Kính chào hội đồng khoa học. Hôm nay tôi xin báo cáo tiến độ nghiên cứu..."    │
│ Từ khóa mục tiêu: [hội đồng khoa học] [nghiên cứu] [bài nói tự động SEAP]       │
├──────────────────────────────────────────────────────────────────────────────────┤
│ [ ] Cho phép gửi âm thanh tới dịch vụ ASR đám mây (Groq Whisper Large-v3-Turbo)  │
│ (Bắt buộc kích hoạt để gọi trực tiếp mô hình đám mây. Mặc định giả lập an toàn) │
├────────────────────────────────────────┬─────────────────────────────────────────┤
│ Section B • BEFORE — Lần đọc trước góp ý│ Section D • AFTER — Lần đọc sau góp ý   │
│ [▶ Audio Player] [Tải file] [Thu lại]  │ [▶ Audio Player] [Tải file] [Thu lại]   │
│ ASR BEFORE: "nghiên kíu... bài lói..." │ ASR AFTER: "nghiên cứu... bài nói..."   │
│ Audio QA: PASS | 5.4s | 25 từ          │ Audio QA: PASS | 5.4s | 25 từ           │
│ Human Verbatim BEFORE [Bản rà soát: R1]│ Human Verbatim AFTER [Bản rà soát: R1]  │
│ Đoạn chưa chắc chắn: [4.1s - 4.9s] líu │ Ghi chú: [Phát âm chuẩn xác toàn bộ]    │
│ Ghi chú: [Phông nền có tiếng quạt nhỏ] │ [💾 Lưu Verbatim] [📝 Tạo bản mới R2]   │
│ [💾 Lưu Verbatim] [📝 Tạo bản mới R2]  │                                         │
├────────────────────────────────────────┴─────────────────────────────────────────┤
│ Section C • Đánh giá của người kiểm tra (Reviewer Assessment) [Bản đánh giá: R1]│
│ Phân loại lỗi: (•) SPEAKER_ERROR ( ) ASR_ERROR ( ) BOTH_POSSIBLE                 │
│                ( ) UNCERTAIN     ( ) NO_ERROR                                   │
│ Góp ý người nói: "Phát âm chuẩn từ 'nghiên cứu' (tránh 'nghiên kíu'). Lưu ý N/L"│
│ Thẩm định viên: [ LeNgocTu-Lead ] [💾 Lưu Đánh giá] [📝 Tạo bản mới R2]          │
├──────────────────────────────────────────────────────────────────────────────────┤
│ Section E • So sánh đối chứng BEFORE ↔ AFTER [Trạng thái: COMPLETED]             │
│ BEFORE (RUN-...-1789917590)            │ AFTER (RUN-...-1789917590)              │
│ ASR: "...nghiên kíu... bài lói..."     │ ASR: "...nghiên cứu... bài nói..."      │
│ Human: "...nghiên kíu... bài lói..."   │ Human: "...nghiên cứu... bài nói..."    │
│ Phân loại: SPEAKER_ERROR               │ Đánh giá: ĐÃ TIẾP THU GÓP Ý             │
│ ──────────────────────────────────────────────────────────────────────────────── │
│ Bảng Kiểm chứng Tiến độ Từ khóa Mục tiêu (Target Spans Verification):           │
│ - hội đồng khoa học   : BEFORE [Có] / AFTER [Có] ➔ ĐẠT / CHUẨN                  │
│ - nghiên cứu          : BEFORE [Không] / AFTER [Có] ➔ TIẾN BỘ / ĐÃ KHẮC PHỤC     │
│ - bài nói tự động SEAP: BEFORE [Không] / AFTER [Có] ➔ TIẾN BỘ / ĐÃ KHẮC PHỤC     │
├──────────────────────────────────────────────────────────────────────────────────┤
│ Section F • CVD Advisory [SHADOW MODE • KHÔNG TỰ SỬA TRANSCRIPT]                 │
│ 🛡️ Nguyên tắc An toàn: Không có word-level probability. Hoạt động thuần túy cố vấn│
│ • [nghiên kíu]: Biến thể phát âm / lỗi phát âm [ADVISORY ONLY]                   │
│ • [bài lói]   : Lỗi lẫn lộn phụ âm đầu L/N   [ADVISORY ONLY]                   │
├──────────────────────────────────────────────────────────────────────────────────┤
│ 🔍 Section G • Chi tiết Kỹ thuật & Bằng chứng Kiểm chứng NCKH (Collapsible)     │
│ Bảng phân đoạn thời gian (Timestamps) & Mã băm SHA-256 & Inspector JSON gốc     │
└──────────────────────────────────────────────────────────────────────────────────┘
```

---

### 4. API Layer Changes

The backend HTTP server (`demo_app/app.py`) introduces a thin, strictly delegated REST interface around `AudioVerifyStore` without reimplementing persistence logic:

| Endpoint | Method | Purpose | Invariants Enforced |
|:---|:---:|:---|:---|
| `/api/verify00/cases` | `GET` | List all verification cases | Summarizes workflow status, created timestamps, and span counts. |
| `/api/verify00/cases` | `POST` | Initialize a new verification case | Creates case directory, `case_manifest.json`, and `script.txt`. |
| `/api/verify00/cases/<id>` | `GET` | Retrieve complete case data bundle | Aggregates manifest, runs, verbatims, feedbacks, and comparison. |
| `/api/verify00/cases/<id>/phases/<phase>` | `POST` | Execute & persist ASR run | Enforces fail-closed consent (`cloud_asr_consent=true`), local policy, atomic budget reservation, audio file storage (`audio.wav`), and `AudioVerifyStore.store_phase_run`. Supports retakes (`BEFORE-R2`, `AFTER-R2`). |
| `/api/verify00/cases/<id>/phases/<phase>/audio` | `GET` | Serve stored phase WAV audio | Streams authentic stored PCM WAV audio with MIME `audio/wav`. |
| `/api/verify00/cases/<id>/human-verbatim` | `POST` | Persist Human Verbatim revision | Enforces append-only immutability. If revision exists, requires incremented `expected_revision`. Strictly validates uncertain spans (`UNCERTAIN`, timing, non-empty note). |
| `/api/verify00/cases/<id>/feedback` | `POST` | Persist Reviewer Assessment revision | Enforces 5 valid scientific classifications (`SPEAKER_ERROR`, `ASR_ERROR`, `BOTH_POSSIBLE`, `UNCERTAIN`, `NO_ERROR`). Strictly append-only. |
| `/api/verify00/cases/<id>/comparison` | `POST` | Generate Paired Comparison | Compares BEFORE and AFTER runs, computes token differences, evaluates target span improvements, persists `before_after_comparison.json`. |

---

### 5. Evidence Persistence Mapping

All data is structured strictly under the authoritative root directory (`tests/evidence/audio_verify00/<case_id>/`):

```text
tests/evidence/audio_verify00/
└── CASE-SIM-001/
    ├── case_manifest.json          # Case ID, intended script, target spans, speaker group
    ├── script.txt                  # Reference text read by speaker
    ├── before/
    │   ├── audio.wav               # Stored PCM WAV audio for BEFORE take
    │   ├── run.json                # ASR metadata, run ID, QA report, hash provenance
    │   ├── normalized_asr.json     # Clean normalized transcript, segments, words
    │   ├── provider_raw_sanitized.json # Sanitized provider response (zero credentials)
    │   ├── cvd_result.json         # Advisory-only CVD shadow report
    │   ├── human_verbatim.json     # Revision 1 Human Verbatim, uncertain spans, unresolved notes
    │   └── human_verbatim-r2.json  # Revision 2 (if revised; zero overwriting)
    ├── feedback/
    │   ├── reviewer_assessment.json    # Revision 1 Reviewer assessment & feedback to speaker
    │   └── reviewer_assessment-r2.json # Revision 2 (if revised; zero overwriting)
    ├── after/
    │   ├── audio.wav               # Stored PCM WAV audio for AFTER take
    │   ├── run.json                # ASR metadata for AFTER take
    │   ├── normalized_asr.json     # Clean normalized transcript for AFTER
    │   ├── provider_raw_sanitized.json # Sanitized provider response for AFTER
    │   ├── cvd_result.json         # CVD shadow report for AFTER
    │   └── human_verbatim.json     # Human Verbatim for AFTER
    └── comparison/
        └── before_after_comparison.json # Exact run IDs, token diffs, target span outcomes
```

---

### 6. BEFORE/AFTER State Model

The verification workflow is managed through a deterministic 6-state finite state machine:

```mermaid
flowchart LR
    A["NOT STARTED"] -->|"BEFORE run completed"| B["HUMAN REVIEW REQUIRED"]
    B -->|"Human Verbatim R1 saved"| C["HUMAN REVIEW COMPLETE"]
    C -->|"Reviewer Assessment saved"| D["AFTER REQUIRED"]
    D -->|"AFTER run completed"| E["AFTER ASR COMPLETE"]
    E -->|"AFTER Human Verbatim saved"| F["COMPARISON READY"]
    F -->|"build_comparison()"| G["COMPLETED"]
```

- In the UI, the 5-step stepper highlights progress dynamically, with green checkmarks for completed milestones and blue pulses for the current active action.
- ASR output and Human Verbatim are rendered in separate visual cards with distinct typography and color codes, preventing any cognitive confusion.

---

### 7. Immutability & Retake Behavior

1. **Human Verbatim Immutability:**
   - Attempting to overwrite an existing revision without incrementing the revision identifier returns `409 Conflict` (`Revision conflict: expected revision X, next is Y`).
   - Clicking `Tạo bản rà soát mới (R2)` switches the form to write `human_verbatim-r2.json`, preserving `human_verbatim.json` intact on disk.
2. **Reviewer Assessment Immutability:**
   - Reviewer assessments follow the identical revision pattern (`reviewer_assessment.json` $\to$ `reviewer_assessment-r2.json`). Overwrites are blocked.
3. **Phase Retake Allocation:**
   - If a speaker or reviewer requires re-recording a take (e.g. acoustic failure or recording error), the `Thu lại` button allocates a distinct phase identity (`BEFORE-R2`, `AFTER-R2`).
   - The retake audio and run metadata are stored in dedicated directories (`case_dir / "before-r2"`, `case_dir / "after-r2"`). The original take remains completely intact for auditing.

---

### 8. CVD Advisory Shadow Mode

The CVD Advisory panel is explicitly isolated:
1. **Prominent Banner:** Labeled `SHADOW MODE • KHÔNG TỰ SỬA TRANSCRIPT`.
2. **Provider Confidence Invariant:** Displays explicit advisory note:
   ```text
   Không có word-level confidence từ provider.
   CVD chỉ đưa cảnh báo để người kiểm tra nghe lại.
   ```
3. **Candidate Items:** Displays tokens flagged by phonetic/dialect heuristics (`nghiên kíu`, `bài lói`) with individual `ADVISORY ONLY` badges.
4. **Zero Mutation Guarantee:** `cvd_result.json` strictly enforces `is_shadow = True`, `advisory_only = True`, `automatic_replacement_blocked = True`, and `resolved_transcript == baseline_transcript`. The ASR transcript is never overwritten or mutated by CVD.

---

### 9. Security & Safe Rendering Invariants

1. **Safe Text Rendering:** All dynamic data (intended scripts, ASR transcripts, human verbatims, uncertain notes, feedback, and token diffs) is injected using `element.textContent = text` or `setTextSafe()`. Unescaped HTML string interpolation is strictly prohibited, completely eliminating XSS vulnerabilities.
2. **Local Loopback Enforcement:** `demo_app` binds strictly to loopback addresses (`127.0.0.1`, `localhost`, `::1`), rejecting public/LAN interfaces.
3. **Explicit Live Cloud Consent:** The client interface includes an unchecked-by-default consent checkbox. Live transport calls without explicit consent (`cloud_asr_consent=true`) fail closed on the server with `403 Forbidden` and `adapter_calls = 0`.
4. **Credential Hygiene:** No API keys are displayed or saved in the browser (`localStorage.removeItem('seap_groq_api_key')` enforced). Authorization is authoritative and server-side only.

---

### 10. Automated Test Commands & Results

Test evidence recorded via `tools/record_verify00_ui_evidence.py` on clean `H_CODE`:

```text
================================================================================
SEAP TEST EXECUTION RECORD - SEAP-AUDIO-VERIFY00-UI
================================================================================
Gate: SEAP-AUDIO-VERIFY00-UI
Tested Git HEAD: 18a188c5e8dbe178afc6455aaae3235a1c9fe1a4
Tested Git Branch: master
Tested Git Dirty: false
Git Status at Test: ''
Overall Exit Code: 0
--------------------------------------------------------------------------------
TEST SUMMARIES:
  Targeted VERIFY00-UI       : 9 total, 9 passed, 0 skipped, 0 failed, 0 errors (clean)
  Targeted VERIFY00 Evidence : 31 total, 31 passed, 0 skipped, 0 failed, 0 errors (clean)
  CVD Regression             : 63 total, 63 passed, 0 skipped, 0 failed, 0 errors (clean)
  Full Test Discovery Suite  : 421 total, 353 passed, 68 skipped, 0 failed, 0 errors (clean)
--------------------------------------------------------------------------------
SKIP REASONS:
  - 68 skips remaining: PostgreSQL/RabbitMQ integration tests blocked by local services.
--------------------------------------------------------------------------------
```

All 15 verification criteria from Section 17 of Astra's assignment are validated:
- [x] Intended Script has its own dedicated UI surface (`Section A`)
- [x] ASR BEFORE and Human Verbatim BEFORE are distinct components
- [x] ASR AFTER and Human Verbatim AFTER are distinct components
- [x] Feedback / classification displayed separately in Section C
- [x] BEFORE/AFTER comparison references exact run IDs (`RUN-CASE-SIM-001-...`)
- [x] CVD panel explicitly says `SHADOW MODE • KHÔNG TỰ SỬA TRANSCRIPT`
- [x] No automatic correction label anywhere on the screen
- [x] No transcript overwrite allowed
- [x] Human revision creates new evidence file (`human_verbatim-r2.json`)
- [x] Feedback revision creates new evidence file (`reviewer_assessment-r2.json`)
- [x] BEFORE retake creates new phase identity (`BEFORE-R2`)
- [x] AFTER retake creates new phase identity (`AFTER-R2`)
- [x] Unsafe transcript/feedback strings rendered via `textContent`
- [x] Live cloud consent remains explicit
- [x] Unauthorized live transport remains zero-call (`adapter_calls = 0`)

---

### 11. Manual UI Acceptance Evidence

High-resolution visual evidence artifacts were captured directly via Google Chrome Headless from `CASE-SIM-001` and mirrored to `G:\SEAP-review\ui_evidence\`:

| Artifact | Resolution | Content Verified | Link |
|:---|:---:|:---|:---:|
| `00_full_verification_dashboard.png` | 1600x3600 | Complete end-to-end dashboard overview | [View Screenshot](file:///G:/SEAP-review/ui_evidence/00_full_verification_dashboard.png) |
| `01_intended_script_and_before.png` | 1600x1020 | Intended Script, Stepper, BEFORE Audio & ASR | [View Screenshot](file:///G:/SEAP-review/ui_evidence/01_intended_script_and_before.png) |
| `02_human_verbatim_and_feedback.png` | 1600x1200 | Human Verbatim, Uncertain Spans, Reviewer Feedback | [View Screenshot](file:///G:/SEAP-review/ui_evidence/02_human_verbatim_and_feedback.png) |
| `03_after_recording_and_asr.png` | 1600x1000 | AFTER Recording, ASR AFTER & Human Verbatim | [View Screenshot](file:///G:/SEAP-review/ui_evidence/03_after_recording_and_asr.png) |
| `04_paired_comparison.png` | 1600x900 | Paired Comparison & Target Spans Verification Matrix | [View Screenshot](file:///G:/SEAP-review/ui_evidence/04_paired_comparison.png) |
| `05_cvd_advisory_shadow_mode.png` | 1600x600 | CVD Advisory Shadow Mode & Candidate Tokens | [View Screenshot](file:///G:/SEAP-review/ui_evidence/05_cvd_advisory_shadow_mode.png) |

---

### 12. Changed Files

```text
modified:
  demo_app/app.py                  # VERIFY00 REST API routes & consent enforcement
  demo_app/static/index.html       # 7-section layout, case navigation, stepper, modal
  demo_app/static/style.css        # Light Modern Tech design styling
  demo_app/static/app.js           # Interactive controller & textContent safe rendering
  src/seap/voice/audio_verify_store.py # get_case_data(), list_cases(), audio.wav saving

added:
  tests/unit/test_audio_verify00_ui.py # 9 unit tests covering UI contracts & invariants
  tools/setup_simulated_ui_case.py # Generator for CASE-SIM-001 simulation evidence
  tools/capture_ui_screenshots.py  # Chrome headless screenshot capture script
  tools/crop_ui_screenshots.py     # FFmpeg focused screenshot generator
  tools/record_verify00_ui_evidence.py # Test execution recorder & clean HEAD binding
  tests/evidence/audio_verify00/CASE-SIM-001/ # Complete simulation evidence case
  tests/evidence/ui/               # 6 high-resolution verification screenshots
```

---

### 13. Known Limitations & Scope Guard

1. **Provider Probabilities:** Groq's Whisper Large-v3-Turbo does not provide word-level probabilities. The UI faithfully reports this limitation in Section F rather than synthesizing counterfeit probabilities.
2. **Runtime Dependencies:** 68 PostgreSQL and RabbitMQ tests remain skipped due to unprovisioned local services. This does not impact audio evidence or UI verification.
3. **Strict Scope Lock Maintained:**
   - Audio 2 acceptance was NOT run.
   - FLR-RUN03 / RAG / Fine-tuning were NOT opened.
   - ASR transcripts were NOT auto-corrected.
   - Model-generated text was NOT substituted for Human Verbatim.

---

### 14. Final Git Status

```text
branch: master
tested_git_head (H_CODE): 18a188c5e8dbe178afc6455aaae3235a1c9fe1a4
tested_git_dirty: false
git_status_at_test: empty
```

---

SEAP-AUDIO-VERIFY00-UI is READY FOR ASTRA AUDIT / AUDIO-2 READINESS VERDICT.

"""Capture automated high-resolution UI acceptance evidence screenshots for SEAP-STUDENT-UI-V1.

Uses headless Google Chrome to capture the 6 required states:
1. 01_initial_recording_state.png: Initial state before recording (Area 1 active, status 'Chưa có bản ghi âm.')
2. 02_recording_complete_state.png: Recorded state (audio player populated, status 'Bản ghi đã sẵn sàng để phân tích.')
3. 03_analysis_loading_state.png: Analysis loading state (status 'Đang phân tích bài nói...', button disabled)
4. 04_raw_corrected_transcript_results.png: Results view with dual columns (BẢN NHẬN DẠNG NGUYÊN BẢN & BẢN HIỆU ĐÍNH ĐỀ XUẤT)
5. 05_highlight_selected_audio_seek.png: Highlighted correction candidate selected with audio player seeked
6. 06_mobile_layout.png: Mobile viewport (412x1050) demonstrating vertical stacking of transcript panels

Outputs saved to:
- tests/evidence/student_ui_v1/
- Mirrored to G:/SEAP-review/evidence_student_ui_v1/
"""

import os
import sys
import time
import shutil
import subprocess
from pathlib import Path

CHROME_PATH = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
REPO_ROOT = Path(__file__).resolve().parent.parent
EVIDENCE_DIR = REPO_ROOT / "tests" / "evidence" / "student_ui_v1"
REVIEW_DIR = Path(r"G:\SEAP-review\evidence_student_ui_v1")
PORT = 8000


def take_screenshot(url: str, output_path: Path, width: int = 1400, height: int = 1000):
    cmd = [
        CHROME_PATH,
        "--headless=new",
        "--disable-gpu",
        "--no-sandbox",
        "--hide-scrollbars",
        "--virtual-time-budget=2500",
        f"--window-size={width},{height}",
        f"--screenshot={str(output_path.resolve())}",
        url
    ]
    subprocess.run(cmd, check=True)
    size_bytes = output_path.stat().st_size
    print(f"[+] Captured {output_path.name} ({size_bytes} bytes)")


def capture_all():
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    REVIEW_DIR.mkdir(parents=True, exist_ok=True)

    base_url = f"http://127.0.0.1:{PORT}/student"

    shots = [
        ("01_initial_recording_state.png", f"{base_url}?state=initial", 1400, 850),
        ("02_recording_complete_state.png", f"{base_url}?state=recorded", 1400, 950),
        ("03_analysis_loading_state.png", f"{base_url}?state=loading", 1400, 950),
        ("04_raw_corrected_transcript_results.png", f"{base_url}?state=analyzed", 1400, 1150),
        ("05_highlight_selected_audio_seek.png", f"{base_url}?state=selected", 1400, 1150),
        ("06_mobile_layout.png", f"{base_url}?state=analyzed", 412, 1050),
    ]

    print(f"[*] Capturing {len(shots)} Student UI V1 screenshots against {base_url}...")
    for filename, url, w, h in shots:
        target = EVIDENCE_DIR / filename
        take_screenshot(url, target, width=w, height=h)
        # Mirror to review dir
        shutil.copy2(target, REVIEW_DIR / filename)

    print(f"[OK] All {len(shots)} screenshots captured and mirrored to {REVIEW_DIR}")


if __name__ == "__main__":
    capture_all()

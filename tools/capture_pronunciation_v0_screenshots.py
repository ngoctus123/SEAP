"""Capture automated UI acceptance screenshots for SEAP-PRONUNCIATION-V0.

Adheres to Section 31 of ASTRA_ANTI_SEAP_PRONUNCIATION_V0_ASSIGNMENT_20260921.md:
1. 01_student_result_phat_am_highlight.png: Student result with a PHÁT ÂM? highlight
2. 02_highlight_clicked_audio_seek.png: Highlight clicked -> audio seek
3. 03_mobile_result_layout.png: Mobile viewport (412x1050)

Outputs saved to:
- tests/evidence/pronunciation_v0/
- Mirrored to G:/SEAP-review/evidence_pronunciation_v0/
"""

import os
import sys
import shutil
import subprocess
from pathlib import Path

CHROME_PATH = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
REPO_ROOT = Path(__file__).resolve().parent.parent
EVIDENCE_DIR = REPO_ROOT / "tests" / "evidence" / "pronunciation_v0"
REVIEW_DIR = Path(r"G:\SEAP-review\evidence_pronunciation_v0")
PORT = 8000


def take_screenshot(url: str, output_path: Path, width: int = 1400, height: int = 1000):
    cmd = [
        CHROME_PATH,
        "--headless=new",
        "--disable-gpu",
        "--no-sandbox",
        "--hide-scrollbars",
        "--virtual-time-budget=3000",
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
        ("01_student_result_phat_am_highlight.png", f"{base_url}?state=analyzed", 1400, 1150),
        ("02_highlight_clicked_audio_seek.png", f"{base_url}?state=selected", 1400, 1150),
        ("03_mobile_result_layout.png", f"{base_url}?state=analyzed", 412, 1050),
    ]

    print(f"[*] Capturing {len(shots)} Pronunciation V0 screenshots against {base_url}...")
    for filename, url, w, h in shots:
        target = EVIDENCE_DIR / filename
        take_screenshot(url, target, width=w, height=h)
        # Mirror to review dir
        shutil.copy2(target, REVIEW_DIR / filename)

    print(f"[OK] All {len(shots)} screenshots captured and mirrored to {REVIEW_DIR}")


if __name__ == "__main__":
    capture_all()

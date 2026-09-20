"""Crop high-resolution focused screenshots for Astra VERIFY00-UI manual acceptance.

Crops from the full 1600x3600 capture:
1. 01_intended_script_and_before.png: Intended Script + Stepper + BEFORE
2. 02_human_verbatim_and_feedback.png: Human Verbatim + Uncertain Spans + Reviewer Feedback
3. 03_after_recording_and_asr.png: Paired Grid focusing on AFTER Recording & ASR
4. 04_paired_comparison.png: BEFORE <-> AFTER Comparison + Target Spans Verification
5. 05_cvd_advisory_shadow_mode.png: CVD Advisory in Shadow Mode with Candidate Tokens
"""

import subprocess
import shutil
from pathlib import Path

FFMPEG_BIN = r"G:\NCKH_SEAP\.venv\Lib\site-packages\imageio_ffmpeg\binaries\ffmpeg-win-x86_64-v7.1.exe"
SRC_PNG = Path("tests/evidence/ui/00_full_verification_dashboard.png")
OUT_DIR = Path("tests/evidence/ui")

CROPS = [
    ("01_intended_script_and_before.png", "1600:1020:0:0"),
    ("02_human_verbatim_and_feedback.png", "1600:1200:0:720"),
    ("03_after_recording_and_asr.png", "1600:1000:0:160"),
    ("04_paired_comparison.png", "1600:900:0:1860"),
    ("05_cvd_advisory_shadow_mode.png", "1600:600:0:2720"),
]

def main():
    if not SRC_PNG.exists():
        print(f"Error: {SRC_PNG} does not exist")
        return 1

    for filename, crop_filter in CROPS:
        out_file = OUT_DIR / filename
        cmd = [
            FFMPEG_BIN,
            "-y",
            "-i", str(SRC_PNG),
            "-filter:v", f"crop={crop_filter}",
            str(out_file)
        ]
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        print(f"[+] Generated {out_file.name} ({out_file.stat().st_size} bytes)")

    # Mirror to G:\SEAP-review\ui_evidence
    mirror_ui_dir = Path("G:/SEAP-review/ui_evidence")
    mirror_ui_dir.mkdir(parents=True, exist_ok=True)
    for p in OUT_DIR.glob("*.png"):
        shutil.copy2(p, mirror_ui_dir / p.name)
    print(f"[+] Mirrored all screenshots to {mirror_ui_dir}")

if __name__ == "__main__":
    main()

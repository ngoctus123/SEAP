"""Capture automated manual UI acceptance evidence screenshots for SEAP-AUDIO-VERIFY00-UI.

Starts demo_app server locally, loads CASE-SIM-001, and captures high-resolution screenshots
using headless Google Chrome for all required verification aspects:
1. Intended Script + BEFORE
2. Human Verbatim + Feedback
3. AFTER (ASR + Human Verbatim)
4. BEFORE <-> AFTER Paired Comparison
5. CVD Advisory Shadow Mode
0. Full Verification Dashboard Overview
"""

import os
import sys
import time
import subprocess
import threading
from pathlib import Path
from http.server import ThreadingHTTPServer

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "demo_app"))

from app import SEAPHandler
import app as app_mod
from seap.voice.audio_verify_store import AudioVerifyStore

PORT = 8877
CHROME_PATH = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
EVIDENCE_UI_DIR = Path("tests/evidence/ui")

def run_server():
    server = ThreadingHTTPServer(("127.0.0.1", PORT), SEAPHandler)
    server.serve_forever()

def take_shot(url: str, output_path: Path, width: int = 1600, height: int = 1200):
    cmd = [
        CHROME_PATH,
        "--headless=new",
        "--disable-gpu",
        "--no-sandbox",
        "--hide-scrollbars",
        "--virtual-time-budget=3000",
        f"--window-size={width},{height}",
        f"--screenshot={output_path.resolve()}",
        url
    ]
    subprocess.run(cmd, check=True)
    print(f"[+] Captured {output_path.name} ({output_path.stat().st_size} bytes)")

def capture_screenshots():
    EVIDENCE_UI_DIR.mkdir(parents=True, exist_ok=True)
    
    # Start server in daemon thread
    app_mod._verify_store = AudioVerifyStore(root_dir="tests/evidence/audio_verify00")
    t = threading.Thread(target=run_server, daemon=True)
    t.start()
    time.sleep(1.0)
    print(f"[*] Local test server running on http://127.0.0.1:{PORT}")

    base_url = f"http://127.0.0.1:{PORT}/?case_id=CASE-SIM-001"
    
    # 0. Full Dashboard Overview (Top-to-Bottom tall scroll)
    take_shot(base_url, EVIDENCE_UI_DIR / "00_full_verification_dashboard.png", width=1600, height=3600)

    # 1. Intended Script + BEFORE
    take_shot(f"{base_url}#sectionA", EVIDENCE_UI_DIR / "01_intended_script_and_before.png", width=1600, height=1100)

    # 2. Human Verbatim + Feedback (Section C)
    take_shot(f"{base_url}#sectionC", EVIDENCE_UI_DIR / "02_human_verbatim_and_feedback.png", width=1600, height=1100)

    # 3. AFTER section (Section D)
    take_shot(f"{base_url}#sectionD", EVIDENCE_UI_DIR / "03_after_recording_and_asr.png", width=1600, height=1100)

    # 4. BEFORE <-> AFTER Paired Comparison (Section E)
    take_shot(f"{base_url}#sectionE", EVIDENCE_UI_DIR / "04_paired_comparison.png", width=1600, height=1100)

    # 5. CVD Advisory Shadow Mode (Section F)
    take_shot(f"{base_url}#sectionF", EVIDENCE_UI_DIR / "05_cvd_advisory_shadow_mode.png", width=1600, height=900)

if __name__ == "__main__":
    capture_screenshots()

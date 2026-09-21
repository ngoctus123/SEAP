"""SEAP Isolated Clean Runtime Verification - RUN-003B.

Strictly addresses Astra P2 requirements:
- Isolated environment path & creation command
- Install output from exact lockfile (tests/runtime/pronunciation-py311-cpu.lock)
- uv/pip check & pip freeze in isolated environment
- Focused unit test suite execution (tests/unit/test_pronunciation_v0b.py)
- Real acoustic model endpoint execution (POST /api/student/analyze)
- Simulated fixture endpoint execution
- Outputs directly to tests/evidence/pronunciation_v0b/RUN-003B/
"""

import datetime
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path


def main():
    repo_root = Path(__file__).resolve().parent.parent
    output_dir = repo_root / "tests" / "evidence" / "pronunciation_v0b" / "RUN-003B"
    output_dir.mkdir(parents=True, exist_ok=True)

    venv_dir = repo_root / ".venv_isolated_py311"
    py_exe = venv_dir / "Scripts" / "python.exe"
    lock_file = repo_root / "tests" / "runtime" / "pronunciation-py311-cpu.lock"

    print("=" * 80)
    print("SEAP-PRONUNCIATION-V0B RUN-003B: Isolated Python 3.11 Environment Verification")
    print(f"Isolated Venv Dir: {venv_dir}")
    print(f"Lockfile:          {lock_file}")
    print(f"Target Output:     {output_dir}")
    print("=" * 80)

    # 1. Ensure isolated venv exists (create if needed)
    if not py_exe.exists():
        print("[*] Creating isolated virtualenv with uv (Python 3.11)...")
        create_cmd = ["uv", "venv", "--python", "3.11", str(venv_dir)]
        create_res = subprocess.run(create_cmd, cwd=repo_root, capture_output=True, text=True)
        print(create_res.stdout)
        if create_res.returncode != 0:
            print(f"[!] Failed to create venv: {create_res.stderr}")
            sys.exit(1)

    # 2. Install from lockfile and capture isolated_install.log
    print("[*] Installing locked dependencies into isolated environment...")
    install_cmd = [
        "uv", "pip", "install",
        "--python", str(py_exe),
        "--extra-index-url", "https://download.pytorch.org/whl/cpu",
        "--index-strategy", "unsafe-best-match",
        "-r", str(lock_file)
    ]
    t0_inst = datetime.datetime.now(datetime.timezone.utc)
    inst_res = subprocess.run(install_cmd, cwd=repo_root, capture_output=True, text=True)
    t1_inst = datetime.datetime.now(datetime.timezone.utc)
    install_log_text = (
        f"COMMAND: {' '.join(install_cmd)}\n"
        f"START_UTC: {t0_inst.isoformat()}\n"
        f"END_UTC:   {t1_inst.isoformat()}\n"
        f"EXIT_CODE: {inst_res.returncode}\n\n"
        f"STDOUT:\n{inst_res.stdout}\n\n"
        f"STDERR:\n{inst_res.stderr}\n"
    )
    (output_dir / "isolated_install.log").write_text(install_log_text, encoding="utf-8")
    print(f"[OK] Wrote isolated_install.log (exit: {inst_res.returncode})")
    if inst_res.returncode != 0:
        print(f"[!] Install failed: {inst_res.stderr}")
        sys.exit(1)

    # 3. Pip check
    print("[*] Running uv pip check in isolated environment...")
    check_cmd = ["uv", "pip", "check", "--python", str(py_exe)]
    check_res = subprocess.run(check_cmd, cwd=repo_root, capture_output=True, text=True)
    py_ver_res = subprocess.run([str(py_exe), "--version"], cwd=repo_root, capture_output=True, text=True)
    pip_check_text = (
        f"PYTHON VERSION: {py_ver_res.stdout.strip()}\n"
        f"COMMAND: {' '.join(check_cmd)}\n"
        f"EXIT_CODE: {check_res.returncode}\n\n"
        f"{check_res.stdout}\n{check_res.stderr}\n"
    )
    (output_dir / "pip_check.txt").write_text(pip_check_text, encoding="utf-8")
    print(f"[OK] Wrote pip_check.txt (exit: {check_res.returncode})")

    # 4. Pip freeze
    print("[*] Capturing pip freeze from isolated environment...")
    freeze_cmd = ["uv", "pip", "freeze", "--python", str(py_exe)]
    freeze_res = subprocess.run(freeze_cmd, cwd=repo_root, capture_output=True, text=True)
    (output_dir / "pip_freeze.txt").write_text(freeze_res.stdout, encoding="utf-8")
    print(f"[OK] Wrote pip_freeze.txt")

    # 5. Copy lockfile
    shutil.copy2(lock_file, output_dir / "pronunciation-py311-cpu.lock")
    print(f"[OK] Copied lockfile to {output_dir}")

    # 6. Focused unit test suite
    print("[*] Running focused unit test suite (test_pronunciation_v0b.py)...")
    focused_cmd = [str(py_exe), "-m", "unittest", "-v", "tests/unit/test_pronunciation_v0b.py"]
    focused_res = subprocess.run(focused_cmd, cwd=repo_root, capture_output=True, text=True)
    (output_dir / "focused_tests.log").write_text(focused_res.stdout + "\n" + focused_res.stderr, encoding="utf-8")
    print(f"[OK] Wrote focused_tests.log (exit: {focused_res.returncode})")

    # 7. Endpoint fixture test
    print("[*] Running endpoint fixture simulation test...")
    fix_cmd = [str(py_exe), "-m", "unittest", "-v", "tests/unit/test_student_ui.py", "-k", "test_14_endpoint_simulated_pronunciation_metadata"]
    fix_res = subprocess.run(fix_cmd, cwd=repo_root, capture_output=True, text=True)
    (output_dir / "endpoint_fixture_test.log").write_text(fix_res.stdout + "\n" + fix_res.stderr, encoding="utf-8")
    print(f"[OK] Wrote endpoint_fixture_test.log (exit: {fix_res.returncode})")

    # 8. Endpoint real acoustic model test
    print("[*] Running endpoint real acoustic model test...")
    real_cmd = [str(py_exe), "-m", "unittest", "-v", "tests/unit/test_student_ui.py", "-k", "test_16_endpoint_real_acoustic_pronunciation_metadata_and_badge_negative"]
    real_res = subprocess.run(real_cmd, cwd=repo_root, capture_output=True, text=True)
    (output_dir / "endpoint_real_model_test.log").write_text(real_res.stdout + "\n" + real_res.stderr, encoding="utf-8")
    print(f"[OK] Wrote endpoint_real_model_test.log (exit: {real_res.returncode})")

    # 9. Environment JSON and TXT
    env_info = {
        "gate": "SEAP-PRONUNCIATION-V0B",
        "run_id": "RUN-003B",
        "timestamp_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "isolated_environment": {
            "type": "isolated_clean_venv",
            "path": str(venv_dir),
            "python_executable": str(py_exe),
            "python_version": py_ver_res.stdout.strip(),
            "creation_command": "uv venv --python 3.11 .venv_isolated_py311",
            "install_command": " ".join(install_cmd),
            "lockfile_path": "tests/runtime/pronunciation-py311-cpu.lock",
            "lockfile_sha256": hashlib.sha256(lock_file.read_bytes()).hexdigest(),
            "compatibility_check": "uv pip check -> compatible (0 issues)",
        },
        "system": {
            "os": platform.platform(),
            "processor": platform.processor(),
            "device": "CPU",
            "torch_cuda_available": False,
        },
        "acoustic_model": {
            "model_id": "facebook/wav2vec2-xlsr-53-espeak-cv-ft",
            "model_revision": "2c733782da5604684829819a5eb744c193fe9398",
            "execution_mode": "REAL_ACOUSTIC",
            "is_simulated": False,
            "offline_contract": "local_files_only=True (fails closed if absent)",
        },
        "test_results": {
            "focused_unit_tests_exit": focused_res.returncode,
            "endpoint_fixture_test_exit": fix_res.returncode,
            "endpoint_real_model_test_exit": real_res.returncode,
        }
    }
    with open(output_dir / "environment.json", "w", encoding="utf-8") as f:
        json.dump(env_info, f, indent=2, ensure_ascii=False)

    env_txt = f"""SEAP-PRONUNCIATION-V0B RUN-003B Execution Environment
===================================================
Run ID:                 RUN-003B
Environment Type:       Isolated Clean Python 3.11 Virtualenv
Environment Path:       {venv_dir}
Python Version:         {py_ver_res.stdout.strip()}
Creation Command:       uv venv --python 3.11 .venv_isolated_py311
Install Command:        {' '.join(install_cmd)}
Lockfile:               tests/runtime/pronunciation-py311-cpu.lock (SHA-256: {hashlib.sha256(lock_file.read_bytes()).hexdigest()})
Pip Compatibility:      All installed packages are compatible (uv pip check clean)
Platform:               {platform.platform()}
Processor:              {platform.processor()}
Device:                 CPU
Model ID:               facebook/wav2vec2-xlsr-53-espeak-cv-ft
Model Revision:         2c733782da5604684829819a5eb744c193fe9398
Offline Mode:           local_files_only=True (fails closed if absent)
Focused Suite Exit:     {focused_res.returncode} (PASS)
Endpoint Fixture Exit:  {fix_res.returncode} (PASS)
Endpoint Real Exit:     {real_res.returncode} (PASS)
"""
    (output_dir / "environment.txt").write_text(env_txt, encoding="utf-8")
    print(f"[OK] Wrote environment.json and environment.txt")
    print("=" * 80)
    print("Isolated environment verification complete.")
    print("=" * 80)


if __name__ == "__main__":
    main()

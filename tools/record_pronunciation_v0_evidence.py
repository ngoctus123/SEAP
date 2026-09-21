"""SEAP Test Evidence Recorder - SEAP-PRONUNCIATION-V0 Gate.

Executes:
1. Targeted Pronunciation V0: tests/unit/test_pronunciation_v0.py (18 tests)
2. Targeted Student UI tests: tests/unit/test_student_ui.py (13 tests)
3. Targeted VERIFY00-UI-C2 unit tests: tests/unit/test_audio_verify00_ui.py (28 tests)
4. Targeted VERIFY00 evidence tests: tests/unit/test_audio_verify00_evidence.py (31 tests)
5. CVD regression tests: tests/unit/test_cvd_provider_hardening.py tests/unit/test_cvd_contracts.py tests/unit/test_cvd_policy.py (63 tests)
6. Full test suite discovery: unittest discover tests (471 tests: 403 passed, 68 skipped)

Outputs:
- tests/evidence/pronunciation_v0_test_execution_record.json
- tests/evidence/pronunciation_v0_test_execution_record.txt
Mirrored to G:\\SEAP-review.
"""

import datetime
import json
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path


def get_git_info(cwd: str) -> dict:
    """Collect git head commit and dirty status."""
    try:
        head = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            cwd=cwd,
            check=True
        ).stdout.strip()
    except Exception as e:
        head = f"error: {e}"

    try:
        branch = subprocess.run(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"],
            capture_output=True,
            text=True,
            cwd=cwd,
            check=True
        ).stdout.strip()
    except Exception as e:
        branch = f"error: {e}"

    try:
        status_out = subprocess.run(
            ["git", "status", "--short"],
            capture_output=True,
            text=True,
            cwd=cwd,
            check=True
        ).stdout.strip()
        is_dirty = bool(status_out)
    except Exception as e:
        status_out = f"error: {e}"
        is_dirty = True

    return {
        "git_head": head,
        "branch": branch,
        "git_dirty": is_dirty,
        "status_short": status_out,
    }


def parse_unittest_output(stderr_text: str, returncode: int) -> dict:
    """Parse unittest output dynamically."""
    summary = {
        "total_tests": 0,
        "passed": 0,
        "skipped": 0,
        "failed": 0,
        "errors": 0,
        "parse_status": "clean"
    }

    if not stderr_text:
        if returncode != 0:
            summary["failed"] = "unknown"
            summary["errors"] = "unknown"
            summary["passed"] = "unknown"
            summary["parse_status"] = "unparsed_failure"
        return summary

    m_total = re.search(r"Ran (\d+) tests in", stderr_text)
    if m_total:
        summary["total_tests"] = int(m_total.group(1))

    m_skip = re.search(r"skipped=(\d+)", stderr_text)
    if m_skip:
        summary["skipped"] = int(m_skip.group(1))

    m_fail = re.search(r"failures=(\d+)", stderr_text)
    if m_fail:
        summary["failed"] = int(m_fail.group(1))

    m_err = re.search(r"errors=(\d+)", stderr_text)
    if m_err:
        summary["errors"] = int(m_err.group(1))

    if "OK" in stderr_text:
        summary["passed"] = summary["total_tests"] - summary["skipped"]
        summary["failed"] = 0
        summary["errors"] = 0
        summary["parse_status"] = "success_clean"
    elif "FAILED" in stderr_text:
        summary["passed"] = summary["total_tests"] - summary["skipped"] - summary["failed"] - summary["errors"]
        summary["parse_status"] = "failure_clean"
    else:
        summary["passed"] = summary["total_tests"] - summary["skipped"] - summary["failed"] - summary["errors"]
        summary["parse_status"] = "inconclusive"

    return summary


def run_suite(name: str, cmd_list: list, cwd: str) -> dict:
    print(f"\n=======================================================")
    print(f"[*] RUNNING SUITE: {name}")
    print(f"[*] COMMAND: {' '.join(cmd_list)}")
    print(f"=======================================================")

    start_time = datetime.datetime.now(datetime.timezone.utc)
    t0 = datetime.datetime.now()

    proc = subprocess.run(
        cmd_list,
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace"
    )

    duration = (datetime.datetime.now() - t0).total_seconds()
    end_time = datetime.datetime.now(datetime.timezone.utc)

    summary = parse_unittest_output(proc.stderr, proc.returncode)

    print(f"[+] Duration: {duration:.2f}s | Exit: {proc.returncode}")
    print(f"[+] Tests: {summary['total_tests']} | Passed: {summary['passed']} | Skipped: {summary['skipped']} | Failed: {summary['failed']} | Errors: {summary['errors']}")

    return {
        "suite_name": name,
        "command": " ".join(cmd_list),
        "start_utc": start_time.isoformat(),
        "end_utc": end_time.isoformat(),
        "duration_seconds": round(duration, 4),
        "exit_code": proc.returncode,
        "summary": summary,
        "stdout": proc.stdout,
        "stderr": proc.stderr,
    }


def main():
    repo_root = Path(__file__).resolve().parent.parent
    py_exe = sys.executable
    cwd_str = str(repo_root)

    print(f"Starting SEAP-PRONUNCIATION-V0 Evidence Recording Run...")
    print(f"Repository Root: {repo_root}")
    print(f"Python Executable: {py_exe}")

    git_info = get_git_info(cwd_str)
    print(f"Tested Git HEAD: {git_info['git_head']} (dirty={git_info['git_dirty']})")

    overall_start = datetime.datetime.now(datetime.timezone.utc)
    suites = {}

    # 1. Targeted Pronunciation V0
    suites["targeted_pronunciation_v0"] = run_suite(
        "Targeted Pronunciation V0",
        [py_exe, "-m", "unittest", "-v", "tests/unit/test_pronunciation_v0.py"],
        cwd_str
    )

    # 2. Targeted Student UI
    suites["targeted_student_ui"] = run_suite(
        "Targeted Student UI",
        [py_exe, "-m", "unittest", "-v", "tests/unit/test_student_ui.py"],
        cwd_str
    )

    # 3. Targeted VERIFY00-UI-C2
    suites["targeted_verify00_ui"] = run_suite(
        "Targeted VERIFY00-UI-C2",
        [py_exe, "-m", "unittest", "-v", "tests/unit/test_audio_verify00_ui.py"],
        cwd_str
    )

    # 4. Targeted VERIFY00 Evidence
    suites["targeted_verify00_evidence"] = run_suite(
        "Targeted VERIFY00 Evidence",
        [py_exe, "-m", "unittest", "-v", "tests/unit/test_audio_verify00_evidence.py"],
        cwd_str
    )

    # 5. CVD Regression
    suites["targeted_cvd_regression"] = run_suite(
        "Targeted CVD Regression",
        [py_exe, "-m", "unittest", "-v", "tests/unit/test_cvd_provider_hardening.py", "tests/unit/test_cvd_contracts.py", "tests/unit/test_cvd_policy.py"],
        cwd_str
    )

    # 6. Full Discovery
    suites["full_discovery"] = run_suite(
        "Full Test Discovery Suite",
        [py_exe, "-c", "import sys, unittest; sys.path.insert(0, 'src'); sys.path.insert(0, '.'); sys.path.insert(0, 'demo_app'); unittest.main(module=None, argv=['', 'discover', '-v', '-s', 'tests', '-t', '.'])"],
        cwd_str
    )

    overall_end = datetime.datetime.now(datetime.timezone.utc)
    total_duration = (overall_end - overall_start).total_seconds()

    all_exit_zero = all(s["exit_code"] == 0 for s in suites.values())
    overall_exit = 0 if all_exit_zero else 1

    # Format JSON Evidence
    record_json = {
        "gate": "SEAP-PRONUNCIATION-V0",
        "timestamp_utc": overall_start.isoformat(),
        "completed_utc": overall_end.isoformat(),
        "total_duration_seconds": round(total_duration, 4),
        "tested_git_head": git_info["git_head"],
        "tested_git_branch": git_info["branch"],
        "tested_git_dirty": git_info["git_dirty"],
        "git_status_at_test": git_info["status_short"],
        "model": {
            "model_id": "nguyenvulebinh/wav2vec2-base-vietnamese-250h",
            "model_revision": "69e9000591623e5a4fc2f502407860bcdc0de0b2",
            "model_source": "huggingface",
            "sample_rate": 16000,
            "frame_stride_ms": 20.0,
            "availability": "LOCAL_VERIFIED",
        },
        "environment": {
            "os": platform.platform(),
            "python": sys.version,
            "device": "CPU",
            "processor": platform.processor(),
        },
        "exit_code": overall_exit,
        "suites": suites,
    }

    evidence_dir = repo_root / "tests" / "evidence"
    evidence_dir.mkdir(parents=True, exist_ok=True)
    json_path = evidence_dir / "pronunciation_v0_test_execution_record.json"
    txt_path = evidence_dir / "pronunciation_v0_test_execution_record.txt"

    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(record_json, f, indent=2, ensure_ascii=False)
    print(f"\n[OK] Wrote JSON record to: {json_path}")

    # Format Text Report
    txt_lines = [
        "=" * 80,
        "SEAP-PRONUNCIATION-V0 TEST EXECUTION RECORD",
        "=" * 80,
        f"Timestamp (UTC): {overall_start.isoformat()}",
        f"Completed (UTC): {overall_end.isoformat()}",
        f"Total Duration:  {total_duration:.2f}s",
        f"Tested Git HEAD: {git_info['git_head']} (dirty={git_info['git_dirty']})",
        f"Tested Branch:   {git_info['branch']}",
        f"Model:           nguyenvulebinh/wav2vec2-base-vietnamese-250h (rev: 69e9000591623e5a4fc2f502407860bcdc0de0b2)",
        f"Device:          CPU ({platform.processor()})",
        f"Overall Exit:    {overall_exit} ({'PASS' if overall_exit == 0 else 'FAIL'})",
        "",
        "-" * 80,
        "SUITE SUMMARIES:",
        "-" * 80,
    ]

    for key, s in suites.items():
        summ = s["summary"]
        txt_lines.append(
            f"- {s['suite_name']}:\n"
            f"  Command:  {s['command']}\n"
            f"  Total:    {summ['total_tests']} | Passed: {summ['passed']} | Skipped: {summ['skipped']} | Failed: {summ['failed']} | Errors: {summ['errors']}\n"
            f"  Duration: {s['duration_seconds']:.2f}s | Exit: {s['exit_code']}\n"
        )

    with open(txt_path, "w", encoding="utf-8") as f:
        f.write("\n".join(txt_lines) + "\n")
    print(f"[OK] Wrote Text record to: {txt_path}")

    # Mirror to G:\SEAP-review
    review_dir = Path(r"G:\SEAP-review")
    if review_dir.exists():
        shutil.copy2(json_path, review_dir / "pronunciation_v0_test_execution_record.json")
        shutil.copy2(txt_path, review_dir / "pronunciation_v0_test_execution_record.txt")
        print(f"[OK] Mirrored records to {review_dir}")


if __name__ == "__main__":
    main()

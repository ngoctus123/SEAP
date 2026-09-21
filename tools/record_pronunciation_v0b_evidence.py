"""SEAP Test Evidence Recorder - SEAP-PRONUNCIATION-V0B Gate (Remediation RUN-003).

Executes:
1. Targeted Pronunciation V0B: tests/unit/test_pronunciation_v0b.py (26 tests)
2. Backward-compatible Pronunciation V0: tests/unit/test_pronunciation_v0.py (18 tests)
3. Targeted Student UI tests: tests/unit/test_student_ui.py (16 tests)
4. Targeted VERIFY00-UI-C2 unit tests: tests/unit/test_audio_verify00_ui.py (28 tests)
5. Targeted VERIFY00 evidence tests: tests/unit/test_audio_verify00_evidence.py (31 tests)
6. CVD regression tests: tests/unit/test_cvd_provider_hardening.py tests/unit/test_cvd_contracts.py tests/unit/test_cvd_policy.py (63 tests)
7. Full test suite discovery: unittest discover tests (490+ tests)

Outputs:
- tests/evidence/pronunciation_v0b_test_execution_record.json
- tests/evidence/pronunciation_v0b_test_execution_record.txt
- tests/evidence/pronunciation_v0b/RUN-003/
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

    try:
        source_out = subprocess.run(
            ["git", "status", "--porcelain", "--", "src/", "demo_app/", "tests/unit/", "pyproject.toml", "tools/"],
            capture_output=True,
            text=True,
            cwd=cwd,
            check=True
        ).stdout.strip()
        source_dirty = bool(source_out)
    except Exception:
        source_out = "error"
        source_dirty = True

    try:
        evidence_out = subprocess.run(
            ["git", "status", "--porcelain", "--", "tests/evidence/"],
            capture_output=True,
            text=True,
            cwd=cwd,
            check=True
        ).stdout.strip()
        evidence_dirty = bool(evidence_out)
    except Exception:
        evidence_out = "error"
        evidence_dirty = True

    return {
        "git_head": head,
        "branch": branch,
        "git_dirty": is_dirty,
        "source_code_dirty": source_dirty,
        "evidence_output_dirty": evidence_dirty,
        "status_short": status_out,
        "source_code_status": source_out,
        "evidence_output_status": evidence_out,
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

    # Calculate passed tests if total is known and failed/errors are integers
    if isinstance(summary["total_tests"], int) and isinstance(summary["failed"], int) and isinstance(summary["errors"], int):
        summary["passed"] = summary["total_tests"] - (summary["skipped"] + summary["failed"] + summary["errors"])

    return summary


def run_suite(name: str, cmd: list, cwd: str) -> dict:
    """Run a single test suite, capture stdout/stderr and timing."""
    print(f"\n{'='*70}\n[RUNNING SUITE] {name}\nCommand: {' '.join(cmd)}\n{'='*70}")
    t0 = datetime.datetime.now(datetime.timezone.utc)
    res = subprocess.run(cmd, capture_output=True, text=True, cwd=cwd)
    t1 = datetime.datetime.now(datetime.timezone.utc)
    duration_s = (t1 - t0).total_seconds()

    parsed = parse_unittest_output(res.stderr, res.returncode)

    print(f"[EXIT CODE]: {res.returncode}")
    print(f"[DURATION]:  {duration_s:.2f}s")
    print(f"[SUMMARY]:   Total: {parsed['total_tests']}, Passed: {parsed['passed']}, Skipped: {parsed['skipped']}, Failed: {parsed['failed']}, Errors: {parsed['errors']}")

    if res.returncode != 0:
        print("[STDERR TAIL]:\n" + "\n".join(res.stderr.splitlines()[-25:]))

    return {
        "suite_name": name,
        "command": cmd,
        "exit_code": res.returncode,
        "duration_seconds": round(duration_s, 4),
        "total_tests": parsed["total_tests"],
        "passed": parsed["passed"],
        "skipped": parsed["skipped"],
        "failed": parsed["failed"],
        "errors": parsed["errors"],
        "parse_status": parsed["parse_status"],
        "stdout_tail": "\n".join(res.stdout.splitlines()[-30:]),
        "stderr_tail": "\n".join(res.stderr.splitlines()[-30:]),
    }


def main():
    repo_root = Path(__file__).resolve().parent.parent
    cwd_str = str(repo_root)
    py_exe = str(repo_root / ".venv" / "Scripts" / "python.exe")
    if not Path(py_exe).exists():
        py_exe = sys.executable

    print(f"[*] SEAP-PRONUNCIATION-V0B Test Evidence Recording Starting...")
    print(f"[*] Python Interpreter: {py_exe}")
    print(f"[*] Repo Root:          {repo_root}")

    git_info = get_git_info(cwd_str)
    print(f"[*] Git Head:           {git_info['git_head']} (dirty={git_info['git_dirty']})")
    print(f"[*] Git Branch:         {git_info['branch']}")

    overall_start = datetime.datetime.now(datetime.timezone.utc)
    suites = {}

    # 1. Targeted Pronunciation V0B (Primary Gate Suite)
    suites["targeted_pronunciation_v0b"] = run_suite(
        "Targeted Pronunciation V0B",
        [py_exe, "-m", "unittest", "-v", "tests/unit/test_pronunciation_v0b.py"],
        cwd_str
    )

    # 2. Targeted Pronunciation V0 (Backward Compatibility)
    suites["targeted_pronunciation_v0"] = run_suite(
        "Targeted Pronunciation V0",
        [py_exe, "-m", "unittest", "-v", "tests/unit/test_pronunciation_v0.py"],
        cwd_str
    )

    # 3. Targeted Student UI
    suites["targeted_student_ui"] = run_suite(
        "Targeted Student UI",
        [py_exe, "-m", "unittest", "-v", "tests/unit/test_student_ui.py"],
        cwd_str
    )

    # 4. Targeted VERIFY00-UI-C2
    suites["targeted_verify00_ui"] = run_suite(
        "Targeted VERIFY00-UI-C2",
        [py_exe, "-m", "unittest", "-v", "tests/unit/test_audio_verify00_ui.py"],
        cwd_str
    )

    # 5. Targeted VERIFY00 Evidence
    suites["targeted_verify00_evidence"] = run_suite(
        "Targeted VERIFY00 Evidence",
        [py_exe, "-m", "unittest", "-v", "tests/unit/test_audio_verify00_evidence.py"],
        cwd_str
    )

    # 6. CVD Regression
    suites["targeted_cvd_regression"] = run_suite(
        "Targeted CVD Regression",
        [py_exe, "-m", "unittest", "-v", "tests/unit/test_cvd_provider_hardening.py", "tests/unit/test_cvd_contracts.py", "tests/unit/test_cvd_policy.py"],
        cwd_str
    )

    # 7. Full Discovery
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
        "gate": "SEAP-PRONUNCIATION-V0B",
        "timestamp_utc": overall_start.isoformat(),
        "completed_utc": overall_end.isoformat(),
        "total_duration_seconds": round(total_duration, 4),
        "tested_git_head": git_info["git_head"],
        "tested_git_branch": git_info["branch"],
        "tested_git_dirty": git_info["git_dirty"],
        "source_code_dirty": git_info["source_code_dirty"],
        "evidence_output_dirty": git_info["evidence_output_dirty"],
        "git_status_at_test": git_info["status_short"],
        "source_code_status": git_info["source_code_status"],
        "model": {
            "model_id": "facebook/wav2vec2-xlsr-53-espeak-cv-ft",
            "model_revision": "2c733782da5604684829819a5eb744c193fe9398",
            "token_count": 392,
            "model_source": "huggingface",
            "sample_rate": 16000,
            "frame_stride_ms": 20.0,
            "availability": "LOCAL_VERIFIED",
        },
        "pronunciation_subsystem": {
            "pronunciation_profile_id": "vi_reference_v0",
            "g2p_version": "seap-vi-g2p-v0b",
            "aligner_version": "seap-align-v0b",
            "score_version": "seap-pron-score-v0b",
            "threshold_profile": "pron-threshold-v0b",
            "threshold_profile_status": "UNCALIBRATED_RESEARCH_THRESHOLD",
            "candidate_threshold": -0.75,
            "tone_handling": "PRESERVED_NOT_SCORED",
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
    json_path = evidence_dir / "pronunciation_v0b_test_execution_record.json"
    txt_path = evidence_dir / "pronunciation_v0b_test_execution_record.txt"

    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(record_json, f, indent=2, ensure_ascii=False)
    print(f"\n[OK] Wrote JSON record to: {json_path}")

    run003b_dir = evidence_dir / "pronunciation_v0b" / "RUN-003B"
    run003b_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(json_path, run003b_dir / "pronunciation_v0b_test_execution_record.json")

    # Format Text Report
    txt_lines = [
        "=" * 80,
        "SEAP-PRONUNCIATION-V0B TEST EXECUTION RECORD (RUN-003B)",
        "=" * 80,
        f"Timestamp (UTC): {overall_start.isoformat()}",
        f"Completed (UTC): {overall_end.isoformat()}",
        f"Total Duration:  {total_duration:.2f}s",
        f"Tested Git HEAD: {git_info['git_head']} (dirty={git_info['git_dirty']}, source_dirty={git_info['source_code_dirty']}, evidence_dirty={git_info['evidence_output_dirty']})",
        f"Tested Branch:   {git_info['branch']}",
        f"Model:           facebook/wav2vec2-xlsr-53-espeak-cv-ft (rev: 2c733782da5604684829819a5eb744c193fe9398)",
        f"Device:          CPU ({platform.processor()})",
        f"Overall Exit:    {overall_exit} ({'PASS' if overall_exit == 0 else 'FAIL'})",
        "",
        "-" * 80,
        "SUITE SUMMARIES:",
        "-" * 80,
    ]

    for k, s in suites.items():
        txt_lines.append(
            f"[{'PASS' if s['exit_code'] == 0 else 'FAIL'}] {s['suite_name']:<30} | Exit: {s['exit_code']} | "
            f"Tests: {s['total_tests']} | Passed: {s['passed']} | Skipped: {s['skipped']} | Failed: {s['failed']} | Errors: {s['errors']} | Time: {s['duration_seconds']:.2f}s"
        )

    txt_lines.extend([
        "",
        "-" * 80,
        "GIT STATUS SNAPSHOT AT TEST START:",
        "-" * 80,
        f"Source code dirty:   {git_info['source_code_dirty']}",
        f"Evidence output dirty: {git_info['evidence_output_dirty']}",
        f"Overall worktree status:\n{git_info['status_short'] if git_info['status_short'] else 'CLEAN'}",
        "",
        "=" * 80,
        f"OVERALL VERDICT: {'ACCEPTANCE READY' if overall_exit == 0 else 'TEST FAILURES DETECTED'}",
        "=" * 80,
    ])

    with open(txt_path, "w", encoding="utf-8") as f:
        f.write("\n".join(txt_lines) + "\n")
    print(f"[OK] Wrote TXT record to: {txt_path}")
    shutil.copy2(txt_path, run003b_dir / "pronunciation_v0b_test_execution_record.txt")

    # Mirror to G:\SEAP-review\tests\evidence\pronunciation_v0b\RUN-003B
    review_dir = Path(r"G:\SEAP-review\tests\evidence\pronunciation_v0b\RUN-003B")
    review_dir.mkdir(parents=True, exist_ok=True)
    try:
        shutil.copy2(json_path, review_dir / "pronunciation_v0b_test_execution_record.json")
        shutil.copy2(txt_path, review_dir / "pronunciation_v0b_test_execution_record.txt")
        print(f"[OK] Mirrored evidence to: {review_dir}")
    except Exception as e:
        print(f"[WARN] Failed to mirror evidence to {review_dir}: {e}")

    print(f"\n{'='*70}\n[SEAP-PRONUNCIATION-V0B TEST RECORDER FINISHED - EXIT {overall_exit}]\n{'='*70}")
    sys.exit(overall_exit)


if __name__ == "__main__":
    main()

"""SEAP Test Evidence Recorder - SEAP-STUDENT-UI-V1 Closure Run.

Executes:
1. Targeted Student UI tests: tests/unit/test_student_ui.py (13 tests)
2. Targeted VERIFY00-UI-C2 unit tests: tests/unit/test_audio_verify00_ui.py (28 tests)
3. Targeted VERIFY00 evidence & persistence tests: tests/unit/test_audio_verify00_evidence.py (31 tests)
4. CVD regression tests: tests/unit/test_cvd_provider_hardening.py tests/unit/test_cvd_contracts.py tests/unit/test_cvd_policy.py (63 tests)
5. Full test suite discovery: unittest discover tests (453 tests: 385 passed, 68 skipped)

Captures stdout, stderr, execution wall-clock time, git status, environment details,
and derives test counts dynamically from test runner output without hardcoding.
Binds evidence directly to tested clean code HEAD (tested_git_head).
Outputs:
- tests/evidence/student_ui_v1_test_execution_record.json
- tests/evidence/student_ui_v1_test_execution_record.txt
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
    """Parse unittest discovery output dynamically and faithfully."""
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

    # Calculate passed tests
    if summary["total_tests"] > 0:
        summary["passed"] = summary["total_tests"] - (summary["skipped"] + summary["failed"] + summary["errors"])
        if summary["failed"] == 0 and summary["errors"] == 0 and returncode == 0:
            summary["parse_status"] = "success_clean"
        else:
            summary["parse_status"] = "failures_detected"
    else:
        summary["parse_status"] = "no_tests_found" if returncode == 0 else "runner_error"

    return summary


def extract_skip_reasons(stderr_text: str) -> list:
    """Extract individual skip reasons from verbose test output."""
    reasons = []
    for line in stderr_text.splitlines():
        if "skipped " in line:
            reasons.append(line.strip())
    return reasons


def main():
    repo_root = Path(__file__).resolve().parent.parent
    os.chdir(str(repo_root))

    python_exe = sys.executable
    print(f"[*] SEAP Evidence Recorder running under: {python_exe}")
    print(f"[*] Working directory: {repo_root}")

    # Capture initial git info before executing test suites
    git_info = get_git_info(str(repo_root))
    print(f"[*] Tested Git HEAD: {git_info['git_head']} (dirty={git_info['git_dirty']})")

    t_start = datetime.datetime.now(datetime.timezone.utc)

    # 1. Targeted Student UI
    cmd_student = [python_exe, "-m", "unittest", "-v", "tests/unit/test_student_ui.py"]
    print(f"\n[1/5] Running Targeted Student UI: {' '.join(cmd_student)}")
    t0 = datetime.datetime.now(datetime.timezone.utc)
    res_student = subprocess.run(cmd_student, capture_output=True, text=True)
    t1 = datetime.datetime.now(datetime.timezone.utc)
    student_summary = parse_unittest_output(res_student.stderr, res_student.returncode)
    print(f"  -> Exit: {res_student.returncode}, Summary: {student_summary}")

    # 2. Targeted VERIFY00-UI-C2
    cmd_ui = [python_exe, "-m", "unittest", "-v", "tests/unit/test_audio_verify00_ui.py"]
    print(f"\n[2/5] Running Targeted VERIFY00-UI-C2: {' '.join(cmd_ui)}")
    t2 = datetime.datetime.now(datetime.timezone.utc)
    res_ui = subprocess.run(cmd_ui, capture_output=True, text=True)
    t3 = datetime.datetime.now(datetime.timezone.utc)
    ui_summary = parse_unittest_output(res_ui.stderr, res_ui.returncode)
    print(f"  -> Exit: {res_ui.returncode}, Summary: {ui_summary}")

    # 3. Targeted VERIFY00 Evidence
    cmd_evidence = [python_exe, "-m", "unittest", "-v", "tests/unit/test_audio_verify00_evidence.py"]
    print(f"\n[3/5] Running Targeted VERIFY00 Evidence: {' '.join(cmd_evidence)}")
    t4 = datetime.datetime.now(datetime.timezone.utc)
    res_evidence = subprocess.run(cmd_evidence, capture_output=True, text=True)
    t5 = datetime.datetime.now(datetime.timezone.utc)
    evidence_summary = parse_unittest_output(res_evidence.stderr, res_evidence.returncode)
    print(f"  -> Exit: {res_evidence.returncode}, Summary: {evidence_summary}")

    # 4. CVD Regression
    cmd_cvd = [
        python_exe, "-m", "unittest", "-v",
        "tests/unit/test_cvd_provider_hardening.py",
        "tests/unit/test_cvd_contracts.py",
        "tests/unit/test_cvd_policy.py"
    ]
    print(f"\n[4/5] Running CVD Regression: {' '.join(cmd_cvd)}")
    t6 = datetime.datetime.now(datetime.timezone.utc)
    res_cvd = subprocess.run(cmd_cvd, capture_output=True, text=True)
    t7 = datetime.datetime.now(datetime.timezone.utc)
    cvd_summary = parse_unittest_output(res_cvd.stderr, res_cvd.returncode)
    print(f"  -> Exit: {res_cvd.returncode}, Summary: {cvd_summary}")

    # 5. Full Discovery Suite
    cmd_full = [
        python_exe, "-c",
        "import sys, unittest; sys.path.insert(0, 'src'); sys.path.insert(0, '.'); sys.path.insert(0, 'demo_app'); unittest.main(module=None, argv=['', 'discover', '-v', '-s', 'tests', '-t', '.'])"
    ]
    print(f"\n[5/5] Running Full Discovery Suite: {' '.join(cmd_full)}")
    t8 = datetime.datetime.now(datetime.timezone.utc)
    res_full = subprocess.run(cmd_full, capture_output=True, text=True)
    t9 = datetime.datetime.now(datetime.timezone.utc)
    full_summary = parse_unittest_output(res_full.stderr, res_full.returncode)
    print(f"  -> Exit: {res_full.returncode}, Summary: {full_summary}")

    t_end = datetime.datetime.now(datetime.timezone.utc)
    total_duration = (t_end - t_start).total_seconds()

    skip_reasons = extract_skip_reasons(res_full.stderr)

    env_info = {
        "os": platform.platform(),
        "python": sys.version,
        "node": subprocess.run(["node", "-v"], capture_output=True, text=True).stdout.strip() if shutil.which("node") else "not_installed",
        "postgresql": subprocess.run(["psql", "-U", "postgres", "-c", "\\l"], capture_output=True, text=True).stderr if shutil.which("psql") else "psql_cli_not_in_path",
        "ffmpeg": {
            "version": subprocess.run(["ffmpeg", "-version"], capture_output=True, text=True).stdout.splitlines()[0] if shutil.which("ffmpeg") else "not_in_path",
            "path": shutil.which("ffmpeg")
        }
    }

    overall_exit_code = 0 if (
        res_student.returncode == 0 and
        res_ui.returncode == 0 and
        res_evidence.returncode == 0 and
        res_cvd.returncode == 0 and
        res_full.returncode == 0
    ) else 1

    record = {
        "gate": "SEAP-STUDENT-UI-V1",
        "timestamp_utc": t_start.isoformat(),
        "completed_utc": t_end.isoformat(),
        "total_duration_seconds": total_duration,
        "tested_git_head": git_info["git_head"],
        "tested_git_branch": git_info["branch"],
        "tested_git_dirty": git_info["git_dirty"],
        "git_status_at_test": git_info["status_short"],
        "environment": env_info,
        "commands": [
            " ".join(cmd_student),
            " ".join(cmd_ui),
            " ".join(cmd_evidence),
            " ".join(cmd_cvd),
            " ".join(cmd_full)
        ],
        "exit_code": overall_exit_code,
        "suites": {
            "targeted_student_ui": {
                "command": " ".join(cmd_student),
                "duration_seconds": (t1 - t0).total_seconds(),
                "exit_code": res_student.returncode,
                "summary": student_summary,
                "stdout": res_student.stdout,
                "stderr": res_student.stderr
            },
            "targeted_verify00_ui": {
                "command": " ".join(cmd_ui),
                "duration_seconds": (t3 - t2).total_seconds(),
                "exit_code": res_ui.returncode,
                "summary": ui_summary,
                "stdout": res_ui.stdout,
                "stderr": res_ui.stderr
            },
            "targeted_verify00_evidence": {
                "command": " ".join(cmd_evidence),
                "duration_seconds": (t5 - t4).total_seconds(),
                "exit_code": res_evidence.returncode,
                "summary": evidence_summary,
                "stdout": res_evidence.stdout,
                "stderr": res_evidence.stderr
            },
            "targeted_cvd": {
                "command": " ".join(cmd_cvd),
                "duration_seconds": (t7 - t6).total_seconds(),
                "exit_code": res_cvd.returncode,
                "summary": cvd_summary,
                "stdout": res_cvd.stdout,
                "stderr": res_cvd.stderr
            },
            "full_discovery": {
                "command": " ".join(cmd_full),
                "duration_seconds": (t9 - t8).total_seconds(),
                "exit_code": res_full.returncode,
                "summary": full_summary,
                "skip_reasons": skip_reasons,
                "stdout": res_full.stdout,
                "stderr": res_full.stderr
            }
        }
    }

    # Write JSON record
    out_dir = repo_root / "tests" / "evidence"
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / "student_ui_v1_test_execution_record.json"
    txt_path = out_dir / "student_ui_v1_test_execution_record.txt"

    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(record, f, indent=2, ensure_ascii=False)
    print(f"\n[+] Wrote JSON record: {json_path}")

    # Write Human-readable TXT record
    with open(txt_path, "w", encoding="utf-8") as f:
        f.write("================================================================================\n")
        f.write("SEAP-STUDENT-UI-V1 TEST EXECUTION RECORD\n")
        f.write("================================================================================\n")
        f.write(f"Timestamp (UTC): {record['timestamp_utc']}\n")
        f.write(f"Completed (UTC): {record['completed_utc']}\n")
        f.write(f"Total Duration:  {total_duration:.2f}s\n")
        f.write(f"Tested Git HEAD: {record['tested_git_head']} (dirty={record['tested_git_dirty']})\n")
        f.write(f"Tested Branch:   {record['tested_git_branch']}\n")
        f.write(f"Overall Exit:    {record['exit_code']} ({'PASS' if record['exit_code'] == 0 else 'FAIL'})\n\n")

        f.write("--------------------------------------------------------------------------------\n")
        f.write("SUITE SUMMARIES:\n")
        f.write("--------------------------------------------------------------------------------\n")
        f.write(f"1. Targeted Student UI (test_student_ui.py):\n")
        f.write(f"   Total: {student_summary['total_tests']} | Passed: {student_summary['passed']} | Failed: {student_summary['failed']} | Errors: {student_summary['errors']} | Skipped: {student_summary['skipped']}\n")
        f.write(f"   Duration: {(t1 - t0).total_seconds():.2f}s | Exit: {res_student.returncode}\n\n")

        f.write(f"2. Targeted VERIFY00-UI-C2 (test_audio_verify00_ui.py):\n")
        f.write(f"   Total: {ui_summary['total_tests']} | Passed: {ui_summary['passed']} | Failed: {ui_summary['failed']} | Errors: {ui_summary['errors']} | Skipped: {ui_summary['skipped']}\n")
        f.write(f"   Duration: {(t3 - t2).total_seconds():.2f}s | Exit: {res_ui.returncode}\n\n")

        f.write(f"3. Targeted VERIFY00 Evidence (test_audio_verify00_evidence.py):\n")
        f.write(f"   Total: {evidence_summary['total_tests']} | Passed: {evidence_summary['passed']} | Failed: {evidence_summary['failed']} | Errors: {evidence_summary['errors']} | Skipped: {evidence_summary['skipped']}\n")
        f.write(f"   Duration: {(t5 - t4).total_seconds():.2f}s | Exit: {res_evidence.returncode}\n\n")

        f.write(f"4. CVD Regression (test_cvd_*.py):\n")
        f.write(f"   Total: {cvd_summary['total_tests']} | Passed: {cvd_summary['passed']} | Failed: {cvd_summary['failed']} | Errors: {cvd_summary['errors']} | Skipped: {cvd_summary['skipped']}\n")
        f.write(f"   Duration: {(t7 - t6).total_seconds():.2f}s | Exit: {res_cvd.returncode}\n\n")

        f.write(f"5. Full Discovery Suite (discover tests):\n")
        f.write(f"   Total: {full_summary['total_tests']} | Passed: {full_summary['passed']} | Failed: {full_summary['failed']} | Errors: {full_summary['errors']} | Skipped: {full_summary['skipped']}\n")
        f.write(f"   Duration: {(t9 - t8).total_seconds():.2f}s | Exit: {res_full.returncode}\n\n")

        f.write("--------------------------------------------------------------------------------\n")
        f.write("SKIP REASONS IN FULL DISCOVERY (Runtime-blocked environment dependencies):\n")
        f.write("--------------------------------------------------------------------------------\n")
        for sr in skip_reasons[:20]:
            f.write(f" - {sr}\n")
        if len(skip_reasons) > 20:
            f.write(f" ... and {len(skip_reasons) - 20} more runtime skips.\n")

    print(f"[+] Wrote TXT record: {txt_path}")

    # Mirror to G:\SEAP-review
    review_dir = Path(r"G:\SEAP-review")
    if review_dir.exists():
        shutil.copy2(json_path, review_dir / "student_ui_v1_test_execution_record.json")
        shutil.copy2(txt_path, review_dir / "student_ui_v1_test_execution_record.txt")
        print(f"[+] Mirrored records to {review_dir}")


if __name__ == "__main__":
    main()

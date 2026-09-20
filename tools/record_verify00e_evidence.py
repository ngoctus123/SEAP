"""SEAP Test Evidence Recorder - VERIFY00E Closure Run.

Executes:
1. Targeted unit tests: tests/unit/test_audio_verify00_evidence.py (31 tests)
2. CVD regression tests: tests/unit/test_cvd_provider_hardening.py tests/unit/test_cvd_contracts.py tests/unit/test_cvd_policy.py (63 tests)
3. Full test discovery suite: unittest discover tests (403 tests)
Captures stdout, stderr, execution wall-clock time, git status, environment details,
and derives test counts dynamically from test runner output without hardcoding.
Binds evidence directly to tested clean code HEAD (tested_git_head).
Outputs:
- tests/evidence/verify00e_test_execution_record.json
- tests/evidence/verify00e_test_execution_record.txt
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

    total = summary["total_tests"]
    skipped = summary["skipped"]

    if returncode == 0:
        summary["passed"] = max(0, total - skipped)
        summary["failed"] = 0
        summary["errors"] = 0
        summary["parse_status"] = "success_clean"
    else:
        failed = summary["failed"] if isinstance(summary["failed"], int) else 0
        errors = summary["errors"] if isinstance(summary["errors"], int) else 0
        if failed == 0 and errors == 0:
            summary["failed"] = "unknown"
            summary["errors"] = "unknown"
            summary["passed"] = "unknown"
            summary["parse_status"] = "unparsed_failure"
        else:
            summary["passed"] = max(0, total - skipped - failed - errors)
            summary["parse_status"] = "failure_parsed"

    return summary


def extract_skip_reasons(stderr_text: str) -> list:
    """Extract skip reasons from unittest verbose stderr."""
    skips = []
    for line in stderr_text.splitlines():
        if " ... skipped " in line or line.startswith("skipped "):
            skips.append(line.strip())
    return skips


def main():
    cwd = os.path.abspath(".")
    os_info = platform.platform()
    python_version = sys.version
    git_info = get_git_info(cwd)

    # Node version probe
    try:
        node_version = subprocess.run(["node", "-v"], capture_output=True, text=True).stdout.strip()
    except Exception as e:
        node_version = f"error: {e}"

    # PostgreSQL probe
    try:
        import psycopg2
        pg_conn = psycopg2.connect("postgresql://seap_admin:seap_secure_dev_password_only@127.0.0.1:5432/seap_test")
        with pg_conn.cursor() as cur:
            cur.execute("SELECT version();")
            pg_version = cur.fetchone()[0]
        pg_conn.close()
    except Exception as e:
        pg_version = f"error: {e}"

    # FFmpeg probe
    try:
        import imageio_ffmpeg
        ffmpeg_bin = imageio_ffmpeg.get_ffmpeg_exe()
        ffmpeg_proc = subprocess.run([ffmpeg_bin, "-version"], capture_output=True, text=True)
        ffmpeg_version = ffmpeg_proc.stdout.splitlines()[0] if ffmpeg_proc.stdout else "unknown"
    except Exception as e:
        ffmpeg_bin = "not found"
        ffmpeg_version = f"error: {e}"

    start_overall = datetime.datetime.now(datetime.timezone.utc)

    # Stage 1: Targeted unit tests for VERIFY00E
    cmd_targeted = [
        sys.executable,
        "-m", "unittest", "-v",
        "tests/unit/test_audio_verify00_evidence.py"
    ]
    t0 = datetime.datetime.now(datetime.timezone.utc)
    res_targeted = subprocess.run(cmd_targeted, capture_output=True, text=True, cwd=cwd)
    t1 = datetime.datetime.now(datetime.timezone.utc)
    targeted_summary = parse_unittest_output(res_targeted.stderr, res_targeted.returncode)

    # Stage 2: CVD regression tests
    cmd_cvd = [
        sys.executable,
        "-m", "unittest", "-v",
        "tests/unit/test_cvd_provider_hardening.py",
        "tests/unit/test_cvd_contracts.py",
        "tests/unit/test_cvd_policy.py"
    ]
    t2 = datetime.datetime.now(datetime.timezone.utc)
    res_cvd = subprocess.run(cmd_cvd, capture_output=True, text=True, cwd=cwd)
    t3 = datetime.datetime.now(datetime.timezone.utc)
    cvd_summary = parse_unittest_output(res_cvd.stderr, res_cvd.returncode)

    # Stage 3: Full test suite discovery
    cmd_full = [
        sys.executable,
        "-c",
        "import sys, unittest; "
        "sys.path.insert(0, 'src'); "
        "sys.path.insert(0, '.'); "
        "sys.path.insert(0, 'demo_app'); "
        "unittest.main(module=None, argv=['', 'discover', '-v', '-s', 'tests', '-t', '.'])"
    ]
    t4 = datetime.datetime.now(datetime.timezone.utc)
    res_full = subprocess.run(cmd_full, capture_output=True, text=True, cwd=cwd)
    t5 = datetime.datetime.now(datetime.timezone.utc)
    full_summary = parse_unittest_output(res_full.stderr, res_full.returncode)
    skip_reasons = extract_skip_reasons(res_full.stderr)

    end_overall = datetime.datetime.now(datetime.timezone.utc)

    overall_exit_code = 0 if (res_targeted.returncode == 0 and res_cvd.returncode == 0 and res_full.returncode == 0) else 1

    record = {
        "gate": "SEAP-AUDIO-VERIFY00E",
        "timestamp_utc": start_overall.isoformat(),
        "completed_utc": end_overall.isoformat(),
        "total_duration_seconds": (end_overall - start_overall).total_seconds(),
        "tested_git_head": git_info["git_head"],
        "tested_git_branch": git_info["branch"],
        "tested_git_dirty": git_info["git_dirty"],
        "git_status_at_test": git_info["status_short"],
        "environment": {
            "os": os_info,
            "python": python_version,
            "node": node_version,
            "postgresql": pg_version,
            "ffmpeg": {
                "version": ffmpeg_version,
                "path": ffmpeg_bin,
            },
        },
        "commands": [
            " ".join(cmd_targeted),
            " ".join(cmd_cvd),
            " ".join(cmd_full)
        ],
        "exit_code": overall_exit_code,
        "test_counts": {
            "full_suite": full_summary,
            "targeted_verify00e": targeted_summary,
            "cvd_regression": cvd_summary
        },
        "skip_reasons": skip_reasons,
        "execution_details": {
            "targeted": {
                "duration_seconds": (t1 - t0).total_seconds(),
                "exit_code": res_targeted.returncode,
                "summary": targeted_summary,
                "stdout": res_targeted.stdout,
                "stderr": res_targeted.stderr
            },
            "cvd_regression": {
                "duration_seconds": (t3 - t2).total_seconds(),
                "exit_code": res_cvd.returncode,
                "summary": cvd_summary,
                "stdout": res_cvd.stdout,
                "stderr": res_cvd.stderr
            },
            "full_suite": {
                "duration_seconds": (t5 - t4).total_seconds(),
                "exit_code": res_full.returncode,
                "summary": full_summary,
                "stdout": res_full.stdout,
                "stderr": res_full.stderr
            }
        }
    }

    out_dir = os.path.join(cwd, "tests", "evidence")
    os.makedirs(out_dir, exist_ok=True)

    prefix = "verify00e"
    json_path = os.path.join(out_dir, f"{prefix}_test_execution_record.json")
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(record, f, indent=2)

    txt_path = os.path.join(out_dir, f"{prefix}_test_execution_record.txt")
    with open(txt_path, "w", encoding="utf-8") as f:
        f.write(f"=== SEAP TEST EXECUTION RECORD - {prefix.upper()} ===\n")
        f.write(f"Gate: {record['gate']}\n")
        f.write(f"Timestamp UTC: {start_overall.isoformat()}\n")
        f.write(f"Completed UTC: {end_overall.isoformat()}\n")
        f.write(f"Total Duration: {(end_overall - start_overall).total_seconds():.3f}s\n")
        f.write(f"Tested Git HEAD: {git_info['git_head']}\n")
        f.write(f"Tested Git Branch: {git_info['branch']}\n")
        f.write(f"Tested Git Dirty: {git_info['git_dirty']}\n")
        f.write(f"OS: {os_info}\n")
        f.write(f"Python: {python_version}\n")
        f.write(f"Node: {node_version}\n")
        f.write(f"PostgreSQL: {pg_version}\n")
        f.write(f"FFmpeg: {ffmpeg_version}\n")
        f.write(f"Exit Code: {overall_exit_code}\n\n")

        f.write("=== TARGETED VERIFY00E UNIT TESTS ===\n")
        f.write(f"Command: {' '.join(cmd_targeted)}\n")
        f.write(f"Exit Code: {res_targeted.returncode}\n")
        f.write(
            f"Summary: {targeted_summary['total_tests']} total, "
            f"{targeted_summary['passed']} passed, "
            f"{targeted_summary['skipped']} skipped, "
            f"{targeted_summary['failed']} failed, "
            f"{targeted_summary['errors']} errors\n\n"
        )

        f.write("=== CVD REGRESSION TESTS ===\n")
        f.write(f"Command: {' '.join(cmd_cvd)}\n")
        f.write(f"Exit Code: {res_cvd.returncode}\n")
        f.write(
            f"Summary: {cvd_summary['total_tests']} total, "
            f"{cvd_summary['passed']} passed, "
            f"{cvd_summary['skipped']} skipped, "
            f"{cvd_summary['failed']} failed, "
            f"{cvd_summary['errors']} errors\n\n"
        )

        f.write("=== FULL SUITE DISCOVERY ===\n")
        f.write(f"Command: {' '.join(cmd_full)}\n")
        f.write(f"Exit Code: {res_full.returncode}\n")
        f.write(
            f"Summary: {full_summary['total_tests']} total, "
            f"{full_summary['passed']} passed, "
            f"{full_summary['skipped']} skipped, "
            f"{full_summary['failed']} failed, "
            f"{full_summary['errors']} errors\n"
        )
        if skip_reasons:
            f.write(f"Skip Reasons ({len(skip_reasons)}):\n")
            for sr in skip_reasons:
                f.write(f"  - {sr}\n")
        f.write("\n")

        f.write("=== TARGETED STDERR (FULL) ===\n")
        f.write(res_targeted.stderr or "(empty)\n")
        f.write("\n=== CVD REGRESSION STDERR (FULL) ===\n")
        f.write(res_cvd.stderr or "(empty)\n")
        f.write("\n=== FULL SUITE STDERR (FULL) ===\n")
        f.write(res_full.stderr or "(empty)\n")

    print(f"[OK] Test evidence recorded to tests/evidence/{prefix}_test_execution_record.[json|txt]")
    print(f"[OK] Exit code: {overall_exit_code}")
    print(
        f"[OK] Targeted: {targeted_summary['total_tests']} total, {targeted_summary['passed']} passed, {targeted_summary['failed']} failed, {targeted_summary['errors']} errors"
    )
    print(
        f"[OK] CVD: {cvd_summary['total_tests']} total, {cvd_summary['passed']} passed, {cvd_summary['failed']} failed, {cvd_summary['errors']} errors"
    )
    print(
        f"[OK] Full: {full_summary['total_tests']} total, {full_summary['passed']} passed, {full_summary['skipped']} skipped, {full_summary['failed']} failed, {full_summary['errors']} errors"
    )

    # Mirror to G:\\SEAP-review if available
    review_dir = r"G:\SEAP-review"
    if os.path.isdir(review_dir):
        try:
            shutil.copy2(json_path, os.path.join(review_dir, f"{prefix}_test_execution_record.json"))
            shutil.copy2(txt_path, os.path.join(review_dir, f"{prefix}_test_execution_record.txt"))
            print(f"[OK] Mirrored evidence files to {review_dir}")
        except Exception as e:
            print(f"[WARN] Failed to mirror to {review_dir}: {e}")

    return overall_exit_code


if __name__ == "__main__":
    sys.exit(main())

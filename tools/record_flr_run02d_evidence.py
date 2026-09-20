"""SEAP Test Evidence Recorder - FLR-RUN02D Security-Order Closure.

Executes the full test suite on Python 3.11 with PostgreSQL 16 active.
Captures stdout, stderr, execution wall-clock time, and derives test counts
dynamically from stderr without hardcoding defaults.
Outputs both flr_run02d_test_execution_record.json and .txt, mirrored to G:\\SEAP-review.
"""

import datetime
import json
import os
import platform
import re
import shutil
import subprocess
import sys


def parse_unittest_output(stderr_text: str, returncode: int) -> dict:
    """Parse unittest discovery output robustly and truthfully."""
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

    # Total tests
    m_total = re.search(r"Ran (\d+) tests in", stderr_text)
    if m_total:
        summary["total_tests"] = int(m_total.group(1))

    # Skipped
    m_skip = re.search(r"skipped=(\d+)", stderr_text)
    if m_skip:
        summary["skipped"] = int(m_skip.group(1))

    # Failures
    m_fail = re.search(r"failures=(\d+)", stderr_text)
    if m_fail:
        summary["failed"] = int(m_fail.group(1))

    # Errors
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
        failed = summary["failed"]
        errors = summary["errors"]
        if failed == 0 and errors == 0:
            summary["failed"] = "unknown"
            summary["errors"] = "unknown"
            summary["passed"] = "unknown"
            summary["parse_status"] = "unparsed_failure"
        else:
            summary["passed"] = max(0, total - skipped - failed - errors)
            summary["parse_status"] = "failure_parsed"

    return summary


def main():
    cwd = os.path.abspath(".")
    os_info = platform.platform()
    python_version = sys.version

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

    # Execute test runner command
    cmd = [
        sys.executable,
        "-c",
        "import sys, unittest; "
        "sys.path.insert(0, 'src'); "
        "sys.path.insert(0, '.'); "
        "sys.path.insert(0, 'demo_app'); "
        "unittest.main(module=None, argv=['', 'discover', '-v', '-s', 'tests', '-t', '.'])"
    ]

    start_time = datetime.datetime.now(datetime.timezone.utc)
    res = subprocess.run(cmd, capture_output=True, text=True, cwd=cwd)
    end_time = datetime.datetime.now(datetime.timezone.utc)
    duration = (end_time - start_time).total_seconds()

    parsed_summary = parse_unittest_output(res.stderr, res.returncode)

    record = {
        "timestamp_utc": start_time.isoformat(),
        "completed_utc": end_time.isoformat(),
        "duration_seconds": duration,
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
        "command": " ".join(cmd),
        "exit_code": res.returncode,
        "summary": parsed_summary,
        "stdout": res.stdout,
        "stderr": res.stderr,
    }

    out_dir = os.path.join(cwd, "tests", "evidence")
    os.makedirs(out_dir, exist_ok=True)

    prefix = "flr_run02d"
    json_path = os.path.join(out_dir, f"{prefix}_test_execution_record.json")
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(record, f, indent=2)

    txt_path = os.path.join(out_dir, f"{prefix}_test_execution_record.txt")
    with open(txt_path, "w", encoding="utf-8") as f:
        f.write(f"=== SEAP TEST EXECUTION RECORD - {prefix.upper()} ===\n")
        f.write(f"Timestamp UTC: {start_time.isoformat()}\n")
        f.write(f"Completed UTC: {end_time.isoformat()}\n")
        f.write(f"Duration: {duration:.3f}s\n")
        f.write(f"OS: {os_info}\n")
        f.write(f"Python: {python_version}\n")
        f.write(f"Node: {node_version}\n")
        f.write(f"PostgreSQL: {pg_version}\n")
        f.write(f"FFmpeg: {ffmpeg_version}\n")
        f.write(f"Test Runner: unittest discovery\n")
        f.write(f"Command: {record['command']}\n")
        f.write(f"Exit Code: {res.returncode}\n")
        f.write(f"Parse Status: {parsed_summary['parse_status']}\n")
        f.write(
            f"Summary: {parsed_summary['total_tests']} total, "
            f"{parsed_summary['passed']} passed, "
            f"{parsed_summary['skipped']} skipped, "
            f"{parsed_summary['failed']} failed, "
            f"{parsed_summary['errors']} errors\n\n"
        )
        f.write("=== STDOUT ===\n")
        f.write(res.stdout or "(empty)\n")
        f.write("\n=== STDERR ===\n")
        f.write(res.stderr or "(empty)\n")

    print(f"[OK] Test evidence recorded to tests/evidence/{prefix}_test_execution_record.[json|txt]")
    print(f"[OK] Exit code: {res.returncode}")
    print(
        f"[OK] Summary: {parsed_summary['total_tests']} total, "
        f"{parsed_summary['passed']} passed, "
        f"{parsed_summary['skipped']} skipped, "
        f"{parsed_summary['failed']} failed, "
        f"{parsed_summary['errors']} errors"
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

    return res.returncode


if __name__ == "__main__":
    sys.exit(main())

"""SEAP Test Evidence Recorder - Run 06 Closure.

Executes the full test suite on Python 3.11 with Node & FFmpeg environment probes.
Captures stdout, stderr, execution wall-clock time, and derives test counts
dynamically from stderr without hardcoding defaults.
"""

import datetime
import json
import os
import platform
import re
import subprocess
import sys


def parse_unittest_output(stderr_text: str, returncode: int) -> dict:
    """Parse unittest discovery output robustly and truthfully.
    
    Parses:
    - total_tests: from "Ran (\\d+) tests in"
    - skipped: from "skipped=(\\d+)"
    - failures: from "failures=(\\d+)"
    - errors: from "errors=(\\d+)"
    
    Defaults: 0 for all counts.
    If suite failed (returncode != 0) but neither failures nor errors could be found
    in stderr, marks parse_status as 'unparsed_failure' and sets failed/errors to 'unknown'
    rather than fabricating 0.
    """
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

    # FFmpeg capability probe
    try:
        import imageio_ffmpeg
        ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()
        ffmpeg_v_res = subprocess.run([ffmpeg_exe, "-version"], capture_output=True, text=True)
        ffmpeg_version = ffmpeg_v_res.stdout.splitlines()[0] if ffmpeg_v_res.stdout else "unknown"
        dec_res = subprocess.run([ffmpeg_exe, "-decoders"], capture_output=True, text=True)
        opus_decoder = "opus" in dec_res.stdout
        demux_res = subprocess.run([ffmpeg_exe, "-demuxers"], capture_output=True, text=True)
        webm_demuxer = ("matroska,webm" in demux_res.stdout) or ("matroska" in demux_res.stdout)
    except Exception as e:
        ffmpeg_exe = "not_found"
        ffmpeg_version = f"error: {e}"
        opus_decoder = False
        webm_demuxer = False

    env_info = {
        "os": os_info,
        "python": python_version,
        "node": node_version,
        "ffmpeg_path": ffmpeg_exe,
        "ffmpeg_version": ffmpeg_version,
        "ffmpeg_opus_decoder": opus_decoder,
        "ffmpeg_webm_demuxer": webm_demuxer,
        "codex_harness_status": "NOT AVAILABLE (Repo-local evidence only; no execution records in this workspace)",
        "test_runner": "unittest discovery",
        "cwd": cwd
    }

    test_cmd = [
        sys.executable,
        "-c",
        "import sys, unittest; sys.path.insert(0, 'src'); sys.path.insert(0, '.'); sys.path.insert(0, 'demo_app'); unittest.main(module=None, argv=['', 'discover', '-v', '-s', 'tests', '-t', '.'])"
    ]

    t_start = datetime.datetime.now(datetime.timezone.utc)
    proc = subprocess.run(test_cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8")
    t_end = datetime.datetime.now(datetime.timezone.utc)
    duration = (t_end - t_start).total_seconds()

    summary = parse_unittest_output(proc.stderr, proc.returncode)

    record = {
        "suite": "SEAP Full Test Suite",
        "run": "Run 06",
        "timestamp_utc": t_start.isoformat(),
        "completed_at_utc": t_end.isoformat(),
        "duration_seconds": round(duration, 3),
        "environment": env_info,
        "test_runner": "unittest discovery",
        "command": 'python -c "import sys, unittest; sys.path.insert(0, \'src\'); sys.path.insert(0, \'.\'); sys.path.insert(0, \'demo_app\'); unittest.main(module=None, argv=[\'\', \'discover\', \'-v\', \'-s\', \'tests\', \'-t\', \'.\'])"',
        "exit_code": proc.returncode,
        "summary": summary,
        "stdout": proc.stdout,
        "stderr": proc.stderr
    }

    os.makedirs("tests/evidence", exist_ok=True)
    with open("tests/evidence/run06_test_execution_record.json", "w", encoding="utf-8") as f:
        json.dump(record, f, indent=2)

    with open("tests/evidence/run06_test_execution_record.txt", "w", encoding="utf-8") as f:
        f.write("=== SEAP TEST EXECUTION RECORD - RUN 06 ===\n")
        f.write(f"Timestamp UTC: {record['timestamp_utc']}\n")
        f.write(f"Completed UTC: {record['completed_at_utc']}\n")
        f.write(f"Duration: {record['duration_seconds']}s\n")
        f.write(f"OS: {env_info['os']}\n")
        f.write(f"Python: {env_info['python']}\n")
        f.write(f"Node: {env_info['node']}\n")
        f.write(f"FFmpeg: {env_info['ffmpeg_version']}\n")
        f.write(f"FFmpeg Path: {env_info['ffmpeg_path']}\n")
        f.write(f"FFmpeg Opus Decoder: {env_info['ffmpeg_opus_decoder']}\n")
        f.write(f"FFmpeg WebM Demuxer: {env_info['ffmpeg_webm_demuxer']}\n")
        f.write(f"Test Runner: {env_info['test_runner']}\n")
        f.write(f"Command: {record['command']}\n")
        f.write(f"Exit Code: {record['exit_code']}\n")
        f.write(f"Parse Status: {summary['parse_status']}\n")
        f.write(f"Summary: {summary['total_tests']} total, {summary['passed']} passed, {summary['skipped']} skipped, {summary['failed']} failed, {summary['errors']} errors\n\n")
        f.write("=== STDOUT ===\n")
        f.write(record["stdout"])
        f.write("\n=== STDERR ===\n")
        f.write(record["stderr"])
        f.write("\n=== END OF RECORD ===\n")

    print(f"[+] Run 06 evidence recorded successfully: {summary['total_tests']} total, {summary['passed']} passed, {summary['skipped']} skipped, {summary['failed']} failed, {summary['errors']} errors (Exit Code: {proc.returncode})")


if __name__ == "__main__":
    main()

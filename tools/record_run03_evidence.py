import sys
import subprocess
import json
import datetime
import platform
import os

start_t = datetime.datetime.now(datetime.timezone.utc)
runner_code = "import sys, unittest; sys.path.insert(0, 'src'); sys.path.insert(0, '.'); sys.path.insert(0, 'demo_app'); unittest.main(module=None, argv=['', 'discover', '-v', '-s', 'tests', '-t', '.'])"
cmd = [sys.executable, "-c", runner_code]

proc = subprocess.run(cmd, capture_output=True, text=True, cwd=os.getcwd())
end_t = datetime.datetime.now(datetime.timezone.utc)

record_data = {
    "suite": "SEAP Full Test Suite",
    "run": "Run 03",
    "timestamp_utc": start_t.isoformat(),
    "completed_at_utc": end_t.isoformat(),
    "duration_seconds": round((end_t - start_t).total_seconds(), 3),
    "environment": {
        "os": platform.platform(),
        "python": sys.version,
        "cwd": os.getcwd()
    },
    "command": f"python -c \"{runner_code}\"",
    "exit_code": proc.returncode,
    "stdout": proc.stdout,
    "stderr": proc.stderr
}

os.makedirs("tests/evidence", exist_ok=True)
with open("tests/evidence/run03_test_execution_record.json", "w", encoding="utf-8") as f:
    json.dump(record_data, f, indent=2)

with open("tests/evidence/run03_test_execution_record.txt", "w", encoding="utf-8") as f:
    f.write("======================================================================\n")
    f.write("SEAP FULL TEST SUITE EXECUTION RECORD - RUN 03\n")
    f.write("======================================================================\n")
    f.write(f"Timestamp (UTC): {start_t.isoformat()}\n")
    f.write(f"Duration:        {record_data['duration_seconds']}s\n")
    f.write(f"Python Version:  {sys.version.split()[0]}\n")
    f.write(f"Platform:        {platform.platform()}\n")
    f.write(f"Exit Code:       {proc.returncode}\n")
    f.write(f"Command:         python -c \"...\"\n")
    f.write("======================================================================\n\n")
    f.write("--- STANDARD OUTPUT ---\n")
    f.write(proc.stdout + "\n\n")
    f.write("--- STANDARD ERROR ---\n")
    f.write(proc.stderr + "\n")

print(f"[+] Execution record written: tests/evidence/run03_test_execution_record.txt (Exit Code: {proc.returncode})")

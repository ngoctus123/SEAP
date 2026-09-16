#!/bin/bash
set -o pipefail

REPO_DIR="/mnt/g/NCKH_SEAP"
EVIDENCE_DIR="$REPO_DIR/docs/handoffs/evidence/g1-4"
mkdir -p "$EVIDENCE_DIR"

export TEST_DATABASE_URL="postgresql://seap_admin:seap_secure_dev_password_only@127.0.0.1:5432/seap_test"
export TEST_APP_DATABASE_URL="postgresql://seap_app_user:seap_app_dev_password_only@127.0.0.1:5432/seap_test"
export TEST_CELERY_BROKER_URL="amqp://seap_broker:seap_broker_dev_pass_only@127.0.0.1:5672/seap_test"

VENV_DIR="/home/seap/.venvs/seap-g1-audit"
PYTHON_EXEC="$VENV_DIR/bin/python"
PIP_EXEC="$VENV_DIR/bin/pip"

# Step 0: Ensure services & pre telemetry
if ! sudo service postgresql status >/dev/null 2>&1; then
    sudo service postgresql start
fi
if ! sudo rabbitmqctl ping >/dev/null 2>&1; then
    sudo service rabbitmq-server start
fi

{
  echo "Timestamp_UTC: $(date -u +"%Y-%m-%dT%H:%M:%SZ")"
  echo "Kernel: $(uname -a)"
  echo "Distro: $(cat /etc/os-release | grep PRETTY_NAME)"
  echo "--- Memory ---"
  free -m
  echo "--- Services ---"
  sudo service postgresql status || true
  sudo rabbitmqctl ping || true
  echo "PG_PID=$(pgrep -f 'postgres: 16/main' | head -n 1 || echo 'N/A')"
  echo "RABBIT_PID=$(pgrep -f 'beam.smp.*rabbit' | head -n 1 || echo 'N/A')"
} > "$EVIDENCE_DIR/telemetry_pre.txt"
echo "Step 0 exit code: $?"

# Step 1: Python environment and pip check
echo "Python: $($PYTHON_EXEC --version 2>&1) at $PYTHON_EXEC" > "$EVIDENCE_DIR/python_env.txt"
$PIP_EXEC check > "$EVIDENCE_DIR/pip_check.txt" 2>&1
echo "Step 1 (pip check) exit code: $?"

# Step 2: File integrity hashes
python3 - << 'EOF_HASH' > "$EVIDENCE_DIR/file_hashes.json"
import hashlib
import json
import os

base_dir = "/mnt/g/NCKH_SEAP"
files = [
    "deploy/requirements.lock",
    "deploy/resolution_report.json",
    "deploy/resolution_additions.json",
    "migrations/001_g1_core_schema.sql",
    "migrations/versions/001_g1_core_schema.py",
    "migrations/002_g1_auth_identity_and_rls.sql",
    "migrations/versions/002_g1_auth_identity_and_rls.py",
    "migrations/env.py",
    "pyproject.toml",
    "src/seap/auth/exceptions.py",
    "src/seap/auth/principal.py",
    "src/seap/auth/jwt_verifier.py",
    "src/seap/auth/resource_authorizer.py",
    "src/seap/auth/tenant_context.py",
    "tests/unit/test_g1_domain_state_machine.py",
    "tests/unit/test_g1_migration_schema.py",
    "tests/unit/test_g1_auth_jwt.py",
    "tests/unit/test_g1_resource_authorization.py",
    "tests/integration/test_g1_pg_broker_integration.py",
    "tests/integration/test_g1_auth_rls_integration.py",
]
res = {}
for f in files:
    p = os.path.join(base_dir, f)
    if os.path.exists(p):
        with open(p, "rb") as fp:
            content = fp.read()
            res[f] = {
                "sha256": hashlib.sha256(content).hexdigest(),
                "size_bytes": len(content)
            }
print(json.dumps(res, indent=2))
EOF_HASH
echo "Step 2 (hashes) exit code: $?"

# Step 3: Run all unit tests
cd "$REPO_DIR"
echo "=== RUNNING ALL G1 + G1.4 UNIT TESTS ==="
$PYTHON_EXEC -m unittest discover -s tests/unit -p "test_g1_*.py" -v > "$EVIDENCE_DIR/unit_tests.log" 2>&1
echo "Unit exit code: $?"
tail -n 35 "$EVIDENCE_DIR/unit_tests.log"

# Step 4: Mid telemetry
{
  echo "Timestamp_UTC: $(date -u +"%Y-%m-%dT%H:%M:%SZ")"
  echo "Type: Point-in-time snapshot between unit and integration test executions"
  free -m
} > "$EVIDENCE_DIR/telemetry_mid.txt"

# Step 5: Run integration tests
echo "=== RUNNING INTEGRATION TESTS (G1.3 BROKER + G1.4 RLS) ==="
$PYTHON_EXEC -m unittest discover -s tests/integration -p "test_g1_*.py" -v > "$EVIDENCE_DIR/integration_raw.log" 2>&1
echo "Integration exit code: $?"

sed 's/seap_secure_dev_password_only/********/g; s/seap_app_dev_password_only/********/g; s/seap_broker_dev_pass_only/********/g' "$EVIDENCE_DIR/integration_raw.log" > "$EVIDENCE_DIR/integration_tests.log"
rm -f "$EVIDENCE_DIR/integration_raw.log"
cat "$EVIDENCE_DIR/integration_tests.log"

# Step 6: Schema cleanup verification (no || true)
SCHEMA_QUERY="SELECT schema_name FROM information_schema.schemata WHERE schema_name LIKE 'seap_test_run_%';"
REMAINING_OUTPUT=$(PGPASSWORD=seap_secure_dev_password_only psql -h 127.0.0.1 -U seap_admin -d seap_test -t -A -c "$SCHEMA_QUERY" 2>&1)
PSQL_EXIT=$?

if [ $PSQL_EXIT -ne 0 ]; then
    echo "FAILED: psql query failed with exit code $PSQL_EXIT. Output: $REMAINING_OUTPUT" > "$EVIDENCE_DIR/schema_cleanup_verification.txt"
elif [ -n "$REMAINING_OUTPUT" ]; then
    echo "FAILED: Remaining schemas detected: $REMAINING_OUTPUT" > "$EVIDENCE_DIR/schema_cleanup_verification.txt"
else
    echo "SUCCESS: 0 test schemas remain in seap_test. Harness cleanup verified!" > "$EVIDENCE_DIR/schema_cleanup_verification.txt"
fi
cat "$EVIDENCE_DIR/schema_cleanup_verification.txt"

# Step 7: Post telemetry
{
  echo "Timestamp_UTC: $(date -u +"%Y-%m-%dT%H:%M:%SZ")"
  echo "--- Memory ---"
  free -m
  echo "--- VMStat ---"
  vmstat 1 2
  echo "--- Kernel OOM Detection ---"
  DMESG_LOG=$(sudo dmesg 2>&1 || true)
  if echo "$DMESG_LOG" | grep -i -E "permission denied|not permitted" >/dev/null 2>&1; then
      echo "WARNING: dmesg read restricted. Kernel OOM cannot be verified via dmesg."
  elif echo "$DMESG_LOG" | grep -i -E "oom|out of memory|killed process" >/dev/null 2>&1; then
      echo "ALERT: Kernel OOM events detected in dmesg log!"
  else
      echo "CLEAN: No kernel OOM events detected in available kernel buffer."
  fi
  echo "--- Service Status ---"
  sudo service postgresql status || true
  sudo rabbitmqctl ping || true
  echo "FINAL_PG_PID=$(pgrep -f 'postgres: 16/main' | head -n 1 || echo 'N/A')"
  echo "FINAL_RABBIT_PID=$(pgrep -f 'beam.smp.*rabbit' | head -n 1 || echo 'N/A')"
} > "$EVIDENCE_DIR/telemetry_post.txt"
cat "$EVIDENCE_DIR/telemetry_post.txt"

echo "ALL G1.4 AUDIT STEPS COMPLETED AT $(date -u +"%Y-%m-%dT%H:%M:%SZ")"

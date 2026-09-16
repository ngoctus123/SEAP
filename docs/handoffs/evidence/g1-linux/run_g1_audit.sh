#!/bin/bash
# ==============================================================================
# SEAP G1 & G1.4 Audit & Verification Script (Hardened Reproducible Blueprint)
# Architecture: Speech Evidence Assessment Platform (SEAP)
# Target Distro: Debian 12 (bookworm) / WSL2 Linux Native
# Security: ZERO hardcoded credentials. All secrets provided via environment variables.
# Reliability: Individual exit code tracking, strict schema verification, safe venv isolation.
# ==============================================================================

set -o pipefail

REPO_DIR="${REPO_DIR:-/mnt/g/NCKH_SEAP}"
RUN_ID="${RUN_ID:-run-$(date -u +%Y%m%d_%H%M%S)}"
EVIDENCE_DIR="${EVIDENCE_DIR:-$REPO_DIR/docs/handoffs/evidence/g1-4/$RUN_ID}"

if [ -d "$EVIDENCE_DIR" ]; then
    echo "ERROR: EVIDENCE_DIR already exists: $EVIDENCE_DIR (refusing to overwrite)." >&2
    exit 1
fi
mkdir -p "$EVIDENCE_DIR"
echo "Logging evidence to: $EVIDENCE_DIR"

echo "=== STEP 0: ENSURE SERVICES STARTED & PRE-TEST TELEMETRY ==="
if ! sudo service postgresql status >/dev/null 2>&1; then
    sudo service postgresql start
fi

if ! sudo rabbitmqctl ping >/dev/null 2>&1; then
    sudo service rabbitmq-server start
fi

# Explicit service health verification without || true
sudo service postgresql status > "$EVIDENCE_DIR/pg_status_pre.txt" 2>&1
PG_PRE_EXIT=$?
sudo rabbitmqctl ping > "$EVIDENCE_DIR/rabbit_status_pre.txt" 2>&1
RABBIT_PRE_EXIT=$?

{
  echo "Timestamp_UTC: $(date -u +"%Y-%m-%dT%H:%M:%SZ")"
  echo "Kernel: $(uname -a)"
  echo "Distro: $(cat /etc/os-release | grep PRETTY_NAME)"
  echo "--- Memory ---"
  free -m
  echo "--- VMStat ---"
  vmstat 1 2
  echo "--- Service Health Pre ---"
  echo "Postgres_status_exit=$PG_PRE_EXIT"
  cat "$EVIDENCE_DIR/pg_status_pre.txt"
  echo "RabbitMQ_ping_exit=$RABBIT_PRE_EXIT"
  cat "$EVIDENCE_DIR/rabbit_status_pre.txt"
  echo "PG_PID=$(pgrep -f 'postgres: 16/main' | head -n 1 || echo 'N/A')"
  echo "RABBIT_PID=$(pgrep -f 'beam.smp.*rabbit' | head -n 1 || echo 'N/A')"
} > "$EVIDENCE_DIR/telemetry_pre.txt"

if [ $PG_PRE_EXIT -ne 0 ] || [ $RABBIT_PRE_EXIT -ne 0 ]; then
    STEP0_EXIT=1
else
    STEP0_EXIT=0
fi
echo "Step 0 exit code: $STEP0_EXIT (PG=$PG_PRE_EXIT, Rabbit=$RABBIT_PRE_EXIT)"
cat "$EVIDENCE_DIR/telemetry_pre.txt"

echo ""
echo "=== STEP 1: CLEAN VENV & DEPENDENCY VERIFICATION (G1.1) ==="
# Safe venv path handling: never destructive rm -rf from arbitrary env vars
DEFAULT_VENV="/home/seap/.venvs/seap-g1-audit"
VENV_DIR="${VENV_DIR:-$DEFAULT_VENV}"

VENV_CREATE_EXIT=0
LOCK_INSTALL_EXIT=0
PROJECT_INSTALL_EXIT=0

if [ ! -d "$VENV_DIR" ]; then
    echo "Creating new virtualenv at $VENV_DIR..."
    /usr/bin/python3.11 -m venv "$VENV_DIR"
    VENV_CREATE_EXIT=$?
    if [ $VENV_CREATE_EXIT -ne 0 ]; then
        echo "ERROR: Failed to create virtualenv at $VENV_DIR" >&2
        exit $VENV_CREATE_EXIT
    fi

    PYTHON_EXEC="$VENV_DIR/bin/python"
    PIP_EXEC="$VENV_DIR/bin/pip"
    echo "Python: $($PYTHON_EXEC --version 2>&1) at $PYTHON_EXEC" > "$EVIDENCE_DIR/python_env.txt"

    echo "Installing lock dependencies from deploy/requirements.lock..."
    $PIP_EXEC install --no-cache-dir -r "$REPO_DIR/deploy/requirements.lock" > "$EVIDENCE_DIR/pip_install_lock.log" 2>&1
    LOCK_INSTALL_EXIT=$?

    echo "Installing project in editable mode with --no-deps -e . ..."
    $PIP_EXEC install --no-deps -e "$REPO_DIR" > "$EVIDENCE_DIR/pip_install_project.log" 2>&1
    PROJECT_INSTALL_EXIT=$?
else
    echo "Using existing verified virtualenv at $VENV_DIR (refusing to overwrite or delete)."
    PYTHON_EXEC="$VENV_DIR/bin/python"
    PIP_EXEC="$VENV_DIR/bin/pip"
    echo "Python: $($PYTHON_EXEC --version 2>&1) at $PYTHON_EXEC" > "$EVIDENCE_DIR/python_env.txt"
fi

echo "Verifying pip check..."
$PIP_EXEC check > "$EVIDENCE_DIR/pip_check.txt" 2>&1
PIP_CHECK_EXIT=$?

if [ "$VENV_CREATE_EXIT" -ne 0 ] || [ "$LOCK_INSTALL_EXIT" -ne 0 ] || [ "$PROJECT_INSTALL_EXIT" -ne 0 ] || [ "$PIP_CHECK_EXIT" -ne 0 ]; then
    STEP1_EXIT=1
else
    STEP1_EXIT=0
fi
echo "Step 1 exit code: $STEP1_EXIT (venv_create=$VENV_CREATE_EXIT, lock_install=$LOCK_INSTALL_EXIT, project_install=$PROJECT_INSTALL_EXIT, pip_check=$PIP_CHECK_EXIT)"
cat "$EVIDENCE_DIR/pip_check.txt"

$PIP_EXEC list --format=json > "$EVIDENCE_DIR/pip_list.json"
$PIP_EXEC list --format=freeze > "$EVIDENCE_DIR/pip_freeze.txt"

echo ""
echo "=== STEP 2: FILE INTEGRITY & SHA-256 HASHES ==="
python3 - << 'EOF_HASH' > "$EVIDENCE_DIR/file_hashes.json"
import hashlib
import json
import os
import sys

base_dir = os.environ.get("REPO_DIR", "/mnt/g/NCKH_SEAP")
files = [
    "deploy/requirements.lock",
    "deploy/resolution_report.json",
    "deploy/resolution_additions.json",
    "src/seap/domain/enums.py",
    "src/seap/domain/entities.py",
    "src/seap/domain/state_machine.py",
    "src/seap/auth/__init__.py",
    "src/seap/auth/exceptions.py",
    "src/seap/auth/principal.py",
    "src/seap/auth/jwt_verifier.py",
    "src/seap/auth/resource_authorizer.py",
    "src/seap/auth/tenant_context.py",
    "src/seap/auth/identity_resolver.py",
    "src/seap/auth/authorization_service.py",
    "migrations/001_g1_core_schema.sql",
    "migrations/versions/001_g1_core_schema.py",
    "migrations/002_g1_auth_identity_and_rls.sql",
    "migrations/versions/002_g1_auth_identity_and_rls.py",
    "migrations/env.py",
    "pyproject.toml",
    "tests/unit/test_g1_domain_state_machine.py",
    "tests/unit/test_g1_migration_schema.py",
    "tests/unit/test_g1_auth_jwt.py",
    "tests/unit/test_g1_resource_authorization.py",
    "tests/integration/test_g1_pg_broker_integration.py",
    "tests/integration/test_g1_auth_rls_integration.py",
    "docs/handoffs/evidence/g1-linux/run_g1_audit.sh",
]
res = {}
missing = []
for f in files:
    p = os.path.join(base_dir, f)
    if not os.path.exists(p):
        missing.append(f)
        continue
    with open(p, "rb") as fp:
        content = fp.read()
        res[f] = {
            "sha256": hashlib.sha256(content).hexdigest(),
            "size_bytes": len(content)
        }

if missing:
    sys.stderr.write(f"ERROR: Missing required files in manifest ({len(missing)}): {missing}\n")
    sys.exit(1)

if len(res) != len(files):
    sys.stderr.write(f"ERROR: Expected {len(files)} files, but got {len(res)}\n")
    sys.exit(1)

print(json.dumps(res, indent=2))
EOF_HASH
STEP2_EXIT=$?
echo "Step 2 exit code: $STEP2_EXIT"
cat "$EVIDENCE_DIR/file_hashes.json"

echo ""
echo "=== STEP 3: RUN ALL UNIT TESTS (DOMAIN + SCHEMA + AUTH JWT + AUTHORIZATION) ==="
cd "$REPO_DIR"
$PYTHON_EXEC -m unittest discover -s tests/unit -p "test_g1_*.py" -v > "$EVIDENCE_DIR/unit_tests.log" 2>&1
STEP3_EXIT=$?
echo "Step 3 (unit tests) exit code: $STEP3_EXIT"
tail -n 30 "$EVIDENCE_DIR/unit_tests.log"

echo ""
echo "=== STEP 4: INTERIM TELEMETRY SNAPSHOT (BETWEEN UNIT & INTEGRATION RUNS) ==="
# Clarification: This is a point-in-time memory snapshot between suites, NOT active CPU profiling during queries.
{
  echo "Timestamp_UTC: $(date -u +"%Y-%m-%dT%H:%M:%SZ")"
  echo "Type: Point-in-time snapshot between test suite executions"
  free -m
} > "$EVIDENCE_DIR/telemetry_mid.txt"
STEP4_EXIT=$?
echo "Step 4 exit code: $STEP4_EXIT"
cat "$EVIDENCE_DIR/telemetry_mid.txt"

echo ""
echo "=== STEP 5: RUN INTEGRATION TESTS (POSTGRESQL 16, BROKER & RLS SUITES) ==="
if [ -z "$TEST_DATABASE_URL" ] || [ -z "$TEST_CELERY_BROKER_URL" ]; then
    echo "ERROR: TEST_DATABASE_URL and TEST_CELERY_BROKER_URL must be exported prior to running integration tests." >&2
    exit 1
fi

# Run both G1.3 broker integration and G1.4 RLS integration
$PYTHON_EXEC -m unittest discover -s tests/integration -p "test_g1_*.py" -v > "$EVIDENCE_DIR/integration_raw.log" 2>&1
STEP5_EXIT=$?
echo "Step 5 (integration tests) exit code: $STEP5_EXIT"

# Verification: For G1.4 live acceptance, 0 skipped tests permitted.
SKIPPED_COUNT=$(grep -E -o "skipped=[0-9]+" "$EVIDENCE_DIR/integration_raw.log" | cut -d'=' -f2 || echo "0")
TOTAL_RAN=$(grep -E -o "Ran [0-9]+ tests" "$EVIDENCE_DIR/integration_raw.log" | awk '{print $2}' || echo "0")

if [ "$TOTAL_RAN" -eq 0 ]; then
    echo "ERROR: 0 integration tests ran. Acceptance refused." >&2
    STEP5_EXIT=2
elif [ "$SKIPPED_COUNT" -gt 0 ]; then
    echo "ERROR: Integration suite had $SKIPPED_COUNT skipped test(s) out of $TOTAL_RAN. For G1.4 runtime acceptance, 0 skipped tests are allowed. Acceptance refused." >&2
    STEP5_EXIT=2
fi

# Sanitize raw credentials before saving evidence
sed -E 's/(password|pass)=[^&[:space:]]+/\1=********/g; s/:\/\/[^:]+:[^@]+@/:\/\/****:****@/g' "$EVIDENCE_DIR/integration_raw.log" > "$EVIDENCE_DIR/integration_tests.log"
rm -f "$EVIDENCE_DIR/integration_raw.log"
cat "$EVIDENCE_DIR/integration_tests.log"

echo ""
echo "=== STEP 6: VERIFY SCHEMA CLEANUP IN POSTGRESQL (NO || TRUE) ==="
# Parse target database connection from TEST_DATABASE_URL
SCHEMA_QUERY="SELECT schema_name FROM information_schema.schemata WHERE schema_name LIKE 'seap_test_run_%';"
REMAINING_OUTPUT=$(psql "$TEST_DATABASE_URL" -t -A -c "$SCHEMA_QUERY" 2>&1)
PSQL_EXIT=$?

if [ $PSQL_EXIT -ne 0 ]; then
    echo "FAILED: psql query failed with exit code $PSQL_EXIT. Output: $REMAINING_OUTPUT" > "$EVIDENCE_DIR/schema_cleanup_verification.txt"
    STEP6_EXIT=$PSQL_EXIT
elif [ -n "$REMAINING_OUTPUT" ]; then
    echo "FAILED: Remaining schemas detected: $REMAINING_OUTPUT" > "$EVIDENCE_DIR/schema_cleanup_verification.txt"
    STEP6_EXIT=1
else
    echo "SUCCESS: 0 test schemas remain in database. Harness cleanup verified!" > "$EVIDENCE_DIR/schema_cleanup_verification.txt"
    STEP6_EXIT=0
fi
echo "Step 6 exit code: $STEP6_EXIT"
cat "$EVIDENCE_DIR/schema_cleanup_verification.txt"

echo ""
echo "=== STEP 7: POST-TEST TELEMETRY & SERVICE HEALTH ==="
# Explicit service health checks post-test without || true
sudo service postgresql status > "$EVIDENCE_DIR/pg_status_post.txt" 2>&1
PG_POST_EXIT=$?
sudo rabbitmqctl ping > "$EVIDENCE_DIR/rabbit_status_post.txt" 2>&1
RABBIT_POST_EXIT=$?

{
  echo "Timestamp_UTC: $(date -u +"%Y-%m-%dT%H:%M:%SZ")"
  echo "--- Memory ---"
  free -m
  echo "--- VMStat ---"
  vmstat 1 2
  echo "--- Kernel OOM Detection ---"
  DMESG_LOG=$(sudo dmesg 2>&1 || true)
  if echo "$DMESG_LOG" | grep -i -E "permission denied|not permitted" >/dev/null 2>&1; then
      echo "WARNING: dmesg read restricted or unavailable. Kernel OOM cannot be verified via dmesg."
  elif echo "$DMESG_LOG" | grep -i -E "oom|out of memory|killed process" >/dev/null 2>&1; then
      echo "ALERT: Kernel OOM events detected in dmesg log!"
  else
      echo "CLEAN: No kernel OOM events detected in available kernel buffer."
  fi
  echo "--- Service Status Post ---"
  echo "Postgres_status_exit=$PG_POST_EXIT"
  cat "$EVIDENCE_DIR/pg_status_post.txt"
  echo "RabbitMQ_ping_exit=$RABBIT_POST_EXIT"
  cat "$EVIDENCE_DIR/rabbit_status_post.txt"
  echo "FINAL_PG_PID=$(pgrep -f 'postgres: 16/main' | head -n 1 || echo 'N/A')"
  echo "FINAL_RABBIT_PID=$(pgrep -f 'beam.smp.*rabbit' | head -n 1 || echo 'N/A')"
} > "$EVIDENCE_DIR/telemetry_post.txt"

if [ $PG_POST_EXIT -ne 0 ] || [ $RABBIT_POST_EXIT -ne 0 ]; then
    STEP7_EXIT=1
else
    STEP7_EXIT=0
fi
echo "Step 7 exit code: $STEP7_EXIT (PG=$PG_POST_EXIT, Rabbit=$RABBIT_POST_EXIT)"
cat "$EVIDENCE_DIR/telemetry_post.txt"

echo ""
echo "SUMMARY OF AUDIT STEP EXIT CODES:"
echo "Step 0 (Services & Pre-telemetry): $STEP0_EXIT"
echo "Step 1 (Pip check & Dependency lock): $STEP1_EXIT"
echo "Step 2 (File SHA-256 integrity): $STEP2_EXIT"
echo "Step 3 (Unit tests): $STEP3_EXIT"
echo "Step 4 (Interim telemetry snapshot): $STEP4_EXIT"
echo "Step 5 (Integration tests): $STEP5_EXIT"
echo "Step 6 (Schema cleanup 0 remaining): $STEP6_EXIT"
echo "Step 7 (Post-telemetry & Service health): $STEP7_EXIT"

FAILED_STEPS=()
[ "$STEP0_EXIT" -ne 0 ] && FAILED_STEPS+=("Step 0 (Services & Pre-telemetry: PG=$PG_PRE_EXIT, Rabbit=$RABBIT_PRE_EXIT)")
[ "$VENV_CREATE_EXIT" -ne 0 ] && FAILED_STEPS+=("Step 1 (Venv create)")
[ "$LOCK_INSTALL_EXIT" -ne 0 ] && FAILED_STEPS+=("Step 1 (Lock dependencies install)")
[ "$PROJECT_INSTALL_EXIT" -ne 0 ] && FAILED_STEPS+=("Step 1 (Project install)")
[ "$PIP_CHECK_EXIT" -ne 0 ] && FAILED_STEPS+=("Step 1 (Pip check)")
[ "$STEP2_EXIT" -ne 0 ] && FAILED_STEPS+=("Step 2 (File SHA-256 integrity & manifest completeness)")
[ "$STEP3_EXIT" -ne 0 ] && FAILED_STEPS+=("Step 3 (Unit tests)")
[ "$STEP4_EXIT" -ne 0 ] && FAILED_STEPS+=("Step 4 (Interim telemetry snapshot)")
[ "$STEP5_EXIT" -ne 0 ] && FAILED_STEPS+=("Step 5 (Integration tests: 0 skips required)")
[ "$STEP6_EXIT" -ne 0 ] && FAILED_STEPS+=("Step 6 (Schema cleanup)")
[ "$STEP7_EXIT" -ne 0 ] && FAILED_STEPS+=("Step 7 (Post-telemetry & Service health: PG=$PG_POST_EXIT, Rabbit=$RABBIT_POST_EXIT)")

if [ ${#FAILED_STEPS[@]} -gt 0 ]; then
    echo "=============================================================================="
    echo "AUDIT RUN FAILED on steps: ${FAILED_STEPS[*]}"
    echo "=============================================================================="
    exit 1
fi

echo "=============================================================================="
echo "AUDIT RUN COMPLETED SUCCESSFULLY (All steps passed with exit code 0)"
echo "Evidence stored at: $EVIDENCE_DIR"
echo "=============================================================================="
exit 0

"""Independent Run 05 audit of original Bash script, with test-only targets."""
import os
from pathlib import Path
import subprocess
import sys
from urllib.parse import urlparse
ROOT = Path('/mnt/g/NCKH_SEAP')
sys.path.insert(0, str(ROOT / 'tests/integration'))
import test_g1_pg_broker_integration as baseline
import test_g1_auth_rls_integration as auth
assert sys.version_info[:2] == (3, 11)
baseline.assert_test_database_safe(baseline.TEST_DATABASE_URL)
auth.assert_test_database_safe(baseline.TEST_DATABASE_URL)
assert urlparse(baseline.TEST_DATABASE_URL).hostname in ('localhost', '127.0.0.1')
assert baseline.parse_amqp_connection_params(baseline.TEST_CELERY_BROKER_URL)['virtual_host'] == 'seap_test'
env = os.environ.copy()
env.update(TEST_DATABASE_URL=baseline.TEST_DATABASE_URL, TEST_APP_DATABASE_URL=auth.DEFAULT_APP_URL, TEST_CELERY_BROKER_URL=baseline.TEST_CELERY_BROKER_URL, RUN_ID='astra-run05-live-20260915', PYTHONIOENCODING='utf-8')
script = ROOT / 'docs/handoffs/evidence/g1-linux/run_g1_audit.sh'
assert b'\r\n' not in script.read_bytes()
print('Python:', sys.version, flush=True)
result = subprocess.run(['bash', str(script)], env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True)
(Path(__file__).parent / 'audit_console.log').write_text(result.stdout + result.stderr)
print('\n'.join((result.stdout + result.stderr).splitlines()[-18:]))
raise SystemExit(result.returncode)

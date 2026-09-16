"""Reviewer launch: existing audit, isolated test targets, no credential output."""
import os
from pathlib import Path
import subprocess
import sys
from urllib.parse import urlparse

ROOT = Path('/mnt/g/NCKH_SEAP')
sys.path.insert(0, str(ROOT / 'tests/integration'))
import test_g1_pg_broker_integration as baseline
import test_g1_auth_rls_integration as auth

baseline.assert_test_database_safe(baseline.TEST_DATABASE_URL)
auth.assert_test_database_safe(baseline.TEST_DATABASE_URL)
assert urlparse(baseline.TEST_DATABASE_URL).hostname in ('localhost', '127.0.0.1')
assert baseline.parse_amqp_connection_params(baseline.TEST_CELERY_BROKER_URL)['virtual_host'] == 'seap_test'
env = os.environ.copy()
env['TEST_DATABASE_URL'] = baseline.TEST_DATABASE_URL
env['TEST_APP_DATABASE_URL'] = auth.DEFAULT_APP_URL.replace('@127.0.0.1:', '@localhost:')
env['TEST_CELERY_BROKER_URL'] = baseline.TEST_CELERY_BROKER_URL
env['RUN_ID'] = 'astra-run04-live-20260915-b'
env['PYTHONIOENCODING'] = 'utf-8'
import typing
import seap.auth.tenant_context as tc
print('Python:', sys.version, flush=True)
assert sys.version_info[:2] == (3, 11)
typing.get_type_hints(tc)
print('Python 3.11 import and tenant annotations: PASS', flush=True)
for label, url in [('admin', env['TEST_DATABASE_URL']), ('app', env['TEST_APP_DATABASE_URL'])]:
    conn = baseline.psycopg2.connect(url, connect_timeout=5)
    try:
        with conn.cursor() as cur:
            cur.execute('SELECT current_database(), current_user, version()')
            print(label, cur.fetchone(), flush=True)
            cur.execute("SELECT nspname FROM pg_namespace WHERE nspname LIKE 'seap_test_run_%'")
            print('Existing test schemas:', cur.fetchall(), flush=True)
    finally:
        conn.close()
script = ROOT / 'docs/handoffs/evidence/g1-linux/run_g1_audit.sh'
print('Reviewer workaround: normalize CRLF to LF in memory; source unchanged.', flush=True)
result = subprocess.run(['bash', '-c', script.read_text()], stdin=subprocess.DEVNULL, text=True, env=env, capture_output=True)
log = result.stdout + result.stderr
import re
log = re.sub(r'://[^\s:]+:[^\s@]+@', '://REDACTED@', log)
(Path(__file__).parent / 'audit_console.log').write_text(log)
print(log)
raise SystemExit(result.returncode)

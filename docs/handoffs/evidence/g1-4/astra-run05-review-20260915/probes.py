"""Read-only/transaction-local reviewer probes; no schema or persistent data writes."""
import hashlib
import json
from pathlib import Path
import sys
import traceback
import uuid

ROOT = Path('/mnt/g/NCKH_SEAP')
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(ROOT / 'tests/integration'))
sys.path.insert(0, str(ROOT / 'tests/unit'))
import test_g1_pg_broker_integration as baseline
import seap.auth.tenant_context as tc
from sqlalchemy import create_engine, text
from test_g1_resource_authorization import MockConnection, MockCursor

out = {'python': sys.version}
old = json.loads((ROOT / 'docs/handoffs/evidence/g1-4/offline-run-05/file_hashes.json').read_text())
out['hash_comparison'] = {'exact': [], 'lf_normalized': [], 'different': []}
for name, record in old.items():
    data = (ROOT / name).read_bytes()
    expected = record['sha256'] if isinstance(record, dict) else record
    kind = 'exact' if hashlib.sha256(data).hexdigest() == expected else ('lf_normalized' if hashlib.sha256(data.replace(b'\r\n', b'\n')).hexdigest() == expected else 'different')
    out['hash_comparison'][kind].append(name)

tenant = uuid.uuid4()
conn = baseline.psycopg2.connect(baseline.TEST_DATABASE_URL)
try:
    with tc.tenant_transaction_scope(conn, tenant):
        conn.commit()
        with conn.cursor() as cur:
            cur.execute('SELECT 1')  # a new transaction has already begun
        with tc.tenant_transaction_scope(conn, tenant):
            with conn.cursor() as cur:
                cur.execute("SELECT NULLIF(current_setting('seap.current_tenant_id', true), '')")
                out['dbapi_nested_after_commit_and_query'] = {'database_tenant': cur.fetchone()[0], 'registry_tenant': tc.get_current_tenant_id(conn)}
finally:
    conn.rollback()
    conn.close()

engine = create_engine(baseline.TEST_DATABASE_URL)
try:
    with engine.connect() as conn:
        conn.begin()
        with tc.tenant_transaction_scope(conn, tenant):
            conn.commit()
            with tc.tenant_transaction_scope(conn, tenant):
                value = conn.execute(text("SELECT NULLIF(current_setting('seap.current_tenant_id', true), '')")).scalar()
                out['sqlalchemy_nested_after_commit'] = {'database_tenant': value, 'registry_tenant': tc.get_current_tenant_id(conn)}
        conn.rollback()
finally:
    engine.dispose()

secret = 'SYNTHETIC_REVIEW_MARKER'
class BadCursor(MockCursor):
    def execute(self, sql, params=None):
        if "= ''" in str(sql):
            raise RuntimeError(secret)
        super().execute(sql, params)
class BadConn(MockConnection):
    def cursor(self):
        return BadCursor()
try:
    with tc.tenant_transaction_scope(BadConn(), tenant):
        pass
except RuntimeError as exc:
    out['cleanup_secret_probe'] = {
        'formatted_trace_contains_marker': secret in ''.join(traceback.format_exception(exc)),
        'context_retains_marker': secret in str(exc.__context__),
        'cause_is_none': exc.__cause__ is None,
    }
err = RuntimeError('unused')
err.pgcode = secret
out['sqlstate_allowlist_rejects_marker'] = secret not in tc._safe_error_summary(err)
from test_g1_auth_rls_integration import TestAuthRLSIntegration
TestAuthRLSIntegration.setUpClass()
try:
    assert TestAuthRLSIntegration._schema_created
    conn = baseline.psycopg2.connect(TestAuthRLSIntegration.admin_db_url, options=f'-c search_path={TestAuthRLSIntegration.test_schema},public')
    try:
        with conn.cursor() as cur:
            cur.execute('SELECT column_name FROM information_schema.columns WHERE table_schema=%s AND table_name=%s ORDER BY ordinal_position', (TestAuthRLSIntegration.test_schema, 'users'))
            out['migrated_users_columns'] = [r[0] for r in cur.fetchall()]
            cur.execute("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname='seap_app_user'")
            out['app_role_superuser_bypassrls'] = list(cur.fetchone())
            try:
                cur.execute('SELECT u.is_active FROM users u LIMIT 0')
            except baseline.psycopg2.Error as exc:
                out['resolver_column_probe'] = {'error': type(exc).__name__, 'sqlstate': exc.pgcode}
    finally:
        conn.rollback()
        conn.close()
finally:
    TestAuthRLSIntegration.tearDownClass()
conn = baseline.psycopg2.connect(baseline.TEST_DATABASE_URL)
try:
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM pg_namespace WHERE nspname LIKE 'seap_test_run_%'")
        out['remaining_test_schemas_after_probes'] = cur.fetchone()[0]
finally:
    conn.close()
print(json.dumps(out, indent=2))
(Path(__file__).parent / 'probes.json').write_text(json.dumps(out, indent=2))

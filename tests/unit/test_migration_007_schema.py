"""Static contract tests for migration 007 and its deterministic seed."""

import ast
import importlib.util
import io
import re
import unittest
from pathlib import Path

from alembic import command
from alembic.config import Config


ROOT = Path(__file__).resolve().parents[2]
MIGRATION = ROOT / "migrations" / "versions" / "007_rubric_levels_rules_and_reports.py"
SEED = ROOT / "tools" / "seed_rubric_v1.py"
BASE_REVISION = "006_flr_run02c_provenance_hardening"
REVISION = "007_rubric_levels_rules_and_reports"
TABLES = ("rubric_levels", "observable_rules", "assessment_reports")
VIEWS = (
    "v_submission_latest_review",
    "v_override_rate_by_criterion",
    "v_evidence_provenance_chain",
)


def _load_seed():
    spec = importlib.util.spec_from_file_location("seed_rubric_v1_under_test", SEED)
    module = importlib.util.module_from_spec(spec)
    if spec.loader is None:
        raise RuntimeError("Cannot load seed module")
    spec.loader.exec_module(module)
    return module


def _assignment_value(tree, name):
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            if any(isinstance(target, ast.Name) and target.id == name for target in node.targets):
                return ast.literal_eval(node.value)
        elif isinstance(node, ast.AnnAssign):
            if isinstance(node.target, ast.Name) and node.target.id == name:
                return ast.literal_eval(node.value)
    raise AssertionError(f"Assignment {name!r} not found")


def _offline_sql(command_fn, target):
    cfg = Config(str(ROOT / "alembic.ini"))
    buffer = io.StringIO()
    cfg.output_buffer = buffer
    command_fn(cfg, target, sql=True)
    return buffer.getvalue()


class Migration007SchemaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = MIGRATION.read_text(encoding="utf-8")
        cls.tree = ast.parse(cls.source)
        cls.seed_source = SEED.read_text(encoding="utf-8")
        cls.seed = _load_seed()
        cls.upgrade_sql = _offline_sql(command.upgrade, "head")

    def test_revision_chain(self):
        self.assertEqual(_assignment_value(self.tree, "revision"), REVISION)
        self.assertEqual(_assignment_value(self.tree, "down_revision"), BASE_REVISION)

    def test_tables_columns_and_constraints_are_declared(self):
        expected = {
            "rubric_levels": {
                "criterion_id", "rubric_revision_id", "level_name", "score_min",
                "score_max", "score_points", "descriptor", "ordinal_position",
            },
            "observable_rules": {
                "level_id", "rule_code", "feature_type", "threshold_condition",
                "parameters_json", "rule_version",
            },
            "assessment_reports": {
                "submission_id", "run_id", "report_version", "is_latest",
                "content_sha256", "storage_ref", "provenance_json", "published_by",
                "published_at",
            },
        }
        for table, columns in expected.items():
            with self.subTest(table=table):
                self.assertRegex(self.source, rf"op\.create_table\(\s*['\"]{table}['\"]")
                for column in columns:
                    self.assertRegex(self.source, rf"sa\.Column\(\s*['\"]{column}['\"]")
        for token in ("ForeignKeyConstraint", "UniqueConstraint", "CheckConstraint", "create_index"):
            self.assertIn(token, self.source)

    def test_rls_and_least_privilege_grants_in_rendered_upgrade_sql(self):
        normalized = re.sub(r"\s+", " ", self.upgrade_sql).lower()
        for table in TABLES:
            with self.subTest(table=table):
                self.assertIn(f"alter table {table} enable row level security", normalized)
                self.assertIn(f"alter table {table} force row level security", normalized)
                self.assertIn(f"create policy {table}_tenant_isolation", normalized)
        self.assertIn("revoke all", normalized)
        self.assertIn("grant select, insert", normalized)
        self.assertIn(
            "grant update (is_latest) on assessment_reports to seap_app_role",
            normalized,
        )
        for view in VIEWS:
            with self.subTest(view=view):
                self.assertRegex(
                    normalized,
                    rf"create or replace view {view} with \(security_invoker\s*=\s*true\)",
                )
                self.assertRegex(normalized, rf"grant select on {view}\s+to seap_app_role")

    def test_downgrade_drops_policies_views_and_tables_in_reverse_dependency_order(self):
        downgrade = next(
            node for node in self.tree.body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == "downgrade"
        )
        source = ast.get_source_segment(self.source, downgrade) or ""
        self.assertIn("{table}_tenant_isolation", source)
        for view in VIEWS:
            self.assertIn(view, source)
        positions = [source.find(f"op.drop_table('{table}')") for table in reversed(TABLES)]
        if all(position >= 0 for position in positions):
            self.assertEqual(positions, sorted(positions))
        else:
            positions = [source.find(table) for table in reversed(TABLES)]
            self.assertTrue(all(position >= 0 for position in positions))
            self.assertEqual(positions, sorted(positions))

    def test_seed_has_expected_contract_and_is_deterministic(self):
        self.assertRegex(self.seed_source, r"def\s+seed_rubric_v1\s*\(\s*conn\s*,\s*tenant_id\s*\)")
        self.assertIn("hashlib.sha256", self.seed_source)
        self.assertIn("ON CONFLICT", self.seed_source.upper())
        self.assertNotRegex(
            self.seed_source,
            r"['\"][0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}['\"]",
        )
        for code in (f"OBS-RULE-{index:02d}" for index in range(1, 9)):
            self.assertIn(code, self.seed_source)
        self.assertTrue(hasattr(self.seed, "seed_rubric_v1"))


if __name__ == "__main__":
    unittest.main()

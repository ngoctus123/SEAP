"""Stateless PostgreSQL repositories for evidence and score proposals.

All records are append-only. This module intentionally contains no UPDATE or DELETE
statements; callers own transaction and connection lifecycle.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional
from uuid import UUID

from psycopg2.extras import Json


def _row_dict(cursor, row):
    if row is None:
        return None
    if isinstance(row, dict):
        return dict(row)
    return {column[0]: value for column, value in zip(cursor.description, row)}


def _fetchone(cursor):
    return _row_dict(cursor, cursor.fetchone())


def _fetchall(cursor):
    return [_row_dict(cursor, row) for row in cursor.fetchall()]


def _str_uuid(value):
    return str(value) if isinstance(value, UUID) else value


def _execute(cursor, query, params=()):
    return cursor.execute(query, tuple(_str_uuid(value) for value in params))


def _effective_revision(conn, tenant_id, run_id, current_input_revision):
    if current_input_revision is not None:
        return int(current_input_revision)
    with conn.cursor() as cur:
        _execute(cur, """
            SELECT input_revision
            FROM pipeline_runs
            WHERE tenant_id = %s AND id = %s
            LIMIT 1
        """, (tenant_id, run_id))
        row = _fetchone(cur)
    return int(row["input_revision"]) if row and row.get("input_revision") is not None else 1


def _linked_evidence(conn, tenant_id, proposal_id):
    with conn.cursor() as cur:
        _execute(cur, """
            SELECT spe.evidence_id, e.status, e.source_revision
            FROM score_proposal_evidence AS spe
            JOIN evidence AS e
              ON e.tenant_id = spe.tenant_id AND e.id = spe.evidence_id
            WHERE spe.tenant_id = %s AND spe.proposal_id = %s
            ORDER BY spe.evidence_id
        """, (tenant_id, proposal_id))
        return _fetchall(cur)


def _decorate_evidence(row, effective_revision):
    result = dict(row)
    stale = result.get("status") != "VALID" or int(result.get("source_revision") or 0) < effective_revision
    result["is_stale"] = stale
    result["effective_status"] = "STALE" if stale else result.get("status")
    return result


def _decorate_proposal(conn, tenant_id, row, current_input_revision=None):
    if row is None:
        return None
    result = dict(row)
    run_id = result["run_id"]
    effective_revision = _effective_revision(
        conn, tenant_id, run_id, current_input_revision
    )
    linked = _linked_evidence(conn, tenant_id, result["id"])
    evidence_ids = []
    linked_stale = False
    for item in linked:
        evidence_ids.append(str(item["evidence_id"]))
        if item.get("status") != "VALID" or int(item.get("source_revision") or 0) < effective_revision:
            linked_stale = True
    result["authoritative_evidence_ids"] = evidence_ids
    expected_prompt = f"input_rev:{effective_revision}"
    result["is_stale"] = (
        result.get("prompt_revision") != expected_prompt or linked_stale
    )
    return result


class EvidenceRepository:
    """Append-only evidence/proposal persistence; callers own transactions."""

    def __init__(self):
        pass

    def insert_evidence(
        self, conn, tenant_id, run_id, criterion_id, rubric_revision_id,
        source_revision=1, word_ids=(), audio_start_ms=None, audio_end_ms=None,
        method_revision="v1", status="VALID", evidence_type="SPAN_DIRECT",
        coverage_scope=None, evidence_id=None,
    ):
        word_id_values = [_str_uuid(value) for value in (word_ids or ())]
        with conn.cursor() as cur:
            _execute(cur, """
                INSERT INTO evidence (
                    id, tenant_id, run_id, criterion_id, rubric_revision_id,
                    source_revision, word_ids, audio_start_ms, audio_end_ms,
                    method_revision, status, evidence_type, coverage_scope
                )
                VALUES (
                    COALESCE(%s, gen_random_uuid()), %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s, %s, %s
                )
                RETURNING *
            """, (
                evidence_id, tenant_id, run_id, criterion_id, rubric_revision_id,
                source_revision, Json(word_id_values), audio_start_ms, audio_end_ms,
                method_revision, status, evidence_type, coverage_scope,
            ))
            return _fetchone(cur)

    def list_evidence_for_run(
        self, conn, tenant_id, run_id, criterion_id=None,
        current_input_revision=None,
    ) -> List[Dict[str, Any]]:
        effective_revision = _effective_revision(
            conn, tenant_id, run_id, current_input_revision
        )
        query = """
            SELECT e.*
            FROM evidence AS e
            WHERE e.tenant_id = %s AND e.run_id = %s
        """
        params = [tenant_id, run_id]
        if criterion_id is not None:
            query += " AND e.criterion_id = %s"
            params.append(criterion_id)
        query += " ORDER BY e.created_at, e.id"
        with conn.cursor() as cur:
            _execute(cur, query, params)
            rows = _fetchall(cur)
        return [_decorate_evidence(row, effective_revision) for row in rows]

    def list_evidence_for_submission(
        self, conn, tenant_id, submission_id, current_input_revision=None
    ) -> List[Dict[str, Any]]:
        query = """
            SELECT e.*, pr.input_revision AS run_input_revision
            FROM evidence AS e
            JOIN pipeline_runs AS pr
              ON pr.tenant_id = e.tenant_id AND pr.id = e.run_id
            WHERE e.tenant_id = %s AND pr.submission_id = %s
            ORDER BY e.created_at, e.id
        """
        params = [tenant_id, submission_id]
        with conn.cursor() as cur:
            _execute(cur, query, params)
            rows = _fetchall(cur)
        decorated = []
        for row in rows:
            row = dict(row)
            effective = (
                int(current_input_revision)
                if current_input_revision is not None
                else int(row.pop("run_input_revision") or 1)
            )
            if current_input_revision is not None:
                row.pop("run_input_revision", None)
            decorated.append(_decorate_evidence(row, effective))
        return decorated

    def insert_proposal_with_evidence(
        self, conn, tenant_id, run_id, criterion_id, rubric_revision_id,
        evidence_ids, proposed_value, rationale, confidence, model_revision,
        input_revision, status="PROPOSED", proposal_id=None,
    ):
        evidence_values = [_str_uuid(value) for value in (evidence_ids or ())]
        confidence_value = None if confidence is None else round(float(confidence), 2)
        prompt_revision = f"input_rev:{int(input_revision)}"
        with conn.cursor() as cur:
            _execute(cur, """
                SELECT COALESCE(MAX(proposal_revision), 0) + 1 AS next_revision
                FROM score_proposals
                WHERE tenant_id = %s AND run_id = %s AND criterion_id = %s
            """, (tenant_id, run_id, criterion_id))
            revision_row = _fetchone(cur)
            proposal_revision = int(revision_row["next_revision"])
            _execute(cur, """
                INSERT INTO score_proposals (
                    id, tenant_id, run_id, criterion_id, rubric_revision_id,
                    evidence_ids, proposed_value, rationale, confidence,
                    model_revision, prompt_revision, proposal_revision, status
                )
                VALUES (
                    COALESCE(%s, gen_random_uuid()), %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s, %s, %s
                )
                RETURNING *
            """, (
                proposal_id, tenant_id, run_id, criterion_id, rubric_revision_id,
                Json(evidence_values), proposed_value, rationale, confidence_value,
                model_revision, prompt_revision, proposal_revision, status,
            ))
            proposal = _fetchone(cur)
            for evidence_id in evidence_values:
                _execute(cur, """
                    INSERT INTO score_proposal_evidence (
                        tenant_id, proposal_id, evidence_id, run_id,
                        criterion_id, rubric_revision_id
                    )
                    VALUES (%s, %s, %s, %s, %s, %s)
                    ON CONFLICT DO NOTHING
                """, (
                    tenant_id, proposal["id"], evidence_id, run_id,
                    criterion_id, rubric_revision_id,
                ))
        return _decorate_proposal(
            conn, tenant_id, proposal, current_input_revision=int(input_revision)
        )

    def list_proposals_for_run(
        self, conn, tenant_id, run_id, latest_only=True,
        current_input_revision=None,
    ) -> List[Dict[str, Any]]:
        query = """
            SELECT sp.*
            FROM score_proposals AS sp
            WHERE sp.tenant_id = %s AND sp.run_id = %s
        """
        params = [tenant_id, run_id]
        if latest_only:
            query += """
                AND sp.proposal_revision = (
                    SELECT MAX(latest.proposal_revision)
                    FROM score_proposals AS latest
                    WHERE latest.tenant_id = sp.tenant_id
                      AND latest.run_id = sp.run_id
                      AND latest.criterion_id = sp.criterion_id
                )
            """
        query += " ORDER BY sp.criterion_id, sp.proposal_revision DESC"
        with conn.cursor() as cur:
            _execute(cur, query, params)
            rows = _fetchall(cur)
        return [
            _decorate_proposal(conn, tenant_id, row, current_input_revision)
            for row in rows
        ]

    def get_proposal(
        self, conn, tenant_id, proposal_id, current_input_revision=None
    ) -> Optional[Dict[str, Any]]:
        with conn.cursor() as cur:
            _execute(cur, """
                SELECT *
                FROM score_proposals
                WHERE tenant_id = %s AND id = %s
                LIMIT 1
            """, (tenant_id, proposal_id))
            row = _fetchone(cur)
        return _decorate_proposal(
            conn, tenant_id, row, current_input_revision
        )

"""HTML renderer for immutable assessment report snapshots."""
from __future__ import annotations

import html
from typing import Any


def render_assessment_report_html(
    *,
    report_version: int,
    submission: dict,
    run: dict,
    criteria: list[dict],
    proposals: list[dict],
    decisions: dict[str, dict],
    evidences: list[dict],
    provenance: dict,
    is_latest: bool = True,
    content_sha256: str | None = None,
    transcript: dict | None = None,
) -> str:
    """Render a printable, escaped A4 assessment report."""
    esc = lambda val: html.escape(str(val), quote=True)

    def get(obj: Any, *keys: str, default: Any = "") -> Any:
        if not isinstance(obj, dict):
            return default
        for key in keys:
            if key in obj and obj[key] is not None:
                return obj[key]
        return default

    def score(obj: dict, *keys: str) -> Any:
        return get(obj, *keys, default="—")

    proposal_by_criterion = {
        str(get(item, "criterion_id", "criterion_key", "key")): item
        for item in proposals
    }
    decision_by_criterion = dict(decisions or {})
    evidence_by_id = {
        str(get(item, "id", "evidence_id")): item for item in evidences
    }

    action_status = {"ACCEPT": "ACCEPTED", "OVERRIDE": "OVERRIDDEN", "REJECT": "REJECTED"}
    rows: list[str] = []
    for criterion in criteria:
        cid = str(get(criterion, "id", "criterion_id", "key"))
        proposal = proposal_by_criterion.get(cid, {})
        decision = decision_by_criterion.get(cid, {})
        raw_action = str(get(decision, "action", default="")).upper()
        status = str(get(decision, "status", default=action_status.get(raw_action, get(proposal, "status", default="PROPOSED")))).upper()
        if status not in {"ACCEPTED", "OVERRIDDEN", "REJECTED", "PROPOSED", "ABSTAINED"}:
            status = "PROPOSED"
        proposed = score(proposal, "proposed_value", "proposed_score", "score", "suggested_score")
        final = score(decision, "final_value", "final_score", "score") if decision else score(proposal, "final_value", "final_score")
        rationale = get(proposal, "rationale", "explanation")
        reviewer_reason = get(decision, "reviewer_reason", "reason", "comment")
        refs = get(proposal, "authoritative_evidence_ids", "evidence_ids", "evidence_refs", default=[])
        if not isinstance(refs, (list, tuple)):
            refs = [refs] if refs else []
        citations = []
        for ref in refs:
            evidence = evidence_by_id.get(str(ref), {})
            span = get(evidence, "text_span", "text", "span", "quote", "coverage_scope", default="")
            if not span and evidence:
                ev_type = get(evidence, "evidence_type", default="EVIDENCE")
                s_ms, e_ms = get(evidence, "audio_start_ms", default=None), get(evidence, "audio_end_ms", default=None)
                span = f"{ev_type} [{s_ms}-{e_ms} ms]" if s_ms is not None and e_ms is not None else f"{ev_type} ({ref})"
            citations.append(f'<li>{esc(span or ref)}</li>')
        if not citations:
            citations = ["<li>—</li>"]
        rows.append(
            "<tr>"
            f"<td>{esc(get(criterion, 'title', 'name', default=cid))}</td>"
            f"<td>{esc(final)}</td><td>{esc(proposed)}</td>"
            f'<td><span class="badge {esc(status.lower())}">{esc(status)}</span></td>'
            f"<td>{esc(rationale)}"
            + (f'<div class="muted">Reviewer: {esc(reviewer_reason)}</div>' if reviewer_reason else "")
            + "</td><td><ul>" + "".join(citations) + "</ul></td></tr>"
        )

    prov_rows = []
    for key, value in (provenance or {}).items():
        prov_rows.append(f"<tr><th>{esc(key)}</th><td>{esc(value)}</td></tr>")
    if content_sha256:
        prov_rows.append(f"<tr><th>content_sha256</th><td>{esc(content_sha256)}</td></tr>")

    transcript_html = ""
    if transcript is not None:
        transcript_text = get(transcript, "corrected_text", "raw_text", "text", "transcript", "content")
        transcript_html = (
            '<section><h2>Transcript</h2><div class="transcript">'
            f"{esc(transcript_text)}</div></section>"
        )

    student = get(submission, "student_id", "student_name", "student", "owner_name", default="—")
    submission_id = get(submission, "id", "submission_id", default="—")
    run_id = get(run, "id", "run_id", default="—")
    latest_note = "Latest report version" if is_latest else "Historical report version"
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>SEAP Assessment Report</title>
<style>
:root{{--white:#FFFFFF;--surface:#F8FAFC;--line:#E2E8F0;--ink:#0F172A;--accent:#4F46E5;}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--surface);color:var(--ink);font:14px/1.55 Inter,Arial,sans-serif}}
.sheet{{width:210mm;min-height:297mm;margin:24px auto;padding:18mm;background:var(--white);box-shadow:0 8px 32px #0f172a12}}
header{{border-bottom:2px solid var(--line);padding-bottom:18px;margin-bottom:22px}}
.eyebrow{{color:var(--accent);font-weight:700;letter-spacing:.12em;text-transform:uppercase;font-size:11px}}
h1{{font-size:27px;line-height:1.2;margin:7px 0}}h2{{font-size:16px;margin:24px 0 10px}}
.muted{{color:#64748B;font-size:12px;margin-top:5px}}.meta{{display:grid;grid-template-columns:1fr 1fr;gap:10px}}
.meta div,.notice{{background:var(--surface);border:1px solid var(--line);border-radius:8px;padding:10px}}
.meta strong{{display:block;font-size:10px;color:#64748B;text-transform:uppercase}}
.notice{{border-left:3px solid var(--accent);margin:18px 0}}
table{{width:100%;border-collapse:collapse;font-size:11px}}th,td{{border:1px solid var(--line);padding:8px;text-align:left;vertical-align:top}}
th{{background:var(--surface)}}.badge{{display:inline-block;padding:3px 7px;border-radius:99px;background:#EEF2FF;color:#3730A3;font-weight:700;font-size:9px}}
.badge.rejected{{background:#FEE2E2;color:#991B1B}}.badge.overridden{{background:#FEF3C7;color:#92400E}}
.badge.accepted{{background:#DCFCE7;color:#166534}}ul{{padding-left:14px;margin:0}}.transcript{{white-space:pre-wrap;background:var(--surface);padding:12px;border-radius:8px}}
footer{{border-top:1px solid var(--line);margin-top:28px;padding-top:10px;color:#64748B;font-size:10px}}
@media print{{@page{{size:A4;margin:0}}body{{background:#fff}}.sheet{{width:auto;min-height:0;margin:0;padding:16mm;box-shadow:none}}thead{{display:table-header-group}}tr{{break-inside:avoid}}}}
</style></head><body><main class="sheet">
<header><div class="eyebrow">SEAP · Assessment</div><h1>Assessment Report</h1>
<div class="muted">Report v{esc(report_version)} · {esc(latest_note)}</div></header>
<div class="meta">
<div><strong>Student</strong>{esc(student)}</div>
<div><strong>Submission ID</strong>{esc(submission_id)}</div>
<div><strong>Assessment run</strong>{esc(run_id)}</div>
<div><strong>Report version</strong>{esc(report_version)}</div>
</div>
<div class="notice"><strong>BR-15 — Pronunciation exclusion.</strong>
Pronunciation V0B is excluded from grading and does not contribute to assessment scores.</div>
<section><h2>Criteria assessment</h2><table>
<thead><tr><th>Criterion</th><th>Final</th><th>Proposed</th><th>Status</th><th>Rationale / reviewer note</th><th>Evidence citations</th></tr></thead>
<tbody>{''.join(rows) or '<tr><td colspan="6">No criteria available.</td></tr>'}</tbody></table></section>
{transcript_html}
<section><h2>Provenance</h2><table><tbody>{''.join(prov_rows) or '<tr><td colspan="2">No provenance metadata.</td></tr>'}</tbody></table></section>
<footer>Generated from the recorded assessment snapshot · SEAP</footer>
</main></body></html>"""

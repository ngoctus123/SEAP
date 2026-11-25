"""Reproducible SEAP scientific benchmark CLI (QT-10.2) with fail-closed official guards."""
from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
import time
from typing import Any, Callable, Optional

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
for entry in (str(ROOT), str(SRC)):
    if entry not in sys.path:
        sys.path.insert(0, entry)

from seap.bootstrap.dev_seed import (
    DEV_TENANT_ID,
    DevFixtureASRProvider,
    build_vietnamese_presentation_wav,
)
from seap.domain.rubric import RubricCriterion
from seap.eval.agreement_metrics import compute_review_governance_metrics
from seap.eval.asr_metrics import (
    aggregate_asr_by_tier,
    compute_cer,
    compute_it_term_metrics,
    compute_wer,
)
from seap.eval.efficiency_metrics import compute_pipeline_performance, compute_time_savings
from seap.eval.error_propagation import (
    evaluate_error_propagation_sample,
    summarize_error_propagation,
)
from seap.eval.evidence_metrics import aggregate_evidence_matches, match_evidences_one_to_one
from seap.eval.schemas import (
    CorpusManifest,
    CorpusSampleEntry,
    CorpusSplit,
    DurationTier,
    GoldCriterionScore,
    GoldEvidenceSpan,
    GoldRubricLabelDoc,
    GoldTranscriptDoc,
    GoldWordSpan,
    SnrTier,
)
from seap.features import extract_all_features
from seap.rubric_mapper import EvidenceRubricMapper, RubricMappingContext
from seap.voice.contracts import ASRSegmentEvidence, AudioQualityReport, CVDWordSpan, TimingStatus
from seap.voice.groq_adapter import parse_segments_from_groq, parse_words_from_groq
from seap.voice.quality import analyze_audio_bytes

DEFAULT_CRIT01_ID = "66666666-6666-4666-8666-666666666661"
DEFAULT_CRIT02_ID = "66666666-6666-4666-8666-666666666662"
DEFAULT_RUBRIC_ID = "55555555-5555-4555-8555-555555555555"


class BenchmarkGuardError(RuntimeError):
    """Raised when official benchmark preconditions fail closed."""


def _default_criteria() -> tuple[RubricCriterion, RubricCriterion]:
    return (
        RubricCriterion(
            id=DEFAULT_CRIT01_ID,
            tenant_id=DEV_TENANT_ID,
            rubric_revision_id=DEFAULT_RUBRIC_ID,
            criterion_key="fluency_delivery",
            title="Độ trôi chảy & Phong thái Trình bày",
            min_value=0.0,
            max_value=10.0,
            weight=0.5,
            ordinal_position=1,
        ),
        RubricCriterion(
            id=DEFAULT_CRIT02_ID,
            tenant_id=DEV_TENANT_ID,
            rubric_revision_id=DEFAULT_RUBRIC_ID,
            criterion_key="structure_terminology",
            title="Cấu trúc & Thuật ngữ Chuyên ngành",
            min_value=0.0,
            max_value=10.0,
            weight=0.5,
            ordinal_position=2,
        ),
    )


def _is_forbidden_mock_provider(provider: Any) -> bool:
    if provider is None:
        return False
    if isinstance(provider, DevFixtureASRProvider):
        return True
    if str(getattr(provider, "asr_mode", "")).lower() in {"dev-fixture", "mock", "synthetic"}:
        return True
    name = type(provider).__name__.lower()
    return "fixture" in name or "mock" in name


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run_benchmark_on_items(
    *,
    mode: str,
    items: list[dict[str, Any]],
    asr_runner: Callable[[bytes, str], dict[str, Any]],
    out_dir: Path,
    asr_mode: str = "live",
) -> dict[str, Any]:
    if mode not in {"official", "synthetic-selftest"}:
        raise ValueError(f"Unsupported benchmark mode: {mode!r}")
    if mode == "official" and asr_mode != "live":
        raise BenchmarkGuardError("Official benchmark refuses non-live asr_mode")
    if mode == "official" and not items:
        raise BenchmarkGuardError("Official benchmark requires non-empty verified items")

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    criteria = _default_criteria()
    mapper = EvidenceRubricMapper()

    asr_records: list[dict[str, Any]] = []
    evidence_matches: list[dict[str, Any]] = []
    error_prop_results = []
    governance_records: list[dict[str, Any]] = []
    timing_pairs: list[tuple[float, float]] = []
    pipeline_timings: list[dict[str, Any]] = []
    per_sample_rows: list[dict[str, Any]] = []
    failed_or_rejected_runs: list[dict[str, str]] = []

    for idx, item in enumerate(items, 1):
        sample: CorpusSampleEntry = item["sample"]
        gold_t: GoldTranscriptDoc = item["gold_transcript"]
        gold_l: GoldRubricLabelDoc = item["gold_labels"]
        wav_bytes: bytes = item["wav_bytes"]

        if mode == "official":
            if not sample.consent_verified or not gold_t.human_verified or not gold_l.instructor_verified:
                raise BenchmarkGuardError(
                    f"{sample.sample_id}: unverified consent/transcript/labels forbidden in official mode"
                )

        stage_ms: dict[str, float] = {}
        t_start = time.perf_counter()

        t0 = time.perf_counter()
        qa = analyze_audio_bytes(wav_bytes)
        stage_ms["VERIFY"] = round((time.perf_counter() - t0) * 1000.0, 3)
        if not qa.is_valid or str(qa.quality_status).upper() == "REJECT":
            failed_or_rejected_runs.append({
                "sample_id": sample.sample_id,
                "reason": f"AUDIO_QA_REJECTED:{qa.quality_status}",
            })
            continue

        stage_ms["NORMALIZE"] = 0.0  # Already canonical 16kHz mono PCM WAV
        t1 = time.perf_counter()
        try:
            asr_raw = asr_runner(wav_bytes, f"{sample.sample_id}.wav")
        except Exception as exc:
            failed_or_rejected_runs.append({
                "sample_id": sample.sample_id,
                "reason": f"ASR_ERROR:{type(exc).__name__}",
            })
            continue
        stage_ms["ASR"] = round((time.perf_counter() - t1) * 1000.0, 3)

        hyp_text = str(asr_raw.get("text") or "").strip()
        asr_words = parse_words_from_groq(asr_raw)
        asr_segments = parse_segments_from_groq(asr_raw)
        timing_status = (
            TimingStatus.PRECISE_ALIGNED if asr_words else TimingStatus.NEEDS_MANUAL_ALIGNMENT
        )

        gold_words = [
            CVDWordSpan(
                word=w.word,
                start_sec=w.start_ms / 1000.0,
                end_sec=w.end_ms / 1000.0,
            )
            for w in gold_t.words
        ]

        t2 = time.perf_counter()
        bundle = extract_all_features(
            wav_bytes,
            asr_words,
            expected_keywords=gold_t.technical_terms,
            run_key=sample.sample_id,
            source_revision=1,
        )
        stage_ms["FEATURES"] = round((time.perf_counter() - t2) * 1000.0, 3)

        run_uuid = f"00000000-0000-4000-8000-{idx:012d}"
        ctx = RubricMappingContext(
            tenant_id=DEV_TENANT_ID,
            run_id=run_uuid,
            rubric_revision_id=DEFAULT_RUBRIC_ID,
            criteria=criteria,
            audio_quality=qa,
            timing_status=timing_status,
            asr_segments=tuple(asr_segments),
        )
        t3 = time.perf_counter()
        mapped = mapper.map_bundle(bundle, ctx)
        stage_ms["PROPOSALS"] = round((time.perf_counter() - t3) * 1000.0, 3)
        total_sec = time.perf_counter() - t_start

        wer_res = compute_wer(gold_t.reference_text, hyp_text)
        cer_res = compute_cer(gold_t.reference_text, hyp_text)
        term_res = compute_it_term_metrics(gold_t.reference_text, hyp_text, gold_t.technical_terms)
        asr_records.append({
            "sample_id": sample.sample_id,
            "snr_tier": sample.snr_tier.value,
            "duration_tier": sample.duration_tier.value,
            "wer": wer_res,
            "cer": cer_res,
            "terms": term_res,
        })

        all_candidates = tuple(bundle.acoustic.candidates) + tuple(bundle.linguistic.candidates)
        ev_match = match_evidences_one_to_one(all_candidates, gold_l.gold_evidences)
        evidence_matches.append(ev_match)

        err_prop = evaluate_error_propagation_sample(
            sample_id=sample.sample_id,
            wav_bytes=wav_bytes,
            gold_words=gold_words,
            asr_words=asr_words,
            asr_segments=asr_segments,
            gold_evidences=gold_l.gold_evidences,
            expected_keywords=gold_t.technical_terms,
            mapping_context_base=ctx,
        )
        error_prop_results.append(err_prop)

        for res in mapped.results:
            crit_key = "CRIT-01" if res.criterion_key == "fluency_delivery" else "CRIT-02"
            gold_score = gold_l.criterion_scores.get(crit_key)
            inst_level = gold_score.level_name if gold_score else None
            prop_level = res.level.value if res.level else None
            if res.proposal.status.value == "ABSTAINED":
                action = "OVERRIDE" if inst_level else None
            elif prop_level == inst_level:
                action = "ACCEPT"
            else:
                action = "OVERRIDE"
            governance_records.append({
                "sample_id": sample.sample_id,
                "criterion_key": crit_key,
                "proposal_status": res.proposal.status.value,
                "proposed_level": prop_level,
                "instructor_level": inst_level,
                "decision_action": action,
            })

        if gold_l.manual_grading_sec and gold_l.seap_assisted_grading_sec:
            timing_pairs.append((gold_l.manual_grading_sec, gold_l.seap_assisted_grading_sec))

        pipeline_timings.append({
            "audio_duration_sec": sample.duration_ms / 1000.0,
            "total_pipeline_sec": total_sec,
            "stage_ms": stage_ms,
        })

        per_sample_rows.append({
            "sample_id": sample.sample_id,
            "duration_tier": sample.duration_tier.value,
            "snr_tier": sample.snr_tier.value,
            "wer": wer_res.error_rate,
            "cer": cer_res.error_rate,
            "term_error_rate": term_res.term_error_rate,
            "evidence_f1_asr": ev_match["overall"]["f1"],
            "evidence_f1_gold": err_prop.f1_gold,
            "delta_f1": err_prop.delta_f1,
        })

    mode_banner = (
        "OFFICIAL_SCIENTIFIC_BENCHMARK"
        if mode == "official"
        else "SYNTHETIC_SELFTEST_DO_NOT_CITE_IN_NCKH_REPORT"
    )
    summary = {
        "benchmark_mode": mode_banner,
        "generated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "asr_mode": asr_mode,
        "evaluated_samples": len(asr_records),
        "failed_or_rejected_runs": failed_or_rejected_runs,
        "asr_accuracy": aggregate_asr_by_tier(asr_records),
        "evidence_extraction": aggregate_evidence_matches(evidence_matches),
        "error_propagation": summarize_error_propagation(error_prop_results),
        "instructor_agreement_and_override": compute_review_governance_metrics(governance_records),
        "efficiency_delta_t": compute_time_savings(timing_pairs),
        "pipeline_performance": compute_pipeline_performance(pipeline_timings),
    }

    summary_path = out_dir / "summary_metrics.json"
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    csv_path = out_dir / "per_sample_metrics.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as fh:
        fieldnames = [
            "sample_id", "duration_tier", "snr_tier", "wer", "cer",
            "term_error_rate", "evidence_f1_asr", "evidence_f1_gold", "delta_f1",
        ]
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(per_sample_rows)

    md_path = out_dir / "error_propagation_report.md"
    ep = summary["error_propagation"]
    md_lines = [
        f"# SEAP Scientific Benchmark Report ({mode_banner})",
        "",
        f"- **Evaluated samples:** `{len(asr_records)}`",
        f"- **Failed / QA-rejected excluded runs:** `{len(failed_or_rejected_runs)}`",
        f"- **Mean F1 (Gold Transcript):** `{ep['mean_f1_gold']}`",
        f"- **Mean F1 (ASR Transcript):** `{ep['mean_f1_asr']}`",
        f"- **Mean Error Propagation (ΔF1):** `{ep['mean_delta_f1']}`",
        f"- **Criterion Level Shift Rate:** `{ep['criterion_level_shift_rate']}`",
        "",
    ]
    md_path.write_text("\n".join(md_lines), encoding="utf-8")

    manifest_sha = {
        "benchmark_mode": mode_banner,
        "artifacts": {
            "summary_metrics.json": _sha256_file(summary_path),
            "per_sample_metrics.csv": _sha256_file(csv_path),
            "error_propagation_report.md": _sha256_file(md_path),
        },
    }
    (out_dir / "manifest_sha256.json").write_text(
        json.dumps(manifest_sha, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return summary


def build_synthetic_selftest_items() -> list[dict[str, Any]]:
    """Build 4 deterministic synthetic Vietnamese items strictly for CI/smoke verification."""
    fixture = DevFixtureASRProvider()
    wav_bytes = build_vietnamese_presentation_wav(60.0)
    canon_sha = hashlib.sha256(wav_bytes).hexdigest()
    raw_resp = fixture.transcribe(wav_bytes, "S01.wav", "vi")
    gold_words = tuple(
        GoldWordSpan(word=w["word"], start_ms=int(w["start"] * 1000), end_ms=int(w["end"] * 1000))
        for w in raw_resp["words"]
    )
    gold_evidences = (
        GoldEvidenceSpan(
            evidence_type="SPAN_DIRECT",
            criterion_key="CRIT-01",
            rule_code="OBS-RULE-03",
            start_ms=20000,
            end_ms=23000,
            snippet="waveform_pause",
        ),
        GoldEvidenceSpan(
            evidence_type="SPAN_DIRECT",
            criterion_key="CRIT-01",
            rule_code="OBS-RULE-04",
            start_ms=4500,
            end_ms=4800,
            snippet="ừm",
        ),
        GoldEvidenceSpan(
            evidence_type="SPAN_DIRECT",
            criterion_key="CRIT-02",
            rule_code="OBS-RULE-05",
            start_ms=200,
            end_ms=780,
            snippet="Xin chào",
        ),
    )
    items = []
    for idx in range(1, 5):
        sid = f"S{idx:02d}"
        sample = CorpusSampleEntry(
            sample_id=sid,
            source_sha256=canon_sha,
            canonical_sha256=canon_sha,
            canonical_relpath=f"audio/{sid}.wav",
            duration_ms=60000,
            duration_tier=DurationTier.SHORT_1_2M,
            estimated_snr_db=24.0,
            snr_tier=SnrTier.HIGH_SNR,
            split=CorpusSplit.CALIBRATION if idx == 1 else CorpusSplit.HELD_OUT,
            consent_verified=True,
        )
        gt = GoldTranscriptDoc(
            sample_id=sid,
            annotator_a="annotator_van",
            annotator_b="annotator_tu",
            adjudicated_by="advisor_bao",
            human_verified=True,
            reference_text=raw_resp["text"],
            technical_terms=("microservices", "API", "PostgreSQL", "Docker", "RLS", "outbox"),
            words=gold_words,
        )
        gl = GoldRubricLabelDoc(
            sample_id=sid,
            annotator_id="instructor_manh",
            instructor_verified=True,
            gold_evidences=gold_evidences,
            criterion_scores={
                "CRIT-01": GoldCriterionScore("CRIT-01", "GOOD", 7.75),
                "CRIT-02": GoldCriterionScore("CRIT-02", "GOOD", 7.75),
            },
            manual_grading_sec=240.0 + idx * 15.0,
            seap_assisted_grading_sec=95.0 + idx * 5.0,
        )
        items.append({
            "sample": sample,
            "gold_transcript": gt,
            "gold_labels": gl,
            "wav_bytes": wav_bytes,
        })
    return items


def load_official_corpus_items(corpus_dir: Path) -> list[dict[str, Any]]:
    from tools.validate_gold_corpus import validate_corpus_dir

    report = validate_corpus_dir(corpus_dir)
    if not report.ok:
        raise BenchmarkGuardError(f"Corpus structural validation failed: {report.structural_errors}")
    if not report.official_ready:
        raise BenchmarkGuardError(
            f"Corpus is NOT ready for official benchmark: {list(report.official_blockers[:5])}"
        )

    manifest = CorpusManifest.from_dict(
        json.loads((corpus_dir / "corpus_manifest.json").read_text(encoding="utf-8"))
    )
    loaded: list[dict[str, Any]] = []
    for sample in manifest.samples:
        gt = GoldTranscriptDoc.from_dict(
            json.loads((corpus_dir / "gold_transcripts" / f"{sample.sample_id}.json").read_text(encoding="utf-8"))
        )
        gl = GoldRubricLabelDoc.from_dict(
            json.loads((corpus_dir / "gold_labels" / f"{sample.sample_id}_gold.json").read_text(encoding="utf-8"))
        )
        wav_bytes = (corpus_dir / sample.canonical_relpath).read_bytes()
        loaded.append({
            "sample": sample,
            "gold_transcript": gt,
            "gold_labels": gl,
            "wav_bytes": wav_bytes,
        })
    return loaded


def main() -> int:
    parser = argparse.ArgumentParser(description="Run SEAP scientific benchmark")
    parser.add_argument("--mode", choices=("official", "synthetic-selftest"), required=True)
    parser.add_argument("--corpus-dir", type=Path, default=ROOT / "data" / "corpus_vi_v1")
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=None,
    )
    args = parser.parse_args()

    if args.mode == "synthetic-selftest":
        out_dir = args.out_dir or (ROOT / "tmp" / "benchmark_synthetic_selftest")
        fixture = DevFixtureASRProvider()
        summary = run_benchmark_on_items(
            mode="synthetic-selftest",
            items=build_synthetic_selftest_items(),
            asr_runner=lambda b, fname: fixture.transcribe(b, fname, "vi"),
            out_dir=out_dir,
            asr_mode="synthetic-selftest",
        )
        print(json.dumps({
            "benchmark_mode": summary["benchmark_mode"],
            "evaluated_samples": summary["evaluated_samples"],
            "out_dir": str(out_dir),
        }, ensure_ascii=False, indent=2))
        return 0

    out_dir = args.out_dir or (ROOT / "tests" / "evidence" / "benchmark_vi_v1")
    try:
        items = load_official_corpus_items(args.corpus_dir)
        from seap.voice.groq_adapter import GroqAdapter

        adapter = GroqAdapter()
        if _is_forbidden_mock_provider(adapter):
            raise BenchmarkGuardError("Forbidden mock/fixture ASR provider in official mode")
        summary = run_benchmark_on_items(
            mode="official",
            items=items,
            asr_runner=lambda b, fname: adapter.transcribe(b, filename=fname, language="vi"),
            out_dir=out_dir,
            asr_mode="live",
        )
    except BenchmarkGuardError as exc:
        print(f"OFFICIAL_BENCHMARK_BLOCKED: {exc}", file=sys.stderr)
        return 2
    print(json.dumps({
        "benchmark_mode": summary["benchmark_mode"],
        "evaluated_samples": summary["evaluated_samples"],
        "out_dir": str(out_dir),
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

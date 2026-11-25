"""Validate anonymized Gold Corpus integrity, zero-PII compliance, and official readiness."""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
for entry in (str(ROOT), str(SRC)):
    if entry not in sys.path:
        sys.path.insert(0, entry)

from seap.eval.schemas import (
    ALLOWED_CRITERION_KEYS,
    CorpusManifest,
    GoldRubricLabelDoc,
    GoldTranscriptDoc,
    MIN_OFFICIAL_CORPUS_SIZE,
    scan_text_for_pii,
)


@dataclass(frozen=True)
class CorpusValidationReport:
    ok: bool
    official_ready: bool
    sample_count: int
    consent_verified_count: int
    human_verified_transcripts: int
    instructor_verified_labels: int
    structural_errors: tuple[str, ...]
    official_blockers: tuple[str, ...]


def validate_corpus_dir(
    corpus_dir: Path,
    *,
    min_official_samples: int = MIN_OFFICIAL_CORPUS_SIZE,
) -> CorpusValidationReport:
    corpus_dir = Path(corpus_dir)
    structural_errors: list[str] = []
    official_blockers: list[str] = []

    manifest_path = corpus_dir / "corpus_manifest.json"
    if not manifest_path.is_file():
        return CorpusValidationReport(
            ok=False,
            official_ready=False,
            sample_count=0,
            consent_verified_count=0,
            human_verified_transcripts=0,
            instructor_verified_labels=0,
            structural_errors=(f"Missing corpus_manifest.json at {manifest_path}",),
            official_blockers=("Missing corpus_manifest.json",),
        )

    raw_manifest_text = manifest_path.read_text(encoding="utf-8")
    for pii_hit in scan_text_for_pii(raw_manifest_text):
        structural_errors.append(f"PII leak detected in corpus_manifest.json ({pii_hit})")

    try:
        manifest = CorpusManifest.from_dict(json.loads(raw_manifest_text))
    except Exception as exc:
        structural_errors.append(f"Invalid corpus_manifest.json schema: {exc}")
        return CorpusValidationReport(
            ok=False,
            official_ready=False,
            sample_count=0,
            consent_verified_count=0,
            human_verified_transcripts=0,
            instructor_verified_labels=0,
            structural_errors=tuple(structural_errors),
            official_blockers=("Manifest schema invalid",),
        )

    for file_path in sorted(corpus_dir.rglob("*")):
        if file_path.is_file():
            rel = file_path.relative_to(corpus_dir).as_posix()
            for pii_hit in scan_text_for_pii(rel):
                structural_errors.append(f"PII leak detected in corpus filename {rel} ({pii_hit})")

    consent_count = 0
    verified_transcripts = 0
    verified_labels = 0

    for entry in manifest.samples:
        sid = entry.sample_id
        audio_path = corpus_dir / entry.canonical_relpath
        if not audio_path.is_file():
            structural_errors.append(f"{sid}: missing canonical audio {entry.canonical_relpath}")
        else:
            actual_sha = hashlib.sha256(audio_path.read_bytes()).hexdigest()
            if actual_sha != entry.canonical_sha256:
                structural_errors.append(f"{sid}: canonical_sha256 mismatch")

        if entry.consent_verified:
            consent_count += 1
        else:
            official_blockers.append(f"{sid}: consent_verified=false")

        t_path = corpus_dir / "gold_transcripts" / f"{sid}.json"
        if not t_path.is_file():
            structural_errors.append(f"{sid}: missing gold_transcripts/{sid}.json")
        else:
            t_raw = t_path.read_text(encoding="utf-8")
            for pii_hit in scan_text_for_pii(t_raw):
                structural_errors.append(f"{sid}: PII leak in gold_transcript ({pii_hit})")
            try:
                tdoc = GoldTranscriptDoc.from_dict(json.loads(t_raw))
                for word in tdoc.words:
                    if word.end_ms > entry.duration_ms:
                        structural_errors.append(
                            f"{sid}: word span end_ms={word.end_ms} exceeds duration_ms={entry.duration_ms}"
                        )
                if tdoc.human_verified:
                    if not tdoc.reference_text.strip():
                        structural_errors.append(f"{sid}: human_verified=true but reference_text is empty")
                    elif not tdoc.annotator_a.strip() or not tdoc.annotator_b.strip() or tdoc.annotator_a == tdoc.annotator_b:
                        structural_errors.append(f"{sid}: human_verified=true requires two distinct annotators")
                    else:
                        verified_transcripts += 1
                else:
                    official_blockers.append(f"{sid}: gold transcript human_verified=false")
            except Exception as exc:
                structural_errors.append(f"{sid}: invalid gold_transcript JSON: {exc}")

        l_path = corpus_dir / "gold_labels" / f"{sid}_gold.json"
        if not l_path.is_file():
            structural_errors.append(f"{sid}: missing gold_labels/{sid}_gold.json")
        else:
            l_raw = l_path.read_text(encoding="utf-8")
            for pii_hit in scan_text_for_pii(l_raw):
                structural_errors.append(f"{sid}: PII leak in gold_labels ({pii_hit})")
            try:
                ldoc = GoldRubricLabelDoc.from_dict(json.loads(l_raw))
                for ev in ldoc.gold_evidences:
                    if ev.end_ms is not None and ev.end_ms > entry.duration_ms:
                        structural_errors.append(
                            f"{sid}: gold evidence end_ms={ev.end_ms} exceeds duration_ms={entry.duration_ms}"
                        )
                if ldoc.instructor_verified:
                    if set(ldoc.criterion_scores.keys()) != set(ALLOWED_CRITERION_KEYS):
                        structural_errors.append(
                            f"{sid}: instructor_verified=true requires scores for both CRIT-01 and CRIT-02"
                        )
                    else:
                        verified_labels += 1
                else:
                    official_blockers.append(f"{sid}: gold label instructor_verified=false")
            except Exception as exc:
                structural_errors.append(f"{sid}: invalid gold_labels JSON: {exc}")

    if len(manifest.samples) < min_official_samples:
        official_blockers.append(
            f"Corpus has {len(manifest.samples)} samples, minimum required for official benchmark is {min_official_samples}"
        )

    structural_ok = len(structural_errors) == 0
    official_ready = structural_ok and len(official_blockers) == 0
    return CorpusValidationReport(
        ok=structural_ok,
        official_ready=official_ready,
        sample_count=len(manifest.samples),
        consent_verified_count=consent_count,
        human_verified_transcripts=verified_transcripts,
        instructor_verified_labels=verified_labels,
        structural_errors=tuple(structural_errors),
        official_blockers=tuple(official_blockers),
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate SEAP Vietnamese Gold Corpus")
    parser.add_argument("--corpus-dir", type=Path, default=ROOT / "data" / "corpus_vi_v1")
    parser.add_argument(
        "--allow-incomplete",
        action="store_true",
        help="Validate structural integrity and zero-PII only without requiring official readiness.",
    )
    args = parser.parse_args()
    report = validate_corpus_dir(args.corpus_dir)
    payload = {
        "ok": report.ok,
        "official_ready": report.official_ready,
        "sample_count": report.sample_count,
        "consent_verified_count": report.consent_verified_count,
        "human_verified_transcripts": report.human_verified_transcripts,
        "instructor_verified_labels": report.instructor_verified_labels,
        "structural_errors": list(report.structural_errors),
        "official_blocker_count": len(report.official_blockers),
        "official_blockers_preview": list(report.official_blockers[:10]),
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    if not report.ok:
        return 1
    if not args.allow_incomplete and not report.official_ready:
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

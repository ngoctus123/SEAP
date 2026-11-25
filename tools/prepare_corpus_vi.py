"""One-way PII-safe corpus preparation and canonicalization tool (QT-10.1a/b)."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import io
import json
import math
from pathlib import Path
import sys
import wave
from typing import Iterable, Optional

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
for entry in (str(ROOT), str(SRC)):
    if entry not in sys.path:
        sys.path.insert(0, entry)

from seap.audio.canonicalize import canonicalize_audio
from seap.eval.schemas import (
    CorpusManifest,
    CorpusSampleEntry,
    CorpusSplit,
    GoldRubricLabelDoc,
    GoldTranscriptDoc,
    MAX_DURATION_MS,
    MIN_DURATION_MS,
    OutOfScopeControlEntry,
    classify_duration_tier,
    classify_snr_tier,
)

AUDIO_EXTENSIONS = {".mp3", ".wav", ".m4a", ".ogg", ".flac", ".webm"}
DEFAULT_CASE003_REF = ROOT / "tests" / "evidence" / "audio_verify00" / "CASE-003" / "before" / "source_audio.mp3"


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def estimate_wav_snr_db(wav_bytes: bytes) -> float:
    """Estimate active-speech vs noise-floor SNR (dB) on 16kHz 16-bit mono PCM WAV."""
    with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
        frames = wf.readframes(wf.getnframes())
    pcm = np.frombuffer(frames, dtype="<i2").astype(np.float64) / 32768.0
    if pcm.size < 320:
        return 0.0
    frame_len = 320  # 20 ms @ 16 kHz
    usable = (pcm.size // frame_len) * frame_len
    blocks = pcm[:usable].reshape(-1, frame_len)
    rms = np.sqrt(np.mean(blocks ** 2, axis=1) + 1e-12)
    noise_rms = float(np.percentile(rms, 15))
    speech_rms = float(np.percentile(rms, 90))
    if noise_rms <= 1e-9:
        return 45.0
    snr = 20.0 * math.log10(max(speech_rms, 1e-9) / max(noise_rms, 1e-9))
    return round(max(-10.0, min(60.0, snr)), 2)


def _default_exclude_hashes(explicit_hashes: Iterable[str]) -> set[str]:
    excluded = {item.strip().lower() for item in explicit_hashes if item and item.strip()}
    if DEFAULT_CASE003_REF.is_file():
        excluded.add(_sha256_bytes(DEFAULT_CASE003_REF.read_bytes()))
    return excluded


def prepare_corpus(
    *,
    raw_dir: Path,
    out_dir: Path,
    private_vault_path: Path,
    exclude_sha256: Iterable[str] = (),
    min_duration_ms: int = MIN_DURATION_MS,
    max_duration_ms: int = MAX_DURATION_MS,
    calibration_ratio: float = 0.30,
) -> dict:
    """Canonicalize and one-way anonymize raw presentations without exposing PII."""
    raw_dir = Path(raw_dir)
    out_dir = Path(out_dir)
    private_vault_path = Path(private_vault_path)
    if not raw_dir.is_dir():
        raise FileNotFoundError(f"Raw audio directory not found: {raw_dir}")

    excluded_hashes = _default_exclude_hashes(exclude_sha256)
    candidates = [
        path for path in raw_dir.iterdir()
        if path.is_file() and path.suffix.lower() in AUDIO_EXTENSIONS
    ]
    # Deterministic hash-ordered indexing so S01..Sxx never depends on student names.
    hashed_items: list[tuple[str, Path, bytes]] = []
    for path in candidates:
        raw_bytes = path.read_bytes()
        hashed_items.append((_sha256_bytes(raw_bytes), path, raw_bytes))
    hashed_items.sort(key=lambda item: item[0])

    existing_vault: dict[str, dict] = {}
    if private_vault_path.is_file():
        existing_vault = json.loads(private_vault_path.read_text(encoding="utf-8"))
    hash_to_existing_id = {
        entry["source_sha256"]: sid
        for sid, entry in existing_vault.get("mapping", {}).items()
        if isinstance(entry, dict) and "source_sha256" in entry
    }

    audio_out = out_dir / "audio"
    transcript_out = out_dir / "gold_transcripts"
    labels_out = out_dir / "gold_labels"
    for directory in (audio_out, transcript_out, labels_out, private_vault_path.parent):
        directory.mkdir(parents=True, exist_ok=True)

    used_ids = set(hash_to_existing_id.values())
    next_idx = 1

    def _next_sample_id() -> str:
        nonlocal next_idx
        while f"S{next_idx:02d}" in used_ids:
            next_idx += 1
        sid = f"S{next_idx:02d}"
        used_ids.add(sid)
        return sid

    existing_manifest_consent: dict[str, tuple[bool, Optional[str]]] = {}
    manifest_path = out_dir / "corpus_manifest.json"
    if manifest_path.is_file():
        prev = json.loads(manifest_path.read_text(encoding="utf-8"))
        for row in prev.get("samples", []):
            existing_manifest_consent[row["source_sha256"]] = (
                bool(row.get("consent_verified", False)),
                row.get("consent_form_ref"),
            )

    samples: list[CorpusSampleEntry] = []
    controls: list[OutOfScopeControlEntry] = []
    vault_mapping: dict[str, dict[str, str]] = {}
    skipped_out_of_range = 0
    control_idx = 1

    for src_sha, raw_path, raw_bytes in hashed_items:
        canon = canonicalize_audio(raw_bytes)
        if not canon.success:
            skipped_out_of_range += 1
            continue
        duration_ms = int(round(canon.duration_sec * 1000))
        if src_sha in excluded_hashes:
            controls.append(
                OutOfScopeControlEntry(
                    control_id=f"CTRL-EN-{control_idx:02d}",
                    reason="english_fail_closed_control_case003",
                    source_sha256=src_sha,
                    duration_ms=duration_ms,
                )
            )
            control_idx += 1
            continue
        if duration_ms < min_duration_ms or duration_ms > max_duration_ms:
            skipped_out_of_range += 1
            continue

        sample_id = hash_to_existing_id.get(src_sha) or _next_sample_id()
        wav_rel = f"audio/{sample_id}.wav"
        wav_target = out_dir / wav_rel
        wav_target.write_bytes(canon.canonical_bytes)
        canon_sha = _sha256_bytes(canon.canonical_bytes)
        snr_db = estimate_wav_snr_db(canon.canonical_bytes)
        consent_ok, consent_ref = existing_manifest_consent.get(src_sha, (False, None))

        samples.append(
            CorpusSampleEntry(
                sample_id=sample_id,
                source_sha256=src_sha,
                canonical_sha256=canon_sha,
                canonical_relpath=wav_rel,
                duration_ms=duration_ms,
                duration_tier=classify_duration_tier(duration_ms),
                estimated_snr_db=snr_db,
                snr_tier=classify_snr_tier(snr_db),
                split=CorpusSplit.HELD_OUT,  # Assigned below
                consent_verified=consent_ok,
                consent_form_ref=consent_ref,
            )
        )
        vault_mapping[sample_id] = {
            "source_sha256": src_sha,
            "raw_filename": raw_path.name,
        }

    # Assign calibration vs held_out deterministically across sorted sample IDs.
    samples.sort(key=lambda s: s.sample_id)
    cal_count = max(1, int(round(len(samples) * calibration_ratio))) if samples else 0
    final_samples: list[CorpusSampleEntry] = []
    for idx, item in enumerate(samples):
        split = CorpusSplit.CALIBRATION if idx < cal_count else CorpusSplit.HELD_OUT
        final_samples.append(
            CorpusSampleEntry(
                sample_id=item.sample_id,
                source_sha256=item.source_sha256,
                canonical_sha256=item.canonical_sha256,
                canonical_relpath=item.canonical_relpath,
                duration_ms=item.duration_ms,
                duration_tier=item.duration_tier,
                estimated_snr_db=item.estimated_snr_db,
                snr_tier=item.snr_tier,
                split=split,
                consent_verified=item.consent_verified,
                consent_form_ref=item.consent_form_ref,
            )
        )
        t_path = transcript_out / f"{item.sample_id}.json"
        if not t_path.is_file():
            t_path.write_text(
                json.dumps(GoldTranscriptDoc(sample_id=item.sample_id).to_dict(), ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
        l_path = labels_out / f"{item.sample_id}_gold.json"
        if not l_path.is_file():
            l_path.write_text(
                json.dumps(GoldRubricLabelDoc(sample_id=item.sample_id).to_dict(), ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )

    created_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    manifest = CorpusManifest(
        corpus_version="vi_it_v1",
        created_at=created_at,
        samples=tuple(final_samples),
        out_of_scope_controls=tuple(controls),
    )
    manifest_path.write_text(
        json.dumps(manifest.to_dict(), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    private_vault_path.write_text(
        json.dumps(
            {
                "warning": "LOCAL_PRIVATE_PII_VAULT_NEVER_COMMIT_OR_PUBLISH",
                "updated_at": created_at,
                "mapping": vault_mapping,
            },
            ensure_ascii=False,
            indent=2,
        ) + "\n",
        encoding="utf-8",
    )

    tier_counts = {
        "short_1_2m": sum(1 for s in final_samples if s.duration_tier.value == "short_1_2m"),
        "standard_2_5m": sum(1 for s in final_samples if s.duration_tier.value == "standard_2_5m"),
    }
    return {
        "corpus_version": manifest.corpus_version,
        "vi_samples": len(final_samples),
        "out_of_scope_controls": len(controls),
        "skipped_out_of_range": skipped_out_of_range,
        "duration_tiers": tier_counts,
        "manifest_path": str(manifest_path),
    }


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Anonymize and prepare Vietnamese SEAP corpus")
    parser.add_argument("--raw-dir", type=Path, default=ROOT / "SEAP_VOICE")
    parser.add_argument("--out-dir", type=Path, default=ROOT / "data" / "corpus_vi_v1")
    parser.add_argument(
        "--private-vault",
        type=Path,
        default=ROOT / "data" / "corpus_vi_private" / "pii_vault.local.json",
    )
    parser.add_argument("--exclude-sha256", action="append", default=[])
    return parser


def main() -> int:
    args = _parser().parse_args()
    summary = prepare_corpus(
        raw_dir=args.raw_dir,
        out_dir=args.out_dir,
        private_vault_path=args.private_vault,
        exclude_sha256=args.exclude_sha256,
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

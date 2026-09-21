"""Generates real acoustic benchmark evidence for SEAP-PRONUNCIATION-V0B gate.

Auditable run on demo_app/static/fixtures/seap_intro_fixture.wav:
- Model: facebook/wav2vec2-xlsr-53-espeak-cv-ft (rev: 2c733782da5604684829819a5eb744c193fe9398)
- G2P: seap-vi-g2p-v0b
- Aligner: seap-align-v0b
- Scorer: seap-pron-score-v0b
- Evidence output: tests/evidence/pronunciation_v0b/FIXTURE-RUN-001/
"""

import hashlib
import json
import os
import shutil
import time
from pathlib import Path

from seap.pronunciation.acoustic_adapter import LocalPretrainedWav2Vec2Adapter
from seap.pronunciation.contracts import OperatingMode
from seap.pronunciation.service import PronunciationService


def main():
    repo_root = Path(__file__).resolve().parent.parent
    wav_path = repo_root / "demo_app" / "static" / "fixtures" / "seap_intro_fixture.wav"
    output_dir = repo_root / "tests" / "evidence" / "pronunciation_v0b" / "FIXTURE-RUN-001"
    output_dir.mkdir(parents=True, exist_ok=True)

    with open(wav_path, "rb") as f:
        audio_bytes = f.read()

    audio_sha = hashlib.sha256(audio_bytes).hexdigest()
    ref_text = "Kính chào thầy cô và các bạn. Hôm nay em xin trình bày về bài nói dự án của em."

    adapter = LocalPretrainedWav2Vec2Adapter()
    service = PronunciationService(
        acoustic_adapter=adapter,
        evidence_base_dir=repo_root / "tests" / "evidence" / "pronunciation_v0b",
    )

    t0_total = time.time()
    t0_g2p = time.time()
    canonical_words = service.g2p.convert_text(ref_text)
    g2p_duration = time.time() - t0_g2p

    t0_inf = time.time()
    emission_result = adapter.extract_emissions(audio_bytes)
    inf_duration = time.time() - t0_inf

    t0_align = time.time()
    aligned_words = service.aligner.align(
        canonical_words,
        emission_result,
        token_resolver=adapter.get_token_id,
    )
    align_duration = time.time() - t0_align

    t0_score = time.time()
    scored_words = service.scorer.score(
        aligned_words,
        emission_result,
        token_resolver=adapter.get_token_id,
    )
    score_duration = time.time() - t0_score
    total_duration = time.time() - t0_total

    analysis_res = service.analyze(
        canonical_audio_bytes=audio_bytes,
        reference_text=ref_text,
        mode=OperatingMode.READ_ALOUD.value,
        source_audio_store_ref="fixture://seap_intro_fixture.wav",
        canonical_audio_store_ref="fixture://seap_intro_fixture.wav",
        source_audio_sha256=audio_sha,
        persist_evidence=True,
        analysis_id="FIXTURE-RUN-001",
    )

    # 1. input_audio_reference.json
    with open(output_dir / "input_audio_reference.json", "w", encoding="utf-8") as f:
        json.dump({
            "source_audio_store_ref": "fixture://seap_intro_fixture.wav",
            "canonical_audio_store_ref": "fixture://seap_intro_fixture.wav",
            "source_audio_sha256": audio_sha,
            "canonical_audio_sha256": audio_sha,
            "sample_rate": 16000,
            "channels": 1,
            "duration_sec": round(emission_result.duration_sec, 3),
        }, f, indent=2, ensure_ascii=False)

    # 2. canonical_phonemes.json
    with open(output_dir / "canonical_phonemes.json", "w", encoding="utf-8") as f:
        json.dump([w.to_dict() for w in canonical_words], f, indent=2, ensure_ascii=False)

    # 3. forced_alignment.json
    with open(output_dir / "forced_alignment.json", "w", encoding="utf-8") as f:
        json.dump([w.to_dict() for w in aligned_words], f, indent=2, ensure_ascii=False)

    # 4. acoustic_scores.json
    with open(output_dir / "acoustic_scores.json", "w", encoding="utf-8") as f:
        json.dump({
            "threshold_profile": service.scorer.threshold_profile,
            "threshold_profile_status": service.scorer.threshold_profile_status,
            "candidate_threshold": service.scorer.candidate_threshold,
            "score_version": service.scorer.score_version,
            "words": [
                {
                    "word_index": w.word_index,
                    "reference_word": w.reference_word,
                    "word_score_raw": w.word_score_raw,
                    "decision": w.decision,
                    "verification_status": w.verification_status,
                    "tone": w.tone,
                    "tone_status": w.tone_status,
                    "phones": [p.to_dict() for p in w.phones],
                }
                for w in scored_words
            ]
        }, f, indent=2, ensure_ascii=False)

    # 5. performance_benchmark.json
    with open(output_dir / "performance_benchmark.json", "w", encoding="utf-8") as f:
        json.dump({
            "audio_duration_sec": round(emission_result.duration_sec, 3),
            "g2p_duration_sec": round(g2p_duration, 4),
            "model_inference_duration_sec": round(inf_duration, 4),
            "alignment_duration_sec": round(align_duration, 4),
            "scoring_duration_sec": round(score_duration, 4),
            "total_pronunciation_analysis_duration_sec": round(total_duration, 4),
            "real_time_factor_rtf": round(total_duration / emission_result.duration_sec, 4),
            "hardware": {
                "device": "CPU",
                "sample_rate": 16000,
                "frame_stride_ms": 20.0,
            }
        }, f, indent=2, ensure_ascii=False)

    print(f"[OK] Generated V0B benchmark evidence in {output_dir}")
    print(f"[OK] Model Inference: {inf_duration:.2f}s | Alignment: {align_duration:.4f}s | RTF: {total_duration / emission_result.duration_sec:.4f}")

    # Mirror to G:\SEAP-review\evidence_pronunciation_v0b
    review_dir = Path(r"G:\SEAP-review\evidence_pronunciation_v0b\FIXTURE-RUN-001")
    review_dir.mkdir(parents=True, exist_ok=True)
    for fn in ["input_audio_reference.json", "canonical_phonemes.json", "forced_alignment.json", "acoustic_scores.json", "performance_benchmark.json", "pronunciation_analysis.json"]:
        src_file = output_dir / fn
        if src_file.exists():
            shutil.copy2(src_file, review_dir / fn)
    print(f"[OK] Mirrored V0B benchmark evidence to {review_dir}")


if __name__ == "__main__":
    main()

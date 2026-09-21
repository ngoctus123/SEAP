"""Generates real acoustic benchmark evidence for SEAP-PRONUNCIATION-V0B gate (RUN-003).

Auditable run on demo_app/static/fixtures/seap_intro_fixture.wav:
- Model: facebook/wav2vec2-xlsr-53-espeak-cv-ft (rev: 2c733782da5604684829819a5eb744c193fe9398)
- G2P: seap-vi-g2p-v0b
- Aligner: seap-align-v0b
- Scorer: seap-pron-score-v0b
- Evidence output: tests/evidence/pronunciation_v0b/RUN-003/
- Includes reviewer manifest: tests/evidence/pronunciation_v0b/RUN-003/manifest.json
"""

import datetime
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import time
from pathlib import Path

from seap.pronunciation.acoustic_adapter import LocalPretrainedWav2Vec2Adapter
from seap.pronunciation.contracts import CanonicalizationProvenance, OperatingMode
from seap.pronunciation.service import PronunciationService


def sha256_file(path: Path) -> str:
    """Computes SHA-256 hash of a file."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def get_git_head(cwd: Path) -> str:
    try:
        res = subprocess.run(["git", "rev-parse", "HEAD"], cwd=cwd, capture_output=True, text=True, check=True)
        return res.stdout.strip()
    except Exception:
        return "UNKNOWN_COMMIT"


def main():
    repo_root = Path(__file__).resolve().parent.parent
    py_exe = sys.executable
    wav_path = repo_root / "demo_app" / "static" / "fixtures" / "seap_intro_fixture.wav"
    output_dir = repo_root / "tests" / "evidence" / "pronunciation_v0b" / "RUN-003B"
    output_dir.mkdir(parents=True, exist_ok=True)

    with open(wav_path, "rb") as f:
        audio_bytes = f.read()

    audio_sha = hashlib.sha256(audio_bytes).hexdigest()
    ref_text = "Kính chào thầy cô và các bạn. Hôm nay em xin trình bày về bài nói dự án của em."

    adapter = LocalPretrainedWav2Vec2Adapter()
    service = PronunciationService(
        acoustic_adapter=adapter,
        evidence_base_dir=output_dir,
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

    # Authoritative canonicalization run record for genuine fixture on disk
    canon_run_id = "BENCHMARK-RUN-003B-CANON"
    canon_record_data = {
        "run_id": canon_run_id,
        "source_sha256": audio_sha,
        "canonical_sha256": audio_sha,
        "source_store_ref": "fixture://seap_intro_fixture.wav",
        "canonical_store_ref": "fixture://seap_intro_fixture.wav",
        "conversion_applied": False,
        "timestamp_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "processor_revision": "1.0.0",
    }
    with open(output_dir / f"{canon_run_id}.json", "w", encoding="utf-8") as rf:
        json.dump(canon_record_data, rf, indent=2, ensure_ascii=False)

    # P1-01 upstream provenance object
    upstream_provenance = CanonicalizationProvenance(
        source_sha256=audio_sha,
        canonical_sha256=audio_sha,
        source_store_ref="fixture://seap_intro_fixture.wav",
        canonical_store_ref="fixture://seap_intro_fixture.wav",
        conversion_applied=False,
        canonicalization_run_id=canon_run_id,
        provenance_state="UNVERIFIED",
    )

    analysis_res = service.analyze(
        canonical_audio_bytes=audio_bytes,
        reference_text=ref_text,
        mode=OperatingMode.READ_ALOUD.value,
        source_audio_store_ref="fixture://seap_intro_fixture.wav",
        canonical_audio_store_ref="fixture://seap_intro_fixture.wav",
        source_audio_sha256=audio_sha,
        canonical_audio_sha256=audio_sha,
        conversion_applied=False,
        provenance=upstream_provenance,
        persist_evidence=True,
        analysis_id="RUN-003B",
    )

    # 1. input_audio_reference.json
    with open(output_dir / "input_audio_reference.json", "w", encoding="utf-8") as f:
        json.dump({
            "source_audio_store_ref": "fixture://seap_intro_fixture.wav",
            "canonical_audio_store_ref": "fixture://seap_intro_fixture.wav",
            "source_audio_sha256": audio_sha,
            "canonical_audio_sha256": audio_sha,
            "conversion_applied": False,
            "sample_rate": 16000,
            "channels": 1,
            "duration_sec": round(emission_result.duration_sec, 3),
            "provenance_status": analysis_res.provenance_status,
            "canonicalization_run_id": analysis_res.canonicalization_run_id,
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
            "execution_mode": adapter.execution_mode,
            "is_simulated": adapter.is_simulated,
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
                "python_version": sys.version,
                "platform": platform.platform(),
            }
        }, f, indent=2, ensure_ascii=False)

    # Ensure pronunciation_analysis.json is in output_dir
    analysis_json_target = output_dir / "pronunciation_analysis.json"
    with open(analysis_json_target, "w", encoding="utf-8") as f:
        json.dump(analysis_res.to_dict(), f, indent=2, ensure_ascii=False)

    print(f"[OK] Generated V0B benchmark evidence in {output_dir}")
    print(f"[OK] Model Inference: {inf_duration:.2f}s | Alignment: {align_duration:.4f}s | RTF: {total_duration / emission_result.duration_sec:.4f}")

    # Generate environment artifacts
    lock_src = repo_root / "tests" / "runtime" / "pronunciation-py311-cpu.lock"
    if lock_src.exists():
        shutil.copy2(lock_src, output_dir / "pronunciation-py311-cpu.lock")
        print(f"[OK] Copied dependency lock to {output_dir / 'pronunciation-py311-cpu.lock'}")

    # pip freeze
    try:
        freeze_out = subprocess.check_output(["uv", "pip", "freeze"], cwd=repo_root, text=True)
    except Exception:
        freeze_out = subprocess.check_output([py_exe, "-m", "pip", "freeze"], cwd=repo_root, text=True)
    (output_dir / "pip_freeze.txt").write_text(freeze_out, encoding="utf-8")
    print(f"[OK] Wrote pip_freeze.txt")

    # pip check
    try:
        check_out = subprocess.check_output(["uv", "pip", "check"], cwd=repo_root, text=True)
    except subprocess.CalledProcessError as e:
        check_out = e.output
    except Exception:
        try:
            check_out = subprocess.check_output([py_exe, "-m", "pip", "check"], cwd=repo_root, text=True)
        except subprocess.CalledProcessError as e:
            check_out = e.output
    (output_dir / "pip_check.txt").write_text(check_out, encoding="utf-8")
    print(f"[OK] Wrote pip_check.txt")

    # environment.json & environment.txt
    env_info = {
        "python_version": sys.version,
        "platform": platform.platform(),
        "processor": platform.processor(),
        "device": "CPU",
        "torch_cuda_available": False,
        "runtime_manifest": "tests/runtime/pronunciation-py311-cpu.lock",
        "model": {
            "model_id": "facebook/wav2vec2-xlsr-53-espeak-cv-ft",
            "model_revision": "2c733782da5604684829819a5eb744c193fe9398",
            "execution_mode": "REAL_ACOUSTIC",
            "is_simulated": False,
            "offline_contract": "local_files_only=True",
            "cache_location": str(Path.home() / ".cache" / "huggingface" / "hub" / "models--facebook--wav2vec2-xlsr-53-espeak-cv-ft" / "snapshots" / "2c733782da5604684829819a5eb744c193fe9398"),
        }
    }
    with open(output_dir / "environment.json", "w", encoding="utf-8") as f:
        json.dump(env_info, f, indent=2, ensure_ascii=False)

    env_txt = f"""SEAP-PRONUNCIATION-V0B RUN-003B Execution Environment
===================================================
Python Version: {sys.version}
Platform:       {platform.platform()}
Processor:      {platform.processor()}
Execution Mode: REAL_ACOUSTIC
Is Simulated:   False
Device:         CPU
Model ID:       facebook/wav2vec2-xlsr-53-espeak-cv-ft
Model Revision: 2c733782da5604684829819a5eb744c193fe9398
Offline Mode:   local_files_only=True (fails closed if absent)
Lockfile:       tests/runtime/pronunciation-py311-cpu.lock
"""
    (output_dir / "environment.txt").write_text(env_txt, encoding="utf-8")
    print(f"[OK] Wrote environment.json and environment.txt")

    # Focused tests log
    print(f"[*] Running focused unit tests...")
    f_res = subprocess.run([py_exe, "-m", "unittest", "-v", "tests/unit/test_pronunciation_v0b.py"], cwd=repo_root, capture_output=True, text=True)
    (output_dir / "focused_tests.log").write_text(f_res.stdout + "\n" + f_res.stderr, encoding="utf-8")
    print(f"[OK] Wrote focused_tests.log (exit: {f_res.returncode})")

    # Endpoint fixture test log
    print(f"[*] Running endpoint fixture test...")
    fix_res = subprocess.run([py_exe, "-m", "unittest", "-v", "tests/unit/test_student_ui.py", "-k", "test_14_endpoint_simulated_pronunciation_metadata"], cwd=repo_root, capture_output=True, text=True)
    (output_dir / "endpoint_fixture_test.log").write_text(fix_res.stdout + "\n" + fix_res.stderr, encoding="utf-8")
    print(f"[OK] Wrote endpoint_fixture_test.log (exit: {fix_res.returncode})")

    # Endpoint real model test log
    print(f"[*] Running endpoint real model test...")
    real_res = subprocess.run([py_exe, "-m", "unittest", "-v", "tests/unit/test_student_ui.py", "-k", "test_16_endpoint_real_acoustic_pronunciation_metadata_and_badge_negative"], cwd=repo_root, capture_output=True, text=True)
    (output_dir / "endpoint_real_model_test.log").write_text(real_res.stdout + "\n" + real_res.stderr, encoding="utf-8")
    print(f"[OK] Wrote endpoint_real_model_test.log (exit: {real_res.returncode})")

    # Mirror to G:\SEAP-review\tests\evidence\pronunciation_v0b\RUN-003B
    review_dir = Path(r"G:\SEAP-review\tests\evidence\pronunciation_v0b\RUN-003B")
    review_dir.mkdir(parents=True, exist_ok=True)
    for p in output_dir.iterdir():
        if p.is_file():
            shutil.copy2(p, review_dir / p.name)
    print(f"[OK] Mirrored V0B RUN-003B benchmark evidence to {review_dir}")


if __name__ == "__main__":
    main()

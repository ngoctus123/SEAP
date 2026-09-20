"""Setup a complete, realistic simulated paired verification case (CASE-SIM-001)

Used exclusively for SEAP-AUDIO-VERIFY00-UI manual acceptance testing and visual verification.
Does not perform any real cloud provider calls.
"""

import sys
import shutil
from pathlib import Path

# Add src to sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from seap.voice.audio_verify_store import AudioVerifyStore
from seap.audio.canonicalize import canonicalize_audio
from seap.voice.quality import analyze_audio_bytes

def create_simulated_case():
    store = AudioVerifyStore(root_dir="tests/evidence/audio_verify00")
    case_id = "CASE-SIM-001"
    
    # If case already exists, clean up for fresh simulation setup
    case_dir = store.get_case_dir(case_id)
    if case_dir.exists():
        shutil.rmtree(case_dir, ignore_errors=True)

    # 1. Initialize case with Intended Script
    intended_script = (
        "Kính chào hội đồng khoa học. Hôm nay tôi xin báo cáo tiến độ "
        "nghiên cứu nền tảng đánh giá bài nói tự động SEAP."
    )
    store.init_case(
        case_id=case_id,
        intended_script=intended_script,
        target_spans=["hội đồng khoa học", "nghiên cứu", "bài nói tự động SEAP"],
        speaker_group_id="PILOT-SIMULATION",
        notes="Simulation case created for SEAP-AUDIO-VERIFY00-UI manual acceptance evidence."
    )
    print(f"[*] Initialized case {case_id}")

    # Read genuine fixture audio
    fixture_audio_path = Path("demo_app/static/fixtures/seap_intro_fixture.wav")
    if fixture_audio_path.exists():
        audio_bytes = fixture_audio_path.read_bytes()
    else:
        # Fallback 1-second 16kHz mono WAV
        import io, wave, struct
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(16000)
            wf.writeframes(struct.pack("<16000h", *([500] * 16000)))
        audio_bytes = buf.getvalue()

    canon_res = canonicalize_audio(audio_bytes, filename="audio.wav")
    qa_report = analyze_audio_bytes(canon_res.canonical_bytes)

    # 2. Store BEFORE run (Simulated ASR with speaker slip)
    before_asr_text = (
        "Kính chào hội đồng khoa học. Hôm nay tôi xin báo cáo tiến độ "
        "nghiên kíu nền tảng đánh giá bài lói tự động SEAP."
    )
    before_raw = {
        "text": before_asr_text,
        "duration": 5.42,
        "language": "vi",
        "segments": [
            {
                "id": 0,
                "start": 0.0,
                "end": 2.2,
                "text": "Kính chào hội đồng khoa học.",
                "avg_logprob": -0.15,
                "no_speech_prob": 0.01
            },
            {
                "id": 1,
                "start": 2.2,
                "end": 5.42,
                "text": "Hôm nay tôi xin báo cáo tiến độ nghiên kíu nền tảng đánh giá bài lói tự động SEAP.",
                "avg_logprob": -0.22,
                "no_speech_prob": 0.02
            }
        ],
        "words": []  # Whisper large-v3-turbo standard: no word probabilities
    }
    cvd_advisory = {
        "status": "NEEDS_REVIEW",
        "confidence_available": False,
        "message": "Không có word-level confidence từ provider. CVD chỉ đưa cảnh báo để người kiểm tra nghe lại.",
        "candidate_items": [
            {
                "token": "nghiên kíu",
                "start": 3.1,
                "end": 3.8,
                "note": "Từ ngữ có thể là biến thể phát âm hoặc lỗi phát âm (nghiên cứu -> nghiên kíu)"
            },
            {
                "token": "bài lói",
                "start": 4.2,
                "end": 4.8,
                "note": "Lỗi lẫn lộn phụ âm đầu L/N (bài nói -> bài lói)"
            }
        ]
    }
    store.store_phase_run(
        case_id=case_id,
        phase="before",
        audio_bytes=audio_bytes,
        raw_provider_resp=before_raw,
        cvd_result=cvd_advisory,
        qa_report=qa_report,
        provenance=canon_res.provenance,
        provider="SEAP Simulation Fixture (Whisper-v3-Turbo Emulated)",
        canonical_audio_bytes=canon_res.canonical_bytes,
        adapter_calls=0,
        is_simulated=True,
        execution_mode="SIMULATION_FIXTURE"
    )
    print("[*] Stored BEFORE run & CVD advisory")

    # 3. Store Human Verbatim BEFORE (Rev 1)
    store.store_human_verbatim(
        case_id=case_id,
        phase="before",
        transcript=before_asr_text,
        reviewer_alias="LeNgocTu-Lead",
        uncertain_spans=[
            {
                "status": "UNCERTAIN",
                "start_sec": 4.1,
                "end_sec": 4.9,
                "human_note": "Người nói bị líu lưỡi giữa âm 'nói' và 'lói', nghe kỹ lại ở 4.5s."
            }
        ],
        unresolved_notes=["Phông nền phòng thu có tiếng quạt nhỏ lúc mở đầu."]
    )
    print("[*] Stored Human Verbatim BEFORE (Rev 1)")

    # 4. Store Reviewer Assessment & Feedback
    store.store_reviewer_feedback(
        case_id=case_id,
        reviewer_alias="LeNgocTu-Lead",
        classification="SPEAKER_ERROR",
        feedback_to_speaker=(
            "Phát âm chuẩn từ 'nghiên cứu' (tránh phát âm bẹt thành 'nghiên kíu'). "
            "Đặc biệt lưu ý phát âm chuẩn âm đầu N trong 'bài nói', tránh lẫn lộn thành L ('bài lói')."
        ),
        disputed_spans=[
            {"span": "nghiên kíu", "intended": "nghiên cứu", "category": "pronunciation_vowel"},
            {"span": "bài lói", "intended": "bài nói", "category": "consonant_l_n"}
        ]
    )
    print("[*] Stored Reviewer Assessment & Feedback")

    # 5. Store AFTER run (Speaker re-reads script after receiving feedback)
    after_asr_text = (
        "Kính chào hội đồng khoa học. Hôm nay tôi xin báo cáo tiến độ "
        "nghiên cứu nền tảng đánh giá bài nói tự động SEAP."
    )
    after_raw = {
        "text": after_asr_text,
        "duration": 5.38,
        "language": "vi",
        "segments": [
            {
                "id": 0,
                "start": 0.0,
                "end": 2.1,
                "text": "Kính chào hội đồng khoa học.",
                "avg_logprob": -0.12,
                "no_speech_prob": 0.01
            },
            {
                "id": 1,
                "start": 2.1,
                "end": 5.38,
                "text": "Hôm nay tôi xin báo cáo tiến độ nghiên cứu nền tảng đánh giá bài nói tự động SEAP.",
                "avg_logprob": -0.14,
                "no_speech_prob": 0.01
            }
        ],
        "words": []
    }
    store.store_phase_run(
        case_id=case_id,
        phase="after",
        audio_bytes=audio_bytes,
        raw_provider_resp=after_raw,
        cvd_result=None,
        qa_report=qa_report,
        provenance=canon_res.provenance,
        provider="SEAP Simulation Fixture (Whisper-v3-Turbo Emulated)",
        canonical_audio_bytes=canon_res.canonical_bytes,
        adapter_calls=0,
        is_simulated=True,
        execution_mode="SIMULATION_FIXTURE"
    )
    print("[*] Stored AFTER run")

    # 6. Store Human Verbatim AFTER
    store.store_human_verbatim(
        case_id=case_id,
        phase="after",
        transcript=after_asr_text,
        reviewer_alias="LeNgocTu-Lead",
        uncertain_spans=[],
        unresolved_notes=["Phát âm chuẩn xác toàn bộ kịch bản, âm lượng đồng đều."]
    )
    print("[*] Stored Human Verbatim AFTER")

    # 7. Generate Paired Comparison
    comp = store.build_comparison(
        case_id=case_id,
        notes="Người nói đã tiếp thu phản hồi: sửa hoàn toàn lỗi 'nghiên kíu' -> 'nghiên cứu' và 'bài lói' -> 'bài nói'."
    )
    print(f"[*] Generated Paired Comparison for case: {case_id}")
    print(f"[+] Case {case_id} fully ready for UI verification!")

if __name__ == "__main__":
    create_simulated_case()

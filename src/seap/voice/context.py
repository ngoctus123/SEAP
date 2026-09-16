"""SEAP Contextual Voice Decision (CVD) - Spoken Context & Audio Crop Builder.

Constructs safe, injection-free context prompts for Groq challenger re-decoding
and slices target audio segments with bounded duration and offset metadata.
"""

import io
import re
import wave
from typing import List, Optional, Tuple
from seap.voice.contracts import CVDWordSpan, UncertaintySpan

MAX_CONTEXT_TOKENS = 150
MAX_CROP_DURATION_SEC = 5.0
DEFAULT_PADDING_SEC = 0.4

INJECTION_PATTERNS = [
    r"(?i)ignore\s+(all\s+)?(previous|prior)\s+instructions",
    r"(?i)system\s*:",
    r"(?i)assistant\s*:",
    r"(?i)user\s*:",
    r"```",
    r"<[^>]+>",
    r"(?i)drop\s+table",
    r"(?i)insert\s+into",
]


def sanitize_text(text: Optional[str]) -> str:
    """Strip injection patterns, tags, and abnormal control characters."""
    if not text:
        return ""

    cleaned = text
    for pat in INJECTION_PATTERNS:
        cleaned = re.sub(pat, " ", cleaned)

    # Remove non-printable control characters except spaces
    cleaned = "".join(ch for ch in cleaned if ch.isprintable() or ch in (" ", "\n"))
    # Normalize excessive whitespace
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def build_context_prompt(
    words: List[CVDWordSpan],
    target_span: UncertaintySpan,
    window_words: int = 5,
    glossary: Optional[List[str]] = None
) -> str:
    """Build a sanitized context prompt within the 150 token budget."""
    left_context: List[str] = []
    right_context: List[str] = []

    for w in words:
        if w.end_sec <= target_span.start_sec:
            left_context.append(w.word)
        elif w.start_sec >= target_span.end_sec:
            right_context.append(w.word)

    left_str = " ".join(left_context[-window_words:])
    right_str = " ".join(right_context[:window_words])

    parts = []
    if left_str or right_str:
        context_phrase = f"{left_str} ___ {right_str}".strip()
        parts.append(f"Context: {context_phrase}")

    if glossary:
        clean_glossary = [sanitize_text(g) for g in glossary if sanitize_text(g)]
        if clean_glossary:
            parts.append(f"Glossary: {', '.join(clean_glossary[:5])}")

    prompt = sanitize_text(". ".join(parts))

    # Token budget safeguard (~4 chars per token, max 150 tokens = 600 chars)
    if len(prompt) > (MAX_CONTEXT_TOKENS * 4):
        prompt = prompt[:MAX_CONTEXT_TOKENS * 4].rsplit(" ", 1)[0]

    return prompt


def crop_audio_segment(
    audio_path: str,
    start_sec: float,
    end_sec: float,
    padding_sec: float = DEFAULT_PADDING_SEC,
    audio_bytes: Optional[bytes] = None
) -> Tuple[bytes, float, float]:
    """Slice target audio segment from a WAV file or in-memory WAV snapshot and return (WAV bytes, crop_start_sec, crop_end_sec)."""
    source = io.BytesIO(audio_bytes) if audio_bytes is not None else audio_path
    with wave.open(source, "rb") as wf:
        framerate = wf.getframerate()
        nchannels = wf.getnchannels()
        sampwidth = wf.getsampwidth()
        total_frames = wf.getnframes()
        total_duration = total_frames / float(framerate)

        if start_sec >= total_duration or start_sec < 0:
            raise ValueError(f"Crop start {start_sec:.2f}s is out of bounds for audio duration {total_duration:.2f}s")

        crop_start = max(0.0, start_sec - padding_sec)
        raw_crop_end = min(total_duration, end_sec + padding_sec)
        crop_end = min(raw_crop_end, crop_start + MAX_CROP_DURATION_SEC)

        start_frame = int(crop_start * framerate)
        end_frame = int(crop_end * framerate)
        frames_to_read = max(0, end_frame - start_frame)

        wf.setpos(start_frame)
        raw_frames = wf.readframes(frames_to_read)

    out_io = io.BytesIO()
    with wave.open(out_io, "wb") as out_wf:
        out_wf.setnchannels(nchannels)
        out_wf.setsampwidth(sampwidth)
        out_wf.setframerate(framerate)
        out_wf.writeframes(raw_frames)

    return out_io.getvalue(), crop_start, crop_end
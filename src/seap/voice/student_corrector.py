"""Speech-preserving correction candidate engine for SEAP-STUDENT-UI-V1.

Adheres strictly to ASTRA_ANTI_SEAP_STUDENT_UI_V1_ASSIGNMENT_20260921.md:
- Raw transcript is immutable direct ASR output.
- Corrected transcript is generated separately.
- Changed spans are encapsulated in CorrectionCandidate objects with status='UNVERIFIED'.
- Timings are mapped from acoustic segments; no fabricated timestamps.
- Conservative correction: speech-preserving, not essay rewriting.
"""

import re
from dataclasses import dataclass, asdict
from typing import List, Optional, Dict, Any, Tuple, Union


# Common spoken/pronunciation/regional variants in Vietnamese speech
PRONUNCIATION_VARIANTS: Dict[str, str] = {
    "nghiên kíu": "nghiên cứu",
    "bài lói": "bài nói",
    "lói": "nói",
    "nàm": "làm",
    "dự ớn": "dự án",
    "thầy kô": "thầy cô",
    "mô hìn": "mô hình",
    "chánh xác": "chính xác",
    "giúp đở": "giúp đỡ",
    "chương chình": "chương trình",
    "kiểm chấn": "kiểm chứng",
    "nắng nghe": "lắng nghe",
    "mô hình lát-v3": "mô hình Large-v3",
    "uých-x-pơ": "Whisper",
    "uýt-x-pơ": "Whisper",
}

# Legitimate Vietnamese reduplication roots (từ láy / lặp từ tự nhiên mang ý nghĩa giảm nhẹ/miêu tả)
VIETNAMESE_REDUPLICATIONS = {
    "vui", "đẹp", "xanh", "đỏ", "trắng", "vàng", "đen", "nâu",
    "xa", "gần", "cao", "thấp", "dài", "ngắn", "to", "nhỏ", "bé",
    "dày", "mỏng", "nặng", "nhẹ", "sâu", "nông", "rõ", "khẽ", "êm",
    "ấm", "mát", "lạnh", "nóng", "nồng", "chậm", "mau", "nhanh", "từ",
    "ít", "nhiều", "buồn", "ngon", "ngọt", "cay", "mặn", "chua", "thoảng",
    "sớm", "chiều", "ngày", "đêm", "người", "nhà", "năm", "tháng",
    "đi", "lại", "gật", "cười", "nói", "nhìn", "ngó", "chờ", "ngóng",
    "run", "rung", "lắc", "bay", "lượn", "trôi", "chảy", "thổi", "cuộn",
    "vờn", "vẫy", "nhấp", "nhô", "bập", "bùng", "chập", "chờn",
}


@dataclass
class CorrectionCandidate:
    correction_id: str
    start_sec: Optional[float]
    end_sec: Optional[float]
    original: str
    suggested: str
    category: str  # REPETITION, NORMALIZATION_CANDIDATE, PRONUNCIATION_CANDIDATE, LEXICAL, UNCERTAIN
    status: str = "UNVERIFIED"
    source: Optional[str] = None
    pronunciation_analysis_id: Optional[str] = None
    reference_word_index: Optional[int] = None
    word_score_raw: Optional[float] = None
    score_version: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        d = {
            "correction_id": self.correction_id,
            "start_sec": self.start_sec,
            "end_sec": self.end_sec,
            "original": self.original,
            "suggested": self.suggested,
            "category": self.category,
            "status": self.status,
        }
        if self.source is not None:
            d["source"] = self.source
        if self.pronunciation_analysis_id is not None:
            d["pronunciation_analysis_id"] = self.pronunciation_analysis_id
        if self.reference_word_index is not None:
            d["reference_word_index"] = self.reference_word_index
        if self.word_score_raw is not None:
            d["word_score_raw"] = self.word_score_raw
        if self.score_version is not None:
            d["score_version"] = self.score_version
        return d


class StudentCorrector:
    """Extracts conservative, speech-preserving correction candidates from raw ASR transcript and acoustic segments."""

    def __init__(self, pronunciation_dict: Optional[Dict[str, str]] = None):
        self.pronunciation_dict = dict(PRONUNCIATION_VARIANTS)
        if pronunciation_dict:
            self.pronunciation_dict.update(pronunciation_dict)

    def analyze(
        self,
        raw_transcript: str,
        segments: Optional[List[Dict[str, Any]]] = None,
        intended_script: Optional[str] = None,
        pronunciation_candidates: Optional[List[Union[CorrectionCandidate, Dict[str, Any]]]] = None,
    ) -> Tuple[str, str, List[CorrectionCandidate]]:
        """Analyzes raw ASR transcript and returns (raw_transcript, corrected_transcript, corrections).

        Guarantees:
        - raw_transcript is returned completely unmodified.
        - corrected_transcript is synthesized separately.
        - Every difference is represented by a CorrectionCandidate.
        - Text-only dictionary replacements emit NORMALIZATION_CANDIDATE (never PRONUNCIATION_CANDIDATE).
        - PRONUNCIATION_CANDIDATE originates strictly from Pronunciation V0 acoustic evidence.
        - Timings are extracted from segments or acoustic alignment without fabrication.
        """
        if not raw_transcript or not raw_transcript.strip():
            return raw_transcript, raw_transcript, []

        clean_raw = raw_transcript.strip()
        segments = segments or []

        # Build word tokens with approximate or exact timing from segments
        word_records = self._tokenize_with_timing(clean_raw, segments)

        corrections: List[CorrectionCandidate] = []
        corr_counter = 1

        # 1. Detect multi-word text normalization variants first (NORMALIZATION_CANDIDATE)
        consumed_indices = set()
        for phrase, target in sorted(self.pronunciation_dict.items(), key=lambda x: -len(x[0])):
            phrase_tokens = phrase.split()
            phrase_len = len(phrase_tokens)
            if phrase_len <= 1:
                continue

            for i in range(len(word_records) - phrase_len + 1):
                if any((i + k) in consumed_indices for k in range(phrase_len)):
                    continue

                sub_words = [word_records[i + k]["word_clean"].lower() for k in range(phrase_len)]
                if " ".join(sub_words) == phrase.lower():
                    start_t = word_records[i]["start"]
                    end_t = word_records[i + phrase_len - 1]["end"]
                    orig_span = " ".join(word_records[i + k]["word_raw"] for k in range(phrase_len))
                    
                    candidate = CorrectionCandidate(
                        correction_id=f"C{corr_counter:03d}",
                        start_sec=round(start_t, 2) if start_t is not None else None,
                        end_sec=round(end_t, 2) if end_t is not None else None,
                        original=orig_span,
                        suggested=target,
                        category="NORMALIZATION_CANDIDATE",
                        status="UNVERIFIED",
                        source="TEXT_DICTIONARY",
                    )
                    corrections.append(candidate)
                    corr_counter += 1
                    for k in range(phrase_len):
                        consumed_indices.add(i + k)

        # 2. Token-level pass: Repetitions (stutter) and single-word normalization variants
        i = 0
        while i < len(word_records):
            if i in consumed_indices:
                i += 1
                continue

            current_rec = word_records[i]
            w_clean = current_rec["word_clean"].lower()

            # Check for repetition / stutter (e.g. "em em", "là là")
            if i + 1 < len(word_records) and (i + 1) not in consumed_indices:
                next_rec = word_records[i + 1]
                next_clean = next_rec["word_clean"].lower()
                if (
                    w_clean
                    and w_clean == next_clean
                    and len(w_clean) > 0
                    and w_clean not in VIETNAMESE_REDUPLICATIONS
                ):
                    if not re.search(r"[,;]$", current_rec["word_raw"]):
                        start_t = next_rec["start"]
                        end_t = next_rec["end"]
                        candidate = CorrectionCandidate(
                            correction_id=f"C{corr_counter:03d}",
                            start_sec=round(start_t, 2) if start_t is not None else None,
                            end_sec=round(end_t, 2) if end_t is not None else None,
                            original=next_rec["word_raw"],
                            suggested="",  # Deletion in corrected transcript
                            category="REPETITION",
                            status="UNVERIFIED",
                            source="STUTTER_DETECTOR",
                        )
                        corrections.append(candidate)
                        corr_counter += 1
                        consumed_indices.add(i + 1)
                        i += 2
                        continue

            # Check for single-word text normalization variant
            if w_clean in self.pronunciation_dict:
                target = self.pronunciation_dict[w_clean]
                start_t = current_rec["start"]
                end_t = current_rec["end"]
                candidate = CorrectionCandidate(
                    correction_id=f"C{corr_counter:03d}",
                    start_sec=round(start_t, 2) if start_t is not None else None,
                    end_sec=round(end_t, 2) if end_t is not None else None,
                    original=current_rec["word_raw"],
                    suggested=target,
                    category="NORMALIZATION_CANDIDATE",
                    status="UNVERIFIED",
                    source="TEXT_DICTIONARY",
                )
                corrections.append(candidate)
                corr_counter += 1
                consumed_indices.add(i)
                i += 1
                continue

            # Check low-confidence acoustic segments (UNCERTAIN)
            if current_rec.get("is_uncertain", False):
                start_t = current_rec["start"]
                end_t = current_rec["end"]
                candidate = CorrectionCandidate(
                    correction_id=f"C{corr_counter:03d}",
                    start_sec=round(start_t, 2) if start_t is not None else None,
                    end_sec=round(end_t, 2) if end_t is not None else None,
                    original=current_rec["word_raw"],
                    suggested=current_rec["word_raw"],  # Speech-preserving: keep original
                    category="UNCERTAIN",
                    status="UNVERIFIED",
                    source="ASR_CONFIDENCE",
                )
                corrections.append(candidate)
                corr_counter += 1
                consumed_indices.add(i)
                i += 1
                continue

            i += 1

        # 3. Integrate genuine acoustic PRONUNCIATION_CANDIDATE objects
        if pronunciation_candidates:
            for p_cand in pronunciation_candidates:
                if isinstance(p_cand, dict):
                    corr_obj = CorrectionCandidate(
                        correction_id=f"C{corr_counter:03d}",
                        start_sec=p_cand.get("start_sec"),
                        end_sec=p_cand.get("end_sec"),
                        original=p_cand.get("original", ""),
                        suggested=p_cand.get("suggested", p_cand.get("original", "")),
                        category="PRONUNCIATION_CANDIDATE",
                        status="UNVERIFIED",
                        source=p_cand.get("source", "PRONUNCIATION_V0"),
                        pronunciation_analysis_id=p_cand.get("pronunciation_analysis_id"),
                        reference_word_index=p_cand.get("reference_word_index"),
                        word_score_raw=p_cand.get("word_score_raw"),
                        score_version=p_cand.get("score_version"),
                    )
                elif isinstance(p_cand, CorrectionCandidate):
                    corr_obj = CorrectionCandidate(
                        correction_id=f"C{corr_counter:03d}",
                        start_sec=p_cand.start_sec,
                        end_sec=p_cand.end_sec,
                        original=p_cand.original,
                        suggested=p_cand.suggested,
                        category="PRONUNCIATION_CANDIDATE",
                        status="UNVERIFIED",
                        source=p_cand.source or "PRONUNCIATION_V0",
                        pronunciation_analysis_id=p_cand.pronunciation_analysis_id,
                        reference_word_index=p_cand.reference_word_index,
                        word_score_raw=p_cand.word_score_raw,
                        score_version=p_cand.score_version,
                    )
                else:
                    continue

                corrections.append(corr_obj)
                corr_counter += 1

        # 4. Synthesize corrected_transcript using applied corrections
        corrected_transcript = self._synthesize_corrected(clean_raw, corrections)

        return raw_transcript, corrected_transcript, corrections

    def _tokenize_with_timing(
        self,
        text: str,
        segments: List[Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        """Maps raw transcript words to acoustic timing from Whisper segments."""
        raw_words = text.split()
        records: List[Dict[str, Any]] = []

        if not segments:
            for w in raw_words:
                records.append({
                    "word_raw": w,
                    "word_clean": re.sub(r"[^\w\s]", "", w, flags=re.UNICODE),
                    "start": None,
                    "end": None,
                    "is_uncertain": False,
                })
            return records

        seg_idx = 0
        total_segs = len(segments)

        for w in raw_words:
            w_clean = re.sub(r"[^\w\s]", "", w, flags=re.UNICODE)
            assigned_seg = None
            for s_i in range(seg_idx, total_segs):
                seg = segments[s_i]
                seg_text = seg.get("text", "")
                if w in seg_text or w_clean in seg_text:
                    assigned_seg = seg
                    seg_idx = s_i
                    break

            if assigned_seg is None and seg_idx < total_segs:
                assigned_seg = segments[seg_idx]

            start_t = None
            end_t = None
            is_uncertain = False

            if assigned_seg:
                start_t = assigned_seg.get("start")
                end_t = assigned_seg.get("end")
                avg_logprob = assigned_seg.get("avg_logprob", 0.0)
                no_speech_prob = assigned_seg.get("no_speech_prob", 0.0)
                if (avg_logprob is not None and avg_logprob < -0.7) or (no_speech_prob is not None and no_speech_prob > 0.5):
                    is_uncertain = True

            records.append({
                "word_raw": w,
                "word_clean": w_clean,
                "start": start_t,
                "end": end_t,
                "is_uncertain": is_uncertain,
            })

        return records

    def _synthesize_corrected(self, base_text: str, corrections: List[CorrectionCandidate]) -> str:
        """Applies candidate modifications to produce the corrected transcript."""
        if not corrections:
            return re.sub(r"\s+", " ", base_text).strip()

        result_text = base_text
        for corr in corrections:
            orig = corr.original
            sugg = corr.suggested
            if corr.category == "REPETITION":
                clean_orig = re.sub(r"[^\w\s]", "", orig)
                trailing_punc = re.findall(r"[^\w\s]+$", orig)
                punc = trailing_punc[0] if trailing_punc else ""
                pattern = r"\b" + re.escape(clean_orig) + r"\b[^\w\s]*\s+\b" + re.escape(clean_orig) + r"\b[^\w\s]*"
                replacement = clean_orig + punc
                result_text = re.sub(pattern, replacement, result_text, count=1, flags=re.IGNORECASE)
            elif orig and sugg and orig.lower() != sugg.lower():
                pattern = r"\b" + re.escape(orig) + r"\b"
                result_text = re.sub(pattern, sugg, result_text, count=1, flags=re.IGNORECASE)

        result_text = re.sub(r"\s+", " ", result_text).strip()
        return result_text

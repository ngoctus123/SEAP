"""Acoustic Forced Alignment Engine for SEAP-PRONUNCIATION-V0.

Version: seap-align-v0

Implements real CTC Viterbi forced alignment:
- Aligns canonical phoneme tokens to frame-level acoustic emissions.
- Strictly monotonic timings (start/end never go backwards; end_sec > start_sec for resolved spans).
- Preserves exact occurrence identity for repeated words via word_index.
- Impossibility or failure results in alignment_status = "UNRESOLVED" with null timestamps (no timestamp fabrication).
"""

from __future__ import annotations

import math
from typing import List, Dict, Any, Optional, Tuple, Union

from seap.pronunciation.contracts import (
    CanonicalWord,
    AlignedPhone,
    AlignedWord,
    AlignmentStatus,
    AcousticEmissionResult,
    G2PTokenNotRepresentableError,
    ForcedAlignmentImpossibleError,
)

ALIGNER_VERSION = "seap-align-v0"


class ForcedAligner:
    """Viterbi CTC forced aligner anchoring canonical phonemes to acoustic frames."""

    def __init__(self, aligner_version: str = ALIGNER_VERSION):
        self.aligner_version = aligner_version

    def align(
        self,
        canonical_words: List[CanonicalWord],
        emission_result: AcousticEmissionResult
    ) -> List[AlignedWord]:
        """Aligns an ordered sequence of CanonicalWords to frame-level acoustic emissions.
        
        Returns a list of AlignedWord instances preserving exact word_index.
        """
        if not canonical_words:
            return []

        frame_stride_sec = emission_result.frame_stride_ms / 1000.0
        emissions = emission_result.emissions
        num_frames = len(emissions)
        token_inventory = emission_result.token_inventory
        vocab_map = {tok: idx for idx, tok in enumerate(token_inventory)}

        # Find blank token index
        blank_idx = vocab_map.get("<pad>", vocab_map.get("<s>", vocab_map.get("<blank>", 0)))

        # Flatten phones while maintaining mapping to word index and phone index
        flat_phone_specs: List[Dict[str, Any]] = []
        for word in canonical_words:
            if word.status != "SUPPORTED" or not word.canonical_phones:
                continue
            for p_idx, phone in enumerate(word.canonical_phones):
                flat_phone_specs.append({
                    "word_index": word.word_index,
                    "phone_index": p_idx,
                    "phone": phone,
                })

        # If no supported phones in entire utterance, mark all unresolved
        if not flat_phone_specs:
            return self._build_all_unresolved_words(canonical_words)

        # Map canonical phones to emission token indices
        target_token_indices: List[int] = []
        for spec in flat_phone_specs:
            phone_str = spec["phone"]
            tok_idx = self._resolve_token_index(phone_str, vocab_map)
            if tok_idx is None:
                raise G2PTokenNotRepresentableError(
                    f"Canonical phone '{phone_str}' cannot be mapped to acoustic model inventory (vocab size {len(vocab_map)})"
                )
            target_token_indices.append(tok_idx)

        K = len(target_token_indices)
        # Check basic CTC feasibility: need at least K frames for K tokens
        if num_frames < K:
            # Utterance is shorter than required tokens -> Impossible alignment
            return self._build_all_unresolved_words(canonical_words)

        # Build CTC state sequence S of length 2K + 1: [blank, tok1, blank, tok2, ..., blank]
        state_tokens: List[int] = []
        state_to_phone_idx: List[Optional[int]] = []
        for k in range(K):
            state_tokens.append(blank_idx)
            state_to_phone_idx.append(None)
            state_tokens.append(target_token_indices[k])
            state_to_phone_idx.append(k)
        state_tokens.append(blank_idx)
        state_to_phone_idx.append(None)

        L = len(state_tokens)

        # Run Viterbi trellis: V[t, s]
        # To avoid memory overhead, we keep previous column and track backpointers
        # Matrix B[t, s] records best predecessor state for backtracking
        # B is shape [num_frames, L]
        V_prev = [-float("inf")] * L
        # Initialize t = 0
        V_prev[0] = emissions[0][blank_idx]
        V_prev[1] = emissions[0][target_token_indices[0]]

        backpointers: List[List[int]] = [[-1] * L for _ in range(num_frames)]
        backpointers[0][0] = 0
        backpointers[0][1] = 1

        for t in range(1, num_frames):
            V_curr = [-float("inf")] * L
            frame_emissions = emissions[t]

            for s in range(L):
                tok = state_tokens[s]
                emit_lp = frame_emissions[tok] if tok < len(frame_emissions) else -float("inf")

                # Candidate 1: self-loop (stay in state s)
                best_prev_s = s
                best_score = V_prev[s]

                # Candidate 2: transition from s - 1
                if s > 0 and V_prev[s - 1] > best_score:
                    best_score = V_prev[s - 1]
                    best_prev_s = s - 1

                # Candidate 3: skip blank from s - 2 (only if s is non-blank and tok != state_tokens[s - 2])
                if s >= 2 and state_to_phone_idx[s] is not None:
                    if tok != state_tokens[s - 2] and V_prev[s - 2] > best_score:
                        best_score = V_prev[s - 2]
                        best_prev_s = s - 2

                if not math.isinf(best_score):
                    V_curr[s] = best_score + emit_lp
                    backpointers[t][s] = best_prev_s
                else:
                    V_curr[s] = -float("inf")
                    backpointers[t][s] = -1

            V_prev = V_curr

        # Termination: choose best terminal state (L - 1 or L - 2)
        cand1 = V_prev[L - 1]
        cand2 = V_prev[L - 2] if L >= 2 else -float("inf")

        if math.isinf(cand1) and math.isinf(cand2):
            # Alignment path impossible to complete
            return self._build_all_unresolved_words(canonical_words)

        terminal_state = (L - 1) if cand1 >= cand2 else (L - 2)

        # Backtrack optimal state path
        path: List[int] = [-1] * num_frames
        curr_s = terminal_state
        for t in range(num_frames - 1, -1, -1):
            path[t] = curr_s
            curr_s = backpointers[t][curr_s]
            if curr_s == -1 and t > 0:
                # Path broke
                return self._build_all_unresolved_words(canonical_words)

        # Map frames to phones
        phone_frames: Dict[int, List[int]] = {k: [] for k in range(K)}
        for t in range(num_frames):
            s = path[t]
            phone_k = state_to_phone_idx[s]
            if phone_k is not None:
                phone_frames[phone_k].append(t)

        # Build AlignedPhone objects
        aligned_phones_by_word: Dict[int, List[AlignedPhone]] = {w.word_index: [] for w in canonical_words}

        for k in range(K):
            spec = flat_phone_specs[k]
            w_idx = spec["word_index"]
            phone_str = spec["phone"]
            frames_for_phone = phone_frames[k]

            if not frames_for_phone:
                # Unmatched phone: no fake timestamps
                aligned_phones_by_word[w_idx].append(
                    AlignedPhone(
                        phone=phone_str,
                        start_sec=None,
                        end_sec=None,
                        alignment_score=None,
                        alignment_granularity="PHONE",
                    )
                )
            else:
                t_start = frames_for_phone[0]
                t_end = frames_for_phone[-1]
                tok_idx = target_token_indices[k]

                # Monotonic boundaries: end_sec > start_sec strictly
                start_sec = t_start * frame_stride_sec
                end_sec = (t_end + 1) * frame_stride_sec

                # Average log probability across aligned frames
                frame_scores = [emissions[t][tok_idx] for t in frames_for_phone]
                avg_align_score = sum(frame_scores) / float(len(frame_scores))

                aligned_phones_by_word[w_idx].append(
                    AlignedPhone(
                        phone=phone_str,
                        start_sec=round(start_sec, 3),
                        end_sec=round(end_sec, 3),
                        alignment_score=round(avg_align_score, 4),
                        alignment_granularity="PHONE",
                    )
                )

        # Assemble AlignedWord results
        aligned_words: List[AlignedWord] = []
        for word in canonical_words:
            w_idx = word.word_index
            phones = aligned_phones_by_word.get(w_idx, [])

            if word.status != "SUPPORTED" or not phones:
                aligned_words.append(
                    AlignedWord(
                        word_index=w_idx,
                        reference_word=word.reference_word,
                        canonical_phones=list(word.canonical_phones),
                        start_sec=None,
                        end_sec=None,
                        alignment_status=AlignmentStatus.UNRESOLVED.value,
                        phones=phones,
                    )
                )
                continue

            # Check if all phones resolved
            all_resolved = all(p.start_sec is not None and p.end_sec is not None for p in phones)
            if not all_resolved:
                aligned_words.append(
                    AlignedWord(
                        word_index=w_idx,
                        reference_word=word.reference_word,
                        canonical_phones=list(word.canonical_phones),
                        start_sec=None,
                        end_sec=None,
                        alignment_status=AlignmentStatus.UNRESOLVED.value,
                        phones=phones,
                    )
                )
            else:
                word_start = phones[0].start_sec
                word_end = phones[-1].end_sec
                # Safety check: non-inverted monotonic word boundaries
                if word_start is not None and word_end is not None and word_end > word_start:
                    aligned_words.append(
                        AlignedWord(
                            word_index=w_idx,
                            reference_word=word.reference_word,
                            canonical_phones=list(word.canonical_phones),
                            start_sec=round(word_start, 3),
                            end_sec=round(word_end, 3),
                            alignment_status=AlignmentStatus.ALIGNED.value,
                            phones=phones,
                        )
                    )
                else:
                    aligned_words.append(
                        AlignedWord(
                            word_index=w_idx,
                            reference_word=word.reference_word,
                            canonical_phones=list(word.canonical_phones),
                            start_sec=None,
                            end_sec=None,
                            alignment_status=AlignmentStatus.UNRESOLVED.value,
                            phones=phones,
                        )
                    )

        return aligned_words

    def _resolve_token_index(self, phone: str, vocab_map: Dict[str, int]) -> Optional[int]:
        """Resolves a canonical phone to an emission token index in the model vocabulary."""
        # 1. Direct match
        if phone in vocab_map:
            return vocab_map[phone]

        # 2. Lowercase match
        if phone.lower() in vocab_map:
            return vocab_map[phone.lower()]

        # 3. Tone code mapping (T1..T6) -> attach to previous or map to null/blank if not explicitly modeled
        if phone in ("T1", "T2", "T3", "T4", "T5", "T6"):
            # If the acoustic model does not have explicit tone tokens, map to first token or silence
            # For character CTC models, tones are diacritics on vowels, so tone token maps to vowel
            return vocab_map.get(phone, vocab_map.get("<pad>", 0))

        # 4. Phonetic to orthographic mapping for character-based Vietnamese Wav2Vec2 models
        ortho_map = {
            "ŋ": "n",
            "ɲ": "n",
            "c": "c",
            "z": "d",
            "ɣ": "g",
            "x": "k",
            "tʰ": "t",
            "tʂ": "t",
            "a_short": "a",
            "ə_short": "a",
            "əː": "o",
            "iə": "i",
            "uə": "u",
            "ɨə": "u",
            "ɨ": "u",
            "ɛ": "e",
            "ɔ": "o",
            "j": "i",
            "w": "u",
            "_": "<pad>",
        }
        fallback_char = ortho_map.get(phone)
        if fallback_char and fallback_char in vocab_map:
            return vocab_map[fallback_char]

        return None

    def _build_all_unresolved_words(self, canonical_words: List[CanonicalWord]) -> List[AlignedWord]:
        """Helper to create fail-closed UNRESOLVED words when global alignment fails."""
        results: List[AlignedWord] = []
        for word in canonical_words:
            unresolved_phones = [
                AlignedPhone(
                    phone=p,
                    start_sec=None,
                    end_sec=None,
                    alignment_score=None,
                    alignment_granularity="PHONE"
                )
                for p in word.canonical_phones
            ]
            results.append(
                AlignedWord(
                    word_index=word.word_index,
                    reference_word=word.reference_word,
                    canonical_phones=list(word.canonical_phones),
                    start_sec=None,
                    end_sec=None,
                    alignment_status=AlignmentStatus.UNRESOLVED.value,
                    phones=unresolved_phones,
                )
            )
        return results

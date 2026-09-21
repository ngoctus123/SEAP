"""Deterministic Vietnamese Canonical G2P Engine.

Version: seap-vi-g2p-v0b
Profile: vi_reference_v0

Performs auditable, deterministic Grapheme-to-Phoneme conversion:
- Unicode normalization (NFC/NFD)
- Strict separation of SEGMENTAL_PHONES and TONE (F02)
- Tone is PRESERVED_NOT_SCORED on syllable/word, not appended to the phone stream
- Initial / Medial / Nucleus / Coda extraction into IPA units
- Punctuation stripping & preservation of exact word indices (0, 1, 2, ...)
- Explicit status = "UNSUPPORTED" for foreign words, acronyms, or unsupported tokens
"""

from __future__ import annotations

import re
import unicodedata
from typing import List, Tuple, Optional, Dict, Any

from seap.pronunciation.contracts import (
    CanonicalWord,
    SyllableStructure,
)
from seap.pronunciation.phoneme_inventory import (
    PROFILE_ID,
    TONES,
    INITIAL_CONSONANTS,
    MEDIAL_GLIDES,
    NUCLEI,
    CODAS,
)

G2P_VERSION = "seap-vi-g2p-v0b"

# Unicode tone combining characters in NFD
TONE_COMBINING_MAP = {
    "\u0300": "huyen",  # `
    "\u0309": "hoi",    # ?
    "\u0303": "nga",    # ~
    "\u0301": "sac",    # /
    "\u0323": "nang",   # .
}

# Multi-letter initials in order of length
MULTI_INITIALS = ["ngh", "ng", "nh", "ch", "kh", "ph", "th", "tr", "gh", "gi", "qu"]
SINGLE_INITIALS = ["b", "c", "d", "đ", "g", "h", "k", "l", "m", "n", "p", "r", "s", "t", "v", "x"]

# Multi-letter codas
MULTI_CODAS = ["ng", "nh", "ch"]
SINGLE_CODAS = ["c", "m", "n", "p", "t", "i", "y", "u", "o"]

# Diphthong endings that are nucleus, NOT codas
DIPHTHONG_VOWELS = {"ia", "ya", "ua", "ưa", "iê", "yê", "uô", "ươ"}


class CanonicalG2P:
    """Deterministic Vietnamese G2P Converter (V0B)."""

    def __init__(self, profile_id: str = PROFILE_ID):
        self.profile_id = profile_id
        self.g2p_version = G2P_VERSION

    def convert_text(self, text: str) -> List[CanonicalWord]:
        """Converts raw reference text into an ordered list of CanonicalWords.
        
        Guarantees:
        - Preserves exact occurrence word_index (0, 1, 2, ...).
        - Separates punctuation cleanly without corrupting phonetic tokens.
        - Segmental phones contain only IPA units (no tone tags).
        - Tone is retained as a separate suprasegmental property.
        - Unsupported tokens receive status='UNSUPPORTED' with zero fake phonemes.
        """
        if not text or not text.strip():
            return []

        # Step 1: Unicode normalize NFC
        norm_text = unicodedata.normalize("NFC", text.strip())

        # Step 2: Extract words and tokens
        raw_tokens = norm_text.split()
        canonical_words: List[CanonicalWord] = []

        for idx, raw_tok in enumerate(raw_tokens):
            # Clean punctuation from edges
            clean_tok = self._strip_punctuation(raw_tok).lower()

            if not clean_tok:
                # Token was only punctuation (e.g. "...", "---")
                canonical_words.append(
                    CanonicalWord(
                        word_index=idx,
                        reference_word=raw_tok,
                        syllables=[],
                        segmental_phones=[],
                        tone="",
                        tone_status="PRESERVED_NOT_SCORED",
                        status="UNSUPPORTED",
                        pronunciation_profile_id=self.profile_id,
                        g2p_version=self.g2p_version,
                    )
                )
                continue

            # Parse Vietnamese syllable
            syllable, status = self._parse_syllable(clean_tok)

            if status == "SUPPORTED" and syllable is not None:
                canonical_words.append(
                    CanonicalWord(
                        word_index=idx,
                        reference_word=raw_tok,
                        syllables=[syllable],
                        segmental_phones=syllable.segmental_phones,
                        tone=syllable.tone,
                        tone_status="PRESERVED_NOT_SCORED",
                        status="SUPPORTED",
                        pronunciation_profile_id=self.profile_id,
                        g2p_version=self.g2p_version,
                    )
                )
            else:
                # Unsupported foreign word, number, acronym, etc.
                canonical_words.append(
                    CanonicalWord(
                        word_index=idx,
                        reference_word=raw_tok,
                        syllables=[],
                        segmental_phones=[],
                        tone="",
                        tone_status="PRESERVED_NOT_SCORED",
                        status="UNSUPPORTED",
                        pronunciation_profile_id=self.profile_id,
                        g2p_version=self.g2p_version,
                    )
                )

        return canonical_words

    def _strip_punctuation(self, word: str) -> str:
        """Strips non-alphanumeric punctuation while preserving Vietnamese diacritics."""
        return re.sub(r"^[^\w]+|[^\w]+$", "", word, flags=re.UNICODE)

    def _parse_syllable(self, token: str) -> Tuple[Optional[SyllableStructure], str]:
        """Parses a single normalized lowercase token into Vietnamese phonological parts."""
        # 1. Decompose tone via NFD
        nfd = unicodedata.normalize("NFD", token)
        detected_tone = "ngang"
        clean_chars = []

        for ch in nfd:
            if ch in TONE_COMBINING_MAP:
                detected_tone = TONE_COMBINING_MAP[ch]
            else:
                clean_chars.append(ch)

        # Recompose base word without tone mark
        base_word = unicodedata.normalize("NFC", "".join(clean_chars))

        if not base_word or not re.match(r"^[a-zà-ỹđ]+$", base_word):
            # Contains digits or invalid characters
            return None, "UNSUPPORTED"

        # 2. Extract Initial Consonant (Âm đầu)
        initial_ortho = ""
        initial_phone = ""
        remainder = base_word

        # Check multi-character initials first
        for init in MULTI_INITIALS:
            if remainder.startswith(init):
                initial_ortho = init
                remainder = remainder[len(init):]
                break

        if not initial_ortho:
            for init in SINGLE_INITIALS:
                if remainder.startswith(init):
                    initial_ortho = init
                    remainder = remainder[len(init):]
                    break

        # Map initial ortho to phone
        if initial_ortho == "qu":
            initial_phone = "k"
            # 'qu' carries medial 'u'
            remainder = "u" + remainder
        elif initial_ortho in INITIAL_CONSONANTS:
            initial_phone = INITIAL_CONSONANTS[initial_ortho]
        else:
            initial_phone = ""

        # 3. Extract Medial Glide (Âm đệm) if present
        medial_phone: Optional[str] = None
        if len(remainder) >= 2 and remainder[0] in ("u", "o") and remainder[1] in ("a", "e", "ă", "â", "ê", "i", "y"):
            # Check if this isn't a known diphthong (like ua, uô)
            if not remainder.startswith(("ua", "uô")):
                medial_phone = "w"
                remainder = remainder[1:]

        # 4. Extract Coda (Âm cuối)
        coda_ortho = ""
        coda_phone = ""

        # Check multi-char coda first
        for coda in MULTI_CODAS:
            if remainder.endswith(coda) and len(remainder) > len(coda):
                coda_ortho = coda
                remainder = remainder[:-len(coda)]
                break

        if not coda_ortho:
            for coda in SINGLE_CODAS:
                if remainder.endswith(coda) and len(remainder) > len(coda):
                    # Check that remainder without coda is still a vowel
                    prefix = remainder[:-len(coda)]
                    if any(v in prefix for v in ("a", "ă", "â", "e", "ê", "i", "y", "o", "ô", "ơ", "u", "ư")):
                        coda_ortho = coda
                        remainder = prefix
                        break

        if coda_ortho in CODAS:
            coda_phone = CODAS[coda_ortho]

        # 5. Remainder is Nucleus (Âm chính)
        nucleus_ortho = remainder
        if nucleus_ortho not in NUCLEI:
            # Check if unreduced diphthong or variant
            if nucleus_ortho in ("ie", "ye"):
                nucleus_ortho = "iê" if nucleus_ortho == "ie" else "yê"
            elif nucleus_ortho in ("uo",):
                nucleus_ortho = "uô"
            elif nucleus_ortho in ("ươ", "ưa"):
                nucleus_ortho = "ươ"

        if nucleus_ortho not in NUCLEI:
            return None, "UNSUPPORTED"

        nucleus_phone = NUCLEI[nucleus_ortho]
        tone_code = TONES.get(detected_tone, "T1")

        # Assemble pure segmental phones: Initial, (Medial), Nucleus, (Coda)
        # Note: Tone is intentionally NOT included here (P0 - F02 fix)
        segmental_phones: List[str] = []
        if initial_phone:
            segmental_phones.append(initial_phone)
        if medial_phone:
            segmental_phones.append(medial_phone)
        segmental_phones.append(nucleus_phone)
        if coda_phone:
            segmental_phones.append(coda_phone)

        syllable = SyllableStructure(
            initial=initial_ortho if initial_ortho else None,
            nucleus=nucleus_ortho,
            coda=coda_ortho if coda_ortho else None,
            tone=detected_tone,
            segmental_phones=segmental_phones,
            tone_status="PRESERVED_NOT_SCORED",
        )

        return syllable, "SUPPORTED"

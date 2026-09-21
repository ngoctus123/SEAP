"""Vietnamese Phoneme Inventory for SEAP-PRONUNCIATION-V0B.

Profile: vi_reference_v0
A deterministic, versioned reference inventory based on Vietnamese phonological structure:
Syllable = Initial + (Medial) + Nucleus + Coda, with Tone as a suprasegmental attribute.

Strict separation:
- SEGMENTAL_PHONES: canonical IPA units directly compatible with acoustic model inventory
- TONES: preserved at syllable and word layer as PRESERVED_NOT_SCORED (never mapped to blank)
"""

from typing import Dict, List, Set, Optional, Tuple, Any


PROFILE_ID = "vi_reference_v0"

# 6 Vietnamese Tones (Suprasegmental - PRESERVED_NOT_SCORED in V0B)
TONES: Dict[str, str] = {
    "ngang": "T1",  # Level (không dấu)
    "huyen": "T2",  # Falling (huyền)
    "hoi":   "T3",  # Dipping-rising (hỏi)
    "nga":   "T4",  # Glottal-rising (ngã)
    "sac":   "T5",  # High-rising (sắc)
    "nang":  "T6",  # Glottal-falling (nặng)
}

TONE_NAMES = set(TONES.keys())
TONE_CODES = set(TONES.values())

# Initial Consonants (Âm đầu) -> IPA
INITIAL_CONSONANTS: Dict[str, str] = {
    "b": "b",
    "c": "k",
    "k": "k",
    "q": "k",
    "ch": "c",
    "d": "z",
    "gi": "z",
    "r": "z",
    "đ": "d",
    "g": "ɣ",
    "gh": "ɣ",
    "h": "h",
    "kh": "x",
    "l": "l",
    "m": "m",
    "n": "n",
    "ng": "ŋ",
    "ngh": "ŋ",
    "nh": "ɲ",
    "p": "p",
    "ph": "f",
    "s": "s",
    "x": "s",
    "t": "t",
    "th": "tʰ",
    "tr": "ʈ",
    "v": "v",
    "": "",  # Zero initial (onsetless)
}

# Medial Glides (Âm đệm) -> IPA
MEDIAL_GLIDES: Dict[str, str] = {
    "u": "w",
    "o": "w",
}

# Nuclei / Vowels (Âm chính) -> IPA
NUCLEI: Dict[str, str] = {
    "a": "a",
    "ă": "ɐ",
    "â": "ə",
    "e": "ɛ",
    "ê": "e",
    "i": "i",
    "y": "i",
    "o": "ɔ",
    "ô": "o",
    "ơ": "ɜ",
    "u": "u",
    "ư": "ɨ",
    # Diphthongs -> IPA units
    "ia": "iə",
    "iê": "iə",
    "ya": "iə",
    "yê": "iə",
    "ua": "uo",
    "uô": "uo",
    "ưa": "ɨə",
    "ươ": "ɨə",
}

# Codas / Final Consonants and Semivowels (Âm cuối) -> IPA
CODAS: Dict[str, str] = {
    "": "",  # Open syllable
    "c": "k",
    "ch": "c",
    "m": "m",
    "n": "n",
    "ng": "ŋ",
    "nh": "ɲ",
    "p": "p",
    "t": "t",
    # Semivowel codas
    "i": "j",
    "y": "j",
    "u": "w",
    "o": "w",
}

# Explicit Canonical-to-Model Token mapping for facebook/wav2vec2-xlsr-53-espeak-cv-ft
# Maps each canonical IPA phone to its exact token string in the model's vocabulary
CANONICAL_TO_MODEL_PHONES: Dict[str, str] = {
    # Onsets & Codas
    "b": "b",
    "k": "k",
    "c": "c",
    "z": "z",
    "d": "d",
    "ɣ": "ɣ",
    "h": "h",
    "x": "x",
    "l": "l",
    "m": "m",
    "n": "n",
    "ŋ": "ŋ",
    "ɲ": "ɲ",
    "p": "p",
    "f": "f",
    "s": "s",
    "t": "t",
    "tʰ": "tʰ",
    "ʈ": "ʈ",
    "v": "v",
    "w": "w",
    "j": "j",
    # Nuclei
    "a": "a",
    "ɐ": "ɐ",
    "ə": "ə",
    "ɛ": "ɛ",
    "e": "e",
    "i": "i",
    "ɔ": "ɔ",
    "o": "o",
    "ɜ": "ɜ",
    "u": "u",
    "ɨ": "ɨ",
    "iə": "iə",
    "uo": "uo",
    "ɨə": "ɨ",  # If compound, mapped or split
}


def get_profile_info() -> Dict[str, Any]:
    """Returns metadata for the vi_reference_v0 phoneme inventory profile."""
    return {
        "profile_id": PROFILE_ID,
        "language": "vi",
        "description": "Deterministic Vietnamese Reference Phonological Profile (Segmental IPA units + Preserved Tone)",
        "tones": list(TONES.keys()),
        "tone_codes": list(TONES.values()),
        "tone_status": "PRESERVED_NOT_SCORED",
        "initials_count": len(INITIAL_CONSONANTS),
        "nuclei_count": len(NUCLEI),
        "codas_count": len(CODAS),
        "acoustic_token_mapping_count": len(CANONICAL_TO_MODEL_PHONES),
    }


def is_valid_tone(tone: str) -> bool:
    """Checks whether a tone name or code is part of the inventory."""
    return tone in TONE_NAMES or tone in TONE_CODES

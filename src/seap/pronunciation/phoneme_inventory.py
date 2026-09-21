"""Vietnamese Phoneme Inventory for SEAP-PRONUNCIATION-V0.

Profile: vi_reference_v0
A deterministic, versioned reference inventory based on Vietnamese phonological structure:
Syllable = Initial + (Medial) + Nucleus + Coda + Tone

Tone is strictly preserved across all representations.
"""

from typing import Dict, List, Set, Optional, Tuple, Any


PROFILE_ID = "vi_reference_v0"

# 6 Vietnamese Tones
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

# Initial Consonants (Âm đầu)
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
    "tr": "tʂ",
    "v": "v",
    "": "_",  # Zero initial (onsetless)
}

# Medial Glides (Âm đệm)
MEDIAL_GLIDES: Dict[str, str] = {
    "u": "w",
    "o": "w",
}

# Nuclei / Vowels (Âm chính)
NUCLEI: Dict[str, str] = {
    "a": "a",
    "ă": "a_short",
    "â": "ə_short",
    "e": "ɛ",
    "ê": "e",
    "i": "i",
    "y": "i",
    "o": "ɔ",
    "ô": "o",
    "ơ": "əː",
    "u": "u",
    "ư": "ɨ",
    # Diphthongs
    "ia": "iə",
    "iê": "iə",
    "ya": "iə",
    "yê": "iə",
    "ua": "uə",
    "uô": "uə",
    "ưa": "ɨə",
    "ươ": "ɨə",
}

# Codas / Final Consonants and Semivowels (Âm cuối)
CODAS: Dict[str, str] = {
    "": "_",  # Open syllable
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


def get_profile_info() -> Dict[str, Any]:
    """Returns metadata for the vi_reference_v0 phoneme inventory profile."""
    return {
        "profile_id": PROFILE_ID,
        "language": "vi",
        "description": "Deterministic Vietnamese Reference Phonological Profile (Northern/Standard baseline with preserved tone)",
        "tones": list(TONES.keys()),
        "tone_codes": list(TONES.values()),
        "initials_count": len(INITIAL_CONSONANTS),
        "nuclei_count": len(NUCLEI),
        "codas_count": len(CODAS),
    }


def is_valid_tone(tone: str) -> bool:
    """Checks whether a tone name or code is part of the inventory."""
    return tone in TONE_NAMES or tone in TONE_CODES

"""SEAP Pronunciation Subsystem (SEAP-PRONUNCIATION-V0).

Acoustic Evidence + Canonical Pronunciation (G2P) + Forced Alignment + Acoustic Scoring.
"""

from seap.pronunciation.contracts import (
    PronunciationDecision,
    VerificationStatus,
    AlignmentStatus,
    OperatingMode,
    PronunciationError,
    PronunciationModelUnavailableError,
    UnsupportedAcousticTokenError,
    G2PTokenNotRepresentableError,
    ForcedAlignmentImpossibleError,
    InvalidCanonicalAudioError,
    InvalidProvenanceError,
    CanonicalizationProvenance,
    PhonemeToken,
    SyllableStructure,
    CanonicalWord,
    AlignedPhone,
    AlignedWord,
    AcousticEmissionResult,
    PronunciationAnalysisResult,
)
from seap.pronunciation.phoneme_inventory import (
    PROFILE_ID,
    TONES,
    INITIAL_CONSONANTS,
    MEDIAL_GLIDES,
    NUCLEI,
    CODAS,
    get_profile_info,
)
from seap.pronunciation.canonical_g2p import CanonicalG2P, G2P_VERSION
from seap.pronunciation.forced_aligner import ForcedAligner, ALIGNER_VERSION
from seap.pronunciation.scorer import PronunciationScorer, SCORE_VERSION, DEFAULT_THRESHOLD_PROFILE
from seap.pronunciation.acoustic_adapter import (
    BaseAcousticModelAdapter,
    LocalPretrainedWav2Vec2Adapter,
    FixtureAcousticAdapter,
)
from seap.pronunciation.service import PronunciationService

__all__ = [
    "PronunciationDecision",
    "VerificationStatus",
    "AlignmentStatus",
    "OperatingMode",
    "PronunciationError",
    "PronunciationModelUnavailableError",
    "UnsupportedAcousticTokenError",
    "G2PTokenNotRepresentableError",
    "ForcedAlignmentImpossibleError",
    "InvalidCanonicalAudioError",
    "InvalidProvenanceError",
    "CanonicalizationProvenance",
    "SyllableStructure",
    "CanonicalWord",
    "AlignedPhone",
    "AlignedWord",
    "AcousticEmissionResult",
    "PronunciationAnalysisResult",
    "PROFILE_ID",
    "TONES",
    "INITIAL_CONSONANTS",
    "MEDIAL_GLIDES",
    "NUCLEI",
    "CODAS",
    "get_profile_info",
    "CanonicalG2P",
    "G2P_VERSION",
    "ForcedAligner",
    "ALIGNER_VERSION",
    "PronunciationScorer",
    "SCORE_VERSION",
    "DEFAULT_THRESHOLD_PROFILE",
    "BaseAcousticModelAdapter",
    "LocalPretrainedWav2Vec2Adapter",
    "FixtureAcousticAdapter",
    "PronunciationService",
]

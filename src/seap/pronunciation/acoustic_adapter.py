"""Pluggable Acoustic Model Adapters for SEAP-PRONUNCIATION-V0B.

Adheres strictly to ASTRA_SEAP_PRONUNCIATION_V0_AUDIT_AND_V0B_ASSIGNMENT_20260921.md:
- Section 3 (F01): Phone-compatible acoustic model (facebook/wav2vec2-xlsr-53-espeak-cv-ft)
- Section 3 (F01): Explicit canonical-phone ↔ model-phone mapping (no lossy collapsing)
- Section 5 (F03): Authoritative unit mapping shared by aligner and scorer via get_token_id
- Section 8: Pluggable adapter interface
- Section 8: Fail-closed on missing model (PRONUNCIATION_MODEL_UNAVAILABLE)
- Section 9: Local-first execution without new third-party cloud APIs
- Section 27: Strict canonical audio validation (16kHz mono PCM)
"""

from __future__ import annotations

import io
import os
import wave
from abc import ABC, abstractmethod
from pathlib import Path
from typing import List, Dict, Any, Optional, Union, Tuple

import numpy as np

try:
    import torch
    from transformers import Wav2Vec2ForCTC, Wav2Vec2FeatureExtractor, Wav2Vec2CTCTokenizer
    TRANSFORMERS_AVAILABLE = True
except Exception:
    TRANSFORMERS_AVAILABLE = False

from seap.pronunciation.contracts import (
    AcousticEmissionResult,
    PronunciationModelUnavailableError,
    UnsupportedAcousticTokenError,
    InvalidCanonicalAudioError,
)
from seap.pronunciation.phoneme_inventory import CANONICAL_TO_MODEL_PHONES

DEFAULT_WAV2VEC2_MODEL_ID = "facebook/wav2vec2-xlsr-53-espeak-cv-ft"
DEFAULT_WAV2VEC2_REVISION = "2c733782da5604684829819a5eb744c193fe9398"


class BaseAcousticModelAdapter(ABC):
    """Abstract base class for SEAP acoustic model adapters."""

    def __init__(self, sample_rate: int = 16000, frame_stride_ms: float = 20.0):
        self.sample_rate = sample_rate
        self.frame_stride_ms = frame_stride_ms

    @abstractmethod
    def get_token_id(self, phone: str) -> Optional[int]:
        """Resolves a canonical phone to its authoritative acoustic model token ID.
        
        Returns None if the phone cannot be represented without lossy collapse.
        """
        pass

    @abstractmethod
    def extract_emissions(self, canonical_audio: Union[bytes, str, Path]) -> AcousticEmissionResult:
        """Extract frame-level acoustic log-probabilities from canonical 16kHz mono audio."""
        pass

    def validate_canonical_wav_bytes(self, audio_bytes: bytes) -> Tuple[int, int, int, float]:
        """Validates canonical WAV requirements: RIFF WAVE, 1 channel, 16000 Hz, 16-bit PCM.
        
        Returns (channels, sample_rate, num_frames, duration_sec).
        Raises InvalidCanonicalAudioError if invalid.
        """
        if not audio_bytes or len(audio_bytes) < 44:
            raise InvalidCanonicalAudioError("Audio data is empty or too short to be a valid WAV header")

        if not (audio_bytes.startswith(b"RIFF") and b"WAVE" in audio_bytes[:16]):
            raise InvalidCanonicalAudioError("Audio is not a valid RIFF WAVE file")

        try:
            with wave.open(io.BytesIO(audio_bytes), "rb") as wf:
                channels = wf.getnchannels()
                sample_rate = wf.getframerate()
                sampwidth = wf.getsampwidth()
                num_frames = wf.getnframes()
                duration_sec = num_frames / float(sample_rate) if sample_rate > 0 else 0.0

                if channels != 1:
                    raise InvalidCanonicalAudioError(f"Expected 1 channel (mono), got {channels}")
                if sample_rate != self.sample_rate:
                    raise InvalidCanonicalAudioError(f"Expected sample rate {self.sample_rate} Hz, got {sample_rate} Hz")
                if sampwidth != 2:
                    raise InvalidCanonicalAudioError(f"Expected 16-bit PCM (sampwidth=2), got {sampwidth}")

                return channels, sample_rate, num_frames, duration_sec
        except wave.Error as e:
            raise InvalidCanonicalAudioError(f"Failed to read WAV audio: {e}")


class LocalPretrainedWav2Vec2Adapter(BaseAcousticModelAdapter):
    """Local acoustic adapter using pretrained multilingual phoneme Wav2Vec2 CTC model."""

    _shared_model = None
    _shared_feature_extractor = None
    _shared_tokenizer = None
    _shared_vocab = None
    _shared_token_inventory = None

    def __init__(
        self,
        model_id: str = DEFAULT_WAV2VEC2_MODEL_ID,
        revision: str = DEFAULT_WAV2VEC2_REVISION,
        device: str = "cpu",
        lazy_load: bool = True
    ):
        super().__init__(sample_rate=16000, frame_stride_ms=20.0)
        self.model_id = model_id
        self.revision = revision
        self.device = device
        self.model_source = "huggingface"
        self.execution_mode = "REAL_ACOUSTIC"
        self.is_simulated = False
        self._model = None
        self._feature_extractor = None
        self._tokenizer = None
        self._vocab: Optional[Dict[str, int]] = None
        self._token_inventory: Optional[List[str]] = None

        if not lazy_load:
            self._ensure_loaded()

    def _get_local_snapshot_dir(self) -> Optional[Path]:
        """Checks if a local snapshot is present in HuggingFace cache."""
        import os
        cache_home = Path(os.environ.get("HF_HOME", Path.home() / ".cache" / "huggingface" / "hub"))
        escaped_id = f"models--{self.model_id.replace('/', '--')}"
        snapshot_dir = cache_home / escaped_id / "snapshots" / self.revision
        if snapshot_dir.exists() and (snapshot_dir / "pytorch_model.bin").exists():
            return snapshot_dir
        return None

    def _ensure_loaded(self):
        """Loads torch, transformers and the pretrained phoneme model weights in strict offline mode."""
        if self._model is not None and self._feature_extractor is not None and self._vocab is not None:
            return

        is_default = (self.model_id == DEFAULT_WAV2VEC2_MODEL_ID and self.revision == DEFAULT_WAV2VEC2_REVISION)
        if (
            is_default
            and LocalPretrainedWav2Vec2Adapter._shared_model is not None
            and LocalPretrainedWav2Vec2Adapter._shared_feature_extractor is not None
            and LocalPretrainedWav2Vec2Adapter._shared_vocab is not None
        ):
            self._model = LocalPretrainedWav2Vec2Adapter._shared_model
            self._feature_extractor = LocalPretrainedWav2Vec2Adapter._shared_feature_extractor
            self._tokenizer = LocalPretrainedWav2Vec2Adapter._shared_tokenizer
            self._vocab = LocalPretrainedWav2Vec2Adapter._shared_vocab
            self._token_inventory = LocalPretrainedWav2Vec2Adapter._shared_token_inventory
            return

        if not TRANSFORMERS_AVAILABLE:
            raise PronunciationModelUnavailableError(
                "Required ML packages (torch, transformers) not available",
                code="PRONUNCIATION_MODEL_DEPENDENCY_MISSING"
            )

        try:
            snapshot_dir = self._get_local_snapshot_dir()
            if not snapshot_dir:
                raise PronunciationModelUnavailableError(
                    f"Pinned local snapshot for '{self.model_id}' (revision {self.revision}) is missing from HuggingFace cache. "
                    f"SEAP operates in strict local offline mode and will not silently fetch weights from the internet. "
                    f"Please acquire the local snapshot under ~/.cache/huggingface/hub/models--facebook--wav2vec2-xlsr-53-espeak-cv-ft/snapshots/{self.revision}.",
                    code="PRONUNCIATION_MODEL_UNAVAILABLE_OFFLINE"
                )
            load_target = str(snapshot_dir)

            self._feature_extractor = Wav2Vec2FeatureExtractor.from_pretrained(
                load_target,
                local_files_only=True,
            )
            self._tokenizer = Wav2Vec2CTCTokenizer.from_pretrained(
                load_target,
                local_files_only=True,
            )
            self._model = Wav2Vec2ForCTC.from_pretrained(
                load_target,
                local_files_only=True,
                use_safetensors=False,
            )
            self._model.to(self.device)
            self._model.eval()

            # Extract token inventory & vocab dictionary
            self._vocab = self._tokenizer.get_vocab()
            sorted_tokens = [tok for tok, _ in sorted(self._vocab.items(), key=lambda x: x[1])]
            self._token_inventory = sorted_tokens

            # Store in shared class-level cache if default model
            if is_default:
                LocalPretrainedWav2Vec2Adapter._shared_model = self._model
                LocalPretrainedWav2Vec2Adapter._shared_feature_extractor = self._feature_extractor
                LocalPretrainedWav2Vec2Adapter._shared_tokenizer = self._tokenizer
                LocalPretrainedWav2Vec2Adapter._shared_vocab = self._vocab
                LocalPretrainedWav2Vec2Adapter._shared_token_inventory = self._token_inventory


        except PronunciationModelUnavailableError:
            raise
        except Exception as e:
            code = "PRONUNCIATION_MODEL_UNAVAILABLE_OFFLINE" if any(w in str(e).lower() for w in ["offline", "local", "snapshot", "not found", "cannot find"]) else "PRONUNCIATION_MODEL_UNAVAILABLE"
            raise PronunciationModelUnavailableError(
                f"Failed to load pretrained model '{self.model_id}' (revision {self.revision}): {e}",
                code=code
            )

    @property
    def token_inventory(self) -> List[str]:
        self._ensure_loaded()
        return self._token_inventory or []

    def get_token_id(self, phone: str) -> Optional[int]:
        """Resolves a canonical IPA phone to its token ID in the model vocabulary.
        
        Guarantees:
        - Non-lossy mapping via CANONICAL_TO_MODEL_PHONES.
        - Tone tokens (T1..T6) are NOT in the acoustic inventory and return None.
        - Unknown or unrepresentable phones return None.
        """
        self._ensure_loaded()
        assert self._vocab is not None

        # Look up mapped IPA token
        model_token = CANONICAL_TO_MODEL_PHONES.get(phone)
        if model_token is None:
            # Check if phone is directly present in vocab
            model_token = phone

        return self._vocab.get(model_token)

    def extract_emissions(self, canonical_audio: Union[bytes, str, Path]) -> AcousticEmissionResult:
        """Extract frame-level acoustic log-probabilities using phoneme Wav2Vec2 model."""
        # 1. Read bytes
        if isinstance(canonical_audio, (str, Path)):
            audio_path = Path(canonical_audio)
            if not audio_path.exists():
                raise InvalidCanonicalAudioError(f"Audio file does not exist: {audio_path}")
            with open(audio_path, "rb") as f:
                audio_bytes = f.read()
        else:
            audio_bytes = canonical_audio

        # 2. Strict canonical WAV validation
        channels, rate, num_frames, duration_sec = self.validate_canonical_wav_bytes(audio_bytes)

        # 3. Ensure model loaded
        self._ensure_loaded()

        import torch

        # Read audio samples as float32 in [-1.0, 1.0] using standard wave module
        with wave.open(io.BytesIO(audio_bytes), "rb") as wf:
            frames_raw = wf.readframes(num_frames)
            speech = np.frombuffer(frames_raw, dtype=np.int16).astype(np.float32) / 32768.0

        inputs = self._feature_extractor(
            speech,
            sampling_rate=self.sample_rate,
            return_tensors="pt"
        )
        input_values = inputs.input_values.to(self.device)

        with torch.no_grad():
            logits = self._model(input_values).logits
            # Shape: [1, frames, vocab_size] -> log_probs: [frames, vocab_size]
            log_probs = torch.log_softmax(logits, dim=-1).squeeze(0).cpu().numpy().tolist()

        return AcousticEmissionResult(
            model_id=self.model_id,
            model_revision=self.revision,
            model_source=self.model_source,
            sample_rate=self.sample_rate,
            frame_stride_ms=self.frame_stride_ms,
            token_inventory=self.token_inventory,
            emissions=log_probs,
            duration_sec=duration_sec,
        )


class FixtureAcousticAdapter(BaseAcousticModelAdapter):
    """Deterministic synthetic emission adapter for fast unit testing and offline evaluation."""

    def __init__(
        self,
        token_inventory: Optional[List[str]] = None,
        frame_stride_ms: float = 20.0,
        synthetic_emissions: Optional[List[List[float]]] = None,
        model_id: str = "seap-fixture-phoneme-v0b",
        model_revision: str = "fixture-v0b-rev-0"
    ):
        super().__init__(sample_rate=16000, frame_stride_ms=frame_stride_ms)
        self.model_id = model_id
        self.model_revision = model_revision
        self.model_source = "fixture"
        self.execution_mode = "FIXTURE_SIMULATION"
        self.is_simulated = True

        # Standard IPA inventory subset for testing
        self._token_inventory = token_inventory or [
            "<pad>", "<s>", "</s>", "<unk>", "|",
            "b", "k", "c", "z", "d", "ɣ", "h", "x", "l", "m", "n", "ŋ", "ɲ", "p", "f", "s", "t", "tʰ", "ʈ", "v", "w", "j",
            "a", "ɐ", "ə", "ɛ", "e", "i", "ɔ", "o", "ɜ", "u", "ɨ", "iə", "uo"
        ]
        self._vocab = {tok: idx for idx, tok in enumerate(self._token_inventory)}
        self._synthetic_emissions = synthetic_emissions

    @property
    def token_inventory(self) -> List[str]:
        return self._token_inventory

    def get_token_id(self, phone: str) -> Optional[int]:
        """Resolves phone to fixture token ID, returning None for unmapped phones."""
        model_token = CANONICAL_TO_MODEL_PHONES.get(phone, phone)
        return self._vocab.get(model_token)

    def set_synthetic_emissions(self, emissions: List[List[float]]):
        self._synthetic_emissions = emissions

    def extract_emissions(self, canonical_audio: Union[bytes, str, Path]) -> AcousticEmissionResult:
        # Validate audio bytes
        if isinstance(canonical_audio, (str, Path)):
            audio_path = Path(canonical_audio)
            if not audio_path.exists():
                raise InvalidCanonicalAudioError(f"Audio file does not exist: {audio_path}")
            with open(audio_path, "rb") as f:
                audio_bytes = f.read()
        else:
            audio_bytes = canonical_audio

        channels, rate, num_frames, duration_sec = self.validate_canonical_wav_bytes(audio_bytes)

        if self._synthetic_emissions is not None:
            emissions = self._synthetic_emissions
        else:
            # Generate uniform baseline emissions corresponding to duration
            frames_count = max(1, int(round((duration_sec * 1000.0) / self.frame_stride_ms)))
            vocab_size = len(self._token_inventory)
            uniform_logprob = -float(vocab_size)
            emissions = [[uniform_logprob] * vocab_size for _ in range(frames_count)]

        return AcousticEmissionResult(
            model_id=self.model_id,
            model_revision=self.model_revision,
            model_source=self.model_source,
            sample_rate=self.sample_rate,
            frame_stride_ms=self.frame_stride_ms,
            token_inventory=self.token_inventory,
            emissions=emissions,
            duration_sec=duration_sec,
        )

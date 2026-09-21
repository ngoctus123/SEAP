"""Pluggable Acoustic Model Adapters for SEAP-PRONUNCIATION-V0.

Adheres strictly to ASTRA_ANTI_SEAP_PRONUNCIATION_V0_ASSIGNMENT_20260921.md:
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

from seap.pronunciation.contracts import (
    AcousticEmissionResult,
    PronunciationModelUnavailableError,
    UnsupportedAcousticTokenError,
    InvalidCanonicalAudioError,
)

DEFAULT_WAV2VEC2_MODEL_ID = "nguyenvulebinh/wav2vec2-base-vietnamese-250h"
DEFAULT_WAV2VEC2_REVISION = "69e9000591623e5a4fc2f502407860bcdc0de0b2"


class BaseAcousticModelAdapter(ABC):
    """Abstract base class for SEAP acoustic model adapters."""

    def __init__(self, sample_rate: int = 16000, frame_stride_ms: float = 20.0):
        self.sample_rate = sample_rate
        self.frame_stride_ms = frame_stride_ms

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
    """Local acoustic adapter using pretrained Vietnamese Wav2Vec2 CTC model."""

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
        self._model = None
        self._processor = None
        self._token_inventory: Optional[List[str]] = None

        if not lazy_load:
            self._ensure_loaded()

    def _ensure_loaded(self):
        """Loads torch, transformers and the pretrained model weights. Fails closed if unavailable."""
        if self._model is not None and self._processor is not None:
            return

        try:
            import torch
            from transformers import Wav2Vec2ForCTC, Wav2Vec2Processor
        except ImportError as e:
            raise PronunciationModelUnavailableError(
                f"Required ML packages (torch, transformers) not available: {e}"
            )

        try:
            self._processor = Wav2Vec2Processor.from_pretrained(
                self.model_id,
                revision=self.revision,
            )
            self._model = Wav2Vec2ForCTC.from_pretrained(
                self.model_id,
                revision=self.revision,
            )
            self._model.to(self.device)
            self._model.eval()

            # Extract token inventory
            vocab = self._processor.tokenizer.get_vocab()
            sorted_tokens = [tok for tok, _ in sorted(vocab.items(), key=lambda x: x[1])]
            self._token_inventory = sorted_tokens

        except Exception as e:
            raise PronunciationModelUnavailableError(
                f"Failed to load pretrained model '{self.model_id}' (revision {self.revision}): {e}"
            )

    @property
    def token_inventory(self) -> List[str]:
        self._ensure_loaded()
        return self._token_inventory or []

    def extract_emissions(self, canonical_audio: Union[bytes, str, Path]) -> AcousticEmissionResult:
        """Extract frame-level acoustic log-probabilities using Wav2Vec2 CTC model."""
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
        import soundfile as sf

        with io.BytesIO(audio_bytes) as bio:
            speech, sr = sf.read(bio)

        if len(speech.shape) > 1:
            speech = speech.mean(axis=1)

        inputs = self._processor(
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
        model_id: str = "seap-fixture-acoustic-v0",
        model_revision: str = "fixture-rev-0"
    ):
        super().__init__(sample_rate=16000, frame_stride_ms=frame_stride_ms)
        self.model_id = model_id
        self.model_revision = model_revision
        self.model_source = "fixture"
        self._token_inventory = token_inventory or [
            "<pad>", "<s>", "</s>", "<unk>", "|",
            "a", "b", "c", "d", "đ", "e", "ê", "g", "h", "i", "k", "l", "m",
            "n", "o", "ô", "ơ", "p", "q", "r", "s", "t", "u", "ư", "v", "x", "y",
            "à", "á", "ả", "ã", "ạ", "è", "é", "ẻ", "ẽ", "ẹ", "ề", "ế", "ể", "ễ", "ệ",
            "ì", "í", "ỉ", "ĩ", "ị", "ò", "ó", "ỏ", "õ", "ọ", "ồ", "ố", "ổ", "ỗ", "ộ",
            "ờ", "ớ", "ở", "ỡ", "ợ", "ù", "ú", "ủ", "ũ", "ụ", "ừ", "ứ", "ử", "ữ", "ự",
            "ỳ", "ý", "ỷ", "ỹ", "ỵ"
        ]
        self._synthetic_emissions = synthetic_emissions

    @property
    def token_inventory(self) -> List[str]:
        return self._token_inventory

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
            uniform_logprob = -float(vocab_size)  # Low base logprob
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

"""SEAP Contextual Voice Decision (CVD) - Groq ASR Adapter.

Handles communication with Groq Whisper API (whisper-large-v3-turbo / whisper-large-v3)
with strict live vs replay mode separation, graceful degradation on HTTP 429/timeout,
and honest timestamp extraction without synthetic linear interpolation.
"""

import os
import json
import urllib.request
import urllib.error
import mimetypes
import uuid
import math
from typing import Dict, Any, List, Optional, Union
from seap.voice.contracts import CVDWordSpan, ASRSegmentEvidence, ParsedASRWords, TimestampCoordinate, LiveASRAuthorization
from seap.voice.provider_budget import ProviderCallBudget

GROQ_DEFAULT_MODEL = "whisper-large-v3-turbo"
GROQ_API_ENDPOINT = "https://api.groq.com/openai/v1/audio/transcriptions"
REQUEST_TIMEOUT_SEC = 15.0
DEFAULT_SEAP_USER_AGENT = "SEAP-Voice-Client/1.0"


class GroqASRError(Exception):
    """Base exception for Groq ASR adapter errors."""
    def __init__(self, message: str, status_code: Optional[int] = None, is_degraded: bool = False):
        super().__init__(message)
        self.status_code = status_code
        self.is_degraded = is_degraded


class GroqAdapter:
    """Client for Groq Speech-to-Text API with strict live / replay mode semantics."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        model: str = GROQ_DEFAULT_MODEL,
        offline_mode: Optional[bool] = None,
        fixture_responses: Optional[Dict[str, Any]] = None,
        live_authorized: Union[bool, LiveASRAuthorization] = False,
        authorization: Optional[LiveASRAuthorization] = None,
        budget: Optional[ProviderCallBudget] = None,
        user_agent: str = DEFAULT_SEAP_USER_AGENT
    ):
        raw_key = api_key if api_key is not None else os.environ.get("GROQ_API_KEY", "")
        self.api_key = raw_key.strip()
        self.model = model
        self.fixture_responses = fixture_responses
        self.budget = budget
        self.user_agent = user_agent

        if authorization is not None:
            if not isinstance(authorization, LiveASRAuthorization):
                raise TypeError("authorization must be an instance of LiveASRAuthorization")
            self.authorization = authorization
        elif isinstance(live_authorized, LiveASRAuthorization):
            self.authorization = live_authorized
        else:
            # In Run 05, direct boolean authorization is forbidden and fails closed.
            # Passing boolean live_authorized=True cannot bypass typed authorization contract.
            self.authorization = None

        # Replay mode is active if fixture_responses is provided or offline_mode is explicitly True
        if fixture_responses is not None:
            self.offline_mode = True
        elif offline_mode is not None:
            self.offline_mode = offline_mode
        else:
            self.offline_mode = False

        self.is_simulation = self.offline_mode

    def transcribe(
        self,
        audio_bytes: bytes,
        filename: str = "audio.wav",
        language: Optional[str] = None,
        prompt: Optional[str] = None,
        temperature: float = 0.0,
        request_kind: str = "baseline"
    ) -> Dict[str, Any]:
        """Transcribe audio bytes using live Groq STT or replay fixtures."""
        if self.offline_mode:
            return self._replay_transcribe(request_kind=request_kind)

        # In live mode: require real non-empty API key
        if not self.api_key:
            raise GroqASRError(
                "UNAVAILABLE: GROQ_API_KEY not configured. Live cloud transcription prohibited.",
                status_code=401,
                is_degraded=False
            )

        # Enforce typed server-derived authorization & consent before initiating live network transport (P1-01 / P1-04 / Run 05)
        if not self.authorization or not self.authorization.authorized:
            reason_msg = f" ({self.authorization.reason})" if (self.authorization and self.authorization.reason) else ""
            raise GroqASRError(
                f"UNAUTHORIZED: Live Groq cloud transport requires explicit typed LiveASRAuthorization and reserved budget{reason_msg}.",
                status_code=403,
                is_degraded=False
            )

        # Enforce request/session budget
        if self.budget is not None:
            if not self.budget.reserve_call():
                raise GroqASRError(
                    "BUDGET_EXHAUSTED: Request/session budget has zero remaining provider transport calls.",
                    status_code=429,
                    is_degraded=False
                )
        else:
            if not self.authorization.budget_reserved or self.authorization.budget_remaining < 0:
                raise GroqASRError(
                    "BUDGET_EXHAUSTED: Request/session budget has zero remaining provider transport calls.",
                    status_code=429,
                    is_degraded=False
                )

        return self._live_transcribe(
            audio_bytes=audio_bytes,
            filename=filename,
            language=language,
            prompt=prompt,
            temperature=temperature
        )

    def _replay_transcribe(self, request_kind: str = "baseline") -> Dict[str, Any]:
        """Replay from configured fixture responses."""
        if not self.fixture_responses:
            raise GroqASRError(
                f"REPLAY_UNAVAILABLE: No fixture responses configured for request kind '{request_kind}'.",
                is_degraded=False
            )

        if request_kind in self.fixture_responses:
            return self.fixture_responses[request_kind]

        # Check default fallback in fixtures if any
        if "default" in self.fixture_responses:
            return self.fixture_responses["default"]

        raise GroqASRError(
            f"FIXTURE_NOT_FOUND: Replay fixture missing response for '{request_kind}'.",
            is_degraded=False
        )

    def _live_transcribe(
        self,
        audio_bytes: bytes,
        filename: str,
        language: Optional[str],
        prompt: Optional[str],
        temperature: float
    ) -> Dict[str, Any]:
        """Execute HTTP multipart POST to Groq endpoint."""
        boundary = f"----WebKitFormBoundary{uuid.uuid4().hex}"
        body_parts = []

        def add_field(name: str, value: str):
            part = (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="{name}"\r\n\r\n'
                f"{value}\r\n"
            )
            body_parts.append(part.encode("utf-8"))

        def add_file(name: str, fname: str, data: bytes):
            mime_type = mimetypes.guess_type(fname)[0] or "audio/wav"
            header = (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="{name}"; filename="{fname}"\r\n'
                f"Content-Type: {mime_type}\r\n\r\n"
            )
            body_parts.append(header.encode("utf-8"))
            body_parts.append(data)
            body_parts.append(b"\r\n")

        add_field("model", self.model)
        add_field("response_format", "verbose_json")
        add_field("timestamp_granularities[]", "word")
        add_field("timestamp_granularities[]", "segment")
        add_field("temperature", str(temperature))

        if language and language != "auto":
            add_field("language", language)
        if prompt:
            add_field("prompt", prompt)

        add_file("file", filename, audio_bytes)
        body_parts.append(f"--{boundary}--\r\n".encode("utf-8"))

        full_body = b"".join(body_parts)
        req = urllib.request.Request(
            GROQ_API_ENDPOINT,
            data=full_body,
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": f"multipart/form-data; boundary={boundary}",
                "Content-Length": str(len(full_body)),
                "User-Agent": self.user_agent,
            },
            method="POST"
        )

        try:
            with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT_SEC) as resp:
                resp_bytes = resp.read()
                return json.loads(resp_bytes.decode("utf-8"))
        except urllib.error.HTTPError as e:
            # Avoid logging raw provider body
            status_code = e.code
            is_degraded = (status_code == 429)
            raise GroqASRError(f"Groq API HTTP error {status_code}", status_code=status_code, is_degraded=is_degraded)
        except urllib.error.URLError as e:
            raise GroqASRError("Groq network connection failed", is_degraded=True)
        except TimeoutError:
            raise GroqASRError(f"Groq request timed out after {REQUEST_TIMEOUT_SEC}s", is_degraded=True)
        except Exception as e:
            raise GroqASRError(f"Unexpected error calling Groq: {type(e).__name__}", is_degraded=False)


def parse_words_from_groq(
    resp: Dict[str, Any],
    coordinate: TimestampCoordinate = TimestampCoordinate.UTTERANCE_GLOBAL
) -> ParsedASRWords:
    """Extract standardized ParsedASRWords object from Groq verbose_json response.
    
    NEVER interpolates or divides segment durations linearly across words.
    If only segment timestamps exist, returns empty word list so runner knows
    word-level timestamps are unavailable.
    """
    resp_coord = resp.get("coordinate")
    if resp_coord is not None:
        if isinstance(resp_coord, TimestampCoordinate):
            coordinate = resp_coord
        elif isinstance(resp_coord, str):
            rc_lower = resp_coord.lower()
            if rc_lower in ("crop_local", "local"):
                coordinate = TimestampCoordinate.CROP_LOCAL
            elif rc_lower in ("utterance_global", "global"):
                coordinate = TimestampCoordinate.UTTERANCE_GLOBAL
            else:
                raise ValueError(f"UNKNOWN_TIMESTAMP_COORDINATE: Unknown coordinate label '{resp_coord}' in response")
        else:
            raise ValueError(f"MALFORMED_TIMESTAMP_COORDINATE: Invalid coordinate type {type(resp_coord)} in response")

    words: List[CVDWordSpan] = []

    raw_words = resp.get("words", [])
    if raw_words:
        for rw in raw_words:
            if not isinstance(rw, dict):
                continue
            w_text = str(rw.get("word", "")).strip()
            if not w_text:
                continue

            try:
                start_val = float(rw.get("start", 0.0))
                end_val = float(rw.get("end", 0.0))
                if math.isnan(start_val) or math.isinf(start_val) or math.isnan(end_val) or math.isinf(end_val):
                    raise ValueError(f"Non-finite timestamp value (start={start_val}, end={end_val})")
                if start_val < 0.0:
                    raise ValueError(f"Negative timestamp {start_val} is invalid")
                prob_raw = rw.get("probability", None)
                prob_val = float(prob_raw) if prob_raw is not None else None
                if prob_val is not None and (math.isnan(prob_val) or math.isinf(prob_val)):
                    raise ValueError(f"Non-finite probability value {prob_val}")
            except (ValueError, TypeError) as e:
                # Malformed numeric timestamp in provider response
                raise ValueError(f"Malformed timestamp values in provider word response: {e}")

            word_coord = coordinate
            if "coordinate" in rw:
                rc = rw["coordinate"]
                if isinstance(rc, TimestampCoordinate):
                    word_coord = rc
                elif isinstance(rc, str):
                    rc_lower = rc.lower()
                    if rc_lower in ("crop_local", "local"):
                        word_coord = TimestampCoordinate.CROP_LOCAL
                    elif rc_lower in ("utterance_global", "global"):
                        word_coord = TimestampCoordinate.UTTERANCE_GLOBAL
                    else:
                        raise ValueError(f"UNKNOWN_TIMESTAMP_COORDINATE: Unknown coordinate label '{rc}' in word payload")
                else:
                    raise ValueError(f"MALFORMED_TIMESTAMP_COORDINATE: Invalid coordinate type {type(rc)} in word payload")

            words.append(
                CVDWordSpan(
                    word=w_text,
                    start_sec=start_val,
                    end_sec=end_val,
                    confidence=prob_val,
                    coordinate=word_coord
                )
            )

    return ParsedASRWords(words=words, coordinate=coordinate)


def parse_segments_from_groq(resp: Dict[str, Any]) -> List[ASRSegmentEvidence]:
    """Extract standardized ASRSegmentEvidence objects from Groq verbose_json response.
    
    Robustly extracts segment timing and acoustic meta (avg_logprob, no_speech_prob, compression_ratio)
    without requiring or forcing word-level probability.
    """
    segments: List[ASRSegmentEvidence] = []
    raw_segments = resp.get("segments", [])
    if not isinstance(raw_segments, list):
        return segments

    for idx, seg in enumerate(raw_segments):
        if not isinstance(seg, dict):
            continue

        try:
            seg_id = int(seg.get("id", idx))
            start_val = float(seg.get("start", 0.0))
            end_val = float(seg.get("end", 0.0))
            text_val = str(seg.get("text", "")).strip()
            seek_val = int(seg.get("seek", 0))

            avg_logprob = float(seg["avg_logprob"]) if seg.get("avg_logprob") is not None else None
            no_speech_prob = float(seg["no_speech_prob"]) if seg.get("no_speech_prob") is not None else None
            compression_ratio = float(seg["compression_ratio"]) if seg.get("compression_ratio") is not None else None
            temperature = float(seg["temperature"]) if seg.get("temperature") is not None else None

            segment = ASRSegmentEvidence(
                id=seg_id,
                start_sec=start_val,
                end_sec=end_val,
                text=text_val,
                seek=seek_val,
                avg_logprob=avg_logprob,
                no_speech_prob=no_speech_prob,
                compression_ratio=compression_ratio,
                temperature=temperature
            )
            segments.append(segment)
        except (ValueError, TypeError) as e:
            raise ValueError(f"Malformed numeric values in provider segment response at index {idx}: {e}")

    return segments
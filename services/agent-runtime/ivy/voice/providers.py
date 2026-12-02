"""Replaceable voice provider interfaces and OpenAI / ElevenLabs / Deepgram implementations."""

from __future__ import annotations

import asyncio
import base64
import io
import json
import struct
import time
import wave
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

import httpx
import websockets
from ivy_contracts import ErrorCode, ErrorSeverity, LocaleCode, ProviderId, VoiceGender

from ivy.core.errors import IvyRuntimeException
from ivy.providers.registry import ProviderRegistry
from ivy.voice.language import build_voice_system_prompt, detect_language


@dataclass(frozen=True)
class VoiceProfile:
    gender: VoiceGender = VoiceGender.FEMALE
    locale: LocaleCode = LocaleCode.EN_IN
    speed: float = 1.0


@dataclass(frozen=True)
class TranscriptResult:
    text: str
    detected_locale: LocaleCode
    latency_ms: float
    provider: str


@dataclass(frozen=True)
class AudioChunk:
    pcm16: bytes
    sample_rate: int
    sequence: int
    is_final: bool = False


@dataclass(frozen=True)
class RealtimeEvent:
    kind: str  # "transcript" | "text_delta" | "audio_delta" | "response_done" | "error"
    text: str | None = None
    audio_pcm16: bytes | None = None
    sample_rate: int = 24_000
    error_message: str | None = None


class SpeechRecognizer(ABC):
    @property
    @abstractmethod
    def provider_name(self) -> str: ...

    @abstractmethod
    async def transcribe(
        self,
        pcm16: bytes,
        *,
        sample_rate: int = 16_000,
        locale_hint: LocaleCode = LocaleCode.EN_IN,
    ) -> TranscriptResult: ...


class ConversationalResponder(ABC):
    @property
    @abstractmethod
    def provider_name(self) -> str: ...

    @abstractmethod
    async def generate_reply(
        self,
        user_text: str,
        *,
        history: list[dict[str, str]],
        profile: VoiceProfile,
    ) -> tuple[str, float]: ...


class SpeechSynthesizer(ABC):
    @property
    @abstractmethod
    def provider_name(self) -> str: ...

    @abstractmethod
    def synthesize_stream(
        self,
        text: str,
        *,
        profile: VoiceProfile,
    ) -> AsyncIterator[AudioChunk]: ...


class RealtimeVoiceSession(ABC):
    @abstractmethod
    async def connect(self, profile: VoiceProfile) -> None: ...

    @abstractmethod
    async def send_audio(self, pcm16: bytes) -> None: ...

    @abstractmethod
    async def commit_turn(self) -> None: ...

    @abstractmethod
    async def cancel_response(self) -> None: ...

    @abstractmethod
    def events(self) -> AsyncIterator[RealtimeEvent]: ...

    @abstractmethod
    async def close(self) -> None: ...


def pcm16_to_wav_bytes(pcm16: bytes, sample_rate: int = 16_000) -> bytes:
    """Wrap raw PCM16 mono bytes into an in-memory WAV container (never written to disk)."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(sample_rate)
        wav_file.writeframes(pcm16)
    return buf.getvalue()


def _require_secret(registry: ProviderRegistry, provider: ProviderId, label: str) -> str:
    secret = registry.get_secret(provider)
    if secret is None or not secret.get_secret_value().strip():
        raise IvyRuntimeException(
            ErrorCode.PROVIDER_UNAVAILABLE,
            f"{label} API key is not configured. Save it in Settings -> AI provider.",
            severity=ErrorSeverity.WARNING,
            http_status=503,
        )
    return secret.get_secret_value().strip()


class OpenAISpeechRecognizer(SpeechRecognizer):
    """OpenAI Whisper / GPT-4o-mini-transcribe adapter over HTTPS."""

    def __init__(
        self,
        registry: ProviderRegistry,
        *,
        base_url: str = "https://api.openai.com/v1",
        model: str = "gpt-4o-mini-transcribe",
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._registry = registry
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._client = http_client

    @property
    def provider_name(self) -> str:
        return "openai_stt"

    async def transcribe(
        self,
        pcm16: bytes,
        *,
        sample_rate: int = 16_000,
        locale_hint: LocaleCode = LocaleCode.EN_IN,
    ) -> TranscriptResult:
        api_key = _require_secret(self._registry, ProviderId.OPENAI, "OpenAI")
        wav_bytes = pcm16_to_wav_bytes(pcm16, sample_rate=sample_rate)
        lang_code = "hi" if locale_hint == LocaleCode.HI_IN else "en"
        t0 = time.perf_counter()

        close_after = self._client is None
        client = self._client or httpx.AsyncClient(timeout=20.0)
        try:
            resp = await client.post(
                f"{self._base_url}/audio/transcriptions",
                headers={"Authorization": f"Bearer {api_key}"},
                data={"model": self._model, "language": lang_code},
                files={"file": ("utterance.wav", wav_bytes, "audio/wav")},
            )
            if resp.status_code >= 400:
                raise IvyRuntimeException(
                    ErrorCode.PROVIDER_UNAVAILABLE,
                    f"Speech recognition failed ({resp.status_code}).",
                    severity=ErrorSeverity.ERROR,
                    retryable=resp.status_code >= 500,
                    http_status=502,
                )
            text = str(resp.json().get("text", "")).strip()
        finally:
            if close_after:
                await client.aclose()

        latency_ms = (time.perf_counter() - t0) * 1000.0
        detected = detect_language(text, preferred_locale=locale_hint)
        return TranscriptResult(
            text=text,
            detected_locale=detected,
            latency_ms=round(latency_ms, 2),
            provider=self.provider_name,
        )


class DeepgramSpeechRecognizer(SpeechRecognizer):
    """Deepgram multilingual STT adapter (supports Hindi/English code-switching)."""

    def __init__(
        self,
        registry: ProviderRegistry,
        *,
        base_url: str = "https://api.deepgram.com/v1",
        model: str = "nova-2",
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._registry = registry
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._client = http_client

    @property
    def provider_name(self) -> str:
        return "deepgram_stt"

    async def transcribe(
        self,
        pcm16: bytes,
        *,
        sample_rate: int = 16_000,
        locale_hint: LocaleCode = LocaleCode.EN_IN,
    ) -> TranscriptResult:
        api_key = _require_secret(self._registry, ProviderId.DEEPGRAM, "Deepgram")
        t0 = time.perf_counter()
        close_after = self._client is None
        client = self._client or httpx.AsyncClient(timeout=20.0)
        try:
            resp = await client.post(
                f"{self._base_url}/listen",
                params={
                    "model": self._model,
                    "encoding": "linear16",
                    "sample_rate": str(sample_rate),
                    "channels": "1",
                    "detect_language": "true",
                },
                headers={
                    "Authorization": f"Token {api_key}",
                    "Content-Type": "application/octet-stream",
                },
                content=pcm16,
            )
            if resp.status_code >= 400:
                raise IvyRuntimeException(
                    ErrorCode.PROVIDER_UNAVAILABLE,
                    f"Deepgram STT failed ({resp.status_code}).",
                    severity=ErrorSeverity.ERROR,
                    retryable=resp.status_code >= 500,
                    http_status=502,
                )
            data = resp.json()
            text = str(
                data.get("results", {})
                .get("channels", [{}])[0]
                .get("alternatives", [{}])[0]
                .get("transcript", "")
            ).strip()
        finally:
            if close_after:
                await client.aclose()

        latency_ms = (time.perf_counter() - t0) * 1000.0
        detected = detect_language(text, preferred_locale=locale_hint)
        return TranscriptResult(
            text=text,
            detected_locale=detected,
            latency_ms=round(latency_ms, 2),
            provider=self.provider_name,
        )


class OpenAIChatResponder(ConversationalResponder):
    """Multilingual conversational reply generator via OpenAI Chat Completions."""

    def __init__(
        self,
        registry: ProviderRegistry,
        *,
        base_url: str = "https://api.openai.com/v1",
        model: str = "gpt-4o-mini",
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._registry = registry
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._client = http_client

    @property
    def provider_name(self) -> str:
        return "openai_chat"

    async def generate_reply(
        self,
        user_text: str,
        *,
        history: list[dict[str, str]],
        profile: VoiceProfile,
    ) -> tuple[str, float]:
        api_key = _require_secret(self._registry, ProviderId.OPENAI, "OpenAI")
        system_prompt = build_voice_system_prompt(profile.locale, profile.gender)
        messages = [{"role": "system", "content": system_prompt}, *history[-10:]]
        messages.append({"role": "user", "content": user_text})

        t0 = time.perf_counter()
        close_after = self._client is None
        client = self._client or httpx.AsyncClient(timeout=25.0)
        try:
            resp = await client.post(
                f"{self._base_url}/chat/completions",
                headers={"Authorization": f"Bearer {api_key}"},
                json={"model": self._model, "messages": messages, "temperature": 0.6},
            )
            if resp.status_code >= 400:
                raise IvyRuntimeException(
                    ErrorCode.PROVIDER_UNAVAILABLE,
                    f"Language response failed ({resp.status_code}).",
                    severity=ErrorSeverity.ERROR,
                    retryable=resp.status_code >= 500,
                    http_status=502,
                )
            content = str(
                resp.json().get("choices", [{}])[0].get("message", {}).get("content", "")
            ).strip()
        finally:
            if close_after:
                await client.aclose()

        latency_ms = (time.perf_counter() - t0) * 1000.0
        return content, round(latency_ms, 2)


class OpenAISpeechSynthesizer(SpeechSynthesizer):
    """Streaming OpenAI TTS PCM16 synthesizer supporting female default and male alternative."""

    VOICE_MAP: dict[VoiceGender, str] = {
        VoiceGender.FEMALE: "coral",
        VoiceGender.MALE: "ash",
    }

    def __init__(
        self,
        registry: ProviderRegistry,
        *,
        base_url: str = "https://api.openai.com/v1",
        model: str = "gpt-4o-mini-tts",
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._registry = registry
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._client = http_client

    @property
    def provider_name(self) -> str:
        return "openai_tts"

    async def synthesize_stream(
        self,
        text: str,
        *,
        profile: VoiceProfile,
    ) -> AsyncIterator[AudioChunk]:
        api_key = _require_secret(self._registry, ProviderId.OPENAI, "OpenAI")
        voice_name = self.VOICE_MAP[profile.gender]
        close_after = self._client is None
        client = self._client or httpx.AsyncClient(timeout=30.0)
        seq = 0
        try:
            async with client.stream(
                "POST",
                f"{self._base_url}/audio/speech",
                headers={"Authorization": f"Bearer {api_key}"},
                json={
                    "model": self._model,
                    "input": text,
                    "voice": voice_name,
                    "response_format": "pcm",
                },
            ) as resp:
                if resp.status_code >= 400:
                    raise IvyRuntimeException(
                        ErrorCode.PROVIDER_UNAVAILABLE,
                        f"Speech synthesis failed ({resp.status_code}).",
                        severity=ErrorSeverity.ERROR,
                        retryable=resp.status_code >= 500,
                        http_status=502,
                    )
                async for chunk in resp.aiter_bytes(chunk_size=4096):
                    if chunk:
                        yield AudioChunk(
                            pcm16=chunk,
                            sample_rate=24_000,
                            sequence=seq,
                            is_final=False,
                        )
                        seq += 1
            yield AudioChunk(pcm16=b"", sample_rate=24_000, sequence=seq, is_final=True)
        finally:
            if close_after:
                await client.aclose()


class ElevenLabsSpeechSynthesizer(SpeechSynthesizer):
    """Streaming ElevenLabs multilingual TTS adapter with female default and male alternative."""

    # Standard ElevenLabs stock voice IDs (non-celebrity commercial stock voices).
    DEFAULT_VOICES: dict[VoiceGender, str] = {
        VoiceGender.FEMALE: "EXAVITQu4vr4xnSDxMaL",
        VoiceGender.MALE: "TxGEqnHWrfWFTfGW9XjX",
    }

    def __init__(
        self,
        registry: ProviderRegistry,
        *,
        base_url: str = "https://api.elevenlabs.io/v1",
        model_id: str = "eleven_multilingual_v2",
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._registry = registry
        self._base_url = base_url.rstrip("/")
        self._model_id = model_id
        self._client = http_client

    @property
    def provider_name(self) -> str:
        return "elevenlabs_tts"

    async def synthesize_stream(
        self,
        text: str,
        *,
        profile: VoiceProfile,
    ) -> AsyncIterator[AudioChunk]:
        api_key = _require_secret(self._registry, ProviderId.ELEVENLABS, "ElevenLabs")
        voice_id = self.DEFAULT_VOICES[profile.gender]
        close_after = self._client is None
        client = self._client or httpx.AsyncClient(timeout=30.0)
        seq = 0
        try:
            async with client.stream(
                "POST",
                f"{self._base_url}/text-to-speech/{voice_id}/stream",
                params={"output_format": "pcm_16000"},
                headers={"xi-api-key": api_key, "Content-Type": "application/json"},
                json={"text": text, "model_id": self._model_id},
            ) as resp:
                if resp.status_code >= 400:
                    raise IvyRuntimeException(
                        ErrorCode.PROVIDER_UNAVAILABLE,
                        f"ElevenLabs synthesis failed ({resp.status_code}).",
                        severity=ErrorSeverity.ERROR,
                        retryable=resp.status_code >= 500,
                        http_status=502,
                    )
                async for chunk in resp.aiter_bytes(chunk_size=4096):
                    if chunk:
                        yield AudioChunk(
                            pcm16=chunk,
                            sample_rate=16_000,
                            sequence=seq,
                            is_final=False,
                        )
                        seq += 1
            yield AudioChunk(pcm16=b"", sample_rate=16_000, sequence=seq, is_final=True)
        finally:
            if close_after:
                await client.aclose()


class OpenAIRealtimeProvider(RealtimeVoiceSession):
    """OpenAI Realtime WebSocket bidirectional speech-to-speech session."""

    VOICE_MAP: dict[VoiceGender, str] = {
        VoiceGender.FEMALE: "coral",
        VoiceGender.MALE: "ash",
    }

    def __init__(
        self,
        registry: ProviderRegistry,
        *,
        ws_url: str = "wss://api.openai.com/v1/realtime?model=gpt-realtime",
    ) -> None:
        self._registry = registry
        self._ws_url = ws_url
        self._ws: Any | None = None
        self._lock = asyncio.Lock()

    async def connect(self, profile: VoiceProfile) -> None:
        api_key = _require_secret(self._registry, ProviderId.OPENAI, "OpenAI")
        headers = {
            "Authorization": f"Bearer {api_key}",
            "OpenAI-Beta": "realtime=v1",
        }
        self._ws = await websockets.connect(self._ws_url, additional_headers=headers)
        session_update = {
            "type": "session.update",
            "session": {
                "voice": self.VOICE_MAP[profile.gender],
                "instructions": build_voice_system_prompt(profile.locale, profile.gender),
                "input_audio_format": "pcm16",
                "output_audio_format": "pcm16",
                "turn_detection": {"type": "server_vad"},
            },
        }
        await self._ws.send(json.dumps(session_update))

    async def send_audio(self, pcm16: bytes) -> None:
        if self._ws is None:
            raise IvyRuntimeException(
                ErrorCode.PROVIDER_UNAVAILABLE,
                "OpenAI Realtime session is not connected.",
                http_status=503,
            )
        encoded = base64.b64encode(pcm16).decode("ascii")
        async with self._lock:
            await self._ws.send(json.dumps({"type": "input_audio_buffer.append", "audio": encoded}))

    async def commit_turn(self) -> None:
        if self._ws is None:
            return
        async with self._lock:
            await self._ws.send(json.dumps({"type": "input_audio_buffer.commit"}))
            await self._ws.send(json.dumps({"type": "response.create"}))

    async def cancel_response(self) -> None:
        if self._ws is None:
            return
        async with self._lock:
            await self._ws.send(json.dumps({"type": "response.cancel"}))
            await self._ws.send(json.dumps({"type": "output_audio_buffer.clear"}))

    async def events(self) -> AsyncIterator[RealtimeEvent]:
        if self._ws is None:
            return
        async for raw_msg in self._ws:
            payload = json.loads(raw_msg)
            msg_type = str(payload.get("type", ""))
            if msg_type == "response.audio.delta":
                b64 = payload.get("delta", "")
                if isinstance(b64, str) and b64:
                    yield RealtimeEvent(
                        kind="audio_delta",
                        audio_pcm16=base64.b64decode(b64),
                        sample_rate=24_000,
                    )
            elif msg_type == "response.audio_transcript.delta":
                yield RealtimeEvent(
                    kind="text_delta",
                    text=str(payload.get("delta", "")),
                )
            elif msg_type == "conversation.item.input_audio_transcription.completed":
                yield RealtimeEvent(
                    kind="transcript",
                    text=str(payload.get("transcript", "")),
                )
            elif msg_type == "response.done":
                yield RealtimeEvent(kind="response_done")
            elif msg_type == "error":
                err = payload.get("error", {})
                yield RealtimeEvent(
                    kind="error",
                    error_message=str(err.get("message", "Realtime session error")),
                )

    async def close(self) -> None:
        if self._ws is not None:
            await self._ws.close()
            self._ws = None


def generate_sine_pcm16(duration_ms: int = 120, freq_hz: float = 440.0) -> bytes:
    """Utility for generating deterministic PCM16 audio frames in tests/benchmarks."""
    sample_rate = 16_000
    count = int(sample_rate * (duration_ms / 1000.0))
    import math

    samples = [
        int(12000 * math.sin(2.0 * math.pi * freq_hz * (i / sample_rate))) for i in range(count)
    ]
    return struct.pack(f"<{count}h", *samples)

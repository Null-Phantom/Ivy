"""Conversational voice session coordinator with local wake/VAD, interruption, and metrics."""

from __future__ import annotations

import asyncio
import contextlib
import time
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime
from uuid import uuid4

from ivy_contracts import (
    SCHEMA_VERSION,
    LocaleCode,
    ProviderId,
    VisemeId,
    VoiceGender,
    VoiceLipSyncEvent,
    VoiceLipSyncFrame,
    VoiceMetrics,
    VoiceMetricsEvent,
    VoiceProviderKind,
    VoiceSession,
    VoiceSessionState,
    VoiceSessionUpdatedEvent,
    VoiceTranscript,
    VoiceTranscriptEvent,
    VoiceVisemeCue,
)

from ivy.core.errors import IvyRuntimeException
from ivy.events.bus import AppEventBus
from ivy.providers.registry import ProviderRegistry
from ivy.voice.language import detect_language, resolve_response_locale
from ivy.voice.providers import (
    AudioChunk,
    ConversationalResponder,
    DeepgramSpeechRecognizer,
    ElevenLabsSpeechSynthesizer,
    OpenAIChatResponder,
    OpenAISpeechRecognizer,
    OpenAISpeechSynthesizer,
    SpeechRecognizer,
    SpeechSynthesizer,
    VoiceProfile,
)
from ivy.voice.vad import LocalEnergyVad
from ivy.voice.visemes import (
    build_chunk_viseme_cues,
    pcm16_normalized_rms,
    text_to_viseme_sequence,
)
from ivy.voice.wake_word import (
    WakeWordEngine,
    build_wake_word_engine,
)


class VoiceSessionManager:
    """Manages microphone gating, wake-word idle isolation, STT/LLM/TTS turns, and interruption."""

    def __init__(
        self,
        event_bus: AppEventBus,
        provider_registry: ProviderRegistry,
        *,
        recognizer: SpeechRecognizer | None = None,
        responder: ConversationalResponder | None = None,
        synthesizer: SpeechSynthesizer | None = None,
        wake_engine_factory: Callable[
            ..., tuple[WakeWordEngine, str | None]
        ] = build_wake_word_engine,
    ) -> None:
        self._event_bus = event_bus
        self._registry = provider_registry
        self._custom_recognizer = recognizer
        self._custom_responder = responder
        self._custom_synthesizer = synthesizer
        self._wake_factory = wake_engine_factory

        now = datetime.now(UTC)
        self._session = VoiceSession(
            schema_version=SCHEMA_VERSION,
            session_id=f"vsess_{uuid4().hex[:12]}",
            state=VoiceSessionState.IDLE,
            locale=LocaleCode.EN_IN,
            voice_gender=VoiceGender.FEMALE,
            provider=VoiceProviderKind.UNCONFIGURED,
            wake_word_enabled=False,
            wake_word_phrase="Hey Ivy",
            wake_word_engine="push_to_talk_only",
            barge_in_supported=True,
            active_mic_capture=False,
            muted=False,
            volume=82,
            retain_transcripts=False,
            input_device_id=None,
            output_device_id=None,
            error_message=None,
            started_at=now,
            updated_at=now,
        )
        self._metrics = VoiceMetrics(
            schema_version=SCHEMA_VERSION,
            wake_detection_ms=None,
            stt_latency_ms=None,
            time_to_first_response_ms=None,
            time_to_first_audio_ms=None,
            end_to_end_ms=None,
            interruption_latency_ms=None,
            audio_dropouts=0,
            idle_cloud_bytes_sent=0,
            measured_at=now,
        )

        self._vad = LocalEnergyVad()
        self._wake_engine: WakeWordEngine | None = None
        self._utterance_pcm = bytearray()
        self._history: list[dict[str, str]] = []
        self._transcripts: list[VoiceTranscript] = []
        self._active_turn_task: asyncio.Task[None] | None = None
        self._active_turn_id: str | None = None
        self._turn_lock = asyncio.Lock()
        self._audio_subscribers: set[asyncio.Queue[AudioChunk]] = set()
        self._preferred_provider: VoiceProviderKind = VoiceProviderKind.OPENAI_REALTIME

    def current_session(self) -> VoiceSession:
        return self._session.model_copy(update={"provider": self._resolve_provider_kind()})

    def current_metrics(self) -> VoiceMetrics:
        return self._metrics

    def transcripts(self) -> list[VoiceTranscript]:
        return list(self._transcripts)

    def clear_transcripts(self) -> None:
        self._transcripts.clear()
        self._history.clear()

    def _resolve_provider_kind(self) -> VoiceProviderKind:
        if (
            self._custom_recognizer is not None
            or self._custom_responder is not None
            or self._custom_synthesizer is not None
        ):
            return self._preferred_provider

        has_openai = self._registry.get_secret(ProviderId.OPENAI) is not None
        has_deepgram = self._registry.get_secret(ProviderId.DEEPGRAM) is not None
        has_eleven = self._registry.get_secret(ProviderId.ELEVENLABS) is not None

        if self._preferred_provider == VoiceProviderKind.OPENAI_REALTIME and has_openai:
            return VoiceProviderKind.OPENAI_REALTIME
        if has_openai or (has_deepgram and has_eleven):
            return VoiceProviderKind.DECOUPLED_STT_TTS
        return VoiceProviderKind.UNCONFIGURED

    def _pick_recognizer(self) -> SpeechRecognizer:
        if self._custom_recognizer is not None:
            return self._custom_recognizer
        if self._registry.get_secret(ProviderId.DEEPGRAM) is not None:
            return DeepgramSpeechRecognizer(self._registry)
        return OpenAISpeechRecognizer(self._registry)

    def _pick_responder(self) -> ConversationalResponder:
        if self._custom_responder is not None:
            return self._custom_responder
        return OpenAIChatResponder(self._registry)

    def _pick_synthesizer(self) -> SpeechSynthesizer:
        if self._custom_synthesizer is not None:
            return self._custom_synthesizer
        if self._registry.get_secret(ProviderId.ELEVENLABS) is not None:
            return ElevenLabsSpeechSynthesizer(self._registry)
        return OpenAISpeechSynthesizer(self._registry)

    async def _emit_session(self) -> VoiceSession:
        updated = self._session.model_copy(
            update={
                "provider": self._resolve_provider_kind(),
                "updated_at": datetime.now(UTC),
            }
        )
        self._session = updated
        await self._event_bus.publish(
            VoiceSessionUpdatedEvent(event_type="voice.session_updated", session=updated),
            correlation_id=updated.session_id,
        )
        return updated

    async def _emit_metrics(self) -> None:
        self._metrics = self._metrics.model_copy(update={"measured_at": datetime.now(UTC)})
        await self._event_bus.publish(
            VoiceMetricsEvent(event_type="voice.metrics", metrics=self._metrics),
            correlation_id=self._session.session_id,
        )

    async def configure(
        self,
        *,
        locale: LocaleCode | None = None,
        voice_gender: VoiceGender | None = None,
        provider: VoiceProviderKind | None = None,
        wake_word_enabled: bool | None = None,
        wake_word_phrase: str | None = None,
        volume: int | None = None,
        retain_transcripts: bool | None = None,
        input_device_id: str | None = None,
        output_device_id: str | None = None,
    ) -> VoiceSession:
        patch: dict[str, object] = {}
        if locale is not None:
            patch["locale"] = locale
        if voice_gender is not None:
            patch["voice_gender"] = voice_gender
        if provider is not None:
            self._preferred_provider = provider
        if wake_word_enabled is not None:
            patch["wake_word_enabled"] = wake_word_enabled
        if wake_word_phrase is not None:
            patch["wake_word_phrase"] = wake_word_phrase
        if volume is not None:
            clamped = max(0, min(100, volume))
            patch["volume"] = clamped
        if retain_transcripts is not None:
            patch["retain_transcripts"] = retain_transcripts
            if not retain_transcripts:
                self.clear_transcripts()
        if input_device_id is not None:
            patch["input_device_id"] = input_device_id or None
        if output_device_id is not None:
            patch["output_device_id"] = output_device_id or None

        self._session = self._session.model_copy(update=patch)
        if wake_word_enabled is not None or wake_word_phrase is not None:
            self._reload_wake_engine()
        return await self._emit_session()

    def _reload_wake_engine(self) -> None:
        if self._wake_engine is not None:
            self._wake_engine.close()
            self._wake_engine = None
        engine, note = self._wake_factory(
            enabled=self._session.wake_word_enabled,
            keyword_phrase=self._session.wake_word_phrase,
        )
        self._wake_engine = engine
        self._session = self._session.model_copy(
            update={
                "wake_word_engine": engine.engine_id,
                "error_message": note,
            }
        )

    async def start_session(self, *, wake_listening: bool = False) -> VoiceSession:
        if self._wake_engine is None:
            self._reload_wake_engine()
        if self._session.muted:
            return await self._emit_session()

        next_state = (
            VoiceSessionState.WAKE_LISTENING
            if (wake_listening or self._session.wake_word_enabled)
            else VoiceSessionState.LISTENING
        )
        self._vad.reset()
        self._utterance_pcm.clear()
        self._session = self._session.model_copy(
            update={
                "state": next_state,
                "active_mic_capture": True,
                "error_message": None,
            }
        )
        return await self._emit_session()

    async def stop_session(self) -> VoiceSession:
        await self.interrupt(reason="Session stopped by user")
        self._utterance_pcm.clear()
        if not self._session.retain_transcripts:
            self.clear_transcripts()
        self._session = self._session.model_copy(
            update={
                "state": VoiceSessionState.MUTED if self._session.muted else VoiceSessionState.IDLE,
                "active_mic_capture": False,
            }
        )
        return await self._emit_session()

    async def set_muted(self, muted: bool) -> VoiceSession:
        if muted:
            await self.interrupt(reason="Microphone muted")
            self._utterance_pcm.clear()
            self._session = self._session.model_copy(
                update={
                    "muted": True,
                    "active_mic_capture": False,
                    "state": VoiceSessionState.MUTED,
                }
            )
        else:
            self._session = self._session.model_copy(
                update={
                    "muted": False,
                    "state": (
                        VoiceSessionState.WAKE_LISTENING
                        if self._session.wake_word_enabled
                        else VoiceSessionState.IDLE
                    ),
                }
            )
        return await self._emit_session()

    async def interrupt(self, reason: str = "User interrupted speech") -> VoiceSession:
        t0 = time.perf_counter()
        if self._active_turn_task is not None and not self._active_turn_task.done():
            self._active_turn_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._active_turn_task
        self._active_turn_task = None

        # Notify any streaming audio output subscribers to flush immediately.
        for queue in list(self._audio_subscribers):
            while not queue.empty():
                with contextlib.suppress(asyncio.QueueEmpty):
                    queue.get_nowait()
            with contextlib.suppress(asyncio.QueueFull):
                queue.put_nowait(
                    AudioChunk(pcm16=b"", sample_rate=16_000, sequence=0, is_final=True)
                )

        if self._active_turn_id is not None:
            await self._event_bus.publish(
                VoiceLipSyncEvent(
                    event_type="voice.lip_sync",
                    frame=VoiceLipSyncFrame(
                        schema_version=SCHEMA_VERSION,
                        turn_id=self._active_turn_id,
                        chunk_sequence=0,
                        sample_rate=16_000,
                        chunk_duration_ms=0.0,
                        rms_level=0.0,
                        visemes=[
                            VoiceVisemeCue(
                                offset_ms=0.0,
                                duration_ms=10.0,
                                viseme=VisemeId.SIL,
                                intensity=0.0,
                            )
                        ],
                        is_final=True,
                        timestamp=datetime.now(UTC),
                    ),
                ),
                correlation_id=self._session.session_id,
            )
            self._active_turn_id = None

        latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        self._metrics = self._metrics.model_copy(update={"interruption_latency_ms": latency_ms})
        await self._emit_metrics()

        next_state = (
            VoiceSessionState.MUTED if self._session.muted else VoiceSessionState.INTERRUPTED
        )
        self._session = self._session.model_copy(
            update={"state": next_state, "error_message": None}
        )
        _ = reason
        return await self._emit_session()

    async def ingest_pcm16_frame(self, pcm16: bytes) -> VoiceSession:
        """Process a local 16 kHz PCM16 frame without sending idle audio to cloud providers."""
        if self._session.muted or self._session.state in (
            VoiceSessionState.IDLE,
            VoiceSessionState.MUTED,
        ):
            # Strict privacy rule: idle/muted frames are never buffered or streamed anywhere.
            return self._session

        if self._session.state == VoiceSessionState.WAKE_LISTENING:
            if self._wake_engine is not None and len(pcm16) == self._wake_engine.frame_length * 2:
                hit = self._wake_engine.process_frame(pcm16)
                if hit is not None:
                    self._metrics = self._metrics.model_copy(
                        update={"wake_detection_ms": hit.latency_ms}
                    )
                    await self._emit_metrics()
                    self._vad.reset()
                    self._utterance_pcm.clear()
                    self._session = self._session.model_copy(
                        update={"state": VoiceSessionState.LISTENING, "active_mic_capture": True}
                    )
                    return await self._emit_session()
            return self._session

        vad_res = self._vad.process_frame(pcm16)

        if self._session.state == VoiceSessionState.SPEAKING:
            if self._session.barge_in_supported and vad_res.speech_started:
                await self.interrupt(reason="Voice barge-in detected")
                self._utterance_pcm.clear()
                self._utterance_pcm.extend(pcm16)
                self._session = self._session.model_copy(
                    update={"state": VoiceSessionState.LISTENING, "active_mic_capture": True}
                )
                return await self._emit_session()
            return self._session

        if self._session.state == VoiceSessionState.LISTENING:
            if vad_res.is_speech:
                self._utterance_pcm.extend(pcm16)
            if vad_res.speech_ended and len(self._utterance_pcm) > 0:
                audio_copy = bytes(self._utterance_pcm)
                self._utterance_pcm.clear()
                await self.submit_utterance_pcm16(audio_copy)
        return self._session

    async def submit_utterance_pcm16(self, pcm16: bytes) -> VoiceSession:
        """Finalize captured speech bytes and run STT -> LLM -> streaming TTS once per turn."""
        if self._turn_lock.locked():
            # Prevent duplicate concurrent turn execution.
            return self._session

        self._active_turn_task = asyncio.create_task(self._run_audio_turn(pcm16))
        with contextlib.suppress(asyncio.CancelledError):
            await self._active_turn_task
        return self._session

    async def submit_text_turn(self, text: str) -> VoiceSession:
        """Process a direct text turn through language routing + conversational voice synthesis."""
        if self._turn_lock.locked():
            return self._session
        self._active_turn_task = asyncio.create_task(self._run_text_turn(text))
        with contextlib.suppress(asyncio.CancelledError):
            await self._active_turn_task
        return self._session

    async def _run_audio_turn(self, pcm16: bytes) -> None:
        async with self._turn_lock:
            turn_t0 = time.perf_counter()
            self._session = self._session.model_copy(
                update={"state": VoiceSessionState.THINKING, "error_message": None}
            )
            await self._emit_session()
            try:
                recognizer = self._pick_recognizer()
                transcript = await recognizer.transcribe(
                    pcm16, sample_rate=16_000, locale_hint=self._session.locale
                )
                if not transcript.text:
                    # Silence or noise-only capture: return cleanly without fake reply.
                    self._session = self._session.model_copy(
                        update={"state": VoiceSessionState.IDLE}
                    )
                    await self._emit_session()
                    return

                self._metrics = self._metrics.model_copy(
                    update={"stt_latency_ms": transcript.latency_ms}
                )
                await self._complete_reply_and_tts(
                    user_text=transcript.text,
                    detected_locale=transcript.detected_locale,
                    turn_t0=turn_t0,
                )
            except IvyRuntimeException as exc:
                self._session = self._session.model_copy(
                    update={"state": VoiceSessionState.ERROR, "error_message": exc.message}
                )
                await self._emit_session()
                raise

    async def _run_text_turn(self, text: str) -> None:
        async with self._turn_lock:
            turn_t0 = time.perf_counter()
            self._session = self._session.model_copy(
                update={"state": VoiceSessionState.THINKING, "error_message": None}
            )
            await self._emit_session()
            detected = detect_language(text, preferred_locale=self._session.locale)
            try:
                await self._complete_reply_and_tts(
                    user_text=text,
                    detected_locale=detected,
                    turn_t0=turn_t0,
                )
            except IvyRuntimeException as exc:
                self._session = self._session.model_copy(
                    update={"state": VoiceSessionState.ERROR, "error_message": exc.message}
                )
                await self._emit_session()
                raise

    async def _complete_reply_and_tts(
        self,
        *,
        user_text: str,
        detected_locale: LocaleCode,
        turn_t0: float,
    ) -> None:
        turn_id = f"turn_{uuid4().hex[:10]}"
        response_locale = resolve_response_locale(detected_locale, self._session.locale)

        user_transcript = VoiceTranscript(
            schema_version=SCHEMA_VERSION,
            turn_id=turn_id,
            role="user",
            text=user_text,
            detected_locale=detected_locale,
            is_final=True,
            timestamp=datetime.now(UTC),
        )
        await self._publish_transcript(user_transcript)

        responder = self._pick_responder()
        profile = VoiceProfile(gender=self._session.voice_gender, locale=response_locale)
        reply_text, llm_ms = await responder.generate_reply(
            user_text, history=self._history, profile=profile
        )
        self._metrics = self._metrics.model_copy(update={"time_to_first_response_ms": llm_ms})

        self._history.append({"role": "user", "content": user_text})
        self._history.append({"role": "assistant", "content": reply_text})
        if len(self._history) > 20:
            self._history = self._history[-20:]

        assistant_transcript = VoiceTranscript(
            schema_version=SCHEMA_VERSION,
            turn_id=turn_id,
            role="assistant",
            text=reply_text,
            detected_locale=response_locale,
            is_final=True,
            timestamp=datetime.now(UTC),
        )
        await self._publish_transcript(assistant_transcript)

        self._active_turn_id = turn_id
        self._session = self._session.model_copy(update={"state": VoiceSessionState.SPEAKING})
        await self._emit_session()

        synthesizer = self._pick_synthesizer()
        visemes = text_to_viseme_sequence(reply_text)
        viseme_cursor = 0
        first_audio_recorded = False
        async for chunk in synthesizer.synthesize_stream(reply_text, profile=profile):
            if chunk.pcm16 and not first_audio_recorded:
                first_audio_ms = round((time.perf_counter() - turn_t0) * 1000.0, 2)
                self._metrics = self._metrics.model_copy(
                    update={"time_to_first_audio_ms": first_audio_ms}
                )
                first_audio_recorded = True

            sample_rate = max(8_000, chunk.sample_rate)
            duration_ms = (
                round((len(chunk.pcm16) / 2) / sample_rate * 1000.0, 2) if chunk.pcm16 else 0.0
            )
            rms_level = pcm16_normalized_rms(chunk.pcm16) if chunk.pcm16 else 0.0
            if chunk.is_final and not chunk.pcm16:
                cues = [
                    VoiceVisemeCue(
                        offset_ms=0.0, duration_ms=10.0, viseme=VisemeId.SIL, intensity=0.0
                    )
                ]
            else:
                cues, viseme_cursor = build_chunk_viseme_cues(
                    visemes, viseme_cursor, duration_ms, rms_level
                )

            await self._event_bus.publish(
                VoiceLipSyncEvent(
                    event_type="voice.lip_sync",
                    frame=VoiceLipSyncFrame(
                        schema_version=SCHEMA_VERSION,
                        turn_id=turn_id,
                        chunk_sequence=chunk.sequence,
                        sample_rate=sample_rate,
                        chunk_duration_ms=duration_ms,
                        rms_level=rms_level,
                        visemes=cues,
                        is_final=chunk.is_final,
                        timestamp=datetime.now(UTC),
                    ),
                ),
                correlation_id=self._session.session_id,
            )

            for queue in list(self._audio_subscribers):
                if queue.full():
                    self._metrics = self._metrics.model_copy(
                        update={"audio_dropouts": self._metrics.audio_dropouts + 1}
                    )
                else:
                    queue.put_nowait(chunk)

        self._active_turn_id = None

        total_ms = round((time.perf_counter() - turn_t0) * 1000.0, 2)
        self._metrics = self._metrics.model_copy(update={"end_to_end_ms": total_ms})
        await self._emit_metrics()

        final_state = (
            VoiceSessionState.WAKE_LISTENING
            if self._session.wake_word_enabled
            else VoiceSessionState.IDLE
        )
        self._session = self._session.model_copy(
            update={
                "state": final_state,
                "active_mic_capture": self._session.wake_word_enabled,
            }
        )
        await self._emit_session()

    async def _publish_transcript(self, item: VoiceTranscript) -> None:
        if self._session.retain_transcripts:
            self._transcripts.append(item)
        await self._event_bus.publish(
            VoiceTranscriptEvent(event_type="voice.transcript", transcript=item),
            correlation_id=self._session.session_id,
        )

    def subscribe_audio_output(self) -> asyncio.Queue[AudioChunk]:
        queue: asyncio.Queue[AudioChunk] = asyncio.Queue(maxsize=256)
        self._audio_subscribers.add(queue)
        return queue

    def unsubscribe_audio_output(self, queue: asyncio.Queue[AudioChunk]) -> None:
        self._audio_subscribers.discard(queue)

    async def stream_audio_output(self) -> AsyncIterator[AudioChunk]:
        q = self.subscribe_audio_output()
        try:
            while True:
                yield await q.get()
        finally:
            self.unsubscribe_audio_output(q)

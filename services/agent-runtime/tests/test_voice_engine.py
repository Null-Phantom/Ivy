"""Phase 3 tests for VAD, wake word, multilingual routing, voice session, providers, and API."""

from __future__ import annotations

import asyncio
import base64
import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from ivy_contracts import (
    AppEventEnvelope,
    ErrorCode,
    LocaleCode,
    ProviderId,
    VisemeId,
    VoiceGender,
    VoiceSessionState,
)
from pydantic import SecretStr
from websockets.asyncio.server import ServerConnection, serve

from ivy.core.config import RuntimeSettings
from ivy.core.errors import IvyRuntimeException
from ivy.events.bus import AppEventBus
from ivy.main import create_app
from ivy.providers.registry import ProviderRegistry
from ivy.voice.language import build_voice_system_prompt, detect_language, resolve_response_locale
from ivy.voice.providers import (
    AudioChunk,
    ConversationalResponder,
    DeepgramSpeechRecognizer,
    ElevenLabsSpeechSynthesizer,
    OpenAIChatResponder,
    OpenAIRealtimeProvider,
    OpenAISpeechRecognizer,
    OpenAISpeechSynthesizer,
    SpeechRecognizer,
    SpeechSynthesizer,
    TranscriptResult,
    VoiceProfile,
    generate_sine_pcm16,
)
from ivy.voice.session_manager import VoiceSessionManager
from ivy.voice.vad import LocalEnergyVad, VadConfig
from ivy.voice.visemes import (
    build_chunk_viseme_cues,
    pcm16_normalized_rms,
    text_to_viseme_sequence,
)
from ivy.voice.wake_word import (
    PorcupineWakeWordEngine,
    PushToTalkWakeWordEngine,
    WakeWordDetection,
    WakeWordEngine,
    build_wake_word_engine,
)

TEST_TOKEN = "voice-test-ipc-token-64chars-ok"
AUTH_HEADERS = {"Authorization": f"Bearer {TEST_TOKEN}"}


class _FakeRecognizer(SpeechRecognizer):
    def __init__(self, transcript_text: str = "Aaj ka schedule batao") -> None:
        self.calls = 0
        self.transcript_text = transcript_text

    @property
    def provider_name(self) -> str:
        return "fake_stt"

    async def transcribe(
        self,
        pcm16: bytes,
        *,
        sample_rate: int = 16_000,
        locale_hint: LocaleCode = LocaleCode.EN_IN,
    ) -> TranscriptResult:
        _ = pcm16, sample_rate
        self.calls += 1
        return TranscriptResult(
            text=self.transcript_text,
            detected_locale=detect_language(self.transcript_text, preferred_locale=locale_hint),
            latency_ms=42.5,
            provider=self.provider_name,
        )


class _FakeResponder(ConversationalResponder):
    def __init__(self, reply_text: str = "Bilkul, main aapka schedule check karti hoon.") -> None:
        self.calls = 0
        self.reply_text = reply_text
        self.seen_profiles: list[VoiceProfile] = []

    @property
    def provider_name(self) -> str:
        return "fake_llm"

    async def generate_reply(
        self,
        user_text: str,
        *,
        history: list[dict[str, str]],
        profile: VoiceProfile,
    ) -> tuple[str, float]:
        _ = user_text, history
        self.calls += 1
        self.seen_profiles.append(profile)
        return self.reply_text, 55.0


class _FakeSynthesizer(SpeechSynthesizer):
    def __init__(self, *, slow_delay_s: float = 0.0, chunk_count: int = 3) -> None:
        self.calls = 0
        self.slow_delay_s = slow_delay_s
        self.chunk_count = chunk_count
        self.seen_genders: list[VoiceGender] = []

    @property
    def provider_name(self) -> str:
        return "fake_tts"

    async def synthesize_stream(
        self,
        text: str,
        *,
        profile: VoiceProfile,
    ) -> AsyncIterator[AudioChunk]:
        _ = text
        self.calls += 1
        self.seen_genders.append(profile.gender)
        pcm = generate_sine_pcm16(duration_ms=30, freq_hz=440.0)
        for seq in range(self.chunk_count):
            if self.slow_delay_s > 0:
                await asyncio.sleep(self.slow_delay_s)
            yield AudioChunk(pcm16=pcm, sample_rate=16_000, sequence=seq, is_final=False)
        yield AudioChunk(pcm16=b"", sample_rate=16_000, sequence=self.chunk_count, is_final=True)


class _FakeWakeEngine(WakeWordEngine):
    def __init__(self, trigger_on_call: int = 2) -> None:
        self.calls = 0
        self.trigger_on_call = trigger_on_call
        self.closed = False

    @property
    def engine_id(self) -> str:
        return "fake_wake"

    @property
    def sample_rate(self) -> int:
        return 16_000

    @property
    def frame_length(self) -> int:
        return 512

    def process_frame(self, pcm16: bytes) -> WakeWordDetection | None:
        _ = pcm16
        self.calls += 1
        if self.calls == self.trigger_on_call:
            return WakeWordDetection(
                keyword="Hey Ivy", confidence=0.99, latency_ms=4.2, engine=self.engine_id
            )
        return None

    def close(self) -> None:
        self.closed = True


def test_local_vad_detects_speech_onset_and_silence_hangover() -> None:
    vad = LocalEnergyVad(VadConfig(frame_duration_ms=30, min_speech_frames=2, hangover_ms=60))
    silence = b"\x00" * (480 * 2)
    speech = generate_sine_pcm16(duration_ms=30, freq_hz=440.0)

    r1 = vad.process_frame(silence)
    assert not r1.is_speech
    assert not r1.speech_started

    r2 = vad.process_frame(speech)
    assert not r2.speech_started
    r3 = vad.process_frame(speech)
    assert r3.speech_started
    assert r3.is_speech

    r4 = vad.process_frame(silence)
    assert not r4.speech_ended
    r5 = vad.process_frame(silence)
    assert r5.speech_ended


def test_multilingual_detection_and_natural_voice_prompts() -> None:
    assert detect_language("नमस्ते इवी, आज मौसम कैसा है?", LocaleCode.EN_IN) == LocaleCode.HI_IN
    assert (
        detect_language("Aaj ka schedule aur calendar check karo please", LocaleCode.EN_IN)
        == LocaleCode.HI_LATN
    )
    assert detect_language("Summarize today's release notes", LocaleCode.EN_US) == LocaleCode.EN_US
    assert resolve_response_locale(LocaleCode.HI_LATN, LocaleCode.EN_IN) == LocaleCode.HI_LATN
    assert (
        resolve_response_locale(LocaleCode.HI_LATN, LocaleCode.EN_IN, auto_switch=False)
        == LocaleCode.EN_IN
    )

    female_prompt = build_voice_system_prompt(LocaleCode.HI_LATN, VoiceGender.FEMALE)
    male_prompt = build_voice_system_prompt(LocaleCode.EN_IN, VoiceGender.MALE)
    assert "calm, warm, helpful conversational tone" in female_prompt
    assert "calm, steady, helpful conversational tone" in male_prompt
    assert "do not imitate any real individual" in female_prompt


def test_porcupine_adapter_and_push_to_talk_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PICOVOICE_ACCESS_KEY", raising=False)
    engine, note = build_wake_word_engine(enabled=True, keyword_phrase="Hey Ivy")
    assert isinstance(engine, PushToTalkWakeWordEngine)
    assert note is not None and "PICOVOICE_ACCESS_KEY" in note

    with pytest.raises(IvyRuntimeException) as exc_info:
        PorcupineWakeWordEngine(access_key="  ")
    assert exc_info.value.code == ErrorCode.PROVIDER_UNAVAILABLE

    class _MockHandle:
        sample_rate = 16_000
        frame_length = 512

        def __init__(self) -> None:
            self.calls = 0
            self.deleted = False

        def process(self, pcm: tuple[int, ...]) -> int:
            assert len(pcm) == 512
            self.calls += 1
            return 0 if self.calls == 2 else -1

        def delete(self) -> None:
            self.deleted = True

    mock_handle = _MockHandle()
    created_kwargs: dict[str, Any] = {}

    def _factory(**kwargs: Any) -> _MockHandle:
        created_kwargs.update(kwargs)
        return mock_handle

    adapter = PorcupineWakeWordEngine(
        access_key="demo-key",
        keywords=["porcupine"],
        sensitivities=[0.65],
        porcupine_factory=_factory,
    )
    assert created_kwargs["keywords"] == ["porcupine"]

    frame = b"\x00\x01" * 512
    assert adapter.process_frame(frame) is None
    hit = adapter.process_frame(frame)
    assert hit is not None
    assert hit.keyword == "porcupine"
    assert hit.engine == "porcupine"
    assert hit.latency_ms >= 0.0

    with pytest.raises(ValueError, match="Porcupine requires exact"):
        adapter.process_frame(b"\x00\x01" * 10)

    adapter.close()
    assert mock_handle.deleted is True


@pytest.mark.asyncio
async def test_session_manager_idle_zero_cloud_and_full_voice_turn() -> None:
    bus = AppEventBus()
    reg = ProviderRegistry()
    stt = _FakeRecognizer("Namaste Ivy, kal morning meeting check karo")
    llm = _FakeResponder("Namaste, main aapki morning meetings check karti hoon.")
    tts = _FakeSynthesizer()
    fake_wake = _FakeWakeEngine(trigger_on_call=2)

    manager = VoiceSessionManager(
        bus,
        reg,
        recognizer=stt,
        responder=llm,
        synthesizer=tts,
        wake_engine_factory=lambda **_kw: (fake_wake, None),
    )

    # Idle frames must never touch STT/LLM/TTS cloud providers.
    idle_pcm = generate_sine_pcm16(duration_ms=30)
    await manager.ingest_pcm16_frame(idle_pcm)
    assert stt.calls == 0
    assert manager.current_metrics().idle_cloud_bytes_sent == 0

    # Enable wake word and verify wake listening only processes locally until triggered.
    await manager.configure(wake_word_enabled=True, voice_gender=VoiceGender.FEMALE)
    started = await manager.start_session(wake_listening=True)
    assert started.state == VoiceSessionState.WAKE_LISTENING

    wake_frame = b"\x00" * (512 * 2)
    await manager.ingest_pcm16_frame(wake_frame)
    assert stt.calls == 0
    assert manager.current_session().state == VoiceSessionState.WAKE_LISTENING

    # 2nd wake frame triggers local wake word -> LISTENING with latency recorded.
    after_wake = await manager.ingest_pcm16_frame(wake_frame)
    assert after_wake.state == VoiceSessionState.LISTENING
    assert manager.current_metrics().wake_detection_ms == 4.2
    assert manager.current_metrics().idle_cloud_bytes_sent == 0

    # Feed speech frames + silence hangover -> STT -> LLM -> TTS stream.
    out_q = manager.subscribe_audio_output()
    speech_30 = generate_sine_pcm16(duration_ms=30, freq_hz=440.0)
    silence_30 = b"\x00" * (480 * 2)
    await manager.ingest_pcm16_frame(speech_30)
    await manager.ingest_pcm16_frame(speech_30)
    for _ in range(22):
        await manager.ingest_pcm16_frame(silence_30)

    assert stt.calls == 1
    assert llm.calls == 1
    assert tts.calls == 1
    assert tts.seen_genders == [VoiceGender.FEMALE]
    assert llm.seen_profiles[0].locale == LocaleCode.HI_LATN

    # Default privacy: retain_transcripts is False so transcripts remain empty in memory.
    assert manager.transcripts() == []

    # Received audio chunks + final sentinel
    chunks: list[AudioChunk] = []
    while not out_q.empty():
        chunks.append(out_q.get_nowait())
    assert len([c for c in chunks if c.pcm16]) == 3
    assert chunks[-1].is_final is True

    metrics = manager.current_metrics()
    assert metrics.stt_latency_ms == 42.5
    assert metrics.time_to_first_response_ms == 55.0
    assert metrics.time_to_first_audio_ms is not None
    assert metrics.end_to_end_ms is not None

    # Switch to male voice and opt-in transcript retention briefly, then clear.
    await manager.configure(voice_gender=VoiceGender.MALE, retain_transcripts=True)
    await manager.submit_text_turn("Switch to English summary please")
    assert tts.seen_genders[-1] == VoiceGender.MALE
    assert len(manager.transcripts()) == 2
    manager.clear_transcripts()
    assert manager.transcripts() == []


@pytest.mark.asyncio
async def test_session_manager_interruption_duplicate_guard_and_mute() -> None:
    bus = AppEventBus()
    reg = ProviderRegistry()
    slow_tts = _FakeSynthesizer(slow_delay_s=0.15, chunk_count=8)
    manager = VoiceSessionManager(
        bus,
        reg,
        recognizer=_FakeRecognizer(),
        responder=_FakeResponder(),
        synthesizer=slow_tts,
    )
    out_q = manager.subscribe_audio_output()

    turn_task = asyncio.create_task(manager.submit_text_turn("Tell me a detailed summary"))
    await asyncio.sleep(0.05)

    # Concurrent utterance attempt while turn lock is held must not trigger duplicate turn.
    await manager.submit_utterance_pcm16(generate_sine_pcm16(duration_ms=60))
    assert slow_tts.calls == 1

    # Wait until TTS begins emitting chunks, then interrupt immediately.
    for _ in range(25):
        if manager.current_session().state == VoiceSessionState.SPEAKING:
            break
        await asyncio.sleep(0.02)

    interrupted = await manager.interrupt(reason="User barge-in")
    await turn_task
    assert interrupted.state == VoiceSessionState.INTERRUPTED
    assert manager.current_metrics().interruption_latency_ms is not None

    # Flush sentinel must appear in audio subscriber queue.
    drained: list[AudioChunk] = []
    while not out_q.empty():
        drained.append(out_q.get_nowait())
    assert any(c.is_final and c.pcm16 == b"" for c in drained)

    # Muting clears active capture and sets MUTED.
    muted = await manager.set_muted(True)
    assert muted.muted is True
    assert muted.state == VoiceSessionState.MUTED


@pytest.mark.asyncio
async def test_voice_providers_http_and_realtime_websocket() -> None:
    reg = ProviderRegistry()
    # Unconfigured provider must fail honestly instead of fabricating voice output.
    stt_missing = OpenAISpeechRecognizer(reg)
    with pytest.raises(IvyRuntimeException) as missing_err:
        await stt_missing.transcribe(b"\x00\x01" * 160)
    assert missing_err.value.code == ErrorCode.PROVIDER_UNAVAILABLE

    reg.sync_from_host(
        {
            ProviderId.OPENAI: "sk-test-openai",
            ProviderId.DEEPGRAM: "dg-test-key",
            ProviderId.ELEVENLABS: "el-test-key",
        }
    )

    seen_voices: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/audio/transcriptions"):
            return httpx.Response(200, json={"text": "Aaj kal sab theek hai"})
        if request.url.path.endswith("/chat/completions"):
            return httpx.Response(
                200, json={"choices": [{"message": {"content": "Haan, sab theek hai!"}}]}
            )
        if request.url.path.endswith("/audio/speech"):
            body = json.loads(request.content.decode("utf-8"))
            seen_voices.append(str(body["voice"]))
            return httpx.Response(200, content=b"\x01\x02" * 512)
        if "/text-to-speech/" in request.url.path:
            return httpx.Response(200, content=b"\x03\x04" * 256)
        if request.url.path.endswith("/listen"):
            return httpx.Response(
                200,
                json={
                    "results": {
                        "channels": [{"alternatives": [{"transcript": "Hello from Deepgram"}]}]
                    }
                },
            )
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        oai_stt = OpenAISpeechRecognizer(reg, http_client=client)
        tr = await oai_stt.transcribe(b"\x00\x01" * 160)
        assert tr.detected_locale == LocaleCode.HI_LATN

        dg_stt = DeepgramSpeechRecognizer(reg, http_client=client)
        dg_tr = await dg_stt.transcribe(b"\x00\x01" * 160)
        assert dg_tr.text == "Hello from Deepgram"

        llm = OpenAIChatResponder(reg, http_client=client)
        reply, _ = await llm.generate_reply(
            "Kaise ho?",
            history=[],
            profile=VoiceProfile(gender=VoiceGender.FEMALE, locale=LocaleCode.HI_LATN),
        )
        assert "theek hai" in reply

        oai_tts = OpenAISpeechSynthesizer(reg, http_client=client)
        chunks_f = [
            c
            async for c in oai_tts.synthesize_stream(
                "Hello", profile=VoiceProfile(gender=VoiceGender.FEMALE)
            )
        ]
        chunks_m = [
            c
            async for c in oai_tts.synthesize_stream(
                "Hello", profile=VoiceProfile(gender=VoiceGender.MALE)
            )
        ]
        assert seen_voices == ["coral", "ash"]
        assert any(c.pcm16 for c in chunks_f) and chunks_m[-1].is_final

        el_tts = ElevenLabsSpeechSynthesizer(reg, http_client=client)
        el_chunks = [
            c
            async for c in el_tts.synthesize_stream(
                "Namaste", profile=VoiceProfile(gender=VoiceGender.FEMALE)
            )
        ]
        assert any(c.pcm16 for c in el_chunks) and el_chunks[-1].is_final

    # Local loopback WebSocket server for OpenAIRealtimeProvider contract test
    received_msgs: list[dict[str, Any]] = []

    async def ws_handler(ws: ServerConnection) -> None:
        async for raw in ws:
            data = json.loads(raw)
            received_msgs.append(data)
            if data.get("type") == "response.create":
                audio_b64 = base64.b64encode(b"\x10\x20" * 64).decode("ascii")
                await ws.send(json.dumps({"type": "response.audio.delta", "delta": audio_b64}))
                await ws.send(json.dumps({"type": "response.done"}))
                break

    async with serve(ws_handler, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        rt = OpenAIRealtimeProvider(reg, ws_url=f"ws://127.0.0.1:{port}")
        await rt.connect(VoiceProfile(gender=VoiceGender.FEMALE, locale=LocaleCode.EN_IN))
        await rt.send_audio(b"\x01\x02" * 160)
        await rt.commit_turn()

        events = [ev async for ev in rt.events()]
        await rt.close()

        assert any(e.kind == "audio_delta" and e.audio_pcm16 for e in events)
        assert any(e.kind == "response_done" for e in events)
        assert received_msgs[0]["session"]["voice"] == "coral"


def test_voice_api_endpoints_auth_emergency_stop_and_ws(tmp_path: Path) -> None:
    settings = RuntimeSettings(
        env="test",
        sqlite_path=tmp_path / "voice_api.db",
        ipc_token=SecretStr(TEST_TOKEN),
    )
    app = create_app(settings)

    with TestClient(app) as client:
        # Unauthenticated voice session query must be rejected.
        assert client.get("/v1/voice/session").status_code == 401

        caps = client.get("/v1/capabilities", headers=AUTH_HEADERS)
        assert caps.status_code == 200
        assert caps.json()["phase"] == "phase-5"

        configured = client.post(
            "/v1/voice/configure",
            json={
                "locale": "hi-Latn",
                "voice_gender": "male",
                "wake_word_enabled": False,
                "volume": 75,
                "retain_transcripts": False,
            },
            headers=AUTH_HEADERS,
        )
        assert configured.status_code == 200
        assert configured.json()["voice_gender"] == "male"
        assert configured.json()["volume"] == 75

        started = client.post(
            "/v1/voice/start",
            json={"wake_listening": False},
            headers=AUTH_HEADERS,
        )
        assert started.status_code == 200
        assert started.json()["state"] == "listening"

        # Verify WebSocket voice event snapshot and audio stream connection.
        with client.websocket_connect("/v1/voice/events", headers=AUTH_HEADERS) as ws_ev:
            env = AppEventEnvelope.model_validate_json(ws_ev.receive_text())
            assert env.payload.event_type == "voice.session_updated"

        with client.websocket_connect("/v1/voice/audio", headers=AUTH_HEADERS) as ws_audio:
            ws_audio.send_bytes(b"\x00" * 960)
            ws_audio.send_text("interrupt")

        # Unconfigured provider returns honest 503 error instead of fabricated speech.
        missing_turn = client.post(
            "/v1/voice/text-turn",
            json={"text": "Hello Ivy"},
            headers=AUTH_HEADERS,
        )
        assert missing_turn.status_code == 503
        assert missing_turn.json()["code"] == "provider_unavailable"

        # Emergency stop immediately mutes microphone and blocks restart while active.
        stop_resp = client.post(
            "/v1/emergency-stop",
            json={"reason": "Test safety mute"},
            headers=AUTH_HEADERS,
        )
        assert stop_resp.status_code == 200
        sess = client.get("/v1/voice/session", headers=AUTH_HEADERS).json()
        assert sess["muted"] is True
        assert sess["state"] == "muted"

        blocked = client.post(
            "/v1/voice/start",
            json={"wake_listening": False},
            headers=AUTH_HEADERS,
        )
        assert blocked.status_code == 409


@pytest.mark.asyncio
async def test_viseme_alignment_and_lip_sync_events_on_speak_and_interrupt() -> None:
    en_seq = text_to_viseme_sequence("Hello world")
    hi_seq = text_to_viseme_sequence("नमस्ते इवी")
    hinglish_seq = text_to_viseme_sequence("Aaj ka plan batao")
    assert VisemeId.MBP in hi_seq and len(en_seq) >= 3 and len(hinglish_seq) >= 4

    silence_rms = pcm16_normalized_rms(b"\x00" * 960)
    speech_rms = pcm16_normalized_rms(generate_sine_pcm16(duration_ms=60, freq_hz=440.0))
    assert silence_rms == 0.0
    assert speech_rms > 0.3

    quiet_cues, idx0 = build_chunk_viseme_cues(en_seq, 0, 120.0, 0.0)
    assert len(quiet_cues) == 1 and quiet_cues[0].viseme == VisemeId.SIL and idx0 == 0
    active_cues, idx1 = build_chunk_viseme_cues(en_seq, 0, 240.0, speech_rms)
    assert len(active_cues) >= 2 and idx1 > 0 and all(c.intensity > 0 for c in active_cues)

    bus = AppEventBus()
    q = bus.subscribe()
    reg = ProviderRegistry()
    manager = VoiceSessionManager(
        bus,
        reg,
        recognizer=_FakeRecognizer(),
        responder=_FakeResponder("Hello there!"),
        synthesizer=_FakeSynthesizer(slow_delay_s=0.05, chunk_count=3),
    )
    await manager.submit_text_turn("Hi")

    events: list[AppEventEnvelope] = []
    while not q.empty():
        events.append(q.get_nowait())
    lip_frames = [ev.payload.frame for ev in events if ev.payload.event_type == "voice.lip_sync"]
    assert len(lip_frames) >= 3
    assert any(not f.is_final and f.rms_level > 0.2 for f in lip_frames)
    assert lip_frames[-1].is_final is True
    bus.unsubscribe(q)

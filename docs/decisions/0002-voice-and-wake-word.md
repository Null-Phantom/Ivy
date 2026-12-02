# ADR 0002: Voice Engine, Wake-Word Evaluation, and Provider Abstraction

- **Status**: Accepted (Phase 3)
- **Date**: 2026-12-01

## Context

Ivy requires a cross-platform (Windows 10/11 and macOS) real-time conversational voice pipeline supporting Hindi (`hi-IN`), Romanized Hinglish (`hi-Latn`), and English (`en-IN`, `en-US`), a warm natural female default voice with a male alternative, low-latency interruption (barge-in), and strict idle privacy (no background cloud audio streaming).

## Decision

### 1. Audio Capture & Playback Separation (`cpal 0.18` in Rust <-> Python Runtime)

- Audio I/O lives in the native Rust host (`apps/desktop/src-tauri/src/audio/mod.rs`) using `cpal 0.18` on a dedicated OS thread (required because `cpal::Stream` is `!Send` on macOS/Windows).
- Capture resamples/converts input channels to 16 kHz mono PCM16 frames streamed over authenticated `127.0.0.1` WebSocket (`/v1/voice/audio`) to the Python runtime.
- Playback buffers streaming PCM16 output in an in-memory ring queue controlled by lock-free atomics for mute, scalar volume gain, and immediate `flush_playback()` cancellation.

### 2. Local Wake-Word & VAD Gating

- Microphone frames while `idle`, `muted`, or `wake_listening` never leave the device (`idle_cloud_bytes_sent == 0`).
- `LocalEnergyVad` (`ivy/voice/vad.py`) tracks an adaptive noise floor before buffering speech utterances for STT or triggering barge-in during playback.
- **Picovoice Porcupine (`pvporcupine >= 3.0.0`, evaluated `4.0.3`)**:
  - **Compatibility**: Supports Windows and macOS (`arm64` / `x86_64`) locally on 512-sample 16 kHz PCM16 frames with minimal wheel footprint (~3.49 MB) and sub-millisecond per-frame wrapper dispatch.
  - **Licensing & Constraints**: Although the Python SDK wrapper is Apache-2.0, runtime execution requires a proprietary Picovoice `AccessKey` (`PICOVOICE_ACCESS_KEY`) and Picovoice Console-trained `.ppn` keyword files for custom phrases such as `"Hey Ivy"`. Built-in stock keywords are English-only and do not natively cover Hinglish or Devanagari wake phrases.
- **Alternative Considered (`openWakeWord`)**: Permissively licensed (Apache-2.0 with `onnxruntime`), cross-platform, and free of commercial access-key gates, but pulls heavier ONNX runtime dependencies and still requires training and calibrating a custom `"Hey Ivy"` model across Hindi/English accents.
- **Implemented Design**: `WakeWordEngine` (`ivy/voice/wake_word.py`) isolates wake-word backends behind a minimal interface. `PorcupineWakeWordEngine` is shipped behind the optional `wakeword` dependency extra; when `PICOVOICE_ACCESS_KEY` or custom `.ppn` files are absent, `build_wake_word_engine` falls back cleanly to `PushToTalkWakeWordEngine` and surfaces the configuration note in Settings -> Wake word.

### 3. Replaceable Voice Provider Contracts

- Reasoning and speech transport sit behind replaceable abstract base classes in `ivy/voice/providers.py`:
  - `SpeechRecognizer`: `OpenAISpeechRecognizer`, `DeepgramSpeechRecognizer`
  - `ConversationalResponder`: `OpenAIChatResponder`
  - `SpeechSynthesizer`: `OpenAISpeechSynthesizer` (`coral` female / `ash` male), `ElevenLabsSpeechSynthesizer` (stock voices only; never impersonates real individuals)
  - `RealtimeVoiceSession`: `OpenAIRealtimeProvider` (primary real-time bidirectional speech-to-speech evaluation over WebSocket with server VAD and `response.cancel` / `output_audio_buffer.clear`)
- Missing API credentials return explicit `PROVIDER_UNAVAILABLE` (`503`) errors rather than generating mock transcripts or audio.

### 4. Privacy & Observability

- Transcripts are not retained in memory (`retain_transcripts = false`) and raw PCM buffers are never written to disk by default (`storeAudioDebug = false`).
- Emergency Stop mutes audio I/O in both Rust and Python immediately and blocks session start (`409 Conflict`) while active.
- `VoiceMetrics` records measured `wake_detection_ms`, `stt_latency_ms`, `time_to_first_response_ms`, `time_to_first_audio_ms`, `end_to_end_ms`, `interruption_latency_ms`, `audio_dropouts`, and `idle_cloud_bytes_sent` per turn.

## Consequences & Known Limitations

- Real hardware acoustic false-activation rates (FAR/FRR) for Hindi/Hinglish accents and full-duplex hardware AEC behavior must be measured on target macOS and Windows microphones once a licensed `.ppn` or custom ONNX wake model is supplied; CI tests validate VAD, gating, protocol framing, interruption cancellation latency, and HTTP/WebSocket APIs using loopback transports.

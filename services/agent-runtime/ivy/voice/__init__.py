"""Voice session, wake-word, VAD, multilingual routing, and provider abstractions."""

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
    RealtimeVoiceSession,
    SpeechRecognizer,
    SpeechSynthesizer,
    TranscriptResult,
    VoiceProfile,
)
from ivy.voice.session_manager import VoiceSessionManager
from ivy.voice.vad import LocalEnergyVad, VadConfig, VadFrameResult, pcm16_rms_dbfs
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

__all__ = [
    "AudioChunk",
    "ConversationalResponder",
    "DeepgramSpeechRecognizer",
    "ElevenLabsSpeechSynthesizer",
    "LocalEnergyVad",
    "OpenAIChatResponder",
    "OpenAIRealtimeProvider",
    "OpenAISpeechRecognizer",
    "OpenAISpeechSynthesizer",
    "PorcupineWakeWordEngine",
    "PushToTalkWakeWordEngine",
    "RealtimeVoiceSession",
    "SpeechRecognizer",
    "SpeechSynthesizer",
    "TranscriptResult",
    "VadConfig",
    "VadFrameResult",
    "VoiceProfile",
    "VoiceSessionManager",
    "WakeWordDetection",
    "WakeWordEngine",
    "build_chunk_viseme_cues",
    "build_voice_system_prompt",
    "build_wake_word_engine",
    "detect_language",
    "pcm16_normalized_rms",
    "pcm16_rms_dbfs",
    "resolve_response_locale",
    "text_to_viseme_sequence",
]

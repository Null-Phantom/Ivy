"""Local energy-based Voice Activity Detection (VAD) for 16 kHz mono PCM16 frames."""

from __future__ import annotations

import math
import struct
from dataclasses import dataclass


@dataclass(frozen=True)
class VadConfig:
    sample_rate: int = 16_000
    frame_duration_ms: int = 30
    speech_threshold_dbfs: float = -36.0
    snr_margin_db: float = 8.0
    min_speech_frames: int = 2
    hangover_ms: int = 600
    noise_adapt_rate: float = 0.06


@dataclass(frozen=True)
class VadFrameResult:
    is_speech: bool
    speech_started: bool
    speech_ended: bool
    rms_dbfs: float
    noise_floor_dbfs: float


def pcm16_rms_dbfs(pcm16: bytes) -> float:
    """Compute RMS level in dBFS for signed 16-bit little-endian mono PCM bytes."""
    sample_count = len(pcm16) // 2
    if sample_count == 0:
        return -96.0
    samples = struct.unpack(f"<{sample_count}h", pcm16[: sample_count * 2])
    mean_square = sum(sample * sample for sample in samples) / sample_count
    if mean_square <= 0:
        return -96.0
    rms = math.sqrt(mean_square) / 32768.0
    return max(-96.0, 20.0 * math.log10(rms))


class LocalEnergyVad:
    """Adaptive-noise-floor VAD detecting speech onset, sustained speech, and silence hangover."""

    def __init__(self, config: VadConfig | None = None) -> None:
        self.config = config or VadConfig()
        self._noise_floor_dbfs = -55.0
        self._in_speech = False
        self._speech_streak = 0
        self._silence_frames = 0
        self._hangover_frames = max(
            1, self.config.hangover_ms // max(1, self.config.frame_duration_ms)
        )

    def reset(self) -> None:
        self._in_speech = False
        self._speech_streak = 0
        self._silence_frames = 0

    def process_frame(self, pcm16: bytes) -> VadFrameResult:
        rms = pcm16_rms_dbfs(pcm16)
        dynamic_threshold = max(
            self.config.speech_threshold_dbfs,
            self._noise_floor_dbfs + self.config.snr_margin_db,
        )
        above = rms >= dynamic_threshold
        speech_started = False
        speech_ended = False

        if above:
            self._speech_streak += 1
            self._silence_frames = 0
            if not self._in_speech and self._speech_streak >= self.config.min_speech_frames:
                self._in_speech = True
                speech_started = True
        else:
            self._speech_streak = 0
            # Adapt noise floor slowly only during non-speech frames.
            alpha = self.config.noise_adapt_rate
            self._noise_floor_dbfs = (1.0 - alpha) * self._noise_floor_dbfs + alpha * rms
            if self._in_speech:
                self._silence_frames += 1
                if self._silence_frames >= self._hangover_frames:
                    self._in_speech = False
                    self._silence_frames = 0
                    speech_ended = True

        return VadFrameResult(
            is_speech=self._in_speech or above,
            speech_started=speech_started,
            speech_ended=speech_ended,
            rms_dbfs=round(rms, 2),
            noise_floor_dbfs=round(self._noise_floor_dbfs, 2),
        )

"""Local-only wake-word detection interfaces, Porcupine adapter, and push-to-talk fallback."""

from __future__ import annotations

import os
import struct
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ivy_contracts import ErrorCode, ErrorSeverity

from ivy.core.errors import IvyRuntimeException


@dataclass(frozen=True)
class WakeWordDetection:
    keyword: str
    confidence: float
    latency_ms: float
    engine: str


class WakeWordEngine(ABC):
    """On-device wake-word detector operating solely on local PCM16 frames."""

    @property
    @abstractmethod
    def engine_id(self) -> str: ...

    @property
    @abstractmethod
    def sample_rate(self) -> int: ...

    @property
    @abstractmethod
    def frame_length(self) -> int: ...

    @abstractmethod
    def process_frame(self, pcm16: bytes) -> WakeWordDetection | None: ...

    @abstractmethod
    def close(self) -> None: ...


class PushToTalkWakeWordEngine(WakeWordEngine):
    """Safe local fallback when no wake-word engine/key is configured (never streams idle audio)."""

    @property
    def engine_id(self) -> str:
        return "push_to_talk_only"

    @property
    def sample_rate(self) -> int:
        return 16_000

    @property
    def frame_length(self) -> int:
        return 512

    def process_frame(self, pcm16: bytes) -> WakeWordDetection | None:
        _ = pcm16
        return None

    def close(self) -> None:
        return None


class PorcupineWakeWordEngine(WakeWordEngine):
    """Picovoice Porcupine local wake-word adapter (requires AccessKey + license check)."""

    def __init__(
        self,
        *,
        access_key: str,
        keywords: list[str] | None = None,
        keyword_paths: list[Path] | None = None,
        sensitivities: list[float] | None = None,
        porcupine_factory: Any | None = None,
    ) -> None:
        if not access_key.strip():
            raise IvyRuntimeException(
                ErrorCode.PROVIDER_UNAVAILABLE,
                "Picovoice Porcupine requires PICOVOICE_ACCESS_KEY for local wake-word activation.",
                severity=ErrorSeverity.WARNING,
                http_status=400,
            )

        if porcupine_factory is None:
            try:
                import pvporcupine  # type: ignore[import-not-found]
            except ImportError as exc:
                raise IvyRuntimeException(
                    ErrorCode.PROVIDER_UNAVAILABLE,
                    "pvporcupine package is not installed. "
                    "Install extra `wakeword` or use push-to-talk.",
                    severity=ErrorSeverity.WARNING,
                    http_status=503,
                ) from exc
            porcupine_factory = pvporcupine.create

        kwargs: dict[str, Any] = {"access_key": access_key.strip()}
        if keyword_paths:
            kwargs["keyword_paths"] = [str(p) for p in keyword_paths]
            self._labels = [p.stem for p in keyword_paths]
        else:
            resolved_keywords = keywords or ["jarvis"]
            kwargs["keywords"] = resolved_keywords
            self._labels = resolved_keywords
        if sensitivities:
            kwargs["sensitivities"] = sensitivities

        self._handle = porcupine_factory(**kwargs)

    @property
    def engine_id(self) -> str:
        return "porcupine"

    @property
    def sample_rate(self) -> int:
        return int(self._handle.sample_rate)

    @property
    def frame_length(self) -> int:
        return int(self._handle.frame_length)

    def process_frame(self, pcm16: bytes) -> WakeWordDetection | None:
        expected_bytes = self.frame_length * 2
        if len(pcm16) != expected_bytes:
            raise ValueError(
                f"Porcupine requires exact {self.frame_length}-sample PCM16 frame "
                f"({expected_bytes} bytes), got {len(pcm16)} bytes"
            )
        t0 = time.perf_counter()
        pcm_tuple = struct.unpack(f"<{self.frame_length}h", pcm16)
        keyword_index = int(self._handle.process(pcm_tuple))
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        if keyword_index >= 0:
            label = (
                self._labels[keyword_index]
                if keyword_index < len(self._labels)
                else f"keyword_{keyword_index}"
            )
            return WakeWordDetection(
                keyword=label,
                confidence=1.0,
                latency_ms=round(elapsed_ms, 3),
                engine=self.engine_id,
            )
        return None

    def close(self) -> None:
        if getattr(self, "_handle", None) is not None:
            self._handle.delete()
            self._handle = None


def build_wake_word_engine(
    *,
    enabled: bool,
    keyword_phrase: str,
    sensitivity: float = 0.6,
) -> tuple[WakeWordEngine, str | None]:
    """Create the best available local wake-word engine, or fall back honestly to push-to-talk."""
    if not enabled:
        return PushToTalkWakeWordEngine(), None

    access_key = os.getenv("PICOVOICE_ACCESS_KEY", "").strip()
    custom_ppn = os.getenv("IVY_PORCUPINE_KEYWORD_PATH", "").strip()
    if access_key:
        try:
            keyword_paths = [Path(custom_ppn)] if custom_ppn else None
            # Porcupine built-in keywords omit custom "Hey Ivy" unless a .ppn file is supplied.
            keywords = None if keyword_paths else ["porcupine"]
            engine = PorcupineWakeWordEngine(
                access_key=access_key,
                keywords=keywords,
                keyword_paths=keyword_paths,
                sensitivities=[max(0.1, min(1.0, sensitivity))],
            )
            note = (
                None
                if custom_ppn
                else (
                    f"Custom wake phrase '{keyword_phrase}' requires a trained .ppn file; "
                    "using Porcupine built-in 'porcupine' keyword."
                )
            )
            return engine, note
        except IvyRuntimeException as exc:
            return PushToTalkWakeWordEngine(), exc.message

    return (
        PushToTalkWakeWordEngine(),
        "Local wake-word engine unconfigured (PICOVOICE_ACCESS_KEY missing); "
        "using push-to-talk mode with zero idle cloud streaming.",
    )

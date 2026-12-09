"""Dictation session state."""

from __future__ import annotations

from dataclasses import dataclass

from .audio import AudioClip
from .asr import Transcriber
from .protocol import final
from .text import normalize_persian, post_process


class SessionError(RuntimeError):
    """Raised when a session operation is invalid."""


@dataclass
class SessionConfig:
    session_id: str
    mode: str = "dictation"
    language: str = "fa"
    sample_rate: int = 16000
    max_seconds: float = 120.0
    post_process: bool = True


class DictationSession:
    """Accumulate PCM16 audio and transcribe it on stop (phase 0)."""

    def __init__(self, config: SessionConfig, transcriber: Transcriber) -> None:
        if config.sample_rate <= 0:
            raise ValueError("sample_rate must be positive")
        if config.max_seconds <= 0:
            raise ValueError("max_seconds must be positive")
        self.config = config
        self.transcriber = transcriber
        self._pcm = bytearray()
        self._closed = False

    @property
    def audio_seconds(self) -> float:
        return len(self._pcm) / (2 * self.config.sample_rate)

    @property
    def closed(self) -> bool:
        return self._closed

    def push_audio(self, pcm: bytes) -> None:
        if self._closed:
            raise SessionError("session is closed")
        if not isinstance(pcm, (bytes, bytearray)):
            raise SessionError("audio payload must be bytes")
        if len(pcm) % 2:
            raise SessionError("PCM16 payload must have an even length")

        max_bytes = int(
            self.config.sample_rate * 2 * self.config.max_seconds
        )
        if len(self._pcm) + len(pcm) > max_bytes:
            raise SessionError("session audio limit exceeded")

        self._pcm.extend(pcm)

    def stop(self) -> dict:
        if self._closed:
            raise SessionError("session is closed")
        self._closed = True

        clip = AudioClip(
            pcm=bytes(self._pcm),
            sample_rate=self.config.sample_rate,
            channels=1,
        )
        text = normalize_persian(self.transcriber.transcribe(clip))
        if self.config.post_process and self.config.language.lower().startswith("fa"):
            text = post_process(text)
        return final(
            self.config.session_id,
            segment=0,
            text=text,
            duration_ms=clip.duration_ms,
        )

    def cancel(self) -> None:
        self._closed = True
        self._pcm.clear()

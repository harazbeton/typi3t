"""ASR interfaces."""

from __future__ import annotations

from typing import Protocol

from ..audio import AudioClip


class AsrError(RuntimeError):
    """Base ASR error."""


class AsrUnavailable(AsrError):
    """Raised when a backend cannot run (missing model, dependency, ...)."""


class Transcriber(Protocol):
    """Batch transcriber interface used in phase 0."""

    name: str

    def transcribe(self, clip: AudioClip) -> str:
        """Return the transcript for a complete audio clip."""

    def close(self) -> None:
        """Release model resources."""

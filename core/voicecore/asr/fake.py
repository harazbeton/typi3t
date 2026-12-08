"""Deterministic backend for tests and smoke runs."""

from __future__ import annotations

from ..audio import AudioClip


class FakeTranscriber:
    """Return a fixed transcript regardless of the audio."""

    name = "fake"

    def __init__(self, text: str = "سلام، این یک تست است.") -> None:
        self.text = text

    def transcribe(self, clip: AudioClip) -> str:
        return self.text

    def close(self) -> None:
        return None

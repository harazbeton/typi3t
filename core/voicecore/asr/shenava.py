"""Shenava (sherpa-onnx NeMo CTC) backend."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..audio import AudioClip
from .base import AsrUnavailable, AsrError


class ShenavaTranscriber:
    """Load a Shenava Koochik model directory lazily via sherpa-onnx."""

    name = "shenava"

    def __init__(self, model_dir: str | Path, num_threads: int = 4) -> None:
        self.model_dir = Path(model_dir)
        self.num_threads = max(1, int(num_threads))
        self._recognizer: Any | None = None

        model_path = self.model_dir / "model.onnx"
        tokens_path = self.model_dir / "tokens.txt"
        missing = [str(path) for path in (model_path, tokens_path) if not path.is_file()]
        if missing:
            raise AsrUnavailable("Shenava model files are missing: %s" % ", ".join(missing))
        self.model_path = model_path
        self.tokens_path = tokens_path

    def _get_recognizer(self) -> Any:
        if self._recognizer is not None:
            return self._recognizer

        try:
            import sherpa_onnx
        except ImportError as exc:
            raise AsrUnavailable(
                "sherpa-onnx is not installed; run: pip install -e '.[asr]'"
            ) from exc

        try:
            self._recognizer = sherpa_onnx.OfflineRecognizer.from_nemo_ctc(
                model=str(self.model_path),
                tokens=str(self.tokens_path),
                num_threads=self.num_threads,
                decoding_method="greedy_search",
            )
        except Exception as exc:  # noqa: BLE001 - backend init errors are reported as-is
            raise AsrError("could not load Shenava model: %s" % exc) from exc

        return self._recognizer

    def transcribe(self, clip: AudioClip) -> str:
        try:
            import numpy as np
        except ImportError as exc:
            raise AsrUnavailable(
                "numpy is required for the Shenava backend; run: pip install -e '.[asr]'"
            ) from exc

        recognizer = self._get_recognizer()
        samples = np.frombuffer(clip.pcm, dtype="<i2").astype("float32") / 32768.0
        stream = recognizer.create_stream()
        stream.accept_waveform(clip.sample_rate, samples)
        recognizer.decode_stream(stream)
        return (stream.result.text or "").strip()

    def close(self) -> None:
        self._recognizer = None

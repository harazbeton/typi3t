"""tinyasr backend (optional alternative to Shenava).

tinyasr is a small on-device engine (https://github.com/dkaraush/tinyasr) that
ships a 34 MB Persian + English model. It is used here only for evaluation and
as a user-selectable second backend: the Shenava backend stays the default and
is not touched.

The engine is loaded through ``tinyasr.dll`` with ctypes, so no extra Python
package is needed. Expected layout of the model directory::

    tinyasr.dll
    en-fa.tzf
    silero_vad.onnx

Note that tinyasr (and its models) are GPL-3.0, so the files are not bundled
with the installer by default; ``scripts/get-tinyasr.ps1`` downloads them.
"""

from __future__ import annotations

import ctypes
import json
from pathlib import Path
from typing import Any

from ..audio import AudioClip
from .base import AsrError, AsrUnavailable

DLL_NAME = "tinyasr.dll"
MODEL_NAME = "en-fa.tzf"
VAD_NAME = "silero_vad.onnx"
TARGET_RATE = 16000


def join_words(words: Any) -> str:
    """Join tinyasr word dicts into one string, keeping their punctuation."""
    out = ""
    for word in words or []:
        text = word.get("text", "") if isinstance(word, dict) else str(word)
        if not text:
            continue
        if out and not text.startswith(" ") and not out.endswith(" "):
            out += " "
        out += text
    return out.strip()


def parse_events(raw: Any) -> list[dict]:
    """Decode the JSON array tinyasr returns for push/finish."""
    if isinstance(raw, bytes):
        try:
            raw = raw.decode("utf-8")
        except UnicodeDecodeError:
            return []
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return []
    return [item for item in data if isinstance(item, dict)] if isinstance(data, list) else []


class TranscriptState:
    """Track committed/open/tail words across tinyasr events."""

    def __init__(self) -> None:
        self.committed: list = []
        self.open: list = []
        self.tail: list = []

    def apply(self, events: list[dict]) -> None:
        for event in events:
            kind = event.get("type")
            if kind == "commit":
                self.committed.extend(event.get("words") or [])
                self.open = []
                self.tail = []
            elif kind == "partial":
                self.open = event.get("open") or []
                self.tail = event.get("tail") or []
            elif kind == "replace":
                self.committed = list(event.get("words") or [])
        return None

    @property
    def text(self) -> str:
        return join_words(self.committed + self.open + self.tail)


class TinyAsrTranscriber:
    """Whole-clip transcription through tinyasr (greedy or beam search)."""

    name = "tinyasr"

    def __init__(
        self,
        model_dir: str | Path,
        num_threads: int = 4,
        beam: int = 4,
        languages: str = "fa",
        low_cpu: bool = False,
    ) -> None:
        self.model_dir = Path(model_dir)
        self.num_threads = max(1, int(num_threads))
        self.beam = max(0, int(beam))
        self.languages = languages or ""
        self.low_cpu = bool(low_cpu)
        self._lib: Any | None = None
        self._models: Any | None = None

        missing = [
            str(path)
            for path in (
                self.model_dir / DLL_NAME,
                self.model_dir / MODEL_NAME,
                self.model_dir / VAD_NAME,
            )
            if not path.is_file()
        ]
        if missing:
            raise AsrUnavailable(
                "tinyasr files are missing: %s\n"
                "Run scripts/get-tinyasr.ps1 to download them." % ", ".join(missing)
            )

    # -- engine --------------------------------------------------------
    def _get_models(self) -> Any:
        if self._models is not None:
            return self._models

        try:
            lib = ctypes.CDLL(str(self.model_dir / DLL_NAME))
        except OSError as exc:
            raise AsrError("cannot load tinyasr.dll: %s" % exc) from exc

        lib.tinyasr_load.argtypes = [
            ctypes.c_char_p,
            ctypes.c_size_t,
            ctypes.c_char_p,
            ctypes.c_size_t,
            ctypes.c_char_p,
            ctypes.c_size_t,
        ]
        lib.tinyasr_load.restype = ctypes.c_void_p
        lib.tinyasr_free.argtypes = [ctypes.c_void_p]
        lib.tinyasr_set_threads.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        lib.tinyasr_session_new.argtypes = [
            ctypes.c_void_p,
            ctypes.c_char_p,
            ctypes.c_char_p,
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.c_int,
        ]
        lib.tinyasr_session_new.restype = ctypes.c_void_p
        lib.tinyasr_session_push.argtypes = [
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_size_t,
        ]
        lib.tinyasr_session_push.restype = ctypes.c_char_p
        lib.tinyasr_session_finish.argtypes = [ctypes.c_void_p]
        lib.tinyasr_session_finish.restype = ctypes.c_char_p
        lib.tinyasr_session_free.argtypes = [ctypes.c_void_p]

        model_bytes = (self.model_dir / MODEL_NAME).read_bytes()
        vad_bytes = (self.model_dir / VAD_NAME).read_bytes()
        error = ctypes.create_string_buffer(512)
        models = lib.tinyasr_load(
            model_bytes,
            len(model_bytes),
            vad_bytes,
            len(vad_bytes),
            error,
            len(error),
        )
        if not models:
            raise AsrError(
                "tinyasr_load failed: %s" % error.value.decode("utf-8", "replace")
            )
        lib.tinyasr_set_threads(models, self.num_threads)

        self._lib = lib
        self._models = models
        return models

    # -- transcription -------------------------------------------------
    def transcribe(self, clip: AudioClip) -> str:
        try:
            import numpy as np
        except ImportError as exc:  # pragma: no cover - dependency is declared
            raise AsrUnavailable(
                "numpy is required for the tinyasr backend; run: pip install -e '.[asr]'"
            ) from exc

        if clip.sample_rate != TARGET_RATE:
            raise AsrError(
                "tinyasr expects %d Hz audio, got %d" % (TARGET_RATE, clip.sample_rate)
            )
        samples = np.frombuffer(clip.pcm, dtype="<i2").astype(np.float32) / 32768.0
        if samples.size == 0:
            return ""

        models = self._get_models()
        lib = self._lib
        state = TranscriptState()
        session = lib.tinyasr_session_new(
            models,
            self.languages.encode("utf-8") or None,
            None,
            None,
            self.beam,
            1 if self.low_cpu else 0,
        )
        if not session:
            raise AsrError("tinyasr_session_new failed")
        try:
            audio = np.ascontiguousarray(samples, dtype=np.float32)
            state.apply(parse_events(lib.tinyasr_session_push(session, audio.ctypes.data, audio.size)))
            state.apply(parse_events(lib.tinyasr_session_finish(session)))
        finally:
            lib.tinyasr_session_free(session)

        return state.text

    def close(self) -> None:
        if self._lib is not None and self._models:
            self._lib.tinyasr_free(self._models)
        self._models = None

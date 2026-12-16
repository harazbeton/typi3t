"""Studio: uploaded audio/video, timed transcription, translation and dubbing.

The web shell writes uploads to ``%APPDATA%\\typi3t\\studio`` and runs the core
CLI (``typi3t-core transcribe --timestamps``) in a worker thread. Translation
of timed segments and TTS dubbing run in the same store, one worker per job at
a time, and every stage updates ``status``/``stage``/``progress`` so the page
can show live feedback. Jobs are kept in ``history.json`` so the Studio list
survives a restart; the oldest jobs (source media, ASR wav, TTS clips and dub
outputs) are pruned once the list grows past ``MAX_JOBS``.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import threading
import time
import uuid
import wave
from dataclasses import dataclass, field
from pathlib import Path

from .. import launcher
from ..config import ClientConfig, config_dir, load_config
from ..settings import guessed_model_dir, guessed_tinyasr_dir
from . import subtitles, textguard

AUDIO_EXTENSIONS = (
    ".wav",
    ".mp3",
    ".m4a",
    ".ogg",
    ".flac",
    ".aac",
    ".wma",
    ".opus",
)
VIDEO_EXTENSIONS = (
    ".mp4",
    ".mkv",
    ".mov",
    ".avi",
    ".m4v",
    ".ts",
    ".webm",
    ".flv",
    ".wmv",
)
SUBTITLE_EXTENSIONS = (".srt", ".vtt")
UPLOAD_EXTENSIONS = AUDIO_EXTENSIONS + VIDEO_EXTENSIONS + SUBTITLE_EXTENSIONS
TTS_ENGINES = ("sapi", "piper", "ava")
DUB_LANGUAGES = ("fa", "en")
# Characters per second used to derive a per-segment translation budget.
CPS_BY_LANG = {"fa": 14.0, "en": 16.0}
DEFAULT_CPS = 15.0
MAX_JOBS = 25
MAX_SEGMENTS = 10000
MAX_UPLOAD_BYTES = 2 * 1024 * 1024 * 1024
TRANSCRIBE_TIMEOUT = 3 * 60 * 60  # a long lecture on a slow CPU
# Keep the frozen core console from flashing a window over the shell.
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class StudioError(RuntimeError):
    """Raised when an upload, transcription, translation or export fails."""


@dataclass
class StudioJob:
    id: str
    name: str
    file: str
    created: float
    status: str = "uploaded"  # uploaded | running | done | error | cancelled
    duration: float = 0.0
    segments: list[dict] = field(default_factory=list)
    text: str = ""
    error: str = ""
    diarize: bool = False
    speakers: int = -1
    process: subprocess.Popen | None = None
    cancelled: bool = False
    kind: str = "audio"  # audio | video
    source: str = ""  # original upload (kept for video files)
    stage: str = ""  # convert | transcribe | translate | tts | mix | export
    progress: int = 0
    message: str = ""
    target: str = ""
    translation: str = ""
    glossary: str = ""
    dub: dict = field(default_factory=dict)
    options: dict = field(default_factory=dict)

    @property
    def path(self) -> Path:
        return Path(self.file)


def safe_name(raw: str) -> str:
    """Keep the display name short and free of path/control characters."""
    name = Path(str(raw or "")).name.strip()
    name = "".join(ch for ch in name if ch.isprintable() and ch not in '<>:"/\\|?*')
    if not name:
        name = "audio.wav"
    if not Path(name).suffix:
        name += ".wav"
    return name[:120]


def needs_ffmpeg(raw_name: str) -> bool:
    """True when the suffix cannot be read as WAV without ffmpeg."""
    return Path(str(raw_name or "")).suffix.lower() != ".wav"


def job_id() -> str:
    return uuid.uuid4().hex[:12]


def probe_duration(path: Path) -> float:
    """Duration in seconds for a usable WAV, otherwise ``StudioError``."""
    try:
        with wave.open(str(path), "rb") as wav:
            frames = wav.getnframes()
            rate = wav.getframerate()
            if rate <= 0:
                raise StudioError("invalid WAV sample rate")
            return frames / float(rate)
    except (wave.Error, EOFError) as exc:
        raise StudioError("cannot read WAV file: %s" % exc) from exc


def convert_to_wav(source: Path, target: Path) -> None:
    """Convert any ffmpeg-readable audio/video file to 16 kHz mono PCM WAV."""
    from . import tools

    ffmpeg = tools.ffmpeg_path()
    if not ffmpeg:
        raise StudioError(
            "برای ویدئو یا فرمت‌های فشرده (MP3/M4A/FLAC/…) اول ffmpeg را نصب کن؛ "
            "دکمهٔ «نصب ffmpeg» در همین صفحه است."
        )
    result = subprocess.run(
        [
            str(ffmpeg),
            "-y",
            "-i",
            str(source),
            "-vn",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-c:a",
            "pcm_s16le",
            str(target),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=1800,
        creationflags=NO_WINDOW,
    )
    if result.returncode != 0 or not target.is_file() or target.stat().st_size <= 0:
        tail = (result.stderr or "").strip().splitlines()[-3:]
        raise StudioError("ffmpeg: " + " | ".join(tail or ["conversion failed"]))


# -- export formats --------------------------------------------------------


def _srt_time(seconds: float) -> str:
    total = max(0, int(round(float(seconds) * 1000)))
    hours, rest = divmod(total, 3_600_000)
    minutes, rest = divmod(rest, 60_000)
    secs, millis = divmod(rest, 1000)
    return "%02d:%02d:%02d,%03d" % (hours, minutes, secs, millis)


def _vtt_time(seconds: float) -> str:
    return _srt_time(seconds).replace(",", ".")


def _speaker_label(segment: dict) -> str:
    speaker = segment.get("speaker")
    if not speaker:
        return ""
    return "گوینده %s: " % speaker


def _segment_text(segment: dict, field_name: str = "text") -> str:
    return str(segment.get(field_name) or "").strip()


def build_txt(segments: list[dict], field_name: str = "text") -> str:
    lines = [_segment_text(segment, field_name) for segment in segments]
    lines = [line for line in lines if line]
    return "\n".join(lines).strip() + ("\n" if lines else "")


def build_srt(segments: list[dict], field_name: str = "text") -> str:
    return subtitles.build_srt(segments, field_name)


def build_vtt(segments: list[dict], field_name: str = "text") -> str:
    return subtitles.build_vtt(segments, field_name)


def build_json(name: str, segments: list[dict], duration: float = 0.0) -> str:
    payload = {
        "name": name,
        "duration": round(float(duration or 0.0), 2),
        "segments": [
            {
                "start": round(float(segment.get("start", 0.0)), 2),
                "end": round(float(segment.get("end", 0.0)), 2),
                "speaker": segment.get("speaker") or None,
                "text": str(segment.get("text") or "").strip(),
                "translation": str(segment.get("translation") or "").strip(),
            }
            for segment in segments
        ],
    }
    return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"


def export_content(
    fmt: str,
    name: str,
    segments: list[dict],
    duration: float = 0.0,
    field_name: str = "text",
):
    fmt = (fmt or "txt").lower()
    if fmt == "txt":
        return build_txt(segments, field_name)
    if fmt == "srt":
        return build_srt(segments, field_name)
    if fmt == "vtt":
        return build_vtt(segments, field_name)
    if fmt == "json":
        return build_json(name, segments, duration)
    if fmt == "md":
        from .documents import build_markdown

        return build_markdown(name, segments, field_name, duration)
    if fmt == "docx":
        from .documents import build_docx

        return build_docx(name, segments, field_name, duration)
    if fmt in ("srt_bilingual", "bilingual"):
        return subtitles.build_bilingual_srt(segments)
    raise StudioError("unsupported export format: %s" % fmt)


# -- store ----------------------------------------------------------------


class StudioStore:
    """Owns the job list, the uploaded media and the history file."""

    def __init__(
        self,
        config_file: str | Path | None = None,
        root: str | Path | None = None,
    ) -> None:
        self.config_file = (
            Path(config_file) if config_file is not None else None
        )
        base = self.config_file.parent if self.config_file is not None else config_dir()
        self.root = Path(root) if root is not None else base / "studio"
        self.audio_dir = self.root / "audio"
        self.media_dir = self.root / "media"
        self.dub_dir = self.root / "dub"
        self.tts_dir = self.root / "tts"
        self.exports_dir = self.root / "exports"
        self.history_file = self.root / "history.json"
        self._lock = threading.RLock()
        self._jobs: dict[str, StudioJob] = {}
        self._load()

    # -- persistence -----------------------------------------------------

    def _load(self) -> None:
        try:
            data = json.loads(self.history_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(data, list):
            return
        for entry in data:
            try:
                job = StudioJob(
                    id=str(entry["id"]),
                    name=str(entry["name"]),
                    file=str(entry["file"]),
                    created=float(entry["created"]),
                    status=str(entry.get("status") or "uploaded"),
                    duration=float(entry.get("duration") or 0.0),
                    segments=list(entry.get("segments") or []),
                    text=str(entry.get("text") or ""),
                    diarize=bool(entry.get("diarize")),
                    speakers=int(entry.get("speakers") or -1),
                    kind=str(entry.get("kind") or "audio"),
                    source=str(entry.get("source") or ""),
                    stage=str(entry.get("stage") or ""),
                    progress=int(entry.get("progress") or 0),
                    message=str(entry.get("message") or ""),
                    target=str(entry.get("target") or ""),
                    translation=str(entry.get("translation") or ""),
                    glossary=str(entry.get("glossary") or ""),
                    dub=dict(entry.get("dub") or {}),
                    options=dict(entry.get("options") or {}),
                )
            except (KeyError, TypeError, ValueError):
                continue
            for segment in job.segments:
                if isinstance(segment, dict):
                    segment.setdefault("translation", "")
            if job.status == "running":
                job.status = "error"
                job.stage = ""
                job.error = "the app closed while working"
            self._jobs[job.id] = job

    def _save(self) -> None:
        entries = []
        for job in sorted(self._jobs.values(), key=lambda item: item.created, reverse=True):
            if not job.path.is_file():
                continue
            entries.append(
                {
                    "id": job.id,
                    "name": job.name,
                    "file": job.file,
                    "created": job.created,
                    "status": job.status,
                    "duration": job.duration,
                    "segments": job.segments,
                    "text": job.text,
                    "diarize": job.diarize,
                    "speakers": job.speakers,
                    "kind": job.kind,
                    "source": job.source,
                    "stage": job.stage,
                    "progress": job.progress,
                    "message": job.message,
                    "target": job.target,
                    "translation": job.translation,
                    "glossary": job.glossary,
                    "dub": job.dub,
                    "options": job.options,
                }
            )
        try:
            self.root.mkdir(parents=True, exist_ok=True)
            tmp = self.history_file.with_suffix(".tmp")
            tmp.write_text(
                json.dumps(entries, ensure_ascii=False), encoding="utf-8"
            )
            tmp.replace(self.history_file)
        except OSError:
            pass

    # -- jobs ------------------------------------------------------------

    def new_job(self, raw_name: str) -> StudioJob:
        name = safe_name(raw_name)
        suffix = Path(name).suffix.lower()
        if suffix not in UPLOAD_EXTENSIONS:
            raise StudioError(
                "این پسوند پشتیبانی نمی‌شود؛ صوت (WAV/MP3/M4A/FLAC/OGG)، "
                "ویدئو (MP4/MKV/MOV/WEBM/AVI) یا زیرنویس (SRT/VTT) بده."
            )
        if suffix in SUBTITLE_EXTENSIONS:
            kind = "subtitle"
        elif suffix in VIDEO_EXTENSIONS:
            kind = "video"
        else:
            kind = "audio"
        identifier = job_id()
        directory = self.media_dir if kind == "video" else self.audio_dir
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / (identifier + suffix)
        job = StudioJob(
            id=identifier,
            name=name,
            file=str(path),
            source=str(path),
            created=time.time(),
            status="uploading",
            kind=kind,
        )
        with self._lock:
            self._jobs[identifier] = job
        return job

    def finish_upload(self, job: StudioJob) -> StudioJob:
        path = job.path
        if not path.is_file() or path.stat().st_size <= 0:
            self.discard(job)
            raise StudioError("فایل خالی یا ناقص است.")
        suffix = path.suffix.lower()
        if suffix in SUBTITLE_EXTENSIONS:
            return self._finish_subtitle_upload(job)
        converted: Path | None = None
        try:
            if suffix == ".wav":
                duration = probe_duration(path)
            else:
                converted = self.audio_dir / (job.id + ".wav")
                self.audio_dir.mkdir(parents=True, exist_ok=True)
                try:
                    convert_to_wav(path, converted)
                except StudioError:
                    converted.unlink(missing_ok=True)
                    raise
                duration = probe_duration(converted)
        except StudioError:
            if converted is not None:
                converted.unlink(missing_ok=True)
            self._cleanup_files(job)
            with self._lock:
                self._jobs.pop(job.id, None)
            raise
        with self._lock:
            if suffix == ".wav":
                job.file = str(path)
                job.source = str(path)
            elif job.kind == "video":
                # Keep the video for ducking and the muxed MP4 output.
                job.source = str(path)
                job.file = str(converted)
            else:
                # Compressed audio: the 16 kHz WAV is all Studio needs.
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    pass
                job.source = str(converted)
                job.file = str(converted)
            job.duration = round(duration, 2)
            job.status = "uploaded"
            job.stage = ""
            job.progress = 100
            job.message = ""
        self._prune()
        self._save()
        return job

    def _finish_subtitle_upload(self, job: StudioJob) -> StudioJob:
        path = job.path
        try:
            raw = path.read_text(encoding="utf-8-sig", errors="replace")
        except OSError as exc:
            self.discard(job)
            raise StudioError("خواندن فایل زیرنویس ناموفق بود: %s" % exc) from exc
        segments = subtitles.parse_subtitles(raw, path.suffix)
        cleaned_segments: list[dict] = []
        for item in segments:
            text = textguard.guard_text(item.get("text") or "")
            if not text:
                continue
            cleaned = dict(item)
            cleaned["text"] = text
            cleaned_segments.append(cleaned)
        segments = cleaned_segments[:MAX_SEGMENTS]
        if not segments:
            self.discard(job)
            raise StudioError("زیرنویس قابل خواندن نبود یا متنی نداشت.")
        for segment in segments:
            segment.setdefault("translation", "")
        duration = max((float(item.get("end") or 0.0) for item in segments), default=0.0)
        with self._lock:
            job.segments = segments
            job.text = "\n".join(item["text"] for item in segments)
            job.duration = round(duration, 2)
            job.kind = "subtitle"
            job.file = str(path)
            job.source = str(path)
            job.status = "done"
            job.stage = ""
            job.progress = 100
            job.message = ""
        self._prune()
        self._save()
        return job

    def discard(self, job: StudioJob) -> None:
        self._cleanup_files(job)
        with self._lock:
            self._jobs.pop(job.id, None)

    def _cleanup_files(self, job: StudioJob) -> None:
        paths = {str(job.file), str(job.source)}
        for key in ("wav", "mp3", "video"):
            value = (job.dub or {}).get(key)
            if value:
                paths.add(str(value))
        for value in paths:
            if not value:
                continue
            try:
                Path(value).unlink(missing_ok=True)
            except OSError:
                pass
        try:
            shutil.rmtree(self.tts_dir / job.id, ignore_errors=True)
        except OSError:
            pass

    def get(self, identifier: str) -> StudioJob | None:
        with self._lock:
            return self._jobs.get(identifier)

    def delete(self, identifier: str) -> bool:
        with self._lock:
            job = self._jobs.pop(identifier, None)
        if job is None:
            return False
        if job.process is not None:
            job.cancelled = True
            try:
                job.process.terminate()
            except OSError:
                pass
        self._cleanup_files(job)
        self._save()
        return True

    def summaries(self) -> list[dict]:
        with self._lock:
            jobs = sorted(
                self._jobs.values(), key=lambda item: item.created, reverse=True
            )
            return [self._summary(job) for job in jobs]

    def _summary(self, job: StudioJob) -> dict:
        dub = job.dub or {}
        return {
            "id": job.id,
            "name": job.name,
            "created": job.created,
            "status": job.status,
            "stage": job.stage,
            "progress": job.progress,
            "duration": job.duration,
            "has_audio": job.path.is_file(),
            "segments": len(job.segments),
            "kind": job.kind,
            "target": job.target,
            "has_translation": any(
                str(segment.get("translation") or "").strip()
                for segment in job.segments
            ),
            "has_dub": bool(dub.get("wav")),
            "has_video": bool(dub.get("video")),
        }

    def payload(self, job: StudioJob) -> dict:
        with self._lock:
            dub = job.dub or {}
            return {
                "id": job.id,
                "name": job.name,
                "created": job.created,
                "status": job.status,
                "stage": job.stage,
                "progress": job.progress,
                "message": job.message,
                "duration": job.duration,
                "segments": [dict(segment) for segment in job.segments],
                "text": job.text,
                "translation": job.translation,
                "glossary": job.glossary,
                "target": job.target,
                "error": job.error,
                "diarize": job.diarize,
                "speakers": job.speakers,
                "kind": job.kind,
                "options": dict(job.options or {}),
                "has_audio": job.kind != "subtitle" and job.path.is_file(),
                "has_source": bool(job.source) and Path(job.source).is_file(),
                "dub": {
                    "ready": bool(dub.get("wav")),
                    "wav": bool(dub.get("wav")) and Path(str(dub.get("wav"))).is_file(),
                    "mp3": bool(dub.get("mp3")) and Path(str(dub.get("mp3"))).is_file(),
                    "video": bool(dub.get("video")) and Path(str(dub.get("video"))).is_file(),
                    "engine": dub.get("engine") or "",
                    "mode": dub.get("mode") or "",
                    "duck": dub.get("duck") or 0.0,
                    "fit": bool(dub.get("fit", True)),
                    "sidechain": bool(dub.get("sidechain", True)),
                    "loudnorm": bool(dub.get("loudnorm", True)),
                    "timing": dict(dub.get("timing") or {}),
                    "voice": dub.get("voice") or "",
                    "voices": dict(dub.get("voices") or {}),
                    "duration": dub.get("duration") or 0.0,
                    "segments": list(dub.get("segments") or []),
                },
            }

    def export_all(
        self,
        job: StudioJob,
        segments=None,
        folder: str | Path | None = None,
    ) -> dict:
        """Write every available output into one folder.

        Files: ``<name>.txt/.srt/.vtt/.json`` for the source transcript,
        ``<name>.translated.*`` when a translation exists and
        ``<name>.dub.wav/.dub.mp3/.dubbed.mp4`` for the dubbing artifacts.
        """
        self._apply_segment_edits(job, segments)
        if job.segments:
            rows = [dict(segment) for segment in job.segments]
        elif isinstance(segments, list):
            rows = [
                dict(segment)
                for segment in segments
                if isinstance(segment, dict)
                and str(segment.get("text") or "").strip()
            ]
        else:
            rows = []
        if not rows:
            raise StudioError("متنی برای خروجی وجود ندارد.")
        base = Path(folder) if folder else self.exports_dir / job.id
        try:
            base.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise StudioError("ساخت پوشهٔ خروجی ناموفق بود: %s" % exc) from exc
        stem = Path(safe_name(job.name)).stem or "studio"
        written: list[str] = []

        def save_text(name: str, content: str) -> None:
            if not content.strip():
                return
            target = base / name
            try:
                target.write_text(content, encoding="utf-8")
            except OSError as exc:
                raise StudioError("ذخیرهٔ %s ناموفق بود: %s" % (name, exc)) from exc
            written.append(str(target))

        save_text(stem + ".txt", build_txt(rows))
        save_text(stem + ".md", export_content("md", job.name, rows, job.duration))
        save_text(stem + ".srt", build_srt(rows))
        save_text(stem + ".vtt", build_vtt(rows))
        save_text(stem + ".json", build_json(job.name, rows, job.duration))
        try:
            docx_bytes = export_content("docx", job.name, rows, job.duration)
        except StudioError:
            docx_bytes = b""
        if docx_bytes:
            target = base / (stem + ".docx")
            try:
                target.write_bytes(docx_bytes)
            except OSError as exc:
                raise StudioError("ذخیرهٔ %s ناموفق بود: %s" % (target.name, exc)) from exc
            written.append(str(target))
        has_translation = any(
            str(segment.get("translation") or "").strip() for segment in rows
        )
        if has_translation:
            save_text(stem + ".translated.txt", build_txt(rows, "translation"))
            save_text(
                stem + ".translated.md",
                export_content("md", job.name, rows, job.duration, "translation"),
            )
            save_text(stem + ".translated.srt", build_srt(rows, "translation"))
            save_text(stem + ".translated.vtt", build_vtt(rows, "translation"))
            try:
                translated_docx = export_content(
                    "docx", job.name, rows, job.duration, "translation"
                )
            except StudioError:
                translated_docx = b""
            if translated_docx:
                target = base / (stem + ".translated.docx")
                try:
                    target.write_bytes(translated_docx)
                except OSError as exc:
                    raise StudioError(
                        "ذخیرهٔ %s ناموفق بود: %s" % (target.name, exc)
                    ) from exc
                written.append(str(target))
            bilingual = subtitles.build_bilingual_srt(rows)
            save_text(stem + ".bilingual.srt", bilingual)
        dub = job.dub or {}
        for key, suffix in (("wav", ".dub.wav"), ("mp3", ".dub.mp3"), ("video", ".dubbed.mp4")):
            value = dub.get(key)
            if not value:
                continue
            source = Path(str(value))
            if not source.is_file():
                continue
            target = base / (stem + suffix)
            try:
                shutil.copy2(source, target)
            except OSError as exc:
                raise StudioError("کپی خروجی %s ناموفق بود: %s" % (suffix, exc)) from exc
            written.append(str(target))
        return {"ok": True, "path": str(base), "files": written}

    def artifact_path(self, job: StudioJob, kind: str) -> Path | None:
        mapping = {"dub_wav": "wav", "dub_mp3": "mp3", "dub_video": "video"}
        key = mapping.get(str(kind or ""))
        if not key:
            return None
        value = (job.dub or {}).get(key)
        if not value:
            return None
        path = Path(str(value))
        return path if path.is_file() else None

    def _prune(self) -> None:
        with self._lock:
            jobs = sorted(
                self._jobs.values(), key=lambda item: item.created, reverse=True
            )
            for job in jobs[MAX_JOBS:]:
                self._cleanup_files(job)
                self._jobs.pop(job.id, None)

    # -- shared helpers --------------------------------------------------

    def _mark(self, job: StudioJob, stage: str, progress: int, message: str = "", save: bool = True) -> None:
        with self._lock:
            job.stage = stage
            job.progress = max(0, min(100, int(progress)))
            job.message = message
        if save:
            self._save()

    def _apply_segment_edits(self, job: StudioJob, segments) -> None:
        """Copy edited text/translation from the page onto the stored rows."""
        if not isinstance(segments, list) or not segments:
            return
        stored = job.segments
        if len(segments) == len(stored):
            pairs = list(zip(stored, segments))
        else:
            pairs = []
            for entry in segments:
                if not isinstance(entry, dict):
                    continue
                try:
                    start = float(entry.get("start") or 0.0)
                except (TypeError, ValueError):
                    continue
                for origin in stored:
                    if abs(float(origin.get("start") or 0.0) - start) <= 0.08:
                        pairs.append((origin, entry))
                        break
        for origin, entry in pairs:
            if not isinstance(entry, dict):
                continue
            text = str(entry.get("text") or "").strip()
            if text:
                origin["text"] = text
            if "translation" in entry:
                origin["translation"] = str(entry.get("translation") or "").strip()

    # -- transcription ---------------------------------------------------

    def start_transcription(
        self,
        identifier: str,
        *,
        diarize: bool = False,
        speakers: int = -1,
    ) -> StudioJob:
        job = self.get(identifier)
        if job is None:
            raise StudioError("job not found")
        if job.kind == "subtitle":
            raise StudioError(
                "این فایل زیرنویس است و رونویسی صوتی لازم ندارد؛ "
                "می‌توانی مستقیم ترجمه یا خروجی بگیری."
            )
        with self._lock:
            if job.status == "running":
                raise StudioError("این فایل همین حالا در حال پردازش است.")
            self._clear_outputs(job)
            job.status = "running"
            job.error = ""
            job.stage = "transcribe"
            job.progress = 5
            job.message = "در حال رونویسی…"
            job.segments = []
            job.text = ""
            job.translation = ""
            job.target = ""
            job.options = {}
            job.cancelled = False
            job.diarize = bool(diarize)
            job.speakers = int(speakers) if diarize else -1
        self._save()
        thread = threading.Thread(
            target=self._run,
            args=(job,),
            name="typi3t-studio-%s" % job.id,
            daemon=True,
        )
        thread.start()
        return job

    def _clear_outputs(self, job: StudioJob) -> None:
        for value in (job.dub or {}).values():
            if isinstance(value, str) and value:
                try:
                    Path(value).unlink(missing_ok=True)
                except OSError:
                    pass
        job.dub = {}
        try:
            shutil.rmtree(self.tts_dir / job.id, ignore_errors=True)
        except OSError:
            pass

    def cancel(self, identifier: str) -> bool:
        job = self.get(identifier)
        if job is None or job.status != "running":
            return False
        job.cancelled = True
        process = job.process
        if process is not None:
            try:
                process.terminate()
            except OSError:
                pass
        return True

    def _config(self) -> ClientConfig:
        if self.config_file is None:
            return ClientConfig()
        return load_config(self.config_file)

    def _command(self, job: StudioJob) -> list[str]:
        config = self._config()
        model_dir = guessed_model_dir(config)
        tinyasr_dir = guessed_tinyasr_dir(config)
        if job.diarize:
            extra = [str(job.path), "--json", "--diarize"]
            if job.speakers and job.speakers > 0:
                extra.extend(["--speakers", str(job.speakers)])
            directory = _diarization_dir()
            if directory is not None:
                extra.extend(["--diarization-dir", str(directory)])
        else:
            extra = [
                str(job.path),
                "--json",
                "--timestamps",
                "--silence",
                "0.45",
                "--max-segment",
                "10",
            ]
        return launcher.core_subcommand(
            "transcribe",
            extra,
            backend=config.backend,
            model_dir=model_dir,
            core_exe=None,
            tinyasr_dir=tinyasr_dir,
            beam=config.tinyasr_beam,
            langs=config.tinyasr_langs,
        )

    def _run(self, job: StudioJob) -> None:
        try:
            command = self._command(job)
            process = subprocess.Popen(
                command,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=NO_WINDOW,
            )
            with self._lock:
                job.process = process
            try:
                stdout, stderr = process.communicate(timeout=TRANSCRIBE_TIMEOUT)
            finally:
                with self._lock:
                    job.process = None
            if job.cancelled:
                self._set_error(job, "لغو شد.", status="cancelled")
                return
            if process.returncode != 0:
                detail = " | ".join(
                    (stderr or "").strip().splitlines()[-3:] or ["core failed"]
                )
                self._set_error(job, detail)
                return
            segments = self._parse(stdout)
            if not segments:
                self._set_error(job, "متنی تشخیص داده نشد (سکوت یا نویز زیاد).")
                return
            for segment in segments:
                segment.setdefault("translation", "")
            text = "\n".join(str(item.get("text") or "") for item in segments)
            with self._lock:
                job.segments = segments
                job.text = text
                job.translation = ""
                job.status = "done"
                job.stage = ""
                job.progress = 100
                job.message = ""
                job.error = ""
            self._save()
        except FileNotFoundError as exc:
            self._set_error(job, "هستهٔ محلی پیدا نشد: %s" % exc)
        except subprocess.TimeoutExpired:
            self._set_error(job, "رونویسی بیش از حد طول کشید.")
        except StudioError as exc:
            self._set_error(job, str(exc))
        except Exception as exc:  # noqa: BLE001 - a job must not kill the shell
            self._set_error(job, str(exc))
        finally:
            with self._lock:
                job.process = None

    # -- translation -----------------------------------------------------

    def start_translation(
        self,
        identifier: str,
        target: str,
        *,
        segments=None,
        settings=None,
        store=None,
        force: bool = False,
        glossary: str | None = None,
    ) -> StudioJob:
        from .translate import LANGUAGE_NAMES, parse_glossary

        job = self.get(identifier)
        if job is None:
            raise StudioError("job not found")
        if job.status == "running":
            raise StudioError("این فایل همین حالا در حال پردازش است.")
        if not job.segments:
            raise StudioError("اول فایل را رونویسی کن.")
        code = str(target or "").strip().lower()
        if code == "auto" or code not in LANGUAGE_NAMES:
            raise StudioError("زبان مقصد نامعتبر است.")
        if settings is None:
            raise StudioError("تنظیمات provider ترجمه در دسترس نیست.")
        self._apply_segment_edits(job, segments)
        if force:
            for segment in job.segments:
                segment["translation"] = ""
        if glossary is not None:
            pairs = parse_glossary(str(glossary))
            job.glossary = "\n".join("%s = %s" % pair for pair in pairs)[:4000]
        # A new translation makes any previous dub stale.
        self._clear_outputs(job)
        with self._lock:
            job.target = code
            job.status = "running"
            job.stage = "translate"
            job.progress = 0
            job.message = "آماده‌سازی ترجمه…"
            job.error = ""
            job.cancelled = False
            job.text = "\n".join(
                str(item.get("text") or "") for item in job.segments
            )
        self._save()
        thread = threading.Thread(
            target=self._run_translation,
            args=(job, settings, store, force),
            name="typi3t-studio-tr-%s" % job.id,
            daemon=True,
        )
        thread.start()
        return job

    def _translation_done(self, job: StudioJob, status: str) -> None:
        with self._lock:
            job.status = status
            job.stage = ""
            job.progress = 100 if status == "done" else job.progress
            job.message = ""
            job.translation = "\n".join(
                str(item.get("translation") or "").strip()
                for item in job.segments
                if str(item.get("translation") or "").strip()
            )
        self._save()

    @staticmethod
    def _translation_context(job: StudioJob, group: list[int]) -> str:
        """Short surrounding context (title and neighbouring lines) per batch."""
        if not job.segments or not group:
            return ""
        first, last = min(group), max(group)
        parts = ["Media: %s." % job.name]
        before = [
            str(job.segments[position].get("text") or "").strip()
            for position in range(max(0, first - 2), first)
        ]
        before = [line for line in before if line]
        if before:
            parts.append("Previous lines: " + " | ".join(before))
        after = [
            str(job.segments[position].get("text") or "").strip()
            for position in range(
                last + 1, min(len(job.segments), last + 3)
            )
        ]
        after = [line for line in after if line]
        if after:
            parts.append("Upcoming lines: " + " | ".join(after))
        return " ".join(parts)

    def _run_translation(self, job: StudioJob, settings, store, force: bool) -> None:
        from dataclasses import replace

        from .translate import TranslateError, translate_lines

        candidate = replace(settings, target=job.target)
        pending = [
            index
            for index, segment in enumerate(job.segments)
            if force or not str(segment.get("translation") or "").strip()
        ]
        if not pending:
            self._translation_done(job, "done")
            return
        total = len(pending)
        group_size = 20
        done = 0
        cps = CPS_BY_LANG.get(job.target, DEFAULT_CPS)
        try:
            for start in range(0, total, group_size):
                if job.cancelled:
                    self._translation_done(job, "cancelled")
                    self._set_error(job, "لغو شد.", status="cancelled", clear=False)
                    return
                group = pending[start : start + group_size]
                lines = [
                    str(job.segments[index].get("text") or "") for index in group
                ]
                budgets: list[int] = []
                for index in group:
                    segment = job.segments[index]
                    duration = float(segment.get("end") or 0.0) - float(
                        segment.get("start") or 0.0
                    )
                    budgets.append(
                        max(18, min(500, int(duration * cps)))
                        if duration > 0.05
                        else 0
                    )
                self._mark(
                    job,
                    "translate",
                    5 + int(done * 90 / total),
                    "ترجمه %d از %d" % (done + 1, total),
                )
                translated = translate_lines(
                    lines,
                    candidate,
                    store,
                    budgets=budgets,
                    glossary=job.glossary or None,
                    context=self._translation_context(job, group),
                )
                with self._lock:
                    for index, text in zip(group, translated):
                        job.segments[index]["translation"] = text
                done += len(group)
                self._mark(
                    job,
                    "translate",
                    5 + int(done * 90 / total),
                    "ترجمه %d از %d" % (done, total),
                )
            if job.cancelled:
                self._set_error(job, "لغو شد.", status="cancelled", clear=False)
                return
            self._translation_done(job, "done")
        except TranslateError as exc:
            self._translation_done(job, "error")
            self._set_error(job, str(exc), clear=False)
        except Exception as exc:  # noqa: BLE001 - a job must not kill the shell
            self._translation_done(job, "error")
            self._set_error(job, str(exc), clear=False)

    # -- dubbing ---------------------------------------------------------

    def start_dubbing(
        self,
        identifier: str,
        options: dict | None = None,
        segments=None,
    ) -> StudioJob:
        job = self.get(identifier)
        if job is None:
            raise StudioError("job not found")
        if job.status == "running":
            raise StudioError("این فایل همین حالا در حال پردازش است.")
        if not job.segments:
            raise StudioError("اول فایل را رونویسی کن.")
        raw = dict(options or {})
        engine = str(raw.get("engine") or "ava").lower()
        if engine not in TTS_ENGINES:
            raise StudioError("موتور TTS ناشناخته است: %s" % engine)
        mode = str(raw.get("mode") or "replace").lower()
        if mode not in ("replace", "duck"):
            raise StudioError("حالت میکس نامعتبر است.")
        try:
            duck = float(raw.get("duck", 0.15))
        except (TypeError, ValueError):
            duck = 0.15
        duck = max(0.0, min(0.6, duck))
        fit = bool(raw.get("fit", True))
        sidechain = bool(raw.get("sidechain", True))
        loudnorm = bool(raw.get("loudnorm", True))
        voice = str(raw.get("voice") or "").strip()
        voices = raw.get("voices") if isinstance(raw.get("voices"), dict) else {}
        voices = {
            str(key): str(value).strip()
            for key, value in voices.items()
            if str(value or "").strip()
        }
        if job.target and job.target not in DUB_LANGUAGES:
            raise StudioError(
                "دوبله فعلاً فقط برای فارسی و انگلیسی پشتیبانی می‌شود؛ "
                "برای زبان‌های دیگر می‌توانی زیرنویس ترجمه بگیری."
            )
        self._apply_segment_edits(job, segments)
        if job.target:
            missing = [
                index + 1
                for index, segment in enumerate(job.segments)
                if not str(segment.get("translation") or "").strip()
            ]
            if missing:
                shown = "، ".join(str(item) for item in missing[:8])
                more = " و %d قطعهٔ دیگر" % (len(missing) - 8) if len(missing) > 8 else ""
                raise StudioError(
                    "اول ترجمه را کامل کن؛ این قطعه‌ها ترجمه ندارند: %s%s"
                    % (shown, more)
                )
        if not any(
            str(segment.get("translation") or segment.get("text") or "").strip()
            for segment in job.segments
        ):
            raise StudioError("متنی برای دوبله وجود ندارد.")
        options_clean = {
            "engine": engine,
            "mode": mode,
            "duck": round(duck, 3),
            "fit": fit,
            "sidechain": sidechain,
            "loudnorm": loudnorm,
            "voice": voice,
            "voices": voices,
        }
        with self._lock:
            self._clear_outputs(job)
            job.options = options_clean
            job.status = "running"
            job.stage = "tts"
            job.progress = 0
            job.message = "آماده‌سازی دوبله…"
            job.error = ""
            job.cancelled = False
        self._save()
        thread = threading.Thread(
            target=self._run_dub,
            args=(job,),
            name="typi3t-studio-dub-%s" % job.id,
            daemon=True,
        )
        thread.start()
        return job

    def _run_dub(self, job: StudioJob) -> None:
        from . import dubbing, tts as tts_engines, tools

        options = dict(job.options or {})
        engine = options.get("engine") or "ava"
        mode = options.get("mode") or "replace"
        duck = float(options.get("duck", 0.15) or 0.0)
        fit = bool(options.get("fit", True))
        sidechain = bool(options.get("sidechain", True))
        loudnorm = bool(options.get("loudnorm", True))
        default_voice = options.get("voice") or ""
        voices = dict(options.get("voices") or {})
        ffmpeg = tools.ffmpeg_path()
        ffmpeg_str = str(ffmpeg) if ffmpeg else None
        tts_root = self.tts_dir / job.id
        speed_engine = engine in ("ava", "piper")
        try:
            shutil.rmtree(tts_root, ignore_errors=True)
            tts_root.mkdir(parents=True, exist_ok=True)
            segments = list(job.segments)
            total = len(segments)
            placements: list[dict] = []
            meta: list[dict] = []
            done = 0
            cursor = 0.0
            for index, segment in enumerate(segments):
                if job.cancelled:
                    self._set_error(job, "لغو شد.", status="cancelled", clear=False)
                    return
                text = str(
                    segment.get("translation") or segment.get("text") or ""
                ).strip()
                if not text:
                    continue
                speaker = segment.get("speaker")
                speaker_key = "" if speaker in (None, "") else str(speaker)
                chosen_voice = voices.get(speaker_key) or default_voice
                clip = tts_root / ("%04d.wav" % index)
                natural = tts_engines.synthesize(
                    text,
                    clip,
                    engine=engine,
                    voice=chosen_voice,
                    speed=1.0,
                    timeout=300,
                )
                natural_seconds = dubbing.wav_duration(natural)
                start = max(0.0, float(segment.get("start") or 0.0))
                # Never let a new clip start before the previous one ends.
                if start < cursor:
                    start = cursor
                end = max(start + 0.3, float(segment.get("end") or 0.0))
                room = max(0.3, end - start)
                next_start = None
                for following in segments[index + 1 :]:
                    if str(
                        following.get("translation") or following.get("text") or ""
                    ).strip():
                        try:
                            candidate = float(following.get("start") or 0.0)
                        except (TypeError, ValueError):
                            candidate = 0.0
                        if candidate > start:
                            next_start = candidate
                        break
                if next_start is not None:
                    room = max(0.3, min(end, next_start) - start)
                speed = 1.0
                if fit and speed_engine:
                    speed = dubbing.fit_speed_range(natural_seconds, room)
                if not speed_engine:
                    speed = 1.0
                if abs(speed - 1.0) > 0.02:
                    tts_engines.synthesize(
                        text,
                        clip,
                        engine=engine,
                        voice=chosen_voice,
                        speed=speed,
                        timeout=300,
                    )
                    natural_seconds = dubbing.wav_duration(clip)
                samples, rate = dubbing.read_wav_mono(clip)
                samples = dubbing.resample(samples, rate, dubbing.SAMPLE_RATE)
                placements.append({"start": start, "samples": samples})
                clip_end = start + len(samples) / float(dubbing.SAMPLE_RATE)
                cursor = clip_end
                overflow = natural_seconds > room + 0.05
                meta.append(
                    {
                        "index": index,
                        "start": round(start, 2),
                        "end": round(float(segment.get("end") or 0.0), 2),
                        "window": round(room, 2),
                        "natural": round(natural_seconds, 2),
                        "gap": round(max(0.0, room - natural_seconds), 2),
                        "duration": round(natural_seconds, 2),
                        "speed": round(speed, 3),
                        "overflow": bool(overflow),
                        "voice": chosen_voice or engine,
                    }
                )
                done += 1
                self._mark(
                    job,
                    "tts",
                    5 + int(done * 55 / max(1, total)),
                    "صداگذاری %d از %d" % (done, total),
                    save=(done == total or done % 4 == 0),
                )
            if job.cancelled:
                self._set_error(job, "لغو شد.", status="cancelled", clear=False)
                return
            self._mark(job, "mix", 65, "در حال میکس صدا…")
            original = None
            if mode == "duck":
                source = (
                    Path(job.source)
                    if job.kind == "video" and job.source
                    else job.path
                )
                original = dubbing.load_original_stereo(source, ffmpeg_str)
            track = dubbing.mix_timeline(
                placements,
                job.duration,
                original,
                duck,
                sidechain=sidechain,
            )
            if loudnorm:
                track = dubbing.normalize_loudness(track)
            duration = round(len(track) / float(dubbing.SAMPLE_RATE), 2)
            timing = dubbing.timing_report(meta, duration)
            self.dub_dir.mkdir(parents=True, exist_ok=True)
            wav_path = self.dub_dir / (job.id + ".wav")
            dubbing.write_wav(wav_path, track)
            result = {
                "wav": str(wav_path),
                "mp3": "",
                "video": "",
                "engine": engine,
                "mode": mode,
                "duck": round(duck, 3),
                "fit": fit,
                "sidechain": sidechain,
                "loudnorm": loudnorm,
                "voice": default_voice,
                "voices": voices,
                "segments": meta,
                "timing": timing,
                "duration": duration,
                "created": time.time(),
            }
            if ffmpeg_str:
                self._mark(job, "export", 80, "ساخت MP3…")
                result["mp3"] = str(dubbing.encode_mp3(wav_path, ffmpeg_str))
                if job.kind == "video" and job.source:
                    self._mark(job, "export", 88, "رندر ویدئوی دوبله‌شده…")
                    video_path = self.dub_dir / (job.id + ".mp4")
                    dubbing.render_video(
                        Path(job.source),
                        wav_path,
                        video_path,
                        ffmpeg_str,
                        original_lang="und",
                        dub_lang=job.target or "und",
                    )
                    result["video"] = str(video_path)
            with self._lock:
                job.dub = result
                job.status = "done"
                job.stage = ""
                job.progress = 100
                job.message = ""
                job.error = ""
            self._save()
        except (dubbing.DubError, tts_engines.TTSError, StudioError) as exc:
            self._set_error(job, str(exc), clear=False)
        except Exception as exc:  # noqa: BLE001 - a job must not kill the shell
            self._set_error(job, str(exc), clear=False)
        finally:
            with self._lock:
                job.process = None
            try:
                shutil.rmtree(tts_root, ignore_errors=True)
            except OSError:
                pass

    def _set_error(
        self, job: StudioJob, message: str, status: str = "error", clear: bool = True
    ) -> None:
        with self._lock:
            job.status = status
            job.error = message
            job.stage = ""
            job.message = ""
            if clear:
                job.segments = []
                job.text = ""
                job.translation = ""
        self._save()

    @staticmethod
    def _parse(stdout: str) -> list[dict]:
        text = (stdout or "").strip()
        if not text:
            return []
        payload = None
        for line in reversed(text.splitlines()):
            line = line.strip()
            if not line:
                continue
            try:
                candidate = json.loads(line)
            except ValueError:
                continue
            if isinstance(candidate, list):
                payload = candidate
                break
            if isinstance(candidate, dict) and "text" in candidate:
                payload = [
                    {
                        "start": 0.0,
                        "end": float(candidate.get("duration_ms") or 0) / 1000.0,
                        "text": candidate.get("text") or "",
                    }
                ]
                break
        if payload is None:
            raise StudioError("خروجی هسته قابل خواندن نبود.")

        segments = []
        for entry in payload[:MAX_SEGMENTS]:
            if not isinstance(entry, dict):
                continue
            segments.append(
                {
                    "start": round(float(entry.get("start") or 0.0), 2),
                    "end": round(float(entry.get("end") or 0.0), 2),
                    "speaker": entry.get("speaker") or None,
                    "text": textguard.guard_text(str(entry.get("text") or "")),
                }
            )
        return [segment for segment in segments if segment["text"]]


def _diarization_dir() -> Path | None:
    """Mirror the shell's diarization lookup without importing the server."""
    if getattr(sys, "frozen", False):
        candidate = Path(sys.executable).resolve().parent / "models" / "diarization"
    else:
        candidate = Path(__file__).resolve().parents[4] / "models" / "diarization"
    return candidate if candidate.is_dir() else None

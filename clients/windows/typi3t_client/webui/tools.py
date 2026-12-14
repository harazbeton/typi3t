"""On-demand external tools: ffmpeg for Studio media work.

Studio needs ffmpeg to read compressed audio, decode/extract video, encode MP3
and mux the dubbed audio back into MP4. The executable is not bundled: pressing
"install ffmpeg" downloads a pinned official build (FFmpeg 9.1 essentials by
GyanD, GPL build) over HTTPS, verifies its SHA-256 and keeps only the binary
under ``%APPDATA%/typi3t/tools/ffmpeg``. A system ffmpeg on ``PATH`` is used
when present, and ``TYPI3T_FFMPEG``/``TYPI3T_TOOLS_DIR`` override both.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

from ..config import config_dir

USER_AGENT = "typi3t-tools/1.0"
CHUNK = 256 * 1024
TIMEOUT = 60
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

FFMPEG = {
    "id": "ffmpeg",
    "version": "9.1",
    "label": "FFmpeg 9.1 essentials",
    "license": "GPL-3.0 (build توسط GyanD/codexffmpeg)",
    "url": (
        "https://github.com/GyanD/codexffmpeg/releases/download/"
        "9.1/ffmpeg-9.1-essentials_build.zip"
    ),
    "size": 119467219,
    "sha256": "b9bbbb3acece000cbeec994f856649354e52c773807841e78908374b24d658fd",
}


class ToolError(RuntimeError):
    """A user-facing tool download or lookup problem."""


_job_lock = threading.Lock()
_JOB: dict = {
    "state": "idle",
    "tool": "",
    "file": "",
    "done": 0,
    "total": 0,
    "percent": 0,
    "error": "",
    "message": "",
}
_JOB_THREAD: threading.Thread | None = None
_VERSION_CACHE: dict[str, str] = {}


def tools_root() -> Path:
    override = os.environ.get("TYPI3T_TOOLS_DIR")
    return Path(override) if override else config_dir() / "tools"


def _exe_name() -> str:
    return "ffmpeg.exe" if os.name == "nt" else "ffmpeg"


def ffmpeg_path() -> Path | None:
    """Return a usable ffmpeg binary (app-installed first, then system)."""
    override = os.environ.get("TYPI3T_FFMPEG")
    candidates = []
    if override:
        candidates.append(Path(override))
    base = tools_root() / "ffmpeg"
    candidates.extend(
        [
            base / "bin" / _exe_name(),
            base / _exe_name(),
        ]
    )
    found = shutil.which("ffmpeg")
    if found:
        candidates.append(Path(found))
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def ffmpeg_version(path: Path | None = None) -> str:
    path = path or ffmpeg_path()
    if path is None:
        return ""
    key = str(path)
    if key in _VERSION_CACHE:
        return _VERSION_CACHE[key]
    try:
        result = subprocess.run(
            [str(path), "-version"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
            creationflags=NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    first = (result.stdout or "").strip().splitlines()[:1]
    version = first[0].split(" Copyright")[0].strip() if first else ""
    if version:
        _VERSION_CACHE[key] = version
    return version


def status() -> dict:
    path = ffmpeg_path()
    source = ""
    if path is not None:
        try:
            source = "app" if "tools" in str(path).lower() else "system"
        except Exception:  # noqa: BLE001 - cosmetic label only
            source = "system"
        if path.parent.parent == tools_root() / "ffmpeg" or path.parent == tools_root() / "ffmpeg":
            source = "app"
    return {
        "ffmpeg": {
            "available": path is not None,
            "path": str(path) if path else "",
            "source": source,
            "version": ffmpeg_version(path) if path else "",
        },
        "download": {
            "label": FFMPEG["label"],
            "license": FFMPEG["license"],
            "size": FFMPEG["size"],
            "url": FFMPEG["url"],
            "sha256": FFMPEG["sha256"],
        },
        "job": job_snapshot(),
    }


def job_snapshot() -> dict:
    with _job_lock:
        return dict(_JOB)


def _set(**values) -> None:
    with _job_lock:
        _JOB.update(values)


def _download_zip(dest: Path) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(dest.suffix + ".part")
    total_expected = int(FFMPEG["size"] or 0)
    existing = part.stat().st_size if part.is_file() else 0
    if total_expected and existing > total_expected:
        existing = 0
        try:
            part.unlink()
        except OSError:
            pass
    headers = {"User-Agent": USER_AGENT}
    mode = "wb"
    if existing:
        headers["Range"] = "bytes=%d-" % existing
        mode = "ab"
    try:
        request = urllib.request.Request(FFMPEG["url"], headers=headers)
        response = urllib.request.urlopen(request, timeout=TIMEOUT)
    except urllib.error.HTTPError as exc:
        if exc.code == 416 and existing:
            return part
        raise ToolError("دانلود ffmpeg ناموفق بود (HTTP %d)." % exc.code) from exc
    except (urllib.error.URLError, OSError) as exc:
        raise ToolError("اتصال هنگام دانلود ffmpeg برقرار نشد: %s" % exc) from exc
    try:
        code = getattr(response, "status", 200)
        total = int(response.headers.get("Content-Length") or 0)
        if existing and code != 206:
            existing = 0
            mode = "wb"
            total = int(response.headers.get("Content-Length") or total_expected or 0)
        if not total:
            total = total_expected or 0
        written = existing
        _set(done=written, total=total, percent=0 if total else 0)
        with part.open(mode) as handle:
            while True:
                block = response.read(CHUNK)
                if not block:
                    break
                handle.write(block)
                written += len(block)
                percent = int(written * 100 / total) if total else 0
                _set(done=written, total=total, percent=min(percent, 99))
    finally:
        response.close()
    return part


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            block = handle.read(1024 * 1024)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


def _extract(archive: Path, target_dir: Path) -> Path:
    wanted = _exe_name()
    target_dir.mkdir(parents=True, exist_ok=True)
    try:
        with zipfile.ZipFile(archive) as bundle:
            names = bundle.namelist()
            bin_name = next(
                (
                    name
                    for name in names
                    if name.replace("\\", "/").lower().endswith("/bin/" + wanted)
                    or name.replace("\\", "/").lower() == "bin/" + wanted
                ),
                None,
            )
            if bin_name is None:
                bin_name = next(
                    (
                        name
                        for name in names
                        if name.replace("\\", "/").lower().endswith("/" + wanted)
                    ),
                    None,
                )
            if bin_name is None:
                raise ToolError("فایل ffmpeg در بستهٔ دانلودی پیدا نشد.")
            binary = target_dir / wanted
            tmp = binary.with_suffix(binary.suffix + ".tmp")
            with bundle.open(bin_name) as src, tmp.open("wb") as dst:
                shutil.copyfileobj(src, dst, length=1024 * 1024)
            tmp.replace(binary)
            license_name = next(
                (
                    name
                    for name in names
                    if name.replace("\\", "/").lower().endswith("/license")
                ),
                None,
            )
            if license_name:
                try:
                    (target_dir.parent / "LICENSE.txt").write_bytes(
                        bundle.read(license_name)
                    )
                except OSError:
                    pass
            return binary
    except zipfile.BadZipFile as exc:
        raise ToolError("بستهٔ دانلودی ffmpeg خراب است.") from exc


def _run_install() -> None:
    base = tools_root() / "ffmpeg"
    archive = base / ("ffmpeg-%s.zip" % FFMPEG["version"])
    try:
        _set(state="running", tool="ffmpeg", error="", message="در حال دانلود ffmpeg…",
             file=archive.name, done=0, total=int(FFMPEG["size"] or 0), percent=0)
        part = _download_zip(archive)
        size = part.stat().st_size if part.is_file() else 0
        expected = int(FFMPEG["size"] or 0)
        if expected and size != expected:
            raise ToolError(
                "اندازهٔ بستهٔ ffmpeg درست نیست (%d به‌جای %d)." % (size, expected)
            )
        _set(percent=99, message="در حال بررسی SHA-256…")
        digest = _sha256(part)
        if FFMPEG["sha256"] and digest.lower() != FFMPEG["sha256"].lower():
            try:
                part.unlink()
            except OSError:
                pass
            raise ToolError("SHA-256 بستهٔ دانلودی درست نبود؛ دانلود دوباره لازم است.")
        _set(message="در حال باز کردن بسته…")
        try:
            part.replace(archive)
        except OSError:
            archive = part
        binary = _extract(archive, base / "bin")
        if not binary.is_file() or binary.stat().st_size <= 0:
            raise ToolError("باز کردن ffmpeg ناموفق بود.")
        try:
            archive.unlink()
        except OSError:
            pass
        _VERSION_CACHE.clear()
        version = ffmpeg_version(binary)
        if not version:
            raise ToolError("ffmpeg نصب شد ولی اجرا نشد.")
        try:
            (base / "manifest.json").write_text(
                json.dumps(
                    {
                        "id": "ffmpeg",
                        "version": FFMPEG["version"],
                        "sha256": digest,
                        "url": FFMPEG["url"],
                        "installed_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                        "binary": version,
                    },
                    ensure_ascii=False,
                    indent=2,
                )
                + "\n",
                encoding="utf-8",
            )
        except OSError:
            pass
        _set(
            state="done",
            percent=100,
            done=size,
            total=size,
            message="ffmpeg نصب شد: %s" % version,
        )
    except ToolError as exc:
        _set(state="error", error=str(exc))
    except Exception as exc:  # noqa: BLE001 - a background job must not crash the shell
        _set(state="error", error=str(exc))


def start_install() -> dict:
    """Start downloading and installing ffmpeg in a background thread."""
    global _JOB_THREAD
    with _job_lock:
        if _JOB["state"] == "running":
            raise ToolError("نصب ffmpeg همین حالا در جریان است.")
        if ffmpeg_path() is not None:
            raise ToolError("ffmpeg از قبل در دسترس است.")
        _JOB.update(
            state="running",
            tool="ffmpeg",
            file="",
            done=0,
            total=int(FFMPEG["size"] or 0),
            percent=0,
            error="",
            message="در حال شروع دانلود ffmpeg…",
        )
    _JOB_THREAD = threading.Thread(
        target=_run_install, name="typi3t-tools-ffmpeg", daemon=True
    )
    _JOB_THREAD.start()
    return job_snapshot()

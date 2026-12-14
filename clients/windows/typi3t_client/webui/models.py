"""Download, update and inspect the local ASR/diarization models.

Everything here works on a plain ``Path`` target supplied by the caller, so the
web shell keeps deciding where each model lives (installed bundle, per-user
directory or a custom folder). Downloads are resumable: data goes to
``<file>.part`` and only replaces the real file after the size checks out.

The only network calls are Hugging Face / GitHub URLs listed below. Nothing is
downloaded until the user presses a button on the models page.
"""

from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

USER_AGENT = "typi3t-model-updater/1.0"
CHUNK = 256 * 1024
TIMEOUT = 60


class ModelError(RuntimeError):
    """A user-facing download or update problem."""


SHENAVA = {
    "id": "shenava-koochik-1.0",
    "repo": "Reza2kn/Shenava-Koochik-v1.0-sherpa-onnx",
    "title": "Shenava Koochik",
    "license": "مدل sherpa-onnx — مجوز را در صفحهٔ repo ببین",
    "files": ("model.onnx", "tokens.txt"),
}
DIARIZATION = {
    "id": "diarization",
    "title": "دیاریزیشن",
    "license": "Apache-2.0",
    "files": {
        "segmentation.onnx": (
            "https://huggingface.co/csukuangfj/sherpa-onnx-pyannote-"
            "segmentation-3-0/resolve/main/model.onnx"
        ),
        "embedding.onnx": (
            "https://github.com/k2-fsa/sherpa-onnx/releases/download/"
            "speaker-recongition-models/"
            "3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx"
        ),
    },
}
TINYASR = {
    "id": "tinyasr",
    "title": "tinyasr",
    "license": "GPL-3.0",
    "base": "https://raw.githubusercontent.com/akitoohashi29-blip/seda/main",
    "files": {
        "tinyasr.dll": (2172225, "tinyasr.dll"),
        "en-fa.tzf": (34619127, "models/en-fa.tzf"),
        "silero_vad.onnx": (2327524, "models/silero_vad.onnx"),
    },
}

_LOCK = threading.Lock()
_JOB: dict = {
    "state": "idle",
    "kind": "",
    "file": "",
    "done": 0,
    "total": 0,
    "percent": 0,
    "index": 0,
    "files": 0,
    "error": "",
    "message": "",
    "updated": False,
}
_THREAD: threading.Thread | None = None


# -- helpers ---------------------------------------------------------------


def _open(url: str, headers: dict | None = None, method: str | None = None):
    request = urllib.request.Request(
        url,
        headers={"User-Agent": USER_AGENT, **(headers or {})},
        method=method,
    )
    return urllib.request.urlopen(request, timeout=TIMEOUT)


def _remote_size(url: str) -> int:
    try:
        with _open(url, headers={"Accept": "*/*"}, method="HEAD") as response:
            return int(response.headers.get("Content-Length") or 0)
    except (urllib.error.URLError, OSError, ValueError):
        return 0


def remote_json(url: str) -> dict:
    try:
        with _open(url, headers={"Accept": "application/json"}) as response:
            raw = response.read(4 * 1024 * 1024)
    except urllib.error.HTTPError as exc:
        raise ModelError("دریافت اطلاعات مدل ناموفق بود (HTTP %d)." % exc.code) from exc
    except (urllib.error.URLError, OSError) as exc:
        raise ModelError("اتصال برای بررسی بروزرسانی برقرار نشد: %s" % exc) from exc
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise ModelError("پاسخ سرور مدل قابل خواندن نبود.") from exc
    if not isinstance(data, dict):
        raise ModelError("پاسخ سرور مدل ساختار مورد انتظار را ندارد.")
    return data


def _set(**values) -> None:
    with _LOCK:
        _JOB.update(values)


def job_snapshot() -> dict:
    with _LOCK:
        return dict(_JOB)


def _read_manifest(target: Path) -> dict:
    try:
        data = json.loads((target / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_manifest(target: Path, repo_sha: str, files: dict[str, int]) -> None:
    payload = {
        "id": SHENAVA["id"],
        "repo": SHENAVA["repo"],
        "repo_sha": repo_sha,
        "last_modified": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "files": files,
        "installed_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }
    try:
        (target / "manifest.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    except OSError:
        pass


def _download(url: str, dest: Path, expected: int = 0) -> int:
    """Download ``url`` to ``dest`` (resuming a ``.part`` file when possible)."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(dest.suffix + ".part")
    existing = part.stat().st_size if part.is_file() else 0
    if expected and existing > expected:
        existing = 0
        try:
            part.unlink()
        except OSError:
            pass
    headers = {}
    mode = "wb"
    if existing:
        headers["Range"] = "bytes=%d-" % existing
        mode = "ab"
    try:
        response = _open(url, headers=headers)
    except urllib.error.HTTPError as exc:
        if exc.code == 416 and existing:
            # Already complete; trust the size check below.
            return existing
        raise ModelError("دانلود %s ناموفق بود (HTTP %d)." % (dest.name, exc.code)) from exc
    except (urllib.error.URLError, OSError) as exc:
        raise ModelError("اتصال هنگام دانلود %s قطع شد: %s" % (dest.name, exc)) from exc
    try:
        status = getattr(response, "status", 200)
        total = int(response.headers.get("Content-Length") or 0)
        if existing and status != 206:
            existing = 0
            mode = "wb"
            total = int(response.headers.get("Content-Length") or expected or 0)
        if not total:
            total = expected or 0
        written = existing
        _set(file=dest.name, done=written, total=total, percent=100 if not total else 0)
        with part.open(mode) as handle:
            while True:
                block = response.read(CHUNK)
                if not block:
                    break
                handle.write(block)
                written += len(block)
                percent = int(written * 100 / total) if total else 0
                _set(done=written, total=total, percent=min(percent, 100))
    finally:
        response.close()
    size = part.stat().st_size if part.is_file() else 0
    if expected and size != expected:
        raise ModelError(
            "اندازهٔ %s درست نیست (%d به‌جای %d)." % (dest.name, size, expected)
        )
    try:
        part.replace(dest)
    except OSError as exc:
        raise ModelError("ذخیرهٔ %s ناموفق بود: %s" % (dest.name, exc)) from exc
    return size


# -- update checks ---------------------------------------------------------


def _shenava_remote() -> tuple[str, dict[str, int]]:
    info = remote_json(
        "https://huggingface.co/api/models/%s?blobs=true" % SHENAVA["repo"]
    )
    sizes: dict[str, int] = {}
    for sibling in info.get("siblings") or []:
        if not isinstance(sibling, dict):
            continue
        name = sibling.get("rfilename")
        if name:
            sizes[str(name)] = int(
                sibling.get("size")
                or (sibling.get("lfs") or {}).get("size")
                or 0
            )
    return str(info.get("sha") or ""), sizes


def check(kind: str, target: Path) -> dict:
    """Compare the local files with the upstream ones (no writes)."""
    target = Path(target)
    manifest = _read_manifest(target)
    result = {
        "kind": kind,
        "path": str(target),
        "installed": False,
        "update_available": False,
        "remote_version": "",
        "local_version": str(manifest.get("repo_sha") or ""),
        "local_bytes": 0,
        "remote_bytes": 0,
        "missing": [],
        "error": "",
    }
    try:
        if kind == "shenava":
            sha, sizes = _shenava_remote()
            result["remote_version"] = sha
            missing = [name for name in SHENAVA["files"] if not (target / name).is_file()]
            local = {
                name: (target / name).stat().st_size
                for name in SHENAVA["files"]
                if (target / name).is_file()
            }
            result["installed"] = not missing
            result["missing"] = missing
            result["local_bytes"] = sum(local.values())
            result["remote_bytes"] = sum(sizes.get(name, 0) for name in SHENAVA["files"])
            changed = any(
                name in sizes and sizes[name] and local.get(name) != sizes[name]
                for name in SHENAVA["files"]
            )
            result["update_available"] = bool(
                missing
                or changed
                or (sha and result["local_version"] and sha != result["local_version"])
            )
        elif kind == "diarization":
            missing = [
                name for name in DIARIZATION["files"] if not (target / name).is_file()
            ]
            local_bytes = 0
            remote_bytes = 0
            changed = False
            for name, url in DIARIZATION["files"].items():
                path = target / name
                if path.is_file():
                    size = path.stat().st_size
                    local_bytes += size
                else:
                    size = 0
                expected = _remote_size(url)
                remote_bytes += expected
                if expected and size != expected:
                    changed = True
            result.update(
                installed=not missing,
                missing=missing,
                local_bytes=local_bytes,
                remote_bytes=remote_bytes,
                update_available=bool(missing or changed),
            )
        elif kind == "tinyasr":
            missing = [
                name for name in TINYASR["files"] if not (target / name).is_file()
            ]
            local_bytes = 0
            changed = False
            remote_bytes = 0
            for name, (expected, _remote) in TINYASR["files"].items():
                path = target / name
                size = path.stat().st_size if path.is_file() else 0
                local_bytes += size
                remote_bytes += expected
                if expected and size != expected:
                    changed = True
            result.update(
                installed=not missing,
                missing=missing,
                local_bytes=local_bytes,
                remote_bytes=remote_bytes,
                update_available=bool(missing or changed),
            )
        else:
            raise ModelError("مدل ناشناخته: %s" % kind)
    except ModelError as exc:
        result["error"] = str(exc)
    return result


# -- install / update ------------------------------------------------------


def _run(kind: str, target: Path) -> None:
    try:
        _set(state="running", kind=kind, error="", updated=False, message="")
        if kind == "shenava":
            sha, sizes = _shenava_remote()
            _set(files=len(SHENAVA["files"]))
            for index, name in enumerate(SHENAVA["files"], start=1):
                _set(index=index, file=name, percent=0)
                expected = sizes.get(name, 0)
                local = target / name
                if expected and local.is_file() and local.stat().st_size == expected:
                    _set(done=expected, total=expected, percent=100)
                    continue
                url = (
                    "https://huggingface.co/%s/resolve/main/%s?download=true"
                    % (SHENAVA["repo"], name)
                )
                _download(url, local, expected=expected)
            manifest_files = {
                name: (target / name).stat().st_size for name in SHENAVA["files"]
            }
            _write_manifest(target, sha, manifest_files)
        elif kind == "diarization":
            _set(files=len(DIARIZATION["files"]))
            for index, (name, url) in enumerate(DIARIZATION["files"].items(), start=1):
                _set(index=index, file=name, percent=0)
                local = target / name
                expected = _remote_size(url)
                if expected and local.is_file() and local.stat().st_size == expected:
                    _set(done=expected, total=expected, percent=100)
                    continue
                _download(url, local, expected=expected)
        elif kind == "tinyasr":
            _set(files=len(TINYASR["files"]))
            for index, (name, (expected, remote)) in enumerate(
                TINYASR["files"].items(), start=1
            ):
                _set(index=index, file=name, percent=0)
                target.mkdir(parents=True, exist_ok=True)
                local = target / name
                if expected and local.is_file() and local.stat().st_size == expected:
                    _set(done=expected, total=expected, percent=100)
                    continue
                url = TINYASR["base"] + "/" + remote
                _download(url, local, expected=expected)
        else:
            raise ModelError("مدل ناشناخته: %s" % kind)
        _set(state="done", percent=100, updated=True, message="نصب/بروزرسانی کامل شد.")
    except Exception as exc:  # noqa: BLE001 - reported to the UI
        _set(state="error", error=str(exc), message="نصب ناموفق بود.")


def start_install(kind: str, target: Path) -> dict:
    global _THREAD
    if kind not in ("shenava", "diarization", "tinyasr"):
        raise ModelError("مدل ناشناخته: %s" % kind)
    with _LOCK:
        if _JOB["state"] in ("running", "starting"):
            raise ModelError("یک دانلود دیگر در جریان است؛ اول آن را تمام کن.")
        _JOB.update(
            state="starting",
            kind=kind,
            file="",
            done=0,
            total=0,
            percent=0,
            index=0,
            files=0,
            error="",
            message="",
            updated=False,
        )
    Path(target).mkdir(parents=True, exist_ok=True)
    _THREAD = threading.Thread(
        target=_run,
        args=(kind, Path(target)),
        name="typi3t-model-install",
        daemon=True,
    )
    _THREAD.start()
    return job_snapshot()


def assert_kind(kind: str) -> str:
    if kind not in ("shenava", "diarization", "tinyasr"):
        raise ModelError("مدل ناشناخته: %s" % kind)
    return kind

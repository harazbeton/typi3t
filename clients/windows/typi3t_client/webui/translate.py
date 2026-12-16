"""Translation and speech for the web shell.

Provider-agnostic on purpose: anything that speaks the OpenAI chat-completions
API works (OpenAI, Azure-style gateways, or a local Ollama at
``http://127.0.0.1:11434/v1``). The API key lives in Windows Credential
Manager through :mod:`.secrets`; ``translate.json`` only keeps the endpoint and
preferences. Text-to-speech uses the built-in Windows SAPI voice, so no extra
Python package or download is needed.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
import uuid
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from urllib.parse import urlparse

from ..config import config_dir
from .secrets import CredentialError, delete_secret, read_secret, write_secret

KEY_NAME = "translate-api-key"
MAX_TEXT_CHARS = 50_000
MAX_CHUNK_CHARS = 3_500
TTS_MAX_CHARS = 20_000
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
TTS_ENGINES = ("sapi", "piper", "ava")
MAX_FALLBACKS = 5
KEY_PROVIDERS = ("openai", "gemini")
# Statuses that usually clear up on their own (overloaded model, brief quota
# spike). Anything else is a configuration problem and is not retried.
TRANSIENT_CODES = frozenset({429, 500, 502, 503, 504})
RETRY_DELAYS = (0.7, 1.8)
MAX_RETRY_DELAY = 8.0

LANGUAGES: dict[str, str] = {
    "auto": "تشخیص خودکار",
    "fa": "فارسی",
    "en": "English",
    "ar": "العربية",
    "tr": "Türkçe",
    "de": "Deutsch",
    "fr": "Français",
    "es": "Español",
    "ru": "Русский",
    "zh": "中文",
}

# Names the model sees; keeping the English name avoids prompt-language drift.
LANGUAGE_NAMES = {
    "fa": "Persian (Farsi)",
    "en": "English",
    "ar": "Arabic",
    "tr": "Turkish",
    "de": "German",
    "fr": "French",
    "es": "Spanish",
    "ru": "Russian",
    "zh": "Chinese",
}

PROVIDERS: dict[str, dict[str, str]] = {
    "openai": {
        "label": "OpenAI (یا سازگار با کلید)",
        "base_url": "https://api.openai.com/v1",
        "model": "gpt-4o-mini",
        "hint": "هر سرویسی که /v1/chat/completions دارد؛ کلید در Credential Manager.",
    },
    "gemini": {
        "label": "Google Gemini (OpenAI-compatible)",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "model": "gemini-3.1-flash-lite",
        "hint": "کلید Google AI Studio؛ مسیر باید /v1beta/openai باشد (خودکار اصلاح می‌شود). مدل‌های سنگین ممکن است بیش از ۶۰ ثانیه طول بکشند.",
    },
    "ollama": {
        "label": "Ollama محلی",
        "base_url": "http://127.0.0.1:11434/v1",
        "model": "qwen2.5:7b",
        "hint": "Ollama را با یک مدل چندزبانه بالا بیاور؛ کلید لازم نیست.",
    },
    "custom": {
        "label": "سرویس سفارشی",
        "base_url": "",
        "model": "",
        "hint": "آدرس پایه و نام مدل دلخواه؛ مسیر /chat/completions خودکار اضافه می‌شود.",
    },
}


class TranslateError(RuntimeError):
    """A user-facing translation, settings or TTS problem."""


@dataclass
class FallbackProvider:
    """One extra endpoint tried when the primary provider fails."""

    id: str
    provider: str
    base_url: str
    model: str

    def to_dict(self) -> dict:
        return asdict(self)


def _new_fallback_id() -> str:
    return uuid.uuid4().hex[:10]


@dataclass
class TranslateSettings:
    provider: str = "openai"
    base_url: str = PROVIDERS["openai"]["base_url"]
    model: str = PROVIDERS["openai"]["model"]
    source: str = "auto"
    target: str = "fa"
    voice: str = ""
    tts_engine: str = "sapi"
    tts_speed: float = 1.0
    timeout: float = 60.0
    fallbacks: list[FallbackProvider] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


def language_options() -> list[dict]:
    return [{"code": code, "label": label} for code, label in LANGUAGES.items()]


def provider_options() -> list[dict]:
    return [
        {
            "code": code,
            "label": preset["label"],
            "base_url": preset["base_url"],
            "model": preset["model"],
            "hint": preset["hint"],
        }
        for code, preset in PROVIDERS.items()
    ]


# -- settings --------------------------------------------------------------


def normalize_base_url(value: str) -> str:
    """Fix the well-known Gemini mistake (native path instead of /openai)."""
    url = str(value or "").strip().rstrip("/")
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if host == "generativelanguage.googleapis.com":
        path = parsed.path.rstrip("/")
        if path.endswith("/chat/completions"):
            path = path[: -len("/chat/completions")]
        if not path.endswith("/openai"):
            return "https://generativelanguage.googleapis.com/v1beta/openai"
    return url


def normalize_model(value: str) -> str:
    model = str(value or "").strip()
    if model.startswith("models/"):
        model = model[len("models/") :]
    return model


def _clean_url(value: str) -> str:
    url = normalize_base_url(value)
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise TranslateError(
            "آدرس پایه باید با http:// یا https:// شروع شود (مثلاً "
            "https://api.openai.com/v1)."
        )
    return url


def _fallback_from_payload(item: dict) -> FallbackProvider:
    if not isinstance(item, dict):
        raise TranslateError("ورودی زنجیرهٔ جایگزین نامعتبر است.")
    provider = str(item.get("provider") or "openai")
    if provider not in PROVIDERS:
        raise TranslateError("provider جایگزین نامعتبر است: %s" % provider)
    base_url = _clean_url(
        item.get("base_url") or PROVIDERS[provider]["base_url"]
    )
    model = normalize_model(str(item.get("model") or ""))
    if not model:
        raise TranslateError("مدل provider جایگزین را وارد کن.")
    if len(model) > 120:
        raise TranslateError("نام مدل جایگزین بیش از حد بلند است.")
    wanted = str(item.get("id") or "").strip().lower()
    # Keep a saved id stable, because its API key is stored under that name.
    identifier = (
        wanted if re.fullmatch(r"[a-z0-9-]{1,40}", wanted) else _new_fallback_id()
    )
    return FallbackProvider(
        id=identifier,
        provider=provider,
        base_url=base_url,
        model=model,
    )


def settings_from_payload(
    payload: dict, base: TranslateSettings | None = None
) -> TranslateSettings:
    """Validate the provider form and return new settings."""
    current = base or TranslateSettings()
    provider = str(payload.get("provider") or current.provider or "openai")
    if provider not in PROVIDERS:
        raise TranslateError("provider نامعتبر است: %s" % provider)
    base_url = _clean_url(payload.get("base_url", current.base_url))
    model = normalize_model(str(payload.get("model", current.model) or ""))
    if not model:
        raise TranslateError("نام مدل را وارد کن (مثلاً gpt-4o-mini).")
    if len(model) > 120:
        raise TranslateError("نام مدل بیش از حد بلند است.")
    source = str(payload.get("source", current.source) or "auto")
    target = str(payload.get("target", current.target) or "fa")
    if source not in LANGUAGES:
        raise TranslateError("زبان مبدأ نامعتبر است.")
    if target not in LANGUAGES or target == "auto":
        raise TranslateError("زبان مقصد نامعتبر است.")
    voice = str(payload.get("voice", current.voice) or "").strip()
    if len(voice) > 120:
        raise TranslateError("نام صدا بیش از حد بلند است.")
    tts_engine = str(payload.get("tts_engine", current.tts_engine) or "sapi")
    if tts_engine not in TTS_ENGINES:
        raise TranslateError("موتور TTS نامعتبر است: %s" % tts_engine)
    try:
        tts_speed = float(payload.get("tts_speed", current.tts_speed) or 1.0)
    except (TypeError, ValueError) as exc:
        raise TranslateError("سرعت خواندن باید عدد باشد.") from exc
    tts_speed = min(2.0, max(0.5, tts_speed))
    try:
        timeout = float(payload.get("timeout", current.timeout) or 60)
    except (TypeError, ValueError) as exc:
        raise TranslateError("زمان انتظار باید عدد باشد.") from exc
    timeout = min(300.0, max(5.0, timeout))

    fallbacks = current.fallbacks
    if "fallbacks" in payload:
        raw = payload.get("fallbacks")
        if raw is None:
            raw = []
        if not isinstance(raw, list):
            raise TranslateError("زنجیرهٔ جایگزین باید فهرست باشد.")
        if len(raw) > MAX_FALLBACKS:
            raise TranslateError(
                "حداکثر %d provider جایگزین مجاز است." % MAX_FALLBACKS
            )
        fallbacks = [
            _fallback_from_payload(item) for item in raw
        ]

    return TranslateSettings(
        provider=provider,
        base_url=base_url,
        model=model,
        source=source,
        target=target,
        voice=voice,
        tts_engine=tts_engine,
        tts_speed=tts_speed,
        timeout=timeout,
        fallbacks=fallbacks,
    )


class TranslateStore:
    """Owns ``translate.json`` and the Credential Manager key."""

    def __init__(
        self,
        config_file: str | Path | None = None,
        root: str | Path | None = None,
    ) -> None:
        self.config_file = (
            Path(config_file) if config_file is not None else None
        )
        base = (
            self.config_file.parent
            if self.config_file is not None
            else config_dir()
        )
        self.root = Path(root) if root is not None else base
        self.settings_file = self.root / "translate.json"
        self.settings = self._load()

    def _load(self) -> TranslateSettings:
        try:
            data = json.loads(self.settings_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return TranslateSettings()
        if not isinstance(data, dict):
            return TranslateSettings()
        try:
            return settings_from_payload(data, TranslateSettings())
        except TranslateError:
            # A hand-edited or half-written file must not break the shell.
            return TranslateSettings()

    def save(self) -> None:
        try:
            self.root.mkdir(parents=True, exist_ok=True)
            tmp = self.settings_file.with_suffix(".tmp")
            tmp.write_text(
                json.dumps(self.settings.to_dict(), ensure_ascii=False, indent=2)
                + "\n",
                encoding="utf-8",
            )
            tmp.replace(self.settings_file)
        except OSError as exc:
            raise TranslateError("ذخیرهٔ تنظیمات ترجمه ناموفق بود: %s" % exc) from exc

    def apply(self, payload: dict) -> TranslateSettings:
        settings = settings_from_payload(payload, self.settings)
        self.settings = settings
        self.save()
        return settings

    # -- key --------------------------------------------------------------

    @staticmethod
    def key_name(identifier: str = "") -> str:
        identifier = str(identifier or "").strip()
        return KEY_NAME if not identifier else KEY_NAME + "-" + identifier

    def has_key(self, identifier: str = "") -> bool:
        try:
            return bool(read_secret(self.key_name(identifier)))
        except CredentialError:
            return False

    def read_key(self, identifier: str = "") -> str:
        try:
            return read_secret(self.key_name(identifier)) or ""
        except CredentialError as exc:
            raise TranslateError(str(exc)) from exc

    def write_key(self, value: str, identifier: str = "") -> None:
        try:
            write_secret(self.key_name(identifier), value)
        except CredentialError as exc:
            raise TranslateError(str(exc)) from exc

    def clear_key(self, identifier: str = "") -> bool:
        try:
            return delete_secret(self.key_name(identifier))
        except CredentialError as exc:
            raise TranslateError(str(exc)) from exc

    def clear_fallback_key(self, identifier: str) -> bool:
        """Delete a fallback key even after its entry was removed from the chain."""
        text = str(identifier or "").strip().lower()
        if not re.fullmatch(r"[a-z0-9-]{1,40}", text):
            return False
        return self.clear_key(text)

    def fallback(self, identifier: str) -> FallbackProvider | None:
        wanted = str(identifier or "").strip()
        for entry in self.settings.fallbacks:
            if entry.id == wanted:
                return entry
        return None

    def payload(self) -> dict:
        data = self.settings.to_dict()
        data["has_key"] = self.has_key()
        fallbacks = []
        for entry in self.settings.fallbacks:
            item = entry.to_dict()
            item["has_key"] = self.has_key(entry.id)
            fallbacks.append(item)
        data["fallbacks"] = fallbacks
        return data


# -- chunking --------------------------------------------------------------


def chunk_text(text: str, limit: int = MAX_CHUNK_CHARS) -> list[str]:
    """Split text on paragraphs, then sentences, so no request is huge."""
    text = (text or "").strip()
    if not text:
        return []
    chunks: list[str] = []
    for paragraph in re.split(r"\n\s*\n", text):
        paragraph = paragraph.strip()
        if not paragraph:
            continue
        if len(paragraph) <= limit:
            chunks.append(paragraph)
            continue
        buffer = ""
        for piece in re.split(r"(?<=[.!?؟])\s+", paragraph):
            while len(piece) > limit:
                if buffer:
                    chunks.append(buffer)
                    buffer = ""
                chunks.append(piece[:limit])
                piece = piece[limit:]
            if not buffer:
                buffer = piece
            elif len(buffer) + 1 + len(piece) <= limit:
                buffer += " " + piece
            else:
                chunks.append(buffer)
                buffer = piece
        if buffer:
            chunks.append(buffer)
    return chunks or [text]


# -- provider calls --------------------------------------------------------


def chat_endpoint(settings: TranslateSettings) -> str:
    base = settings.base_url.rstrip("/")
    if base.endswith("/chat/completions"):
        return base
    return base + "/chat/completions"


def models_endpoint(settings: TranslateSettings) -> str:
    base = settings.base_url.rstrip("/")
    if base.endswith("/chat/completions"):
        base = base[: -len("/chat/completions")]
    return base + "/models"


def _error_detail(exc: urllib.error.HTTPError) -> str:
    try:
        raw = exc.read(2000)
    except Exception:  # noqa: BLE001 - the body is best effort
        return ""
    try:
        data = json.loads(raw.decode("utf-8", "replace"))
    except ValueError:
        return raw.decode("utf-8", "replace").strip()[:200]
    if isinstance(data, dict):
        error = data.get("error")
        if isinstance(error, dict):
            return str(error.get("message") or "")[:200]
        if error:
            return str(error)[:200]
        return str(data.get("message") or "")[:200]
    return ""


def _http_message(exc: urllib.error.HTTPError, action: str) -> str:
    code = int(getattr(exc, "code", 0) or 0)
    detail = _error_detail(exc)
    if code in (401, 403):
        return "کلید API پذیرفته نشد (HTTP %d).%s%s" % (
            code,
            " " + detail if detail else "",
            " برای Gemini آدرس پایه باید …/v1beta/openai باشد؛ کلید Google AI Studio را "
            "با provider=gemini ذخیره کن.",
        )
    if code == 404:
        return (
            "آدرس یا مدل پیدا نشد (HTTP 404)؛ base_url و model را بررسی کن. "
            "برای Gemini آدرس درست https://generativelanguage.googleapis.com/v1beta/openai "
            "است.%s"
            % (" " + detail if detail else "")
        )
    if code == 429:
        return (
            "provider محدودیت نرخ داد (HTTP 429)؛ چند لحظه صبر کن و دوباره "
            "تلاش کن یا مدل سبک‌تری انتخاب کن.%s"
            % (" " + detail if detail else "")
        )
    if code >= 500:
        hint = ""
        if code in (502, 503, 504):
            hint = (
                " سرویس موقتاً شلوغ یا در دسترس نیست؛ چند لحظه بعد دوباره "
                "تلاش کن یا مدل سبک‌تری (مثل gemini-3.1-flash-lite) انتخاب کن."
            )
        return "provider خطا داد (HTTP %d).%s%s" % (
            code,
            " " + detail if detail else "",
            hint,
        )
    return "%s ناموفق بود (HTTP %d).%s" % (
        action,
        code,
        " " + detail if detail else "",
    )


def _retry_delay(exc: urllib.error.HTTPError, attempt: int) -> float:
    """Seconds to wait before retrying a transient error."""
    header = ""
    try:
        header = str(exc.headers.get("Retry-After") or "").strip()
    except Exception:  # noqa: BLE001 - the header is advisory
        header = ""
    if header:
        try:
            return max(0.0, min(float(header), MAX_RETRY_DELAY))
        except ValueError:
            pass
    index = min(attempt, len(RETRY_DELAYS) - 1)
    return RETRY_DELAYS[index]


def _request(
    url: str,
    *,
    payload: dict | None = None,
    api_key: str = "",
    timeout: float = 60.0,
    action: str,
    attempts: int = len(RETRY_DELAYS) + 1,
) -> dict:
    data = None
    headers = {"Accept": "application/json"}
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json; charset=utf-8"
    if api_key:
        headers["Authorization"] = "Bearer " + api_key
    total = max(1, attempts)
    raw = b""
    for attempt in range(total):
        request = urllib.request.Request(url, data=data, headers=dict(headers))
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                raw = response.read(4 * 1024 * 1024)
            break
        except urllib.error.HTTPError as exc:
            code = int(getattr(exc, "code", 0) or 0)
            if code in TRANSIENT_CODES and attempt + 1 < total:
                delay = _retry_delay(exc, attempt)
                try:
                    exc.close()
                except Exception:  # noqa: BLE001 - best effort cleanup
                    pass
                if delay > 0:
                    time.sleep(delay)
                continue
            raise TranslateError(_http_message(exc, action)) from exc
        except urllib.error.URLError as exc:
            reason = getattr(exc, "reason", exc)
            raise TranslateError(
                "اتصال به سرور ترجمه برقرار نشد: %s. آدرس پایه و اجرای سرور را "
                "بررسی کن." % reason
            ) from exc
        except TimeoutError as exc:
            raise TranslateError(
                "پاسخی از سرور ترجمه نرسید (timeout). اگر مدل سنگین است، "
                "زمان انتظار (timeout) را در تنظیمات بیشتر کن یا مدل سریع‌تری "
                "انتخاب کن."
            ) from exc
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise TranslateError("پاسخ provider قابل خواندن نبود (JSON نامعتبر).") from exc
    if not isinstance(parsed, dict):
        raise TranslateError("پاسخ provider ساختار مورد انتظار را ندارد.")
    return parsed


def _content_text(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                text = item.get("text")
                if isinstance(text, str):
                    parts.append(text)
        return "".join(parts)
    return ""


def _translate_chunk(
    chunk: str,
    settings: TranslateSettings,
    api_key: str,
) -> str:
    if settings.source == "auto":
        instruction = "Detect the language and translate the text into %s." % (
            LANGUAGE_NAMES[settings.target]
        )
    else:
        instruction = "Translate the text from %s into %s." % (
            LANGUAGE_NAMES[settings.source],
            LANGUAGE_NAMES[settings.target],
        )
    payload = {
        "model": settings.model,
        "temperature": 0.2,
        "messages": [
            {
                "role": "system",
                "content": (
                    "You are a precise translator. %s Preserve line breaks, "
                    "numbers, names and formatting. Return only the translated "
                    "text, without quotes or explanations." % instruction
                ),
            },
            {"role": "user", "content": chunk},
        ],
    }
    data = _request(
        chat_endpoint(settings),
        payload=payload,
        api_key=api_key,
        timeout=settings.timeout,
        action="ترجمه",
    )
    choices = data.get("choices")
    if not isinstance(choices, list) or not choices:
        raise TranslateError("provider ترجمه‌ای برنگرداند (choices خالی است).")
    first = choices[0] if isinstance(choices[0], dict) else {}
    message = first.get("message") if isinstance(first.get("message"), dict) else {}
    text = _content_text(message.get("content")).strip()
    if not text and isinstance(first.get("text"), str):
        text = first["text"].strip()
    if not text:
        raise TranslateError("پاسخ provider متن خالی داشت.")
    return text


def complete_text(
    system: str,
    user: str,
    settings: TranslateSettings,
    api_key: str = "",
    action: str = "درخواست",
    temperature: float = 0.2,
    timeout: float | None = None,
) -> str:
    """Run one OpenAI-compatible chat completion and return its text."""
    payload = {
        "model": settings.model,
        "temperature": temperature,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
    }
    data = _request(
        chat_endpoint(settings),
        payload=payload,
        api_key=api_key,
        timeout=settings.timeout if timeout is None else timeout,
        action=action,
    )
    choices = data.get("choices")
    if not isinstance(choices, list) or not choices:
        raise TranslateError("provider پاسخی برنگرداند (choices خالی است).")
    first = choices[0] if isinstance(choices[0], dict) else {}
    message = first.get("message") if isinstance(first.get("message"), dict) else {}
    text = _content_text(message.get("content")).strip()
    if not text and isinstance(first.get("text"), str):
        text = first["text"].strip()
    if not text:
        raise TranslateError("پاسخ provider متن خالی داشت.")
    return text


def _provider_settings(
    settings: TranslateSettings,
    provider: str,
    base_url: str,
    model: str,
) -> TranslateSettings:
    return replace(
        settings,
        provider=provider,
        base_url=base_url,
        model=model,
        fallbacks=[],
    )


def _entry_key(store, identifier: str, explicit: str = "") -> str:
    if explicit:
        return explicit
    if store is None:
        return ""
    try:
        return store.read_key(identifier) or ""
    except TranslateError:
        return ""


def provider_entries(
    settings: TranslateSettings,
    store=None,
    api_key: str = "",
) -> list[tuple[TranslateSettings, str, str]]:
    """Primary endpoint first, then each fallback, with its own key."""
    entries = [
        (
            _provider_settings(
                settings, settings.provider, settings.base_url, settings.model
            ),
            _entry_key(store, "", api_key),
            settings.provider,
        )
    ]
    for fallback in settings.fallbacks:
        entries.append(
            (
                _provider_settings(
                    settings,
                    fallback.provider,
                    fallback.base_url,
                    fallback.model,
                ),
                _entry_key(store, fallback.id),
                fallback.provider,
            )
        )
    return entries


def _chain_hint(errors: list[str]) -> str:
    joined = "\n".join(errors)
    if "HTTP 429" in joined or "HTTP 50" in joined:
        return (
            "\nراهنما: خطای 429/50x معمولاً گذراست؛ چند لحظه بعد دوباره تلاش کن، "
            "یا در «زنجیرهٔ جایگزین» یک مدل سبک‌تر (مثل gemini-3.1-flash-lite) اضافه کن."
        )
    return ""


def _translate_chunk_chain(
    chunk: str,
    entries: list[tuple[TranslateSettings, str, str]],
    start: int = 0,
    skip: set[int] | None = None,
) -> tuple[str, int, set[int]]:
    """Translate one chunk, walking the chain; return (text, entry, failures).

    ``failures`` lists entries that failed for this chunk so the caller can
    skip them for the remaining chunks and avoid burning the timeout again.
    """
    errors: list[str] = []
    failed: set[int] = set()
    order = list(range(start, len(entries))) + list(range(0, start))
    for index in order:
        if skip and index in skip:
            continue
        candidate, key, label = entries[index]
        try:
            return _translate_chunk(chunk, candidate, key), index, failed
        except TranslateError as exc:
            failed.add(index)
            errors.append("%s/%s: %s" % (label, candidate.model, exc))
    if not errors:
        errors.append("همهٔ providerهای زنجیره قبلاً برای این درخواست ناموفق بودند.")
    raise TranslateError(
        "همهٔ providerها ناموفق بودند:\n- "
        + "\n- ".join(errors)
        + _chain_hint(errors)
    )


def complete_with_fallback(
    system: str,
    user: str,
    settings: TranslateSettings,
    store=None,
    api_key: str = "",
    action: str = "درخواست",
    temperature: float = 0.2,
    timeout: float | None = None,
) -> str:
    """Run one completion, walking the fallback chain on provider errors."""
    errors: list[str] = []
    for candidate, key, label in provider_entries(settings, store, api_key):
        try:
            return complete_text(
                system,
                user,
                candidate,
                api_key=key,
                action=action,
                temperature=temperature,
                timeout=timeout,
            )
        except TranslateError as exc:
            errors.append("%s/%s: %s" % (label, candidate.model, exc))
    raise TranslateError(
        "هیچ providerی پاسخ نداد:\n- "
        + "\n- ".join(errors)
        + _chain_hint(errors)
    )


def provider_models(settings: TranslateSettings, api_key: str = "") -> list[str]:
    """Ask the provider for its model ids (used by the settings UI)."""
    if settings.provider in KEY_PROVIDERS and not api_key:
        raise TranslateError("برای دریافت مدل‌ها اول کلید API را ذخیره کن.")
    data = _request(
        models_endpoint(settings),
        api_key=api_key,
        timeout=min(settings.timeout, 30.0),
        action="دریافت فهرست مدل‌ها",
    )
    models = data.get("data")
    if not isinstance(models, list):
        models = data.get("models")
    ids: list[str] = []
    for item in models if isinstance(models, list) else []:
        if isinstance(item, dict):
            value = item.get("id") or item.get("name")
        else:
            value = item
        if isinstance(value, str) and value.strip():
            ids.append(normalize_model(value))
    return sorted(set(ids))


def translate_text(
    text: str,
    settings: TranslateSettings,
    api_key: str = "",
    store=None,
) -> dict:
    """Translate ``text`` in chunks; return the text plus chunk count."""
    cleaned = (text or "").strip()
    if not cleaned:
        raise TranslateError("متنی برای ترجمه نیست.")
    if len(cleaned) > MAX_TEXT_CHARS:
        raise TranslateError(
            "متن بیش از %d نویسه است؛ آن را کوتاه‌تر کن."
            % MAX_TEXT_CHARS
        )
    if (
        settings.provider in KEY_PROVIDERS
        and not api_key
        and store is None
    ):
        raise TranslateError(
            "کلید API ذخیره نشده؛ در تنظیمات ترجمه آن را وارد و ذخیره کن."
        )
    if settings.source != "auto" and settings.source == settings.target:
        return {
            "translation": cleaned,
            "chunks": 0,
            "provider": settings.provider,
            "model": settings.model,
        }

    entries = provider_entries(settings, store, api_key)
    chunks = chunk_text(cleaned)
    active = 0
    skipped: set[int] = set()
    results: list[str] = []
    for chunk in chunks:
        translated, active, failed = _translate_chunk_chain(
            chunk, entries, active, skipped
        )
        skipped |= failed
        results.append(translated)
    used = entries[active][0]
    return {
        "translation": "\n\n".join(results),
        "chunks": len(chunks),
        "provider": used.provider,
        "model": used.model,
        "fallbacks_used": active > 0,
        "attempts": len(entries),
    }


def _line_instruction(settings: TranslateSettings) -> str:
    if settings.source == "auto":
        return "Detect the language of every segment and translate it into %s." % (
            LANGUAGE_NAMES[settings.target]
        )
    return "Translate every segment from %s into %s." % (
        LANGUAGE_NAMES[settings.source],
        LANGUAGE_NAMES[settings.target],
    )


def _parse_numbered(raw: str, expected: int) -> list[str]:
    """Read ``[n] text`` replies (brackets optional) into a fixed-size list."""
    found: dict[int, str] = {}
    for line in (raw or "").splitlines():
        match = re.match(r"^\s*\[?(\d{1,4})\]?[.):\-]?\s+(.*\S)\s*$", line)
        if not match:
            continue
        number = int(match.group(1))
        text = match.group(2).strip()
        if 1 <= number <= expected and text:
            found[number] = text
    return [found.get(index + 1, "") for index in range(expected)]


def parse_glossary(value) -> list[tuple[str, str]]:
    """Read glossary pairs from text lines, a dict or a list of pairs.

    Text lines accept ``source = target``, ``source: target``, ``source -> target``
    or ``source | target``; lines starting with ``#`` are comments.
    """
    pairs: list[tuple[str, str]] = []
    if isinstance(value, dict):
        for key, target in value.items():
            pairs.append((str(key), str(target)))
    elif isinstance(value, str):
        for raw_line in value.splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            for separator in ("=>", "->", "→", "=", ":", "|"):
                if separator in line:
                    left, right = line.split(separator, 1)
                    break
            else:
                continue
            left = left.strip()
            right = right.strip()
            if left and right:
                pairs.append((left, right))
    elif isinstance(value, (list, tuple)):
        for item in value:
            if isinstance(item, dict):
                left = item.get("source") or item.get("from") or ""
                right = item.get("target") or item.get("to") or ""
            elif isinstance(item, (list, tuple)) and len(item) >= 2:
                left, right = item[0], item[1]
            else:
                continue
            left = str(left).strip()
            right = str(right).strip()
            if left and right:
                pairs.append((left, right))
    cleaned: list[tuple[str, str]] = []
    seen: set[str] = set()
    for left, right in pairs:
        left = left.strip()[:80]
        right = right.strip()[:80]
        if not left or not right or left in seen:
            continue
        seen.add(left)
        cleaned.append((left, right))
        if len(cleaned) >= 200:
            break
    return cleaned


def _glossary_text(value) -> str:
    pairs = parse_glossary(value)
    if not pairs:
        return ""
    return "; ".join("%s => %s" % (left, right) for left, right in pairs)[:2500]


def _batch_system(
    base: str,
    *,
    glossary: str,
    context: str,
    budget_map: dict[int, int],
) -> str:
    extras: list[str] = []
    if glossary:
        extras.append(
            "Glossary (use these translations for the source terms when they "
            "appear): " + glossary
        )
    if context:
        extras.append(
            "Context for understanding only; do not translate or repeat it: "
            + context[:1500]
        )
    if budget_map:
        budgets = ", ".join(
            "%d: %d" % (number, chars)
            for number, chars in sorted(budget_map.items())
        )
        extras.append(
            "Approximate character budget per translated segment (number: "
            "max characters): %s. Prefer a natural, concise wording that fits "
            "the spoken duration, but never drop meaning or merge segments."
            % budgets
        )
    if not extras:
        return base
    return base + " " + " ".join(extras)


def translate_lines(
    lines: list[str],
    settings: TranslateSettings,
    store=None,
    api_key: str = "",
    batch_size: int = 20,
    max_batch_chars: int = 6000,
    on_progress=None,
    *,
    budgets=None,
    glossary=None,
    context: str = "",
) -> list[str]:
    """Translate numbered subtitle lines, keeping the input order and count.

    Segments go out in small numbered batches (fewer requests, cheaper) and a
    missing or reordered line is retried on its own instead of shifting every
    timestamp that follows. ``budgets`` (max characters per line, usually
    derived from the spoken duration) and ``glossary`` are passed as prompt
    hints; existing callers that omit them get the same requests as before.
    """
    cleaned = [str(line or "").strip() for line in lines]
    if not cleaned:
        return []
    for line in cleaned:
        if len(line) > MAX_CHUNK_CHARS:
            raise TranslateError(
                "یک قطعه برای ترجمه بلندتر از حد مجاز است؛ آن را کوتاه‌تر کن."
            )
    results = [""] * len(cleaned)
    base_system = (
        "You are a precise subtitle translator. %s "
        "The input is a numbered list of subtitle segments. Translate every "
        "segment and keep the same numbers. Return exactly one line per segment "
        "in the format [n] translation. Do not merge, split, reorder or add "
        "any explanation or quotes."
        % _line_instruction(settings)
    )
    single_system = (
        "You are a precise translator. %s Return only the translated text, "
        "without quotes or explanations." % _line_instruction(settings)
    )
    glossary_text = _glossary_text(glossary)
    context_text = " ".join(str(context or "").split())[:1500]
    budget_list = list(budgets) if isinstance(budgets, (list, tuple)) else []
    if glossary_text:
        single_system = _batch_system(
            single_system, glossary=glossary_text, context=context_text, budget_map={}
        )

    size = max(1, int(batch_size))
    index = 0
    while index < len(cleaned):
        batch: list[int] = []
        chars = 0
        while index < len(cleaned) and len(batch) < size:
            length = len(cleaned[index])
            if batch and chars + length > max_batch_chars:
                break
            batch.append(index)
            chars += length + 8
            index += 1
        budget_map: dict[int, int] = {}
        for offset, line_index in enumerate(batch):
            if line_index < len(budget_list):
                try:
                    value = int(budget_list[line_index] or 0)
                except (TypeError, ValueError):
                    value = 0
                if value > 0:
                    budget_map[offset + 1] = value
        system = _batch_system(
            base_system,
            glossary=glossary_text,
            context=context_text,
            budget_map=budget_map,
        )
        numbered = "\n".join(
            "[%d] %s" % (offset + 1, cleaned[line_index])
            for offset, line_index in enumerate(batch)
        )
        raw = complete_with_fallback(
            system,
            numbered,
            settings,
            store,
            api_key,
            action="ترجمه",
            temperature=0.1,
        )
        parsed = _parse_numbered(raw, len(batch))
        for position, line_index in enumerate(batch):
            text = parsed[position]
            if not text:
                text = complete_with_fallback(
                    single_system,
                    cleaned[line_index],
                    settings,
                    store,
                    api_key,
                    action="ترجمه",
                    temperature=0.1,
                ).strip()
            if not text:
                raise TranslateError(
                    "ترجمهٔ قطعهٔ %d خالی برگشت." % (line_index + 1)
                )
            results[line_index] = text
        if on_progress is not None:
            try:
                on_progress(min(index, len(cleaned)), len(cleaned))
            except Exception:  # noqa: BLE001 - progress must not break translation
                pass
    return results


def probe_provider(settings: TranslateSettings, api_key: str = "") -> dict:
    """Check that the endpoint answers ``/models`` with the current key."""
    if settings.provider in KEY_PROVIDERS and not api_key:
        raise TranslateError("برای تست، اول کلید API را ذخیره کن.")
    data = _request(
        models_endpoint(settings),
        api_key=api_key,
        timeout=min(settings.timeout, 30.0),
        action="تست اتصال",
    )
    models = data.get("data")
    if not isinstance(models, list):
        models = data.get("models")
    ids: list[str] = []
    for item in models if isinstance(models, list) else []:
        if isinstance(item, dict):
            value = item.get("id") or item.get("name")
        else:
            value = item
        if isinstance(value, str) and value.strip():
            ids.append(normalize_model(value))
    return {
        "ok": True,
        "models": len(ids),
        "model_ids": sorted(set(ids)),
        "endpoint": models_endpoint(settings),
    }


# -- Windows SAPI speech ---------------------------------------------------


def _powershell() -> str:
    for name in ("powershell.exe", "powershell"):
        path = shutil.which(name)
        if path:
            return path
    raise TranslateError("Windows PowerShell پیدا نشد؛ پخش صدا در دسترس نیست.")


def _ps_quote(value: str) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def list_voices() -> list[str]:
    """Names of installed SAPI voices (may be an empty list)."""
    if os.name != "nt":
        return []
    script = (
        "[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
        "Add-Type -AssemblyName System.Speech;"
        "$s=New-Object System.Speech.Synthesis.SpeechSynthesizer;"
        "$s.GetInstalledVoices() | ForEach-Object { $_.VoiceInfo.Name }"
    )
    try:
        result = subprocess.run(
            [
                _powershell(),
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                script,
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=25,
            creationflags=NO_WINDOW,
        )
    except (OSError, subprocess.TimeoutExpired):
        return []
    if result.returncode != 0:
        return []
    return [line.strip() for line in result.stdout.splitlines() if line.strip()]


def tts_to_wav(
    text: str, target: str | Path, voice: str = "", timeout: float = 180.0
) -> Path:
    """Render ``text`` to a WAV file with the Windows SAPI voice."""
    if os.name != "nt":
        raise TranslateError("تبدیل متن به گفتار فقط روی ویندوز در دسترس است.")
    cleaned = (text or "").strip()
    if not cleaned:
        raise TranslateError("متنی برای خواندن نیست.")
    if len(cleaned) > TTS_MAX_CHARS:
        raise TranslateError(
            "برای خواندن، متن را کوتاه‌تر کن (حداکثر %d نویسه)."
            % TTS_MAX_CHARS
        )
    path = Path(target)
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, text_name = tempfile.mkstemp(
        prefix="typi3t-tts-", suffix=".txt", dir=str(path.parent)
    )
    os.close(handle)
    text_path = Path(text_name)
    try:
        text_path.write_text(cleaned, encoding="utf-8")
        script = (
            "[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
            "$ErrorActionPreference='Stop';"
            "Add-Type -AssemblyName System.Speech;"
            "$s=New-Object System.Speech.Synthesis.SpeechSynthesizer;"
            "$voice=%s; if($voice){ $s.SelectVoice($voice) };"
            "$s.SetOutputToWaveFile(%s);"
            "try { $s.Speak([IO.File]::ReadAllText(%s,[Text.Encoding]::UTF8)) } "
            "finally { $s.Dispose() }"
            % (
                _ps_quote(voice),
                _ps_quote(str(path)),
                _ps_quote(str(text_path)),
            )
        )
        result = subprocess.run(
            [
                _powershell(),
                "-NoProfile",
                "-NonInteractive",
                "-ExecutionPolicy",
                "Bypass",
                "-Command",
                script,
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            creationflags=NO_WINDOW,
        )
        if result.returncode != 0 or not path.is_file() or path.stat().st_size <= 46:
            detail = (result.stderr or result.stdout or "").strip().splitlines()
            raise TranslateError(
                "خواندن با SAPI ناموفق بود: %s"
                % (" | ".join(detail[-2:]) or "خروجی صوتی ساخته نشد")
            )
    except subprocess.TimeoutExpired as exc:
        raise TranslateError("خواندن متن بیش از حد طول کشید.") from exc
    finally:
        try:
            text_path.unlink(missing_ok=True)
        except OSError:
            pass
    return path


def prune_tts(directory: Path, keep: int = 8) -> None:
    """Keep only the newest rendered WAV files."""
    try:
        files = sorted(
            (item for item in directory.glob("*.wav") if item.is_file()),
            key=lambda item: item.stat().st_mtime,
            reverse=True,
        )
    except OSError:
        return
    for item in files[keep:]:
        try:
            item.unlink(missing_ok=True)
        except OSError:
            pass

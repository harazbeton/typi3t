"""Protocol v1 messages and validation."""

from __future__ import annotations

import json
from typing import Any

from .errors import ERRORS, ProtocolError
from .schema import validate_schema

PROTOCOL_VERSION = 1

REQUIRED_FIELDS: dict[str, tuple[str, ...]] = {
    "hello": ("client",),
    "hello.ok": ("server",),
    "session.start": ("session_id", "mode"),
    "session.started": ("session_id",),
    "session.stop": ("session_id",),
    "cancel": ("session_id",),
    "cancelled": ("session_id",),
    "partial": ("session_id", "segment", "revision", "text"),
    "final": ("session_id", "segment", "text"),
    "error": ("code",),
    "inject.report": ("session_id", "ok", "method", "chars"),
    "ping": (),
    "pong": (),
}


def _message(type_: str, **fields: Any) -> dict[str, Any]:
    message: dict[str, Any] = {"v": PROTOCOL_VERSION, "type": type_}
    message.update(fields)
    return message


def hello_ok(
    server_version: str = "0.1.0",
    capabilities: list[str] | None = None,
) -> dict[str, Any]:
    if capabilities is None:
        capabilities = ["batch", "dictation", "assistant"]
    return _message(
        "hello.ok",
        server={"version": server_version, "capabilities": capabilities},
    )


def session_started(session_id: str) -> dict[str, Any]:
    return _message("session.started", session_id=session_id)


def partial(session_id: str, segment: int, revision: int, text: str) -> dict[str, Any]:
    return _message(
        "partial",
        session_id=session_id,
        segment=segment,
        revision=revision,
        text=text,
    )


def final(
    session_id: str,
    segment: int,
    text: str,
    duration_ms: int | None = None,
) -> dict[str, Any]:
    message = _message("final", session_id=session_id, segment=segment, text=text)
    if duration_ms is not None:
        message["duration_ms"] = duration_ms
    return message


def cancelled(session_id: str, reason: str = "user") -> dict[str, Any]:
    return _message("cancelled", session_id=session_id, reason=reason)


def error(
    code: str,
    message: str = "",
    session_id: str | None = None,
    retryable: bool | None = None,
) -> dict[str, Any]:
    info = ERRORS.get(code, {"retryable": False, "description": "Unknown error."})
    payload = _message(
        "error",
        code=code,
        message=message or str(info["description"]),
        retryable=info["retryable"] if retryable is None else retryable,
    )
    if session_id is not None:
        payload["session_id"] = session_id
    return payload


def inject_report(
    session_id: str,
    ok: bool,
    method: str,
    chars: int,
) -> dict[str, Any]:
    return _message(
        "inject.report",
        session_id=session_id,
        ok=ok,
        method=method,
        chars=chars,
    )


def pong() -> dict[str, Any]:
    return _message("pong")


def validate_message(message: Any) -> dict[str, Any]:
    """Validate a control message and return it unchanged."""
    if not isinstance(message, dict):
        raise ProtocolError("message must be a JSON object")

    if message.get("v") != PROTOCOL_VERSION:
        raise ProtocolError(
            "unsupported protocol version: %r" % (message.get("v"),),
            code="PROTOCOL_MISMATCH",
        )

    type_ = message.get("type")
    if not isinstance(type_, str) or type_ not in REQUIRED_FIELDS:
        raise ProtocolError("unsupported message type: %r" % (type_,))

    for field in REQUIRED_FIELDS[type_]:
        if field not in message:
            raise ProtocolError("missing field %r for %s" % (field, type_))

    if "session_id" in REQUIRED_FIELDS[type_]:
        session_id = message.get("session_id")
        if not isinstance(session_id, str) or not session_id:
            raise ProtocolError("session_id must be a non-empty string")

    if type_ == "hello" and not isinstance(message.get("client"), dict):
        raise ProtocolError("client must be an object")

    if type_ == "inject.report":
        if not isinstance(message.get("ok"), bool):
            raise ProtocolError("ok must be a boolean")
        if not isinstance(message.get("chars"), int):
            raise ProtocolError("chars must be an integer")

    return validate_schema(message)


def dumps(message: dict[str, Any]) -> str:
    return json.dumps(message, ensure_ascii=False)

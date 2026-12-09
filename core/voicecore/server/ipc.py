"""Local IPC server (phase 0 WebSocket bridge)."""

from __future__ import annotations

import json
import logging
import re
import secrets
from typing import Any
from urllib.parse import parse_qs, urlparse

from ..asr import Transcriber
from ..protocol import (
    ProtocolError,
    cancelled,
    dumps,
    error,
    hello_ok,
    pong,
    session_started,
    validate_message,
)
from ..protocol.schema import preload_validator
from ..session import DictationSession, SessionConfig, SessionError

LOG = logging.getLogger("typi3t.ipc")

_LOCAL_ORIGIN = re.compile(r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$")
_MAX_MESSAGE_BYTES = 8 * 1024 * 1024


class VoiceServer:
    """WebSocket server for native clients and the browser bridge.

    Phase 0 uses a loopback WebSocket with a bearer token. Named pipes
    (Windows) and Unix sockets (macOS/Linux) are added in phase 1.
    """

    def __init__(
        self,
        transcriber: Transcriber,
        host: str = "127.0.0.1",
        port: int = 0,
        token: str | None = None,
        server_version: str = "0.1.0",
        fa_post: bool = True,
    ) -> None:
        self.transcriber = transcriber
        self.host = host
        self.port = port
        self.token = token
        self.server_version = server_version
        self.fa_post = bool(fa_post)
        self._server: Any | None = None

    async def start(self) -> "VoiceServer":
        try:
            from websockets.asyncio.server import serve
        except ImportError as exc:
            raise RuntimeError(
                "websockets is required for the server; run: pip install -e '.[server]'"
            ) from exc

        preload_validator()

        self._server = await serve(
            self._handle,
            self.host,
            self.port,
            max_size=_MAX_MESSAGE_BYTES,
        )
        self.port = self._server.sockets[0].getsockname()[1]
        return self

    async def serve_forever(self) -> None:
        if self._server is None:
            raise RuntimeError("server is not started")
        await self._server.serve_forever()

    async def close(self) -> None:
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            self._server = None

    def _authorized(self, path: str, headers: Any) -> bool:
        if self.token:
            query = parse_qs(urlparse(path).query)
            supplied = query.get("token", [""])[0]
            if not secrets.compare_digest(supplied, self.token):
                return False

        origin = headers.get("Origin") if headers is not None else None
        if origin and not _LOCAL_ORIGIN.match(origin):
            return False

        return True

    async def _send(self, websocket: Any, message: dict) -> None:
        await websocket.send(dumps(message))

    async def _handle(self, websocket: Any) -> None:
        request = getattr(websocket, "request", None)
        path = getattr(request, "path", "")
        headers = getattr(request, "headers", None)

        if not self._authorized(path, headers):
            await websocket.close(code=1008, reason="auth failed")
            return

        session: DictationSession | None = None
        greeted = False

        try:
            async for raw in websocket:
                if isinstance(raw, (bytes, bytearray)):
                    if not greeted or session is None:
                        await self._send(
                            websocket,
                            error("INVALID_MESSAGE", "send hello and session.start first"),
                        )
                        continue
                    try:
                        session.push_audio(bytes(raw))
                    except SessionError as exc:
                        await self._send(
                            websocket,
                            error(
                                "INVALID_MESSAGE",
                                str(exc),
                                session_id=session.config.session_id,
                            ),
                        )
                    continue

                try:
                    message = validate_message(json.loads(raw))
                except (json.JSONDecodeError, ProtocolError) as exc:
                    code = getattr(exc, "code", "INVALID_MESSAGE")
                    await self._send(websocket, error(code, str(exc)))
                    continue

                type_ = message["type"]

                if type_ == "hello":
                    greeted = True
                    await self._send(websocket, hello_ok(self.server_version))
                    continue

                if type_ == "ping":
                    await self._send(websocket, pong())
                    continue

                if type_ == "session.start":
                    if not greeted:
                        await self._send(
                            websocket,
                            error("INVALID_MESSAGE", "send hello first"),
                        )
                        continue
                    if session is not None:
                        await self._send(
                            websocket,
                            error("INVALID_MESSAGE", "a session is already active"),
                        )
                        continue
                    session = DictationSession(
                        SessionConfig(
                            session_id=message["session_id"],
                            mode=message.get("mode", "dictation"),
                            language=message.get("language", "fa"),
                            post_process=self.fa_post,
                        ),
                        self.transcriber,
                    )
                    await self._send(
                        websocket, session_started(session.config.session_id)
                    )
                    continue

                if type_ == "session.stop":
                    if session is None or message["session_id"] != session.config.session_id:
                        await self._send(
                            websocket,
                            error("INVALID_MESSAGE", "unknown session_id"),
                        )
                        continue
                    try:
                        event = session.stop()
                    except SessionError as exc:
                        await self._send(
                            websocket,
                            error("INVALID_MESSAGE", str(exc), session_id=message["session_id"]),
                        )
                        session = None
                        continue
                    await self._send(websocket, event)
                    session = None
                    continue

                if type_ == "cancel":
                    if session is not None and message["session_id"] == session.config.session_id:
                        session.cancel()
                        session = None
                    await self._send(
                        websocket,
                        cancelled(message["session_id"], message.get("reason", "user")),
                    )
                    continue

                if type_ == "inject.report":
                    # The client performed injection; phase 0 only acknowledges silently.
                    continue

                await self._send(
                    websocket,
                    error("INVALID_MESSAGE", "unsupported message type: %s" % type_),
                )
        except Exception as exc:  # noqa: BLE001 - connection lifecycle
            LOG.debug("connection closed: %s", exc)
        finally:
            if session is not None:
                session.cancel()

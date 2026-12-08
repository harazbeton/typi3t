"""WebSocket client for the typi3t core."""

from __future__ import annotations

import asyncio
import json
import sys
import uuid
from contextlib import asynccontextmanager
from urllib.parse import quote

PROTOCOL_VERSION = 1


class CoreError(RuntimeError):
    """Raised when the core rejects a request or cannot be reached."""

    def __init__(self, code: str, message: str = "", retryable: bool = False) -> None:
        super().__init__("%s: %s" % (code, message) if message else code)
        self.code = code
        self.message = message
        self.retryable = retryable


class VoiceClient:
    """Send one batch utterance to the core and return the final transcript."""

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 8765,
        token: str = "",
        timeout: float = 20.0,
        client_name: str = "typi3t-windows",
        client_version: str = "0.1.0",
    ) -> None:
        self.host = host
        self.port = port
        self.token = token
        self.timeout = timeout
        self.client_name = client_name
        self.client_version = client_version

    @property
    def url(self) -> str:
        query = "?token=%s" % quote(self.token, safe="") if self.token else ""
        return "ws://%s:%d/%s" % (self.host, self.port, query)

    @asynccontextmanager
    async def _connection(self):
        try:
            from websockets.asyncio.client import connect
            from websockets.exceptions import ConnectionClosed, InvalidStatus
        except ImportError as exc:  # pragma: no cover - dependency is declared
            raise CoreError(
                "CLIENT_MISSING",
                "websockets is not installed; run: pip install -e clients/windows",
            ) from exc

        try:
            async with connect(
                self.url,
                open_timeout=self.timeout,
                close_timeout=2,
                max_size=8 * 1024 * 1024,
            ) as websocket:
                yield websocket
        except InvalidStatus as exc:
            raise CoreError("AUTH_FAILED", "the core rejected the connection") from exc
        except ConnectionClosed as exc:
            close = getattr(exc, "rcvd", None)
            code = getattr(close, "code", None) if close is not None else None
            if code in (1008, 1006):
                raise CoreError("AUTH_FAILED", "the core rejected the connection") from exc
            raise CoreError(
                "NETWORK_ERROR",
                "the connection to the core was closed (code %r)" % (code,),
            ) from exc
        except OSError as exc:
            raise CoreError(
                "NETWORK_ERROR",
                "cannot reach the core at %s: %s" % (self.url, exc),
            ) from exc

    async def _recv(self, websocket) -> dict:
        try:
            raw = await asyncio.wait_for(websocket.recv(), timeout=self.timeout)
        except asyncio.TimeoutError as exc:
            raise CoreError("ASR_TIMEOUT", "the core did not answer in time") from exc

        try:
            message = json.loads(raw)
        except (TypeError, json.JSONDecodeError) as exc:
            raise CoreError("INVALID_MESSAGE", "the core sent an invalid message") from exc

        if not isinstance(message, dict):
            raise CoreError("INVALID_MESSAGE", "the core sent a non-object message")
        return message

    @staticmethod
    def _raise_if_error(message: dict) -> None:
        if message.get("type") == "error":
            raise CoreError(
                str(message.get("code", "INVALID_MESSAGE")),
                str(message.get("message", "")),
                bool(message.get("retryable", False)),
            )

    async def _hello(self, websocket) -> dict:
        await websocket.send(
            json.dumps(
                {
                    "v": PROTOCOL_VERSION,
                    "type": "hello",
                    "client": {
                        "name": self.client_name,
                        "version": self.client_version,
                        "platform": sys.platform,
                    },
                }
            )
        )
        message = await self._recv(websocket)
        self._raise_if_error(message)
        if message.get("type") != "hello.ok":
            raise CoreError("INVALID_MESSAGE", "expected hello.ok from the core")
        return message

    async def handshake(self) -> dict:
        """Connect, send ``hello`` and return ``hello.ok``."""
        async with self._connection() as websocket:
            return await self._hello(websocket)

    def handshake_sync(self) -> dict:
        return asyncio.run(self.handshake())

    async def deliver(
        self,
        pcm: bytes,
        sample_rate: int = 16000,
        language: str = "fa",
        mode: str = "dictation",
        chunk_bytes: int = 3200,
        on_partial=None,
    ) -> dict:
        """Send a complete utterance and return the ``final`` event."""
        if not pcm:
            raise CoreError("INVALID_MESSAGE", "audio payload is empty")
        if len(pcm) % 2:
            raise CoreError("INVALID_MESSAGE", "PCM16 payload must have an even length")
        if chunk_bytes <= 0 or chunk_bytes % 2:
            raise CoreError("INVALID_MESSAGE", "chunk_bytes must be an even positive number")

        session_id = "win-" + uuid.uuid4().hex[:12]
        async with self._connection() as websocket:
            await self._hello(websocket)

            await websocket.send(
                json.dumps(
                    {
                        "v": PROTOCOL_VERSION,
                        "type": "session.start",
                        "session_id": session_id,
                        "mode": mode,
                        "language": language,
                        "audio": {
                            "codec": "pcm16",
                            "rate": sample_rate,
                            "channels": 1,
                            "frame_ms": 20,
                        },
                    }
                )
            )
            message = await self._recv(websocket)
            self._raise_if_error(message)
            if message.get("type") != "session.started":
                raise CoreError("INVALID_MESSAGE", "expected session.started from the core")

            for start in range(0, len(pcm), chunk_bytes):
                await websocket.send(pcm[start : start + chunk_bytes])

            await websocket.send(
                json.dumps(
                    {
                        "v": PROTOCOL_VERSION,
                        "type": "session.stop",
                        "session_id": session_id,
                    }
                )
            )

            while True:
                message = await self._recv(websocket)
                self._raise_if_error(message)
                if message.get("type") == "partial":
                    if on_partial is not None:
                        on_partial(message)
                    continue
                if message.get("type") == "final":
                    return message
                if message.get("type") == "cancelled":
                    raise CoreError("CANCELLED", "the core cancelled the session")
                raise CoreError(
                    "INVALID_MESSAGE",
                    "unexpected message from the core: %r" % (message.get("type"),),
                )

    def deliver_sync(self, *args, **kwargs) -> dict:
        return asyncio.run(self.deliver(*args, **kwargs))

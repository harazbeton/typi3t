import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "core"))

try:
    from websockets.asyncio.client import connect
except ImportError:  # pragma: no cover - optional dependency
    connect = None

from voicecore.asr import FakeTranscriber  # noqa: E402
from voicecore.server import VoiceServer  # noqa: E402


@unittest.skipIf(connect is None, "websockets is not installed")
class IpcTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.server = VoiceServer(FakeTranscriber("سلام علي"), token="secret")
        await self.server.start()

    async def asyncTearDown(self):
        await self.server.close()

    async def test_dictation_round_trip(self):
        url = "ws://127.0.0.1:%d/?token=secret" % self.server.port
        async with connect(url) as websocket:
            await websocket.send(
                json.dumps(
                    {
                        "v": 1,
                        "type": "hello",
                        "client": {"name": "test", "version": "0", "platform": "test"},
                    }
                )
            )
            hello = json.loads(await websocket.recv())
            self.assertEqual(hello["type"], "hello.ok")

            await websocket.send(
                json.dumps(
                    {
                        "v": 1,
                        "type": "session.start",
                        "session_id": "s-1",
                        "mode": "dictation",
                    }
                )
            )
            started = json.loads(await websocket.recv())
            self.assertEqual(started["type"], "session.started")

            await websocket.send(b"\x00\x00" * 16000)
            await websocket.send(
                json.dumps(
                    {
                        "v": 1,
                        "type": "session.stop",
                        "session_id": "s-1",
                    }
                )
            )
            final = json.loads(await websocket.recv())

        self.assertEqual(final["type"], "final")
        self.assertEqual(final["text"], "سلام علی")
        self.assertEqual(final["duration_ms"], 1000)

    async def test_rejects_missing_token(self):
        url = "ws://127.0.0.1:%d/" % self.server.port
        async with connect(url) as websocket:
            with self.assertRaises(Exception):
                await websocket.recv()


if __name__ == "__main__":
    unittest.main()

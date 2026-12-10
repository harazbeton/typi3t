import json
import socket
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "clients" / "windows"))

from typi3t_client import launcher  # noqa: E402


class FakeProcess:
    def __init__(self, code=None):
        self.code = code

    def poll(self):
        return self.code


class ConfigTests(unittest.TestCase):
    def test_ensure_token_creates_and_persists(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "client.json"
            data = {"port": 9000}
            token = launcher.ensure_token(data, path)
            self.assertTrue(token)
            saved = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(saved["token"], token)
            self.assertEqual(saved["port"], 9000)

            again = launcher.ensure_token(saved, path)
            self.assertEqual(again, token)

    def test_read_config_rejects_bad_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "client.json"
            path.write_text("{oops", encoding="utf-8")
            with self.assertRaises(SystemExit):
                launcher.read_config(path)

    def test_missing_config_is_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(launcher.read_config(Path(tmp) / "none.json"), {})


class ModelTests(unittest.TestCase):
    def test_valid_model_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            (path / "tokens.txt").write_text("a", encoding="utf-8")
            self.assertFalse(launcher.valid_model_dir(path))
            (path / "model.onnx").write_bytes(b"x")
            self.assertTrue(launcher.valid_model_dir(path))
            self.assertFalse(launcher.valid_model_dir(None))

    def test_explicit_model_dir_wins(self):
        data = {"model_dir": "C:/configured"}
        self.assertEqual(
            launcher.resolve_model_dir(data, "C:/explicit", Path("C:/app")),
            Path("C:/explicit"),
        )

    def test_configured_model_dir(self):
        data = {"model_dir": "C:/configured"}
        self.assertEqual(
            launcher.resolve_model_dir(data, None, Path("C:/app")),
            Path("C:/configured"),
        )

    def test_unset_model_dir_returns_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(launcher.resolve_model_dir({}, None, Path(tmp)))


class CommandTests(unittest.TestCase):
    def test_core_command_with_model(self):
        command = launcher.core_command(
            "shenava",
            "127.0.0.1",
            8765,
            "secret",
            Path("C:/models/shenava"),
            "C:/app/typi3t-core.exe",
        )
        self.assertEqual(command[:2], ["C:/app/typi3t-core.exe", "serve"])
        self.assertIn("--model-dir", command)
        self.assertEqual(command[-1], str(Path("C:/models/shenava")))

    def test_core_command_fake_has_no_model(self):
        command = launcher.core_command(
            "fake", "127.0.0.1", 8765, "t", None, "C:/core.exe"
        )
        self.assertNotIn("--model-dir", command)

    def test_client_command_passes_args(self):
        command = launcher.client_command(
            Path("C:/cfg.json"), ["run", "--mode", "toggle"], "C:/client.exe"
        )
        self.assertEqual(
            command,
            [
                "C:/client.exe",
                "--config",
                "C:\\cfg.json",
                "run",
                "--mode",
                "toggle",
            ],
        )

    def test_client_command_accepts_testbox(self):
        command = launcher.client_command(
            Path("C:/cfg.json"), ["testbox", "--mode", "toggle"], "C:/client.exe"
        )
        self.assertEqual(command[:4], ["C:/client.exe", "--config", "C:\\cfg.json", "testbox"])


class PortTests(unittest.TestCase):
    def test_wait_for_port_detects_exit(self):
        process = FakeProcess(code=1)
        self.assertFalse(
            launcher.wait_for_port("127.0.0.1", 1, process, timeout=0.5)
        )

    def test_port_open_with_listener(self):
        server = socket.socket()
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        port = server.getsockname()[1]
        try:
            self.assertTrue(launcher.port_open("127.0.0.1", port, timeout=1.0))
        finally:
            server.close()

    def test_wait_for_port_with_listener(self):
        server = socket.socket()
        server.bind(("127.0.0.1", 0))
        port = server.getsockname()[1]
        server.listen(1)
        try:
            self.assertTrue(
                launcher.wait_for_port("127.0.0.1", port, FakeProcess(), timeout=1.0)
            )
        finally:
            server.close()


if __name__ == "__main__":
    unittest.main()

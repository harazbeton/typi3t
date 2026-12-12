import argparse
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


class TinyAsrTests(unittest.TestCase):
    def test_valid_tinyasr_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            self.assertFalse(launcher.valid_tinyasr_dir(path))
            for name in ("tinyasr.dll", "en-fa.tzf"):
                (path / name).write_bytes(b"x")
            self.assertFalse(launcher.valid_tinyasr_dir(path))
            (path / "silero_vad.onnx").write_bytes(b"x")
            self.assertTrue(launcher.valid_tinyasr_dir(path))
            self.assertFalse(launcher.valid_tinyasr_dir(None))

    def test_explicit_tinyasr_dir_wins(self):
        data = {"tinyasr_dir": "C:/configured"}
        self.assertEqual(
            launcher.resolve_tinyasr_dir(data, "C:/explicit", Path("C:/app")),
            Path("C:/explicit"),
        )

    def test_configured_tinyasr_dir(self):
        data = {"tinyasr_dir": "C:/configured"}
        self.assertEqual(
            launcher.resolve_tinyasr_dir(data, None, Path("C:/app")),
            Path("C:/configured"),
        )

    def test_core_command_tinyasr(self):
        command = launcher.core_command(
            "tinyasr",
            "127.0.0.1",
            8765,
            "t",
            None,
            "C:/core.exe",
            tinyasr_dir=Path("C:/models/tinyasr"),
            beam=2,
            langs="fa",
        )
        self.assertIn("--tinyasr-dir", command)
        self.assertIn("--beam", command)
        self.assertEqual(command[command.index("--beam") + 1], "2")
        self.assertNotIn("--model-dir", command)

    def test_core_command_shenava_has_no_tinyasr_flags(self):
        command = launcher.core_command(
            "shenava", "127.0.0.1", 8765, "t", Path("C:/m"), "C:/core.exe"
        )
        self.assertNotIn("--tinyasr-dir", command)
        self.assertNotIn("--beam", command)


class BackendTests(unittest.TestCase):
    def test_cli_flag_wins(self):
        args = argparse.Namespace(backend="tinyasr")
        self.assertEqual(launcher._resolve_backend(args, {"backend": "shenava"}), "tinyasr")

    def test_config_is_used_when_no_flag(self):
        args = argparse.Namespace(backend=None)
        self.assertEqual(launcher._resolve_backend(args, {"backend": "tinyasr"}), "tinyasr")

    def test_default_is_shenava(self):
        args = argparse.Namespace(backend=None)
        self.assertEqual(launcher._resolve_backend(args, {}), "shenava")

    def test_unknown_config_value_falls_back(self):
        args = argparse.Namespace(backend=None)
        self.assertEqual(launcher._resolve_backend(args, {"backend": "nope"}), "shenava")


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

    def test_core_subcommand_forwards_transcribe(self):
        command = launcher.core_subcommand(
            "transcribe",
            ["lecture.wav", "--diarize"],
            "shenava",
            Path("C:/models/shenava"),
            "C:/app/typi3t-core.exe",
        )
        self.assertEqual(command[:2], ["C:/app/typi3t-core.exe", "transcribe"])
        self.assertIn("lecture.wav", command)
        self.assertIn("--diarize", command)
        self.assertIn("--model-dir", command)
        self.assertNotIn("serve", command)

    def test_core_subcommand_tinyasr_flags(self):
        command = launcher.core_subcommand(
            "bench",
            ["a.wav"],
            "tinyasr",
            None,
            "C:/core.exe",
            tinyasr_dir=Path("C:/models/tinyasr"),
            beam=2,
            langs="fa,en",
        )
        self.assertIn("--tinyasr-dir", command)
        self.assertIn("2", command)
        self.assertIn("fa,en", command)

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

    def test_client_command_accepts_every_subcommand(self):
        for name in launcher.CLIENT_SUBCOMMANDS:
            command = launcher.client_command(
                Path("C:/cfg.json"), [name], "C:/client.exe"
            )
            self.assertEqual(command[3], name)

    def test_unknown_first_argument_stays_a_run_argument(self):
        command = launcher.client_command(
            Path("C:/cfg.json"), ["--mode", "toggle"], "C:/client.exe"
        )
        self.assertEqual(command[3], "run")
        self.assertEqual(command[4:], ["--mode", "toggle"])

    def test_standalone_commands_need_no_core(self):
        self.assertIn("settings", launcher.CLIENT_STANDALONE)
        self.assertIn("devices", launcher.CLIENT_STANDALONE)
        self.assertNotIn("run", launcher.CLIENT_STANDALONE)
        self.assertNotIn("once", launcher.CLIENT_STANDALONE)
        # selftest pings the core, so it is not a standalone command.
        self.assertNotIn("selftest", launcher.CLIENT_STANDALONE)


class InstanceTests(unittest.TestCase):
    @unittest.skipUnless(sys.platform.startswith("win"), "windows only")
    def test_second_instance_is_rejected(self):
        name = "Local\\typi3t-test-mutex"
        first = launcher.acquire_single_instance(name)
        second = launcher.acquire_single_instance(name)
        self.assertTrue(first)
        self.assertIsNone(second)


class AutostartTests(unittest.TestCase):
    def test_enable_and_disable(self):
        from unittest import mock

        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict("os.environ", {"APPDATA": tmp}):
                path = launcher.autostart_path()
                self.assertEqual(path.parent.name, "Startup")
                self.assertEqual(path.name, "typi3t.cmd")
                written = launcher.enable_autostart()
                self.assertEqual(written, path)
                content = path.read_text(encoding="utf-8")
                self.assertIn("@echo off", content)
                self.assertIn("start", content)
                self.assertEqual(launcher.disable_autostart(), path)
                self.assertFalse(path.exists())
                self.assertIsNone(launcher.disable_autostart())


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

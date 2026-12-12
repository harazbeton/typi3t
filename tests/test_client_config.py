import sys
import tempfile
import unittest
from dataclasses import asdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "clients" / "windows"))

from typi3t_client.config import (  # noqa: E402
    ClientConfig,
    ConfigError,
    load_config,
    save_config,
)


class ConfigTests(unittest.TestCase):
    def test_defaults_when_file_is_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = load_config(Path(tmp) / "missing.json")
        self.assertEqual(config.hotkey, "ctrl+alt+space")
        self.assertEqual(config.hotkey_mode, "push-to-talk")
        self.assertTrue(config.streaming)
        self.assertEqual(config.port, 8765)

    def test_save_and_load_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "nested" / "client.json"
            original = ClientConfig(port=9000, hotkey="ctrl+shift+f9", language="en")
            saved = save_config(original, path)

            self.assertEqual(saved, path)
            loaded = load_config(path)

        self.assertEqual(asdict(loaded), asdict(original))

    def test_rejects_unknown_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "client.json"
            path.write_text('{"port": 9000, "nope": true}', encoding="utf-8")
            with self.assertRaises(ConfigError) as ctx:
                load_config(path)
        self.assertIn("nope", str(ctx.exception))

    def test_rejects_bad_port(self):
        with self.assertRaises(ConfigError):
            ClientConfig(port=70000).validate()

    def test_rejects_unknown_inject_method(self):
        with self.assertRaises(ConfigError):
            ClientConfig(inject_method="telepathy").validate()

    def test_rejects_unknown_hotkey_mode(self):
        with self.assertRaises(ConfigError):
            ClientConfig(hotkey_mode="shout").validate()

    def test_backend_defaults_to_shenava(self):
        self.assertEqual(ClientConfig().backend, "shenava")

    def test_rejects_unknown_backend(self):
        with self.assertRaises(ConfigError):
            ClientConfig(backend="whisper").validate()

    def test_accepts_tinyasr_settings(self):
        config = ClientConfig(
            backend="tinyasr",
            tinyasr_dir="C:/models/tinyasr",
            tinyasr_beam=2,
            tinyasr_langs="fa",
        )
        config.validate()
        self.assertEqual(config.backend, "tinyasr")

    def test_rejects_negative_tinyasr_beam(self):
        with self.assertRaises(ConfigError):
            ClientConfig(tinyasr_beam=-1).validate()

    def test_overlay_style_defaults_to_pill(self):
        self.assertEqual(ClientConfig().overlay_style, "pill")

    def test_rejects_unknown_overlay_style(self):
        with self.assertRaises(ConfigError):
            ClientConfig(overlay_style="glass").validate()

    def test_replacements_default_to_empty(self):
        self.assertEqual(ClientConfig().replacements, {})
        ClientConfig().validate()

    def test_rejects_bad_replacements(self):
        with self.assertRaises(ConfigError):
            ClientConfig(replacements=[["a", "b"]]).validate()
        with self.assertRaises(ConfigError):
            ClientConfig(replacements={"a": 1}).validate()
        with self.assertRaises(ConfigError):
            ClientConfig(replacements={"": "x"}).validate()

    def test_rejects_bad_stream_settings(self):
        with self.assertRaises(ConfigError):
            ClientConfig(stream_threshold=2.0).validate()
        with self.assertRaises(ConfigError):
            ClientConfig(stream_silence_seconds=0).validate()
        with self.assertRaises(ConfigError):
            ClientConfig(stream_min_seconds=5, stream_max_seconds=1).validate()

    def test_source_and_profile_defaults(self):
        config = ClientConfig()
        config.validate()
        self.assertEqual(config.capture_source, "microphone")
        self.assertEqual(config.profile, "normal")
        self.assertIsNone(config.system_device)

    def test_rejects_bad_source_and_profile(self):
        with self.assertRaises(ConfigError):
            ClientConfig(capture_source="screen").validate()
        with self.assertRaises(ConfigError):
            ClientConfig(profile="stadium").validate()
        with self.assertRaises(ConfigError):
            ClientConfig(system_device=3).validate()

    def test_rejects_invalid_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "client.json"
            path.write_text("{not json", encoding="utf-8")
            with self.assertRaises(ConfigError):
                load_config(path)


if __name__ == "__main__":
    unittest.main()

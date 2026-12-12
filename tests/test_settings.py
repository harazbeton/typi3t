import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "clients" / "windows"))

from typi3t_client.config import ClientConfig, ConfigError  # noqa: E402
from typi3t_client.settings import config_from_form  # noqa: E402


def form(**overrides):
    values = {
        "backend": "shenava",
        "model_dir": "C:/models/shenava",
        "tinyasr_dir": "",
        "tinyasr_beam": "4",
        "tinyasr_langs": "fa",
        "hotkey": "ctrl+alt+space",
        "hotkey_mode": "push-to-talk",
        "language": "fa",
        "device": "",
        "device_key": "",
        "prefer_wasapi": True,
        "capture_source": "microphone",
        "profile": "normal",
        "streaming": True,
        "preview": True,
        "inject_method": "sendinput",
        "overlay_style": "pill",
        "replacements": {},
    }
    values.update(overrides)
    return values


class ConfigFromFormTests(unittest.TestCase):
    def test_maps_all_fields(self):
        config = config_from_form(
            ClientConfig(),
            form(
                backend="tinyasr",
                tinyasr_dir="C:/models/tinyasr",
                tinyasr_beam="2",
                tinyasr_langs="fa,en",
                hotkey="ctrl+shift+f9",
                hotkey_mode="toggle",
                device="3",
                device_key="key",
                prefer_wasapi=False,
                capture_source="system",
                profile="classroom",
                preview=False,
                inject_method="clipboard",
                overlay_style="tk",
            ),
        )
        self.assertEqual(config.backend, "tinyasr")
        self.assertEqual(config.tinyasr_dir, "C:/models/tinyasr")
        self.assertEqual(config.tinyasr_beam, 2)
        self.assertEqual(config.tinyasr_langs, "fa,en")
        self.assertEqual(config.hotkey, "ctrl+shift+f9")
        self.assertEqual(config.hotkey_mode, "toggle")
        self.assertEqual(config.device, 3)
        self.assertEqual(config.device_key, "key")
        self.assertFalse(config.prefer_wasapi)
        self.assertEqual(config.capture_source, "system")
        self.assertEqual(config.profile, "classroom")
        self.assertFalse(config.preview)
        self.assertEqual(config.inject_method, "clipboard")
        self.assertEqual(config.overlay_style, "tk")

    def test_empty_optional_values_become_none(self):
        config = config_from_form(ClientConfig(), form(device="", model_dir="  "))
        self.assertIsNone(config.device)
        self.assertIsNone(config.model_dir)
        self.assertIsNone(config.device_key)

    def test_keeps_unrelated_fields(self):
        base = ClientConfig(port=9000, max_seconds=60.0)
        config = config_from_form(base, form())
        self.assertEqual(config.port, 9000)
        self.assertEqual(config.max_seconds, 60.0)

    def test_rejects_bad_numbers(self):
        for value in ("abc", "-1"):
            with self.assertRaises(ConfigError):
                config_from_form(ClientConfig(), form(tinyasr_beam=value))
        with self.assertRaises(ConfigError):
            config_from_form(ClientConfig(), form(device="microphone"))

    def test_rejects_unknown_choices(self):
        for key, value in (
            ("backend", "whisper"),
            ("hotkey_mode", "shout"),
            ("inject_method", "telepathy"),
            ("overlay_style", "blur"),
            ("capture_source", "television"),
            ("profile", "stadium"),
        ):
            with self.assertRaises(ConfigError):
                config_from_form(ClientConfig(), form(**{key: value}))

    def test_empty_source_and_profile_fall_back(self):
        config = config_from_form(
            ClientConfig(), form(capture_source=" ", profile="")
        )
        self.assertEqual(config.capture_source, "microphone")
        self.assertEqual(config.profile, "normal")

    def test_rejects_empty_hotkey(self):
        with self.assertRaises(ConfigError):
            config_from_form(ClientConfig(), form(hotkey="  "))

    def test_maps_replacements(self):
        rules = {"چت جی پی تی": "ChatGPT", "وی اس کد": "VS Code"}
        config = config_from_form(ClientConfig(), form(replacements=rules))
        self.assertEqual(config.replacements, rules)

    def test_rejects_bad_replacements(self):
        for value in (["a"], "a", {"a": 1}, {"": "x"}):
            with self.assertRaises(ConfigError):
                config_from_form(ClientConfig(), form(replacements=value))


if __name__ == "__main__":
    unittest.main()

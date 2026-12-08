"""Command line entry point for the typi3t Windows client."""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

from . import __version__
from .app import DictationApp
from .capture import CaptureError, MicRecorder, default_input_device, list_input_devices
from .config import ClientConfig, ConfigError, config_path, load_config, save_config
from .hotkey import HotkeyError, HotkeyListener
from .inject import InjectionError, inject_text
from .ipc import CoreError, VoiceClient


def _enable_utf8_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (ValueError, OSError):
                pass


def _client(config: ClientConfig) -> VoiceClient:
    return VoiceClient(
        host=config.host,
        port=config.port,
        token=config.token,
        client_version=__version__,
    )


def _cmd_config(args: argparse.Namespace) -> int:
    path = Path(args.config) if args.config else config_path()
    if args.init:
        config = ClientConfig()
        saved = save_config(config, path)
        print("config written to %s" % saved)
        return 0

    try:
        config = load_config(path)
    except ConfigError as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 2

    print("config: %s (%s)" % (path, "present" if path.is_file() else "defaults"))
    print("  host          = %s" % config.host)
    print("  port          = %s" % config.port)
    print("  token         = %s" % ("<set>" if config.token else "<empty>"))
    print("  hotkey        = %s" % config.hotkey)
    print("  language      = %s" % config.language)
    print("  sample_rate   = %s" % config.sample_rate)
    print("  device        = %s" % (config.device if config.device is not None else "<default>"))
    print("  inject_method = %s" % config.inject_method)
    print("  max_seconds   = %s" % config.max_seconds)
    return 0


def _cmd_devices(args: argparse.Namespace) -> int:
    _ = args
    try:
        devices = list_input_devices()
        default = default_input_device()
    except CaptureError as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 2

    if not devices:
        print("no input devices found")
        return 1

    default_index = default.index if default is not None else None
    for device in devices:
        marker = " (default)" if device.index == default_index else ""
        print(
            "[%d] %s%s  channels=%d  rate=%.0f"
            % (device.index, device.name, marker, device.channels, device.default_rate)
        )
    return 0


def _cmd_inject(args: argparse.Namespace) -> int:
    try:
        count = inject_text(args.text, method=args.method)
    except InjectionError as exc:
        print("error: %s (%s)" % (exc, exc.code), file=sys.stderr)
        return 1

    print("injected %d characters" % count)
    return 0


def _cmd_once(args: argparse.Namespace) -> int:
    try:
        config = load_config(args.config)
    except ConfigError as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 2

    seconds = max(0.5, float(args.seconds))
    recorder = MicRecorder(
        sample_rate=config.sample_rate,
        device=config.device if args.device is None else args.device,
        max_seconds=max(seconds + 5.0, config.max_seconds),
    )

    print("recording %.1fs from the default microphone..." % seconds)
    try:
        recorder.start()
    except CaptureError as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 2

    try:
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            time.sleep(min(0.25, max(0.0, deadline - time.monotonic())))
    except KeyboardInterrupt:
        print("\nstopped early")
    finally:
        try:
            pcm = recorder.stop()
        except CaptureError as exc:
            print("error: %s" % exc, file=sys.stderr)
            return 2

    if not pcm:
        print("error: no audio was captured", file=sys.stderr)
        return 1

    client = _client(config)
    try:
        event = client.deliver_sync(
            pcm,
            sample_rate=config.sample_rate,
            language=config.language,
        )
    except CoreError as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 1

    text = str(event.get("text") or "").strip()
    print(text)

    if args.inject and text:
        try:
            count = inject_text(text, method=args.method or config.inject_method)
        except InjectionError as exc:
            print("error: %s (%s)" % (exc, exc.code), file=sys.stderr)
            return 1
        print("injected %d characters" % count)

    return 0


def _cmd_run(args: argparse.Namespace) -> int:
    if os.name != "nt":
        print("error: the run command is only implemented on Windows", file=sys.stderr)
        return 2

    try:
        config = load_config(args.config)
    except ConfigError as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 2

    client = _client(config)
    try:
        hello = client.handshake_sync()
    except CoreError as exc:
        print("error: cannot reach the core: %s" % exc, file=sys.stderr)
        print("hint: start it with: python -m voicecore serve --port %d" % config.port, file=sys.stderr)
        return 1

    capabilities = ", ".join((hello.get("server") or {}).get("capabilities", []))
    print(
        "core: %s (capabilities: %s)"
        % ((hello.get("server") or {}).get("version"), capabilities),
        flush=True,
    )

    app = DictationApp(config, client=client)

    def toggle() -> None:
        app.toggle()

    listener = HotkeyListener(config.hotkey, toggle)
    try:
        listener.start()
    except HotkeyError as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 1

    print(
        "READY hotkey=%s core=%s:%d inject=%s"
        % (config.hotkey, config.host, config.port, config.inject_method),
        flush=True,
    )
    print("press the hotkey to start/stop dictation, Ctrl+C to quit", flush=True)

    try:
        while True:
            time.sleep(0.5)
    except KeyboardInterrupt:
        print("\nstopping")
    finally:
        listener.stop()
        app.cancel()
    return 0


def _cmd_selftest(args: argparse.Namespace) -> int:
    failures = 0

    def report(name: str, ok: bool, detail: str = "") -> None:
        nonlocal failures
        print("%s %s%s" % ("PASS" if ok else "FAIL", name, (": " + detail) if detail else ""))
        if not ok:
            failures += 1

    report("windows", os.name == "nt", os.name)

    try:
        import sounddevice

        report("sounddevice", True, sounddevice.__version__)
    except ImportError:
        report("sounddevice", False, "not installed")

    try:
        devices = list_input_devices()
        report("microphones", bool(devices), "%d input device(s)" % len(devices))
    except CaptureError as exc:
        report("microphones", False, str(exc))

    if os.name == "nt":
        try:
            from . import inject as inject_module

            inject_module._libs()
            report("sendinput", True)
        except Exception as exc:  # noqa: BLE001 - diagnostics only
            report("sendinput", False, str(exc))
    else:
        report("sendinput", False, "Windows only")

    try:
        config = load_config(args.config)
        report("config", True, str(args.config or config_path()))
    except ConfigError as exc:
        report("config", False, str(exc))
        config = ClientConfig()

    try:
        hello = _client(config).handshake_sync()
        report("core", True, str((hello.get("server") or {}).get("version")))
    except CoreError as exc:
        report("core", False, "%s (start it with: python -m voicecore serve)" % exc)

    print("selftest: %s" % ("PASS" if failures == 0 else "%d failure(s)" % failures))
    return 0 if failures == 0 else 1


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="typi3t-client", description="typi3t Windows client")
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("--config", default=None, help="path to client.json")
    subparsers = parser.add_subparsers(dest="command", required=True)

    run = subparsers.add_parser("run", help="listen for the hotkey and dictate")
    run.set_defaults(func=_cmd_run)

    once = subparsers.add_parser("once", help="record N seconds, transcribe, optionally inject")
    once.add_argument("--seconds", type=float, default=3.0)
    once.add_argument("--device", type=int, default=None)
    once.add_argument("--inject", action="store_true", help="type the transcript into the focused field")
    once.add_argument("--method", choices=("sendinput", "clipboard"), default=None)
    once.set_defaults(func=_cmd_once)

    devices = subparsers.add_parser("devices", help="list microphones")
    devices.set_defaults(func=_cmd_devices)

    inject = subparsers.add_parser("inject", help="type text into the focused field")
    inject.add_argument("text")
    inject.add_argument("--method", choices=("sendinput", "clipboard"), default="sendinput")
    inject.set_defaults(func=_cmd_inject)

    selftest = subparsers.add_parser("selftest", help="check the client environment")
    selftest.set_defaults(func=_cmd_selftest)

    config = subparsers.add_parser("config", help="show or create the client config")
    config.add_argument("--init", action="store_true", help="write a default config file")
    config.set_defaults(func=_cmd_config)

    return parser


def main(argv: list[str] | None = None) -> int:
    _enable_utf8_console()
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())

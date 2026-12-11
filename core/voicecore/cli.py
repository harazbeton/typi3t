"""Command line entry point for the typi3t core."""

from __future__ import annotations

import argparse
import asyncio
import json
import secrets
import sys

from . import __version__
from .asr import (
    AsrError,
    AsrUnavailable,
    FakeTranscriber,
    ShenavaTranscriber,
    TinyAsrTranscriber,
)
from .audio import WavError, load_wav
from .protocol import dumps, final
from .text import normalize_persian, post_process


def _enable_utf8_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (ValueError, OSError):
                pass


def _add_backend_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--backend",
        choices=("fake", "shenava", "tinyasr"),
        default="fake",
        help="ASR backend (default: fake)",
    )
    parser.add_argument(
        "--text",
        default="سلام، این یک تست است.",
        help="fixed transcript for the fake backend",
    )
    parser.add_argument(
        "--model-dir",
        default=None,
        help="Shenava model directory (model.onnx + tokens.txt)",
    )
    parser.add_argument(
        "--tinyasr-dir",
        default=None,
        help="tinyasr directory (tinyasr.dll + en-fa.tzf + silero_vad.onnx)",
    )
    parser.add_argument(
        "--beam",
        type=int,
        default=4,
        help="tinyasr beam width (0 default, 1 greedy; default: 4)",
    )
    parser.add_argument(
        "--langs",
        default="fa",
        help="tinyasr languages, comma separated (default: fa; 'fa,en' lets it pick)",
    )
    parser.add_argument(
        "--threads",
        type=int,
        default=4,
        help="thread count for the ASR backend (default: 4)",
    )
    parser.add_argument(
        "--no-fa-post",
        action="store_true",
        help="disable Persian post-processing (numbers, می/نمی joining)",
    )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="typi3t",
        description="typi3t local voice core",
    )
    parser.add_argument("--version", action="version", version=__version__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    transcribe = subparsers.add_parser(
        "transcribe",
        help="transcribe a WAV file and print the text",
    )
    transcribe.add_argument("wav", help="path to a PCM WAV file")
    _add_backend_options(transcribe)
    transcribe.add_argument(
        "--json",
        action="store_true",
        help="print a protocol final event instead of plain text",
    )

    serve = subparsers.add_parser(
        "serve",
        help="run the local WebSocket bridge",
    )
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=0)
    serve.add_argument(
        "--token",
        default=None,
        help="bearer token (default: generated and printed)",
    )
    _add_backend_options(serve)

    bench = subparsers.add_parser(
        "bench",
        help="measure transcription latency on a WAV file",
    )
    bench.add_argument("wav", help="path to a PCM WAV file")
    _add_backend_options(bench)
    bench.add_argument("--iterations", type=int, default=5)
    bench.add_argument("--warmup", type=int, default=1)
    bench.add_argument("--json", action="store_true")

    return parser


def _make_transcriber(args: argparse.Namespace):
    if args.backend == "fake":
        return FakeTranscriber(args.text)

    if args.backend == "tinyasr":
        if not args.tinyasr_dir:
            raise SystemExit("--tinyasr-dir is required for the tinyasr backend")
        return TinyAsrTranscriber(
            args.tinyasr_dir,
            num_threads=args.threads,
            beam=args.beam,
            languages=args.langs,
        )

    if not args.model_dir:
        raise SystemExit("--model-dir is required for the shenava backend")
    return ShenavaTranscriber(args.model_dir, num_threads=args.threads)


def _cmd_transcribe(args: argparse.Namespace) -> int:
    clip = load_wav(args.wav)
    transcriber = _make_transcriber(args)
    try:
        text = normalize_persian(transcriber.transcribe(clip))
        if not args.no_fa_post:
            text = post_process(text)
    finally:
        transcriber.close()

    if args.json:
        print(dumps(final("cli", segment=0, text=text, duration_ms=clip.duration_ms)))
    else:
        print(text)
    return 0


def _cmd_bench(args: argparse.Namespace) -> int:
    from .bench import run_benchmark

    clip = load_wav(args.wav)
    transcriber = _make_transcriber(args)
    try:
        result = run_benchmark(
            clip,
            transcriber,
            iterations=args.iterations,
            warmup=args.warmup,
        )
    finally:
        transcriber.close()

    if args.json:
        print(json.dumps(result.to_dict(), ensure_ascii=False))
    else:
        print(
            "%s: p50=%.1fms p95=%.1fms (audio=%dms) -> %s"
            % (
                result.backend,
                result.p50_ms,
                result.p95_ms,
                result.audio_ms,
                result.text,
            )
        )
    return 0


def _cmd_serve(args: argparse.Namespace) -> int:
    from .server import VoiceServer

    token = args.token if args.token is not None else secrets.token_urlsafe(24)
    transcriber = _make_transcriber(args)
    server = VoiceServer(
        transcriber,
        host=args.host,
        port=args.port,
        token=token,
        fa_post=not args.no_fa_post,
    )

    async def run() -> None:
        await server.start()
        try:
            print(
                "READY ws://%s:%d/?token=%s" % (server.host, server.port, token),
                flush=True,
            )
            await server.serve_forever()
        finally:
            await server.close()
            transcriber.close()

    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        return 0
    return 0


def main(argv: list[str] | None = None) -> int:
    _enable_utf8_console()
    parser = _build_parser()
    args = parser.parse_args(argv)

    try:
        if args.command == "transcribe":
            return _cmd_transcribe(args)
        if args.command == "serve":
            return _cmd_serve(args)
        if args.command == "bench":
            return _cmd_bench(args)
    except (WavError, AsrUnavailable) as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 2
    except AsrError as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 1

    parser.print_help()
    return 1

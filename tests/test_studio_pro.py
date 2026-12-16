import http.cookiejar
import json
import os
import re
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "core"))
sys.path.insert(0, str(ROOT / "clients" / "windows"))

from typi3t_client.config import ClientConfig, save_config  # noqa: E402
from typi3t_client.webui import dubbing, tools  # noqa: E402
from typi3t_client.webui import tts as tts_engines  # noqa: E402
from typi3t_client.webui.server import WebShell  # noqa: E402
from typi3t_client.webui.studio import StudioStore  # noqa: E402
from typi3t_client.webui.translate import (  # noqa: E402
    TranslateSettings,
    translate_lines,
)


class NumberedProvider(BaseHTTPRequestHandler):
    """OpenAI-compatible stub that answers numbered subtitle batches."""

    def log_message(self, *args):  # noqa: D401 - silence the test log
        return

    def do_POST(self):  # noqa: N802 - http.server API
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            payload = json.loads(raw.decode("utf-8"))
        except ValueError:
            payload = {}
        text = ""
        for message in reversed(payload.get("messages") or []):
            if message.get("role") == "user":
                text = str(message.get("content") or "")
                break
        self.server.calls.append(text)
        if getattr(self.server, "broken", False):
            content = "EN: " + text.replace("\n", " ")
        else:
            lines = []
            for line in text.splitlines():
                match = re.match(r"^\[(\d+)\]\s*(.*)$", line.strip())
                if match:
                    lines.append("[%s] EN: %s" % (match.group(1), match.group(2)))
            content = "\n".join(lines) if lines else "EN: " + text
        body = json.dumps(
            {
                "choices": [
                    {"index": 0, "message": {"role": "assistant", "content": content}}
                ]
            },
            ensure_ascii=False,
        ).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class ProviderServer:
    def __init__(self):
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), NumberedProvider)
        self.httpd.calls = []
        self.httpd.broken = False
        self.thread = threading.Thread(
            target=self.httpd.serve_forever,
            kwargs={"poll_interval": 0.05},
            daemon=True,
        )

    @property
    def base_url(self) -> str:
        return "http://127.0.0.1:%d/v1" % self.httpd.server_address[1]

    def start(self):
        self.thread.start()
        return self

    def stop(self):
        self.httpd.shutdown()
        self.httpd.server_close()


def sample_wav(path: Path, seconds: float = 2.4) -> Path:
    rate = 16000
    frames = bytearray()
    for index in range(int(rate * seconds)):
        value = int(6000 * ((index // 40) % 2 * 2 - 1))
        frames.extend(int(value).to_bytes(2, "little", signed=True))
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(bytes(frames))
    return path


class TranslateLinesTests(unittest.TestCase):
    def setUp(self):
        self.server = ProviderServer().start()
        self.addCleanup(self.server.stop)
        self.settings = TranslateSettings(
            provider="custom",
            base_url=self.server.base_url,
            model="fake",
            source="fa",
            target="en",
            timeout=10,
        )

    def test_batches_numbered_segments_in_one_request(self):
        result = translate_lines(["یک", "دو", "سه"], self.settings, batch_size=20)
        self.assertEqual(result, ["EN: یک", "EN: دو", "EN: سه"])
        self.assertEqual(len(self.server.httpd.calls), 1)

    def test_splits_batches_by_size(self):
        result = translate_lines(
            ["الف", "ب", "پ"], self.settings, batch_size=2
        )
        self.assertEqual(result, ["EN: الف", "EN: ب", "EN: پ"])
        self.assertEqual(len(self.server.httpd.calls), 2)
        self.assertIn("[1] الف\n[2] ب", self.server.httpd.calls[0])
        self.assertEqual(self.server.httpd.calls[1], "[1] پ")

    def test_broken_numbering_retries_each_line_alone(self):
        self.server.httpd.broken = True
        result = translate_lines(["یک", "دو"], self.settings, batch_size=20)
        self.assertEqual(result, ["EN: یک", "EN: دو"])
        self.assertEqual(len(self.server.httpd.calls), 3)


class DubbingMathTests(unittest.TestCase):
    def test_fit_speed_clamps_to_the_documented_range(self):
        self.assertEqual(dubbing.fit_speed(0.5, 2.0), 1.0)
        self.assertEqual(dubbing.fit_speed(1.5, 1.0), 1.35)
        self.assertEqual(dubbing.fit_speed(3.0, 1.0), 1.35)
        self.assertAlmostEqual(dubbing.fit_speed(1.2, 1.0), 1.2)
        self.assertEqual(dubbing.fit_speed(0, 1), 1.0)

    def test_mix_places_clips_at_their_start_times(self):
        np = dubbing._numpy()
        rate = dubbing.SAMPLE_RATE
        clip = np.ones(int(rate * 0.5), dtype=np.float32) * 0.4
        track = dubbing.mix_timeline(
            [{"start": 1.0, "samples": clip}], duration=2.0, original=None
        )
        self.assertEqual(track.shape, (int(2.0 * rate), 2))
        self.assertEqual(float(np.max(np.abs(track[: rate // 2]))), 0.0)
        self.assertGreater(float(np.max(np.abs(track[rate + 200 : rate + 2000]))), 0.2)
        self.assertAlmostEqual(float(track[-10, 0]), 0.0, places=4)
        self.assertLessEqual(float(np.max(np.abs(track))), 0.98)

    def test_sidechain_ducking_ducks_only_under_speech(self):
        np = dubbing._numpy()
        rate = dubbing.SAMPLE_RATE
        original = np.full((rate * 2, 2), 0.4, dtype=np.float32)
        clip = np.ones(int(rate * 0.5), dtype=np.float32) * 0.2
        track = dubbing.mix_timeline(
            [{"start": 1.0, "samples": clip}],
            duration=2.0,
            original=original,
            duck=0.15,
        )
        self.assertEqual(track.shape, (rate * 2, 2))
        # Far from speech the original stays at full level.
        self.assertAlmostEqual(float(track[100, 0]), 0.4, places=3)
        # Under the speech clip it is ducked to 15% underneath the voice.
        under = float(track[int(1.25 * rate), 0])
        self.assertAlmostEqual(under, 0.4 * 0.15 + 0.2, places=2)
        # Constant attenuation stays available with sidechain=False.
        flat = dubbing.mix_timeline(
            [],
            duration=1.0,
            original=np.full((rate, 2), 0.4, dtype=np.float32),
            duck=0.15,
            sidechain=False,
        )
        self.assertAlmostEqual(float(flat[100, 0]), 0.4 * 0.15, places=4)

    def test_write_and_read_wav_round_trip(self):
        np = dubbing._numpy()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "tone.wav"
            samples = np.zeros((dubbing.SAMPLE_RATE, 2), dtype=np.float32)
            samples[:, 0] = 0.25
            dubbing.write_wav(path, samples)
            self.assertAlmostEqual(dubbing.wav_duration(path), 1.0, places=2)
            mono, rate = dubbing.read_wav_mono(path)
            self.assertEqual(rate, dubbing.SAMPLE_RATE)
            self.assertAlmostEqual(float(mono[100]), 0.125, places=2)


class StudioWorkerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.directory = Path(self.tmp.name)
        self.config_file = self.directory / "client.json"
        save_config(ClientConfig(backend="fake"), self.config_file)
        self.store = StudioStore(self.config_file)

    def make_job(self, name="memo.wav", segments=None):
        job = self.store.new_job(name)
        source = sample_wav(self.directory / ("src-" + name))
        job.path.write_bytes(source.read_bytes())
        self.store.finish_upload(job)
        if segments is not None:
            job.segments = segments
        return job

    def wait(self, identifier, timeout=20):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            job = self.store.get(identifier)
            if job is not None and job.status != "running":
                return job
            time.sleep(0.05)
        self.fail("job did not finish in time")

    def test_translation_worker_fills_segments(self):
        server = ProviderServer().start()
        self.addCleanup(server.stop)
        job = self.make_job(
            segments=[
                {"start": 0.0, "end": 1.0, "speaker": None, "text": "سلام", "translation": ""},
                {"start": 1.0, "end": 2.0, "speaker": None, "text": "دنیا", "translation": ""},
            ]
        )
        settings = TranslateSettings(
            provider="custom",
            base_url=server.base_url,
            model="fake",
            source="fa",
            target="en",
            timeout=10,
        )
        self.store.start_translation(job.id, "en", settings=settings, force=True)
        finished = self.wait(job.id)
        self.assertEqual(finished.status, "done", finished.error)
        self.assertEqual(
            [segment["translation"] for segment in finished.segments],
            ["EN: سلام", "EN: دنیا"],
        )
        self.assertEqual(finished.translation, "EN: سلام\nEN: دنیا")
        self.assertEqual(len(server.httpd.calls), 1)

    def test_dub_worker_mixes_tts_into_wav(self):
        job = self.make_job(
            segments=[
                {"start": 0.0, "end": 1.0, "speaker": "1", "text": "سلام", "translation": ""},
                {"start": 1.2, "end": 2.0, "speaker": "2", "text": "دنیا", "translation": ""},
            ]
        )
        calls = []

        def fake_synthesize(text, out, engine="sapi", voice="", speed=1.0, timeout=0):
            calls.append({"text": text, "voice": voice, "speed": speed})
            dubbing.write_wav(out, dubbing._numpy().ones(4410, dtype="float32") * 0.3)
            return out

        with mock.patch.object(tts_engines, "synthesize", fake_synthesize), mock.patch.object(
            tools, "ffmpeg_path", return_value=None
        ):
            self.store.start_dubbing(
                job.id,
                {"engine": "sapi", "mode": "replace", "fit": True, "voices": {"1": "VoiceA"}},
            )
            finished = self.wait(job.id)
        self.assertEqual(finished.status, "done", finished.error)
        self.assertTrue(finished.dub.get("wav"))
        wav = Path(finished.dub["wav"])
        self.assertTrue(wav.is_file())
        self.assertGreater(dubbing.wav_duration(wav), 2.0)
        self.assertEqual(len(finished.dub["segments"]), 2)
        self.assertEqual(calls[0]["voice"], "VoiceA")
        self.assertEqual(finished.dub["segments"][0]["voice"], "VoiceA")
        self.assertEqual(finished.dub["mp3"], "")

    def test_export_all_writes_every_artifact(self):
        job = self.make_job(
            "talk.wav",
            segments=[
                {
                    "start": 0.0,
                    "end": 1.0,
                    "speaker": None,
                    "text": "سلام",
                    "translation": "Hello",
                }
            ],
        )
        dub_wav = self.directory / "dub.wav"
        dub_mp3 = self.directory / "dub.mp3"
        dub_video = self.directory / "dub.mp4"
        for path in (dub_wav, dub_mp3, dub_video):
            path.write_bytes(b"data")
        job.dub = {
            "wav": str(dub_wav),
            "mp3": str(dub_mp3),
            "video": str(dub_video),
            "ready": True,
        }
        result = self.store.export_all(job, folder=self.directory / "out")
        names = sorted(Path(item).name for item in result["files"])
        self.assertEqual(
            names,
            sorted(
                [
                    "talk.txt",
                    "talk.md",
                    "talk.srt",
                    "talk.vtt",
                    "talk.json",
                    "talk.docx",
                    "talk.translated.txt",
                    "talk.translated.md",
                    "talk.translated.srt",
                    "talk.translated.vtt",
                    "talk.translated.docx",
                    "talk.bilingual.srt",
                    "talk.dub.wav",
                    "talk.dub.mp3",
                    "talk.dubbed.mp4",
                ]
            ),
        )
        out = self.directory / "out"
        self.assertTrue((out / "talk.docx").read_bytes().startswith(b"PK"))
        self.assertIn("سلام", (out / "talk.md").read_text(encoding="utf-8"))
        bilingual = (out / "talk.bilingual.srt").read_text(encoding="utf-8")
        self.assertIn("سلام", bilingual)
        self.assertIn("Hello", bilingual)
        self.assertIn("Hello", (out / "talk.translated.srt").read_text(encoding="utf-8"))
        self.assertIn("-->", (out / "talk.srt").read_text(encoding="utf-8"))
        payload = json.loads((out / "talk.json").read_text(encoding="utf-8"))
        self.assertEqual(payload["segments"][0]["translation"], "Hello")


class StudioProWebTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.directory = Path(self.tmp.name)
        self.config_file = self.directory / "client.json"
        save_config(ClientConfig(backend="fake"), self.config_file)
        self.shell = WebShell(self.config_file, idle_seconds=300, close_grace=2).start()
        self.addCleanup(self.shell.stop)
        self.base = "http://127.0.0.1:%d" % self.shell.port
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.jar)
        )
        self.opener.open(self.base + "/?t=" + quote(self.shell.token), timeout=5)

    def get(self, path, headers=None):
        request = urllib.request.Request(self.base + path, headers=headers or {})
        return self.opener.open(request, timeout=10)

    def post(self, path, body):
        request = urllib.request.Request(
            self.base + path,
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        return self.opener.open(request, timeout=20)

    def upload(self, path: Path, name: str) -> dict:
        request = urllib.request.Request(
            self.base + "/api/studio/upload?name=" + quote(name),
            data=path.read_bytes(),
            headers={"Content-Type": "application/octet-stream"},
            method="POST",
        )
        return json.loads(self.opener.open(request, timeout=20).read().decode("utf-8"))

    def test_export_endpoint_writes_to_chosen_folder(self):
        wav = sample_wav(self.directory / "src.wav")
        job = self.upload(wav, "lesson.wav")["job"]
        folder = self.directory / "bundle"
        response = json.loads(
            self.post(
                "/api/studio/export",
                {
                    "id": job["id"],
                    "folder": str(folder),
                    "segments": [
                        {
                            "start": 0,
                            "end": 1,
                            "text": "سلام",
                            "translation": "Hello",
                        }
                    ],
                },
            )
            .read()
            .decode("utf-8")
        )
        self.assertTrue(response["ok"])
        self.assertTrue((folder / "lesson.txt").is_file())
        self.assertTrue((folder / "lesson.vtt").is_file())
        self.assertTrue((folder / "lesson.translated.srt").is_file())
        self.assertFalse((folder / "lesson.dub.wav").exists())

    def test_save_supports_vtt_and_translation(self):
        wav = sample_wav(self.directory / "src.wav")
        job = self.upload(wav, "lesson.wav")["job"]
        target = self.directory / "sub.vtt"
        with mock.patch(
            "typi3t_client.webui.server.save_file", return_value=str(target)
        ):
            response = json.loads(
                self.post(
                    "/api/studio/save",
                    {
                        "id": job["id"],
                        "format": "vtt",
                        "lang": "translation",
                        "segments": [
                            {
                                "start": 0,
                                "end": 1,
                                "text": "سلام",
                                "translation": "Hello",
                            }
                        ],
                    },
                )
                .read()
                .decode("utf-8")
            )
        self.assertTrue(response["ok"])
        content = target.read_text(encoding="utf-8")
        self.assertTrue(content.startswith("WEBVTT"))
        self.assertIn("Hello", content)

    def test_translate_endpoint_updates_timed_segments(self):
        server = ProviderServer().start()
        self.addCleanup(server.stop)
        wav = sample_wav(self.directory / "src.wav")
        job = self.upload(wav, "lesson.wav")["job"]
        stored = self.shell.studio.get(job["id"])
        stored.segments = [
            {"start": 0.0, "end": 1.0, "speaker": None, "text": "سلام", "translation": ""},
            {"start": 1.0, "end": 2.0, "speaker": None, "text": "دنیا", "translation": ""},
        ]
        self.shell.translate.settings = TranslateSettings(
            provider="custom",
            base_url=server.base_url,
            model="fake",
            source="fa",
            target="fa",
            timeout=10,
        )
        started = json.loads(
            self.post(
                "/api/studio/translate",
                {
                    "id": job["id"],
                    "target": "en",
                    "glossary": "سلام = Hi",
                },
            )
            .read()
            .decode("utf-8")
        )
        self.assertEqual(started["job"]["status"], "running")
        latest = None
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            latest = json.loads(
                self.get("/api/studio/job?id=" + quote(job["id"]))
                .read()
                .decode("utf-8")
            )["job"]
            if latest["status"] != "running":
                break
            time.sleep(0.05)
        self.assertEqual(latest["status"], "done", latest.get("error"))
        self.assertEqual(
            [segment["translation"] for segment in latest["segments"]],
            ["EN: سلام", "EN: دنیا"],
        )
        self.assertEqual(latest["target"], "en")
        self.assertEqual(latest["glossary"], "سلام = Hi")
        self.assertEqual(self.shell.translate.settings.target, "en")

    def test_quality_endpoint_reports_issue_counts(self):
        wav = sample_wav(self.directory / "src.wav")
        job = self.upload(wav, "lesson.wav")["job"]
        response = json.loads(
            self.post(
                "/api/studio/quality",
                {
                    "id": job["id"],
                    "segments": [
                        {"start": 0, "end": 0.5, "text": "ا" * 80},
                        {"start": 0.2, "end": 0.6, "text": "سلام"},
                    ],
                },
            )
            .read()
            .decode("utf-8")
        )
        self.assertTrue(response["ok"])
        report = response["report"]
        self.assertFalse(report["ok"])
        self.assertIn("cps_high", report["counts"])
        self.assertIn("overlap", report["counts"])

    def test_save_supports_docx_and_markdown(self):
        wav = sample_wav(self.directory / "src.wav")
        job = self.upload(wav, "lesson.wav")["job"]
        segments = [
            {"start": 0, "end": 1, "text": "سلام", "translation": "Hello"}
        ]
        for fmt in ("docx", "md"):
            target = self.directory / ("sub." + fmt)
            with mock.patch(
                "typi3t_client.webui.server.save_file", return_value=str(target)
            ):
                response = json.loads(
                    self.post(
                        "/api/studio/save",
                        {
                            "id": job["id"],
                            "format": fmt,
                            "segments": segments,
                        },
                    )
                    .read()
                    .decode("utf-8")
                )
            self.assertTrue(response["ok"], response)
            content = target.read_bytes()
            if fmt == "docx":
                self.assertTrue(content.startswith(b"PK"))
            else:
                self.assertIn("سلام", content.decode("utf-8"))

    def test_tools_status_and_install_guard(self):
        status = json.loads(self.get("/api/tools").read().decode("utf-8"))
        self.assertTrue(status["ok"])
        self.assertIn("available", status["ffmpeg"])
        self.assertRegex(status["download"]["sha256"], r"^[0-9a-f]{64}$")
        self.assertRegex(status["download"]["url"], r"^https://")

        fake = self.directory / "ffmpeg.exe"
        fake.write_bytes(b"stub")
        with mock.patch.dict(
            os.environ,
            {
                "TYPI3T_FFMPEG": str(fake),
                "TYPI3T_TOOLS_DIR": str(self.directory / "tools"),
            },
        ):
            info = json.loads(self.get("/api/tools").read().decode("utf-8"))
            self.assertTrue(info["ffmpeg"]["available"])
            with self.assertRaises(urllib.error.HTTPError) as caught:
                self.post("/api/tools/install", {})
            self.assertEqual(caught.exception.code, 400)

    def test_source_endpoint_is_only_for_video_jobs(self):
        wav = sample_wav(self.directory / "src.wav")
        job = self.upload(wav, "clip.wav")["job"]
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.get("/api/studio/source?id=" + quote(job["id"]))
        self.assertEqual(caught.exception.code, 404)

    def test_open_folder_rejects_export_path_traversal(self):
        response = json.loads(
            self.post("/api/open-folder", {"key": "exports:../../"})
            .read()
            .decode("utf-8")
        )
        self.assertFalse(response["ok"])
        self.assertEqual(response["error"], "folder not found")

    def test_source_endpoint_serves_video_with_ranges(self):
        store = self.shell.studio
        job = store.new_job("clip.mp4")
        job.path.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"x" * 4096)
        asr = sample_wav(self.directory / "asr.wav")
        job.kind = "video"
        job.source = str(job.path)
        job.file = str(asr)
        job.status = "done"
        job.duration = 2.4
        response = self.get(
            "/api/studio/source?id=" + quote(job.id),
            headers={"Range": "bytes=0-99"},
        )
        self.assertEqual(response.status, 206)
        self.assertEqual(len(response.read()), 100)
        self.assertIn("video/mp4", response.headers.get("Content-Type"))


if __name__ == "__main__":
    unittest.main()

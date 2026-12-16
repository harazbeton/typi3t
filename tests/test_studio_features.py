import io
import json
import re
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "core"))
sys.path.insert(0, str(ROOT / "clients" / "windows"))

from typi3t_client.config import ClientConfig, save_config  # noqa: E402
from typi3t_client.webui import documents, dubbing, subtitles, textguard  # noqa: E402
from typi3t_client.webui import tts as tts_engines  # noqa: E402
from typi3t_client.webui import tools  # noqa: E402
from typi3t_client.webui.studio import StudioError, StudioStore  # noqa: E402
from typi3t_client.webui.translate import (  # noqa: E402
    TranslateSettings,
    parse_glossary,
    translate_lines,
)


class CaptureProvider(BaseHTTPRequestHandler):
    """Stub provider that records request payloads and echoes numbered lines."""

    def log_message(self, *args):
        return

    def do_POST(self):  # noqa: N802 - http.server API
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            payload = json.loads(raw.decode("utf-8"))
        except ValueError:
            payload = {}
        self.server.payloads.append(payload)
        user = ""
        for message in reversed(payload.get("messages") or []):
            if message.get("role") == "user":
                user = str(message.get("content") or "")
                break
        lines = []
        for line in user.splitlines():
            match = re.match(r"^\[(\d+)\]\s*(.*)$", line.strip())
            if match:
                lines.append("[%s] EN: %s" % (match.group(1), match.group(2)))
        content = "\n".join(lines) if lines else "EN: " + user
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


def start_provider():
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), CaptureProvider)
    httpd.payloads = []
    thread = threading.Thread(
        target=httpd.serve_forever,
        kwargs={"poll_interval": 0.05},
        daemon=True,
    )
    thread.start()
    return httpd


class TranslatePromptTests(unittest.TestCase):
    def setUp(self):
        self.httpd = start_provider()
        self.addCleanup(self._stop)
        self.settings = TranslateSettings(
            provider="custom",
            base_url="http://127.0.0.1:%d/v1" % self.httpd.server_address[1],
            model="fake",
            source="fa",
            target="en",
            timeout=10,
        )

    def _stop(self):
        self.httpd.shutdown()
        self.httpd.server_close()

    def test_glossary_budget_and_context_go_into_system_prompt(self):
        result = translate_lines(
            ["سلام دنیا"],
            self.settings,
            budgets=[25],
            glossary="سلام => Hello\nدنیا: World",
            context="Lesson about greetings.",
        )
        self.assertEqual(result, ["EN: سلام دنیا"])
        self.assertEqual(len(self.httpd.payloads), 1)
        messages = self.httpd.payloads[0]["messages"]
        system = messages[0]["content"]
        self.assertIn("Glossary", system)
        self.assertIn("سلام => Hello; دنیا => World", system)
        self.assertIn("Approximate character budget", system)
        self.assertIn("1: 25", system)
        self.assertIn("Lesson about greetings.", system)
        # The numbered user line itself stays clean for reliable parsing.
        self.assertEqual(messages[1]["content"], "[1] سلام دنیا")

    def test_omitting_hints_keeps_the_original_prompt(self):
        translate_lines(["سلام"], self.settings)
        system = self.httpd.payloads[0]["messages"][0]["content"]
        self.assertNotIn("Glossary", system)
        self.assertNotIn("Context", system)
        self.assertNotIn("budget", system.lower())

    def test_parse_glossary_accepts_common_separators(self):
        pairs = parse_glossary(
            "# comment\nAPI -> رابط برنامه‌نویسی\nسلام = Hello\nbad line"
        )
        self.assertEqual(
            pairs,
            [("API", "رابط برنامه‌نویسی"), ("سلام", "Hello")],
        )
        self.assertEqual(parse_glossary({"a": "b"}), [("a", "b")])
        self.assertEqual(parse_glossary([("x", "y"), {"source": "p", "target": "q"}]), [("x", "y"), ("p", "q")])
        self.assertEqual(parse_glossary(""), [])


class SubtitleTests(unittest.TestCase):
    def test_wrap_text_respects_width_and_splits_long_words(self):
        text = "سلام این یک آزمایش کوتاه است"
        lines = subtitles.wrap_text(text, max_chars=12, max_lines=2)
        self.assertTrue(all(len(line) <= 12 for line in lines))
        self.assertEqual(" ".join(lines).split(), text.split())
        hard = subtitles.wrap_text("ا" * 30, max_chars=10)
        self.assertEqual(hard, ["ا" * 10, "ا" * 10, "ا" * 10])

    def test_build_srt_splits_long_segments_and_stays_monotonic(self):
        style = subtitles.SubtitleStyle(max_chars=25, max_lines=2)
        segments = [
            {
                "start": 0.0,
                "end": 6.0,
                "speaker": "1",
                "text": "این یک جمله بسیار طولانی است که باید به چندین زیرنویس تقسیم شود تا خواندن آن راحت باشد.",
            }
        ]
        cues = subtitles.format_cues(segments, "text", style)
        self.assertGreaterEqual(len(cues), 2)
        self.assertEqual(cues[0]["start"], 0.0)
        self.assertAlmostEqual(cues[-1]["end"], 6.0, places=2)
        for previous, current in zip(cues, cues[1:]):
            self.assertLessEqual(previous["end"], current["start"] + 0.001)
        for cue in cues:
            self.assertLessEqual(len(cue["lines"]), 2)
            self.assertTrue(all(len(line) <= 25 for line in cue["lines"]))
        self.assertTrue(cues[0]["lines"][0].startswith("گوینده 1: "))
        srt = subtitles.build_srt(segments, "text", style)
        parsed = subtitles.parse_srt(srt)
        self.assertEqual(len(parsed), len(cues))
        self.assertIn("جمله", parsed[0]["text"])

    def test_quality_report_flags_length_speed_timing(self):
        report = subtitles.quality_report(
            [
                {"start": 0.0, "end": 1.0, "text": "ا" * 100},
                {"start": 0.5, "end": 0.7, "text": "سلام"},
                {"start": 2.0, "end": 12.0, "text": "سلام دنیا"},
            ]
        )
        self.assertFalse(report["ok"])
        counts = report["counts"]
        self.assertGreaterEqual(counts.get("too_long", 0), 1)
        self.assertGreaterEqual(counts.get("cps_high", 0), 1)
        self.assertGreaterEqual(counts.get("overlap", 0), 1)
        self.assertGreaterEqual(counts.get("too_short", 0), 1)
        self.assertGreaterEqual(counts.get("too_long_duration", 0), 1)
        clean = subtitles.quality_report(
            [{"start": 0.0, "end": 2.0, "text": "سلام دنیا"}]
        )
        self.assertTrue(clean["ok"])
        self.assertEqual(clean["cues"], 1)

    def test_parse_subtitles_handles_vtt_speaker_tags_and_roundtrip(self):
        vtt = (
            "WEBVTT\n\n"
            "1\n00:00:01.000 --> 00:00:03.500\n<v Ali><b>سلام</b> دنیا\n\n"
            "2\n00:01:00.000 --> 00:01:02.250\nHello\n"
        )
        parsed = subtitles.parse_vtt(vtt)
        self.assertEqual(len(parsed), 2)
        self.assertEqual(parsed[0]["text"], "سلام دنیا")
        self.assertAlmostEqual(parsed[0]["start"], 1.0, places=2)
        self.assertAlmostEqual(parsed[1]["end"], 62.25, places=2)
        rebuilt = subtitles.build_vtt(parsed, "text")
        self.assertEqual(len(subtitles.parse_vtt(rebuilt)), 2)

    def test_bilingual_srt_contains_source_and_translation(self):
        text = subtitles.build_bilingual_srt(
            [
                {
                    "start": 0.0,
                    "end": 2.0,
                    "text": "سلام",
                    "translation": "Hello",
                }
            ]
        )
        self.assertIn("سلام", text)
        self.assertIn("Hello", text)
        self.assertEqual(len(subtitles.parse_srt(text)), 1)


class TextGuardTests(unittest.TestCase):
    def test_normalizes_arabic_variants_and_spacing(self):
        self.assertEqual(
            textguard.normalize_persian("سلام يک  كلمه ، خوب"), "سلام یک کلمه، خوب"
        )

    def test_collapses_word_and_phrase_loops_but_keeps_emphasis(self):
        self.assertEqual(textguard.collapse_repeats("سلام سلام سلام دنیا"), "سلام دنیا")
        self.assertEqual(
            textguard.collapse_repeats("این را این را این را ببین"), "این را ببین"
        )
        self.assertEqual(
            textguard.collapse_repeats("خیلی خیلی خوب است"), "خیلی خیلی خوب است"
        )

    def test_guard_text_drops_stray_cyrillic_noise(self):
        self.assertEqual(
            textguard.guard_text("سلام привет دنیا", drop_noise=True),
            "سلام دنیا",
        )
        self.assertEqual(textguard.guard_text("  "), "")
        self.assertEqual(
            textguard.guard_segments([{"text": "سلام سلام سلام"}])[0]["text"],
            "سلام",
        )


class DocumentTests(unittest.TestCase):
    def test_markdown_has_timestamps_speakers_and_duration(self):
        text = documents.build_markdown(
            "lesson",
            [
                {
                    "start": 65.0,
                    "end": 70.0,
                    "speaker": "1",
                    "text": "سلام <دنیا>",
                }
            ],
            "text",
            duration=125.0,
        )
        self.assertIn("# lesson", text)
        self.assertIn("[01:05]", text)
        self.assertIn("گوینده 1:", text)
        self.assertIn("02:05", text)

    def test_docx_is_a_valid_rtl_package_with_escaped_text(self):
        data = documents.build_docx(
            "lesson",
            [{"start": 1.0, "end": 2.0, "speaker": "2", "text": "سلام <دنیا>"}],
            "text",
            duration=2.0,
        )
        self.assertTrue(data.startswith(b"PK"))
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            names = set(archive.namelist())
            self.assertIn("word/document.xml", names)
            self.assertIn("[Content_Types].xml", names)
            xml = archive.read("word/document.xml").decode("utf-8")
        self.assertIn("<w:bidi/>", xml)
        self.assertIn("سلام &lt;دنیا&gt;", xml)
        self.assertIn("گوینده 2:", xml)


class DubbingExtraTests(unittest.TestCase):
    def test_fit_speed_range_speeds_long_and_slows_short(self):
        self.assertEqual(dubbing.fit_speed_range(1.5, 1.0), 1.35)
        self.assertEqual(dubbing.fit_speed_range(0.5, 1.0), 0.9)
        self.assertEqual(dubbing.fit_speed_range(0.8, 1.0), 0.9)
        self.assertEqual(dubbing.fit_speed_range(0.95, 1.0), 0.95)
        self.assertEqual(dubbing.fit_speed_range(0, 1), 1.0)

    def test_timing_report_counts_overflow_and_limited_speed(self):
        report = dubbing.timing_report(
            [
                {
                    "index": 0,
                    "start": 0.0,
                    "end": 1.0,
                    "natural": 1.4,
                    "window": 1.0,
                    "speed": 1.35,
                    "overflow": True,
                },
                {
                    "index": 1,
                    "start": 1.0,
                    "end": 2.0,
                    "natural": 1.35,
                    "window": 1.0,
                    "speed": 1.35,
                    "overflow": False,
                },
            ],
            total_duration=2.5,
        )
        self.assertEqual(report["total"], 2)
        self.assertEqual(len(report["overflow"]), 1)
        self.assertEqual(report["speed_limited"], 1)
        self.assertEqual(report["duration"], 2.5)

    def test_normalize_loudness_boosts_quiet_and_caps_peak(self):
        np = dubbing._numpy()
        quiet = np.full((dubbing.SAMPLE_RATE, 2), 0.02, dtype=np.float32)
        boosted = dubbing.normalize_loudness(quiet)
        self.assertLessEqual(float(np.max(np.abs(boosted))), 0.98 + 1e-6)
        active = float(np.sqrt(np.mean(np.square(boosted))))
        self.assertAlmostEqual(active, dubbing.TARGET_RMS, places=2)
        loud = np.full((dubbing.SAMPLE_RATE, 2), 0.9, dtype=np.float32)
        shaped = dubbing.normalize_loudness(loud)
        self.assertLessEqual(float(np.max(np.abs(shaped))), 0.98 + 1e-6)

    def test_render_video_keeps_original_as_second_track(self):
        import subprocess

        commands = []

        def fake_run(command, **kwargs):
            commands.append(command)
            Path(command[-1]).write_bytes(b"mp4")
            return subprocess.CompletedProcess(command, 0, "", "")

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            source = base / "src.mp4"
            wav = base / "dub.wav"
            target = base / "out.mp4"
            source.write_bytes(b"x")
            wav.write_bytes(b"w")
            with mock.patch.object(dubbing.subprocess, "run", side_effect=fake_run):
                result = dubbing.render_video(
                    source, wav, target, "ffmpeg", dub_lang="fa"
                )
            self.assertEqual(result, target)
            command = commands[0]
            self.assertIn("0:a:0?", command)
            self.assertIn("1:a:0", command)
            self.assertIn("language=fa", command)
            self.assertIn("default", command)
            self.assertIn("-metadata:s:a:1", command)
            self.assertIn("language=fa", command)
            position = command.index("-disposition:a:1")
            self.assertEqual(command[position + 1], "default")


class StudioExtraTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.directory = Path(self.tmp.name)
        self.config_file = self.directory / "client.json"
        save_config(ClientConfig(backend="fake"), self.config_file)
        self.store = StudioStore(self.config_file)

    def wait(self, identifier, timeout=20):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            job = self.store.get(identifier)
            if job is not None and job.status != "running":
                return job
            time.sleep(0.05)
        self.fail("job did not finish in time")

    def test_subtitle_upload_is_parsed_and_not_transcribed(self):
        job = self.store.new_job("lesson.srt")
        job.path.write_text(
            "1\n00:00:01,000 --> 00:00:03,500\nسلام سلام سلام\n\n"
            "2\n00:00:04,000 --> 00:00:06,000\nدنیا\n",
            encoding="utf-8",
        )
        finished = self.store.finish_upload(job)
        self.assertEqual(finished.kind, "subtitle")
        self.assertEqual(finished.duration, 6.0)
        self.assertEqual([item["text"] for item in finished.segments], ["سلام", "دنیا"])
        payload = self.store.payload(finished)
        self.assertFalse(payload["has_audio"])
        self.assertTrue(payload["has_source"])
        with self.assertRaises(StudioError):
            self.store.start_transcription(finished.id)

    def test_translation_uses_glossary_budgets_and_stores_it(self):
        httpd = start_provider()
        try:
            job = self.store.new_job("lesson.srt")
            job.path.write_text(
                "1\n00:00:00,000 --> 00:00:02,000\nسلام\n\n"
                "2\n00:00:02,000 --> 00:00:04,000\nدنیا\n",
                encoding="utf-8",
            )
            self.store.finish_upload(job)
            settings = TranslateSettings(
                provider="custom",
                base_url="http://127.0.0.1:%d/v1" % httpd.server_address[1],
                model="fake",
                source="fa",
                target="en",
                timeout=10,
            )
            self.store.start_translation(
                job.id,
                "en",
                settings=settings,
                force=True,
                glossary="سلام => Hello",
            )
            finished = self.wait(job.id)
            self.assertEqual(finished.status, "done", finished.error)
            self.assertEqual(finished.glossary, "سلام = Hello")
            self.assertEqual(
                [item["translation"] for item in finished.segments],
                ["EN: سلام", "EN: دنیا"],
            )
            system = httpd.payloads[0]["messages"][0]["content"]
            self.assertIn("سلام => Hello", system)
            self.assertIn("Approximate character budget", system)
            self.assertIn("Media: lesson.srt", system)
        finally:
            httpd.shutdown()
            httpd.server_close()

    def test_dub_worker_reports_timing_and_normalizes(self):
        job = self.store.new_job("memo.wav")
        job.path.write_bytes(b"RIFF")
        import wave

        with wave.open(str(job.path), "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(16000)
            handle.writeframes(b"\x00\x00" * 32000)
        self.store.finish_upload(job)
        job.segments = [
            {"start": 0.0, "end": 1.0, "speaker": "1", "text": "سلام", "translation": ""},
            {"start": 1.0, "end": 2.0, "speaker": "1", "text": "دنیا", "translation": ""},
        ]

        def fake_synthesize(text, out, engine="sapi", voice="", speed=1.0, timeout=0):
            dubbing.write_wav(out, dubbing._numpy().full(22050, 0.05, dtype="float32"))
            return out

        with mock.patch.object(tts_engines, "synthesize", fake_synthesize), mock.patch.object(
            tools, "ffmpeg_path", return_value=None
        ):
            self.store.start_dubbing(
                job.id, {"engine": "piper", "mode": "replace", "fit": True}
            )
            finished = self.wait(job.id)
        self.assertEqual(finished.status, "done", finished.error)
        dub = finished.dub
        self.assertTrue(dub["sidechain"])
        self.assertTrue(dub["loudnorm"])
        self.assertEqual(dub["timing"]["total"], 2)
        self.assertEqual(len(dub["segments"]), 2)
        self.assertIn("window", dub["segments"][0])
        samples, rate = dubbing.read_wav_mono(dub["wav"])
        self.assertLessEqual(float(abs(samples).max()), 0.98 + 1e-6)
        self.assertGreater(float(abs(samples).max()), 0.11)
        payload = self.store.payload(finished)
        self.assertIn("timing", payload["dub"])
        self.assertEqual(payload["glossary"], "")


if __name__ == "__main__":
    unittest.main()

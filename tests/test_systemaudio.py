import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "clients" / "windows"))

from typi3t_client import systemaudio  # noqa: E402
from typi3t_client.capture import CaptureError  # noqa: E402
from typi3t_client.systemaudio import (  # noqa: E402
    SystemAudioRecorder,
    find_loopback,
    float_frames_to_pcm16,
)


def _numpy():
    try:
        import numpy
    except ImportError:  # pragma: no cover - declared dependency
        raise unittest.SkipTest("numpy is not installed")
    return numpy


class ConversionTests(unittest.TestCase):
    def test_stereo_is_averaged(self):
        np = _numpy()
        frames = np.array([[1.0, -1.0], [0.5, 0.5]], dtype=np.float32)
        pcm = float_frames_to_pcm16(frames, 2)
        self.assertEqual(len(pcm), 4)
        values = np.frombuffer(pcm, dtype="<i2")
        self.assertEqual(list(values), [0, 16383])

    def test_mono_is_kept(self):
        np = _numpy()
        frames = np.array([[0.25], [-0.25]], dtype=np.float32)
        values = np.frombuffer(float_frames_to_pcm16(frames, 1), dtype="<i2")
        self.assertEqual(list(values), [8191, -8191])

    def test_clips_loud_samples(self):
        np = _numpy()
        frames = np.array([[4.0, 4.0], [-4.0, -4.0]], dtype=np.float32)
        values = np.frombuffer(float_frames_to_pcm16(frames, 2), dtype="<i2")
        self.assertEqual(list(values), [32767, -32767])

    def test_empty_frames(self):
        np = _numpy()
        self.assertEqual(float_frames_to_pcm16(np.zeros((0, 2), dtype=np.float32), 2), b"")

    def test_flat_buffer_is_treated_as_mono(self):
        np = _numpy()
        values = np.frombuffer(
            float_frames_to_pcm16(np.array([0.5, 0.5], dtype=np.float32), 2), dtype="<i2"
        )
        self.assertEqual(list(values), [16383, 16383])


class _FakeStream:
    def __init__(self, frames, peak=0.5):
        self.frames = frames
        self.peak = peak

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def record(self, numframes=None):
        np = _numpy()
        return np.full((numframes or self.frames, 2), self.peak, dtype=np.float32)


class _FakeMic:
    def __init__(self, name, isloopback=True, recorder=None):
        self.name = name
        self.isloopback = isloopback
        self._recorder = recorder

    def recorder(self, **_kwargs):
        if self._recorder is not None:
            return self._recorder
        return _FakeStream(1600)


class _FakeSoundcard:
    def __init__(self, mics, speaker=None):
        self._mics = mics
        self._speaker = speaker or mics[0]

    def all_microphones(self, include_loopback=False):
        return list(self._mics)

    def default_speaker(self):
        return self._speaker


class RecorderTests(unittest.TestCase):
    def setUp(self):
        self._original = systemaudio._soundcard

    def tearDown(self):
        systemaudio._soundcard = self._original

    def test_records_until_the_cap(self):
        mics = [_FakeMic("Speakers (Fake)")]
        systemaudio._soundcard = lambda: _FakeSoundcard(mics)
        recorder = SystemAudioRecorder(max_seconds=0.5, block_ms=20)
        recorder.start()
        deadline = time.monotonic() + 2.0
        while not recorder.overflowed and time.monotonic() < deadline:
            time.sleep(0.005)
        pcm = recorder.stop()
        self.assertEqual(len(pcm), 16000)  # 0.5 s at 16 kHz, 2 bytes
        self.assertEqual(recorder.device_name, "Speakers (Fake)")
        self.assertTrue(recorder.overflowed)
        self.assertFalse(recorder.recording)
        self.assertAlmostEqual(recorder.level, 0.5, places=2)

    def test_uses_the_named_output(self):
        mics = [_FakeMic("Speakers A"), _FakeMic("Speakers B")]
        systemaudio._soundcard = lambda: _FakeSoundcard(mics)
        self.assertEqual(find_loopback("b").name, "Speakers B")
        self.assertEqual(find_loopback(None).name, "Speakers A")

    def test_start_failure_is_reported(self):
        class BrokenMic(_FakeMic):
            def recorder(self, **_kwargs):
                raise RuntimeError("device busy")

        mics = [BrokenMic("Speakers")]
        systemaudio._soundcard = lambda: _FakeSoundcard(mics)
        recorder = SystemAudioRecorder()
        with self.assertRaises(CaptureError):
            recorder.start()

    def test_cancel_keeps_nothing(self):
        systemaudio._soundcard = lambda: _FakeSoundcard([_FakeMic("Speakers")])
        recorder = SystemAudioRecorder(max_seconds=1.0)
        recorder.start()
        recorder.cancel()
        self.assertEqual(recorder.pending(), b"")
        with self.assertRaises(CaptureError):
            recorder.stop()

    def test_no_loopback_device(self):
        systemaudio._soundcard = lambda: _FakeSoundcard([_FakeMic("Mic", isloopback=False)])
        with self.assertRaises(CaptureError):
            find_loopback(None)


if __name__ == "__main__":
    unittest.main()

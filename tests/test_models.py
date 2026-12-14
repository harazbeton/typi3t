import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "clients" / "windows"))

from typi3t_client.webui import models  # noqa: E402


class ModelCheckTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.target = Path(self.tmp.name) / "tinyasr"

    def test_missing_files_need_an_install(self):
        result = models.check("tinyasr", self.target)
        self.assertFalse(result["installed"])
        self.assertTrue(result["update_available"])
        self.assertEqual(len(result["missing"]), len(models.TINYASR["files"]))
        self.assertEqual(result["error"], "")

    def test_partial_files_are_still_an_update(self):
        self.target.mkdir(parents=True)
        (self.target / "tinyasr.dll").write_bytes(b"x")
        result = models.check("tinyasr", self.target)
        self.assertFalse(result["installed"])
        self.assertTrue(result["update_available"])
        self.assertEqual(result["local_bytes"], 1)

    def test_unknown_kind_is_reported_not_raised(self):
        result = models.check("magic", self.target)
        self.assertIn("مدل ناشناخته", result["error"])

    def test_assert_kind_and_start_install_guard(self):
        self.assertEqual(models.assert_kind("shenava"), "shenava")
        with self.assertRaises(models.ModelError):
            models.assert_kind("magic")
        with self.assertRaises(models.ModelError):
            models.start_install("magic", self.target)

    def test_job_snapshot_is_a_copy(self):
        snapshot = models.job_snapshot()
        snapshot["state"] = "changed"
        self.assertNotEqual(models.job_snapshot()["state"], "changed")


if __name__ == "__main__":
    unittest.main()

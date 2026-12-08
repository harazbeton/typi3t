import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "clients" / "windows"))

from typi3t_client.controller import DictationController  # noqa: E402


class SlowApp:
    def __init__(self, delay: float = 0.0, status: str = "done") -> None:
        self.delay = delay
        self.status = status
        self.calls = 0
        self.cancelled = False
        self.last_text = ""
        self.last_status = "idle"

    def toggle(self) -> str:
        self.calls += 1
        time.sleep(self.delay)
        self.last_text = "سلام دنیا"
        self.last_status = self.status
        return self.status

    def cancel(self) -> None:
        self.cancelled = True

    @property
    def level(self) -> float:
        return 0.5


class ControllerTests(unittest.TestCase):
    def _controller(self, app):
        results = []
        controller = DictationController(
            app,
            on_result=lambda status, text: results.append((status, text)),
            log=lambda _message: None,
        )
        return controller.start(), results

    def test_runs_toggle_and_reports_result(self):
        controller, results = self._controller(SlowApp())

        self.assertTrue(controller.request_toggle())
        self.assertTrue(controller.wait_idle(5))
        self.assertEqual(results, [("done", "سلام دنیا")])

        controller.shutdown()

    def test_rejects_second_request_while_pending(self):
        app = SlowApp(delay=0.25)
        controller, results = self._controller(app)

        self.assertTrue(controller.request_toggle())
        self.assertFalse(controller.request_toggle())
        self.assertTrue(controller.wait_idle(5))
        self.assertEqual(app.calls, 1)
        self.assertEqual(len(results), 1)

        controller.shutdown()

    def test_shutdown_cancels_app_and_stops(self):
        app = SlowApp()
        controller, results = self._controller(app)

        controller.shutdown()
        self.assertTrue(app.cancelled)
        self.assertFalse(controller.request_toggle())

    def test_level_is_proxied(self):
        controller, _results = self._controller(SlowApp())
        self.assertEqual(controller.level, 0.5)
        controller.shutdown()


if __name__ == "__main__":
    unittest.main()

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "clients" / "windows"))

from typi3t_client import pill  # noqa: E402


class GeometryTests(unittest.TestCase):
    def test_centered_above_the_bottom_edge(self):
        x, y, width, height = pill.pill_geometry(1920, 1080, 1.0)
        self.assertEqual(width, pill.LOGICAL_WIDTH)
        self.assertEqual(height, pill.LOGICAL_HEIGHT)
        self.assertEqual(x, (1920 - width) // 2)
        self.assertEqual(y, 1080 - height - (pill.LOGICAL_MARGIN + pill.LOGICAL_BOTTOM_EXTRA))

    def test_scales_with_dpi(self):
        _x, _y, width, height = pill.pill_geometry(2560, 1440, 1.5)
        self.assertEqual(width, int(round(pill.LOGICAL_WIDTH * 1.5)))
        self.assertEqual(height, int(round(pill.LOGICAL_HEIGHT * 1.5)))

    def test_never_negative(self):
        x, y, _width, _height = pill.pill_geometry(200, 100, 1.0)
        self.assertGreaterEqual(x, 0)
        self.assertGreaterEqual(y, 0)


@unittest.skipUnless(pill.available(), "Pillow + numpy are required")
class RenderTests(unittest.TestCase):
    def test_size_and_alpha(self):
        image = pill.render_pill("recording", "سلام", level=0.5, elapsed=2.0)
        self.assertEqual(image.size, (pill.LOGICAL_WIDTH, pill.LOGICAL_HEIGHT))
        self.assertEqual(image.mode, "RGBA")
        # Rounded corners stay transparent; the middle is a solid glass card.
        self.assertEqual(image.getpixel((0, 0))[3], 0)
        self.assertEqual(image.getpixel((pill.LOGICAL_WIDTH - 1, 0))[3], 0)
        self.assertGreater(image.getpixel((pill.LOGICAL_WIDTH // 2, pill.LOGICAL_HEIGHT // 2))[3], 200)

    def test_dot_colour_follows_state(self):
        def dot(state):
            image = pill.render_pill(state, "", scale=1.0)
            return image.getpixel((pill.LOGICAL_PAD + pill.DOT_RADIUS, pill.DOT_CY))

        self.assertGreater(dot("recording")[0], 200)  # red
        self.assertGreater(dot("done")[1], 150)  # green
        self.assertNotEqual(dot("recording"), dot("done"))

    def test_backdrop_image_is_accepted(self):
        from PIL import Image

        backdrop = Image.new("RGB", (pill.LOGICAL_WIDTH, pill.LOGICAL_HEIGHT), (10, 20, 30))
        image = pill.render_pill("processing", "", backdrop=backdrop)
        self.assertEqual(image.size, (pill.LOGICAL_WIDTH, pill.LOGICAL_HEIGHT))

    def test_premultiplied_bytes(self):
        from PIL import Image

        image = Image.new("RGBA", (2, 1), (255, 128, 0, 0))
        image.putpixel((1, 0), (255, 128, 0, 255))
        data = pill._premultiplied_bgra(image)
        self.assertEqual(len(data), 8)
        # Fully transparent pixels carry no colour.
        self.assertEqual(data[0:3], b"\x00\x00\x00")
        # BGRA order: blue, green, red, alpha.
        self.assertEqual(data[4:8], bytes((0, 128, 255, 255)))


class SignatureTests(unittest.TestCase):
    def test_available_is_boolean(self):
        self.assertIsInstance(pill.available(), bool)


if __name__ == "__main__":
    unittest.main()

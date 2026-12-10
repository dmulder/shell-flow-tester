import base64
import io
import unittest

from PIL import Image

from lab import RATINGS, build_cases, report

from terminal_io import Input, Layout, draw_image, kitty_image, quadrant_cell
from wire import FRAME_LENGTH, INPUT, KEY, PRESS, RELEASE, FrameReader, PageItem, pack_screen, unpack_screen


class IoTests(unittest.TestCase):
    def test_partial_frames_and_latest_frame(self):
        reader = FrameReader()
        frame = FRAME_LENGTH.pack(3) + b"one" + FRAME_LENGTH.pack(3) + b"two"
        self.assertIsNone(reader.feed(frame[:6]))
        self.assertEqual(reader.feed(frame[6:]), b"two")
        with self.assertRaises(ValueError):
            reader.feed(FRAME_LENGTH.pack(0))

    def test_page_text_cannot_write_terminal_escape_sequences(self):
        framed = pack_screen(b"", [("text", "Sample\x1b[2J\r\nNext", False, "", None, None, 0, 0, ""),
                                   ("field", "Label\u202e", True, "before\x1b[Hafter",
                                    (500, 400), (50, 100), 60, 90, "rgb(0, 0, 0)")])
        update = FrameReader().feed(framed)
        self.assertEqual(unpack_screen(update), (
            b"", (PageItem("text", "Sample [2J  Next", False, "", None, None),
                  PageItem("field", "Label ", True, "before [Hafter", (500, 400), (50, 100), 60, 90, "rgb(0, 0, 0)")),
            b"",
        ))

    def test_split_mouse_sequence_keyboard_and_quit(self):
        mouse = Input()
        layout = Layout.fit(100, 34, 8, 16)
        self.assertEqual((layout.left, layout.top, layout.cols, layout.rows), (0, 2, 100, 30))
        self.assertFalse(mouse.feed(b"\x1b[<0;11;", layout, 0.0))
        self.assertEqual(mouse.feed(b"9M\x1b[<0;11;9mT", layout, 0.04),
                         INPUT.pack(PRESS, 1, 84, 104) + INPUT.pack(RELEASE, 1, 84, 104) +
                         INPUT.pack(KEY, 0, 0, ord("T")))
        self.assertFalse(mouse.feed(b"\x11", layout, 0.05))
        self.assertTrue(mouse.done)

    def test_releases_drag_outside_the_preview(self):
        mouse = Input()
        layout = Layout.fit(100, 34, 8, 16)
        mouse.feed(b"\x1b[<0;11;9M", layout, 0.0)
        self.assertEqual(mouse.feed(b"\x1b[<0;11;34m", layout, 0.01),
                         INPUT.pack(RELEASE, 1, 84, 479))

    def test_kitty_uses_inline_graphics_chunks(self):
        png = b"example" * 1000
        result = kitty_image(png, Layout.fit(100, 34, 8, 16))
        chunks = [block.split(b";", 1)[1] for block in result.split(b"\x1b_G")[2:]]
        self.assertEqual(base64.b64decode(b"".join(chunk.removesuffix(b"\x1b\\") for chunk in chunks)), png)
        self.assertTrue(all(len(chunk) <= 4098 for chunk in chunks))

    def test_lab_intercepts_rating_keys_and_reports_partial_runs(self):
        keyboard = Input(lab_mode=True)
        self.assertFalse(keyboard.feed(b"\x1b[15~", None, 0.0))
        self.assertEqual(keyboard.actions, [0xffc2])
        cases = build_cases(["kitty", "sixel"])
        self.assertEqual(len(cases), 16)
        result = list(report(cases, [RATINGS[0xffc2], RATINGS[0xffc3], RATINGS[0xffc2]]))
        self.assertIn("kitty native pixels", result[0])
        self.assertIn("not tested", result[3])
        self.assertEqual(result[-3], "Commands for clear, interactive trials")
        self.assertIn("Trial 1: shell-flow-tester --renderer kitty", result[-2])
        self.assertIn("Trial 3: shell-flow-tester --renderer sixel", result[-1])

    def test_quadrants_use_four_samples_and_preserve_diagonals(self):
        black, white = (0, 0, 0), (255, 255, 255)
        self.assertEqual(quadrant_cell((black, white, white, black)), (9, black, white))

    def test_compact_viewport_maps_mouse_to_smaller_browser(self):
        layout = Layout.fit(100, 34, 8, 16, (560, 420))
        self.assertEqual((layout.frame_width, layout.frame_height), (560, 420))
        end = layout.point(layout.left + layout.cols, layout.top + layout.rows)
        self.assertTrue(550 < end[0] < 560 and 410 < end[1] < 420)

    def test_sixel_layout_fits_the_raster_limit_in_large_windows(self):
        layout = Layout.fit(150, 55, 10, 20, (800, 480), (1000, 1000))
        self.assertEqual((layout.pixel_width, layout.pixel_height), (1000, 600))
        self.assertEqual(layout.point(layout.left + 51, layout.top + 16), (404, 248))

    def test_sixel_and_ansi_generate_real_terminal_sequences(self):
        png = io.BytesIO()
        Image.new("RGB", (800, 480), (234, 48, 57)).save(png, format="PNG")
        layout = Layout.fit(60, 22, 8, 16)
        self.assertIn(b"\x1bP", draw_image(png.getvalue(), layout, "sixel"))
        ansi = draw_image(png.getvalue(), layout, "ansi")
        self.assertIn(b"\x1b[38;2;232;48;56m", ansi)
        self.assertIn("▀".encode(), ansi)
        self.assertIn(b"\x1b[30;107m", draw_image(png.getvalue(), layout, "braille"))


if __name__ == "__main__":
    unittest.main()

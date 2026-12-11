"""Saved font and layout checks; no ROM or game execution required."""

import string, sys, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
from song_font import load_font, layout_title
from texture_image import encode_image
import texture_bank
from PIL import Image


class FontTests(unittest.TestCase):
    def setUp(self):
        self.font, self.atlas = load_font()

    def test_complete_printable_ascii_uppercase(self):
        for c in (chr(n).upper() for n in range(32, 127)):
            self.assertIn(c, self.font["glyphs"])

    def test_current_songs_fit_and_share_character_boxes(self):
        titles = [
            "NUMBER ONE",
            "SPACE BOY",
            "DON'T STOP THE MUSIC",
            "HEARTBEAT",
            "NIGHT OF FIRE",
            "RUNNING IN THE 90'S",
        ]
        for i, title in enumerate(titles):
            row = layout_title(title, 12 + i, self.font)
            self.assertEqual(
                "".join(g["character"] for g in row[1:]),
                (f"{12+i}. " + title).replace(" ", ""),
            )
            self.assertEqual((row[0]["x"], row[0]["y"]), (49, 426))
            self.assertEqual(row[1]["x"], 61)
            for g in row:
                self.assertEqual(g["box"], self.font["glyphs"][g["character"]]["box"])

    def test_unsupported_and_overflow_fail(self):
        with self.assertRaisesRegex(ValueError, "Missing"):
            layout_title("\u2603", 12, self.font)
        with self.assertRaises(ValueError):
            layout_title("W" * 28, 12, self.font)

    def test_lowercase_uses_same_quads(self):
        self.assertEqual(
            layout_title("jazz mix", 12, self.font),
            layout_title("JAZZ MIX", 12, self.font),
        )

    def test_saved_pixels_survive_argb4444_twiddle(self):
        raw = encode_image(self.atlas)
        im = Image.frombytes(
            "RGBA",
            self.atlas.size,
            texture_bank.decode(raw, *self.atlas.size, 2, "twiddled"),
        ).transpose(Image.Transpose.FLIP_TOP_BOTTOM)
        self.assertEqual(self.atlas.tobytes(), im.tobytes())


if __name__ == "__main__":
    unittest.main()

"""Image pipeline tests: `prepare` must yield exactly 1040x1560 baseline JPEG."""

from __future__ import annotations

import io
import os
import tempfile
import unittest

from PIL import Image, ImageOps

from mizink.image import PRINT_H, PRINT_W, prepare


def _decode(jpeg: bytes) -> Image.Image:
    return Image.open(io.BytesIO(jpeg))


class PrepareTests(unittest.TestCase):
    def test_size_and_mode_for_each_fit(self):
        src = Image.new("RGB", (300, 200), (10, 20, 30))
        for fit in ("cover", "contain", "stretch"):
            decoded = _decode(prepare(src, fit=fit))
            self.assertEqual(decoded.size, (PRINT_W, PRINT_H), fit)
            self.assertEqual(decoded.mode, "RGB", fit)
            self.assertEqual(decoded.format, "JPEG", fit)

    def test_accepts_path(self):
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
            Image.new("RGB", (50, 50), (1, 2, 3)).save(tmp, format="PNG")
            path = tmp.name
        try:
            decoded = _decode(prepare(path, fit="cover"))
        finally:
            os.unlink(path)
        self.assertEqual(decoded.size, (PRINT_W, PRINT_H))

    def test_accepts_bytes(self):
        buf = io.BytesIO()
        Image.new("RGB", (50, 50), (1, 2, 3)).save(buf, format="PNG")
        decoded = _decode(prepare(buf.getvalue(), fit="cover"))
        self.assertEqual(decoded.size, (PRINT_W, PRINT_H))

    def test_alpha_becomes_rgb(self):
        src = Image.new("RGBA", (100, 100), (255, 0, 0, 0))
        decoded = _decode(prepare(src, fit="cover"))
        self.assertEqual(decoded.mode, "RGB")
        self.assertEqual(decoded.size, (PRINT_W, PRINT_H))

    def test_transparent_rgba_becomes_background(self):
        # A fully transparent image must composite onto the background (white),
        # not print black (F-22).
        src = Image.new("RGBA", (100, 100), (0, 0, 0, 0))
        decoded = _decode(prepare(src, fit="cover"))
        self.assertEqual(decoded.getpixel((PRINT_W // 2, PRINT_H // 2)), (255, 255, 255))

    def test_transparent_la_becomes_background(self):
        src = Image.new("LA", (100, 100), (0, 0))  # black + transparent
        decoded = _decode(prepare(src, fit="cover"))
        self.assertEqual(decoded.getpixel((PRINT_W // 2, PRINT_H // 2)), (255, 255, 255))

    def test_transparent_palette_becomes_background(self):
        src = Image.new("P", (100, 100))
        src.putpalette([0, 0, 0] + [255, 255, 255] * 255)
        src.info["transparency"] = 0  # palette entry 0 is transparent
        src.paste(0, (0, 0, 100, 100))
        decoded = _decode(prepare(src, fit="cover"))
        self.assertEqual(decoded.getpixel((PRINT_W // 2, PRINT_H // 2)), (255, 255, 255))

    def test_applies_exif_orientation(self):
        src = Image.new("RGB", (100, 200), (255, 0, 0))
        exif = Image.Exif()
        exif[274] = 6  # Orientation: rotate for display
        buf = io.BytesIO()
        src.save(buf, format="JPEG", exif=exif)
        buf.seek(0)
        loaded = Image.open(buf)
        # prepare() applies exif_transpose; feeding the already-transposed image
        # must produce the identical result. If prepare() ignored EXIF, the two
        # would differ (one rotated, one not).
        self.assertEqual(prepare(loaded, fit="cover"),
                         prepare(ImageOps.exif_transpose(loaded), fit="cover"))


if __name__ == "__main__":
    unittest.main()

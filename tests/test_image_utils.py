from __future__ import annotations

import unittest
import uuid
from pathlib import Path
from unittest import mock

from PIL import Image, ImageDraw

from image_utils import (
    ALPHA_BACKGROUND,
    PREVIEW_MAX_EDGE,
    ImageImportError,
    delete_preview,
    delete_previews,
    get_previews_dir,
    import_image,
    preview_path,
)
from tests.support import make_scratch_dir, remove_scratch_dir


class ImageUtilsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = make_scratch_dir()
        self.addCleanup(remove_scratch_dir, self.root)
        self.sources = self.root / "sources"
        self.sources.mkdir()
        self.previews = self.root / "data" / "previews"

    def _source(
        self,
        filename: str,
        size: tuple[int, int] = (64, 48),
        color: tuple[int, int, int] = (30, 120, 210),
        image_format: str | None = None,
    ) -> Path:
        path = self.sources / filename
        image = Image.new("RGB", size, color)
        image.save(path, format=image_format or path.suffix.lstrip(".").upper())
        return path

    def test_supported_formats_generate_uuid_jpeg_and_full_metadata(self) -> None:
        cases = [
            ("sample.png", "PNG"),
            ("sample.jpg", "JPEG"),
            ("sample.jpeg", "JPEG"),
            ("sample.webp", "WEBP"),
            ("sample.bmp", "BMP"),
        ]
        names: set[str] = set()
        for filename, file_format in cases:
            with self.subTest(filename=filename):
                source = self._source(filename, image_format=file_format)
                original_bytes = source.read_bytes()
                result = import_image(source, self.previews)
                self.assertIsInstance(result, tuple)
                self.assertEqual(len(result), 3)
                preview_filename, original_path, original_filename = result
                self.assertRegex(
                    preview_filename,
                    r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-"
                    r"[89ab][0-9a-f]{3}-[0-9a-f]{12}\.jpg$",
                )
                self.assertEqual(uuid.UUID(Path(preview_filename).stem).version, 4)
                self.assertEqual(Path(preview_filename).parent, Path("."))
                self.assertEqual(original_path, str(source.resolve()))
                self.assertEqual(original_filename, filename)
                self.assertEqual(source.read_bytes(), original_bytes)

                output = preview_path(preview_filename, self.previews)
                self.assertTrue(output.is_file())
                self.assertEqual(output.parent, self.previews.resolve())
                with Image.open(output) as loaded:
                    self.assertEqual(loaded.format, "JPEG")
                    self.assertEqual(loaded.mode, "RGB")
                    self.assertEqual(loaded.size, (64, 48))
                names.add(preview_filename)
        self.assertEqual(len(names), len(cases))

    def test_longest_edge_limit_downscales_only_when_needed(self) -> None:
        cases = [
            ("wide.png", (3200, 1600), (1600, 800)),
            ("tall.png", (1000, 2400), (667, 1600)),
            ("small.png", (800, 600), (800, 600)),
            ("exact.png", (1600, 900), (1600, 900)),
            ("four_by_three.png", (4000, 3000), (1600, 1200)),
        ]
        for filename, source_size, expected in cases:
            with self.subTest(filename=filename):
                source_path = self._source(filename, size=source_size)
                preview_filename, _, _ = import_image(source_path, self.previews)
                with Image.open(self.previews / preview_filename) as preview:
                    self.assertEqual(preview.size, expected)
                    self.assertLessEqual(max(preview.size), PREVIEW_MAX_EDGE)

    def test_exif_orientation_is_applied(self) -> None:
        source = self.sources / "rotated.jpg"
        exif = Image.Exif()
        exif[0x0112] = 6  # 顺时针旋转 90° 后才是正确方向
        Image.new("RGB", (80, 40), (200, 80, 40)).save(
            source, format="JPEG", exif=exif
        )
        preview_filename, _, _ = import_image(source, self.previews)
        with Image.open(self.previews / preview_filename) as preview:
            self.assertEqual(preview.size, (40, 80))
            self.assertEqual(preview.mode, "RGB")

    def test_rgba_transparency_is_composited_on_light_gray_white(self) -> None:
        source = self.sources / "alpha.png"
        image = Image.new("RGBA", (120, 80), (0, 0, 0, 0))
        ImageDraw.Draw(image).rectangle((0, 0, 39, 79), fill=(230, 40, 30, 255))
        image.save(source, format="PNG")
        preview_filename, _, _ = import_image(source, self.previews)
        with Image.open(self.previews / preview_filename) as preview:
            self.assertEqual(preview.mode, "RGB")
            self.assertEqual(preview.format, "JPEG")
            background_pixel = preview.getpixel((110, 40))
            opaque_pixel = preview.getpixel((20, 40))
        for actual, expected in zip(background_pixel, ALPHA_BACKGROUND):
            self.assertLessEqual(abs(actual - expected), 3)
        self.assertGreater(opaque_pixel[0], 200)
        self.assertLess(opaque_pixel[1], 80)
        self.assertLess(opaque_pixel[2], 70)

    def test_palette_transparency_is_also_flattened(self) -> None:
        source = self.sources / "palette.png"
        image = Image.new("P", (80, 40), 0)
        image.putpalette([235, 50, 40, 20, 80, 200])
        image.paste(1, (40, 0, 80, 40))
        image.save(source, format="PNG", transparency=0)
        preview_filename, _, _ = import_image(source, self.previews)
        with Image.open(self.previews / preview_filename) as preview:
            self.assertEqual(preview.mode, "RGB")
            background_pixel = preview.getpixel((10, 20))
            opaque_pixel = preview.getpixel((65, 20))
        for actual, expected in zip(background_pixel, ALPHA_BACKGROUND):
            self.assertLessEqual(abs(actual - expected), 3)
        self.assertLess(opaque_pixel[0], 110)
        self.assertGreater(opaque_pixel[2], 140)

    def test_jpeg_is_saved_with_quality_88(self) -> None:
        source = self._source("quality.png")
        original_save = Image.Image.save
        calls: list[tuple[object, dict]] = []

        def spy(image_self, fp, format=None, **params):
            calls.append((format, dict(params)))
            return original_save(image_self, fp, format=format, **params)

        with mock.patch.object(Image.Image, "save", spy):
            import_image(source, self.previews)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][0], "JPEG")
        self.assertEqual(calls[0][1].get("quality"), 88)

    def test_invalid_sources_raise_friendly_error_without_orphans(self) -> None:
        corrupt = self.sources / "broken.jpg"
        corrupt.write_text("this is not an image", encoding="utf-8")
        for bad_source in (self.sources / "missing.png", corrupt, self.sources):
            with self.subTest(source=str(bad_source)):
                with self.assertRaises(ImageImportError):
                    import_image(bad_source, self.previews)
                self.assertEqual(list(self.previews.glob("*.jpg")), [])

    def test_save_failure_removes_partial_preview(self) -> None:
        source = self._source("valid.png")
        with mock.patch.object(
            Image.Image, "save", side_effect=OSError("disk full")
        ):
            with self.assertRaises(ImageImportError):
                import_image(source, self.previews)
        self.assertEqual(list(self.previews.glob("*.jpg")), [])

    def test_delete_preview_is_idempotent_and_blocks_traversal(self) -> None:
        source = self._source("sample.png")
        first, _, _ = import_image(source, self.previews)
        second, _, _ = import_image(source, self.previews)
        outside = self.root / "outside.jpg"
        outside.write_bytes(b"do not delete")

        first_path = preview_path(first, self.previews)
        self.assertTrue(first_path.is_file())
        failed = delete_previews(
            [first, "already-missing.jpg", "../outside.jpg"], self.previews
        )
        self.assertEqual(failed, ["../outside.jpg"])
        self.assertFalse(first_path.exists())
        self.assertTrue(outside.exists())
        self.assertTrue(delete_preview(first, self.previews))
        self.assertTrue(delete_preview(second, self.previews))
        self.assertFalse((self.previews / second).exists())
        self.assertTrue(delete_preview("", self.previews))

    def test_preview_path_rejects_non_jpg_or_directory_escape(self) -> None:
        for bad_name in ("", "a.png", "../outside.jpg", "sub/a.jpg", "a\\b.jpg"):
            with self.subTest(name=bad_name):
                with self.assertRaises(ValueError):
                    preview_path(bad_name, self.previews)

    def test_default_previews_dir_follows_get_base_dir(self) -> None:
        from database import get_base_dir

        self.assertEqual(get_previews_dir(), get_base_dir() / "data" / "previews")


if __name__ == "__main__":
    unittest.main()

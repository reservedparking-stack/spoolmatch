"""Unit tests for foreground flood-fill, k-means++, CIEDE2000 shading merge, and single-color skip."""

import unittest

from PIL import Image, ImageDraw

from poller.color_extract import extract_colors_from_image
from poller.color_math import ciede2000, hex_to_lab


class ColorExtractionTests(unittest.TestCase):
    def test_border_flood_fill_isolates_multicolor_model_on_white_backdrop(self) -> None:
        # Studio white backdrop (should NOT appear in extracted colors)
        img = Image.new("RGB", (180, 180), (248, 248, 248))
        draw = ImageDraw.Draw(img)
        # Red left half + Blue right half + Yellow badge inside object
        draw.rectangle((40, 40, 90, 140), fill=(231, 47, 29))    # Red
        draw.rectangle((91, 40, 140, 140), fill=(0, 102, 217))   # Azure Blue
        draw.ellipse((70, 70, 110, 110), fill=(244, 192, 50))    # Yellow

        res = extract_colors_from_image(img, seed=7)
        self.assertTrue(res.is_multicolor)
        self.assertFalse(res.used_center_fallback)
        self.assertEqual(len(res.colors), 3)

        # Ensure white backdrop was excluded
        white_lab = hex_to_lab("#F8F8F8")
        for c in res.colors:
            self.assertGreater(ciede2000(c.lab, white_lab), 18.0)

        # Ensure Red, Blue, Yellow are each closely recovered
        targets = ["#E72F1D", "#0066D9", "#F4C032"]
        for target in targets:
            t_lab = hex_to_lab(target)
            best_de = min(ciede2000(c.lab, t_lab) for c in res.colors)
            self.assertLess(best_de, 6.0, f"Expected {target} in {[c.hex for c in res.colors]}")

    def test_shading_duplicates_merge_via_ciede2000(self) -> None:
        # Neutral tabletop backdrop
        img = Image.new("RGB", (180, 180), (235, 232, 226))
        draw = ImageDraw.Draw(img)
        # Shaded red plastic (3 red lighting bands) + solid dark green
        draw.rectangle((35, 40, 62, 140), fill=(190, 35, 24))   # Shadowed red
        draw.rectangle((63, 40, 88, 140), fill=(231, 47, 29))   # Midtone red
        draw.rectangle((89, 40, 105, 140), fill=(246, 82, 58))  # Highlight red
        draw.rectangle((106, 40, 145, 140), fill=(45, 158, 89)) # Distinct green

        res = extract_colors_from_image(img, seed=11)
        self.assertTrue(res.is_multicolor)
        # Three shades of red should collapse into 1 red + 1 green = 2 distinct spools
        self.assertEqual(len(res.colors), 2, f"Expected 2 merged colors, got {res.colors}")

    def test_single_color_print_is_skipped(self) -> None:
        img = Image.new("RGB", (160, 160), (242, 242, 242))
        draw = ImageDraw.Draw(img)
        # Single blue print with gentle shading gradient across it
        for x in range(40, 120):
            shade = int((x - 40) * 0.45)
            draw.line((x, 40, x, 120), fill=(20 + shade, 90 + shade, 190 + shade // 2))

        res = extract_colors_from_image(img, seed=19)
        self.assertFalse(res.is_multicolor)
        self.assertIsNotNone(res.skip_reason)

    def test_genuine_black_and_white_print_is_kept(self) -> None:
        # Colored mat background so both black and white belong to the printed model
        img = Image.new("RGB", (180, 180), (70, 130, 110))
        draw = ImageDraw.Draw(img)
        draw.rectangle((40, 40, 90, 140), fill=(15, 16, 18))     # Black filament
        draw.rectangle((91, 40, 140, 140), fill=(245, 245, 245)) # White filament

        res = extract_colors_from_image(img, seed=23)
        self.assertTrue(res.is_multicolor)
        self.assertEqual(len(res.colors), 2)

    def test_full_bleed_hueforge_triggers_center_fallback(self) -> None:
        # Full-bleed striped art touching all 4 edges (like a framed HueForge panel)
        img = Image.new("RGB", (160, 160), (20, 20, 25))
        draw = ImageDraw.Draw(img)
        draw.rectangle((0, 0, 160, 52), fill=(20, 20, 25))      # Black band
        draw.rectangle((0, 53, 160, 106), fill=(220, 60, 35))   # Red band
        draw.rectangle((0, 107, 160, 160), fill=(245, 200, 55)) # Yellow band

        res = extract_colors_from_image(img, seed=31)
        self.assertTrue(res.is_multicolor)
        self.assertGreaterEqual(len(res.colors), 3)

    def test_single_hue_plastic_shading_and_neutral_stone_are_rejected(self) -> None:
        # 1) Single-hue glossy orange filament with dark shadow + bright highlight on white studio sweep
        img_orange = Image.new("RGB", (180, 180), (246, 246, 246))
        draw_o = ImageDraw.Draw(img_orange)
        draw_o.rectangle((40, 40, 88, 140), fill=(182, 86, 20))   # Deep shadow orange
        draw_o.rectangle((89, 40, 140, 140), fill=(242, 134, 48)) # Lit orange
        res_o = extract_colors_from_image(img_orange, seed=41)
        self.assertFalse(res_o.is_multicolor, f"Expected single-hue orange rejection, got {res_o.colors}")

        # 2) Single-color grey stone print (mid grey + shadow dark grey) on green cutting mat
        img_grey = Image.new("RGB", (180, 180), (50, 128, 92))
        draw_g = ImageDraw.Draw(img_grey)
        draw_g.rectangle((40, 40, 90, 140), fill=(95, 96, 98))
        draw_g.rectangle((91, 40, 140, 140), fill=(158, 160, 162))
        res_g = extract_colors_from_image(img_grey, seed=43)
        self.assertFalse(res_g.is_multicolor, f"Expected monochrome stone shading rejection, got {res_g.colors}")


if __name__ == "__main__":
    unittest.main()

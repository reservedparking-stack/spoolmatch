"""Unit tests for CIELAB conversions and exact CIEDE2000 math."""

import unittest

from poller.color_math import (
    ciede2000,
    hex_to_rgb,
    lab_to_rgb,
    nearest_color_name,
    normalize_hex,
    rgb_to_hex,
    rgb_to_lab,
)


class ColorMathTests(unittest.TestCase):
    def test_hex_normalization_and_rgb_roundtrip(self) -> None:
        self.assertEqual(normalize_hex("#f0a"), "#FF00AA")
        self.assertEqual(normalize_hex("e72f1dff"), "#E72F1D")
        self.assertEqual(hex_to_rgb("#E72F1D"), (231, 47, 29))
        self.assertEqual(rgb_to_hex((8, 10, 13)), "#080A0D")
        with self.assertRaises(ValueError):
            normalize_hex("#ZZZZZZ")

    def test_srgb_lab_roundtrip(self) -> None:
        samples = [
            (0, 0, 0),
            (255, 255, 255),
            (231, 47, 29),   # SnapSpeed Red
            (244, 192, 50),  # SnapSpeed Yellow
            (45, 158, 89),   # SnapSpeed Green
            (0, 55, 118),    # SnapSpeed Blue
            (108, 91, 177),  # SnapSpeed Purple
        ]
        for rgb in samples:
            lab = rgb_to_lab(rgb)
            back = lab_to_rgb(lab)
            for c1, c2 in zip(rgb, back):
                self.assertLessEqual(abs(c1 - c2), 1, f"Roundtrip mismatch for {rgb}: got {back}")

    def test_ciede2000_sharma_2005_reference_pairs(self) -> None:
        """Verify against published reference pairs from Sharma, Wu & Dalal (2005) Table 1."""
        pairs = [
            # Pair 1
            ((50.0, 2.6772, -79.7751), (50.0, 0.0, -82.7485), 2.0425),
            # Pair 2
            ((50.0, 3.1571, -77.2803), (50.0, 0.0, -82.7485), 2.8615),
            # Pair 7 (achromatic / near-gray)
            ((50.0, -1.3802, -84.2814), (50.0, 0.0, -82.7485), 1.0000),
            # Pair 15 (hue wraparound near 360/0)
            ((50.0, 2.5, 0.0), (50.0, 0.0, -2.5), 4.3065),
            # Pair 16 (180-degree opposite hues near achromatic)
            ((50.0, 2.4900, -0.0010), (50.0, -2.4900, 0.0009), 7.1792),
            # Pair 25 (high lightness / green-blue)
            ((60.2574, -34.0099, 36.2677), (60.4626, -34.1751, 39.4387), 1.2644),
            # Identical colors
            ((50.0, 0.0, 0.0), (50.0, 0.0, 0.0), 0.0),
        ]
        for lab1, lab2, expected in pairs:
            actual = ciede2000(lab1, lab2)
            self.assertAlmostEqual(actual, expected, places=3)

    def test_nearest_color_name(self) -> None:
        self.assertEqual(nearest_color_name("#E72F1D"), "Red")
        self.assertEqual(nearest_color_name("#080A0D"), "Black")
        self.assertEqual(nearest_color_name("#F4C032"), "Yellow")


if __name__ == "__main__":
    unittest.main()

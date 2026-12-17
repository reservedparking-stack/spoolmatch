"""Unit tests for popularity gating, multicolor metadata verification, and Color Matters vs. Any Colors classification."""

import unittest

from poller.classify import (
    classify_category,
    classify_color_mode,
    has_multicolor_metadata,
    is_excluded_utility,
    is_popular_model,
)


class ClassifyTests(unittest.TestCase):
    def test_popularity_gate_enforces_likes_downloads_and_makes_alt(self) -> None:
        # Clearly popular models pass
        self.assertTrue(is_popular_model(likes=50, downloads=150, makes=0))
        self.assertTrue(is_popular_model(likes=320, downloads=1900, makes=12))

        # Moderately liked with proven community makes passes alt gate
        self.assertTrue(is_popular_model(likes=38, downloads=90, makes=4))

        # Unpopular / low-engagement models fail
        self.assertFalse(is_popular_model(likes=0, downloads=0, makes=0))
        self.assertFalse(is_popular_model(likes=12, downloads=45, makes=0))
        self.assertFalse(is_popular_model(likes=49, downloads=149, makes=0))
        self.assertFalse(is_popular_model(likes=40, downloads=200, makes=1))
        self.assertFalse(is_popular_model(likes=100, downloads=40, makes=0))

    def test_excluded_utilities_rejected(self) -> None:
        utilities = [
            ("Bambu Lab P1S Poop Chute", "", ()),
            ("Filament Swatch Card Box", "", ()),
            ("AMS Lite Top Mount Enclosure", "", ()),
            ("Spool Holder Roller for AMS", "", ()),
            ("Calibration Cube 20mm Test", "", ()),
            ("Nozzle Wiper Silicone Holder", "", ()),
            ("Extruder Visualizer Spinner", "", ()),
            ("Four-Color Multicolor Test Benchy for AMS", "", ()),
            ("Multicolor Test Print for Bambu AMS", "", ()),
            ("Your Color Change Buddy - filament manager", "", ()),
            ("Original Prusa Enclosure Side Boxes", "", ()),
            ("Some Print", "A handy print", ("poopchute", "bambu")),
        ]
        for title, summary, tags in utilities:
            self.assertTrue(
                is_excluded_utility(title, summary, tags),
                f"Expected utility exclusion for: {title!r}",
            )
            self.assertFalse(
                has_multicolor_metadata(title, summary, tags, mmu=True),
                f"Utility should never pass multicolor gate: {title!r}",
            )

        # Genuine models mentioning AMS compatibility should NOT be excluded
        self.assertFalse(is_excluded_utility("Multicolor Pokeball (Works with AMS Lite)", "Fun print", ("ams",)))

    def test_multicolor_metadata_proof_and_single_spool_traps(self) -> None:
        # Accepted: explicit MMU flag, multicolor keywords, or multi-color STL filenames
        self.assertTrue(has_multicolor_metadata("Articulated Dragon", mmu=True))
        self.assertTrue(has_multicolor_metadata("Multicolor Pokeball Keychain"))
        self.assertTrue(has_multicolor_metadata("Gridfinity Bin", summary="Includes 2-color AMS 3MF"))
        self.assertTrue(has_multicolor_metadata("Wave Planter", tags=("hueforge",)))
        self.assertTrue(has_multicolor_metadata("Coaster Set", summary="Manual filament swap at layer 10 (M600)"))
        self.assertTrue(
            has_multicolor_metadata(
                "Mario Mushroom",
                file_names=("cap_red.stl", "spots_white.stl", "stem_beige.stl"),
            )
        )

        # Rejected: bare single-color titles with no multicolor metadata
        self.assertFalse(has_multicolor_metadata("Articulated Bone Dragon", summary="Print in place, no supports"))
        self.assertFalse(has_multicolor_metadata("Dice Tower Castle Stairs", tags=("dnd", "tabletop")))
        self.assertFalse(has_multicolor_metadata("Flexi Gecko", file_names=("gecko.stl",)))

        # Rejected: single-spool silk/rainbow filament or hand-painted traps without multi-spool proof
        self.assertFalse(
            has_multicolor_metadata(
                "Multicolor Silk PLA Dragon",
                summary="Looks awesome printed in rainbow PLA filament!",
            )
        )
        self.assertFalse(
            has_multicolor_metadata(
                "2-Color Painted Miniature",
                summary="Hand-painted with acrylic paint after resin print",
            )
        )

        # Accepted: strong multi-spool proof overrides casual mention of silk PLA
        self.assertTrue(
            has_multicolor_metadata(
                "AMS 4-Color Dragon (MMU3)",
                summary="Uses 4 AMS slots; gold accent looks nice in silk PLA",
                mmu=True,
            )
        )

    def test_classify_color_mode_differentiates_specific_vs_any(self) -> None:
        specific_cases = [
            ("Multicolor Pokeball (No AMS)", "Gaming & Pop Culture", "", ()),
            ("Super Mario Question Block AMS", "Gaming & Pop Culture", "", ()),
            ("Starry Night HueForge Filament Painting", "HueForge & Art", "", ()),
            ("Tux Linux Penguin MMU3", "Flexi & Articulated", "", ()),
            ("Cute Panda Keychain 2-Color", "Keychains & Quick", "", ()),
            ("Grinch Christmas Ornament AMS", "Home & Planters", "", ()),
            ("USA Flag Wall Plaque Color Change", "Functional & Desk", "", ()),
            ("Multicolor Strawberry Planter", "Home & Planters", "", ()),
            ("Monster Energy Coaster Multicolor", "Functional & Desk", "", ()),
            ("Blades of Chaos Keychains Multicolour - God of War", "Keychains & Quick", "", ()),
        ]
        for title, cat, summary, tags in specific_cases:
            self.assertEqual(
                classify_color_mode(title, cat, summary, tags),
                "specific",
                f"Expected 'specific' (Color Matters) for: {title!r}",
            )

        any_color_cases = [
            ("Geometric Hex Planter Dual Color", "Home & Planters", "", ()),
            ("Two-Color Travel Chess Set (AMS)", "Tabletop & Minis", "", ()),
            ("Gridfinity Desk Organizer 2-Color", "Functional & Desk", "", ()),
            ("Spiral Impossible Cone Fidget AMS", "Flexi & Articulated", "", ()),
            ("Multi-Color Dice Tower & Tray", "Tabletop & Minis", "", ()),
            ("Articulated Crystal Dragon MMU", "Flexi & Articulated", "", ()),
            ("TPU + PLA Multi-Material Soft-Grip Pliers", "Multi-Material", "", ()),
            ("Custom Name Tag Keychain Filament Swap", "Keychains & Quick", "", ()),
        ]
        for title, cat, summary, tags in any_color_cases:
            self.assertEqual(
                classify_color_mode(title, cat, summary, tags),
                "any",
                f"Expected 'any' (Any Colors) for: {title!r}",
            )

    def test_source_category_exclusions_and_auto_routing(self) -> None:
        self.assertTrue(is_excluded_utility("Cool Bracket", source_category="Bambu Lab Parts & Upgrades"))
        self.assertTrue(is_excluded_utility("Tolerance Plate", source_category="Test Models"))
        self.assertFalse(has_multicolor_metadata("Prusa Part", mmu=True, source_category="Prusa Parts & Upgrades"))

        routing_cases = [
            ("Starry Night HueForge", "Multi-Material", "", (), "2D Plates & Logos", "HueForge & Art"),
            ("Articulated Axolotl Remix", "Multi-Material", "", (), "Animals", "Flexi & Articulated"),
            ("Batwing over Gotham City", "Multi-Material", "", (), "Vehicles", "Gaming & Pop Culture"),
            ("Travel Chess Set Dual Color", "Multi-Material", "", (), "Board Games", "Tabletop & Minis"),
            ("8-Bit Fridge Magnet", "Multi-Material", "", (), "Office", "Keychains & Quick"),
            ("Travel Soap Dish Dual Color", "Multi-Material", "", (), "Bathroom", "Home & Planters"),
            ("Phone Stand (No AMS Needed)", "Multi-Material", "", (), "Office", "Functional & Desk"),
            ("TPU Soft-Grip Pliers", "Multi-Material", "", (), "Tools", "Multi-Material"),
        ]
        for title, default_cat, summary, tags, src_cat, expected in routing_cases:
            self.assertEqual(
                classify_category(title, default_cat, summary, tags, src_cat),
                expected,
                f"Expected {expected!r} for {title!r} ({src_cat!r})",
            )


if __name__ == "__main__":
    unittest.main()

"""Unit tests for incremental caching and single-color filtering in poll.py."""

import io
import json
import tempfile
import unittest
import urllib.request
from pathlib import Path
from typing import Dict, List, Sequence, Tuple

from PIL import Image, ImageDraw

from poller.adapters import BaseAdapter, PoliteHttpClient, RawModel
from poller.poll import run_poll


def _png_bytes(multicolor: bool) -> bytes:
    img = Image.new("RGB", (140, 140), (248, 248, 248))
    draw = ImageDraw.Draw(img)
    if multicolor:
        draw.rectangle((30, 30, 70, 110), fill=(231, 47, 29))  # Red
        draw.rectangle((71, 30, 110, 110), fill=(0, 102, 217)) # Blue
    else:
        draw.rectangle((35, 35, 105, 105), fill=(45, 158, 89)) # Solid Green only
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


class _FakeAdapter(BaseAdapter):
    source_name = "Printables"
    requires_secret = False

    def __init__(self, http: PoliteHttpClient, models: List[RawModel]) -> None:
        super().__init__(http)
        self.models = models

    def search_category(
        self, category_name: str, queries: Sequence[str], limit_per_query: int = 10
    ) -> List[RawModel]:
        return [m for m in self.models if m.category == category_name]


class IncrementalCacheTests(unittest.TestCase):
    def test_incremental_cache_skips_repeat_image_fetches_and_updates_metrics(self) -> None:
        downloaded_urls: List[str] = []
        multi_png = _png_bytes(multicolor=True)
        single_png = _png_bytes(multicolor=False)

        def fake_open(req: urllib.request.Request, timeout: float) -> Tuple[int, bytes, Dict[str, str]]:
            downloaded_urls.append(req.full_url)
            if "single" in req.full_url:
                return 200, single_png, {"Content-Type": "image/png"}
            return 200, multi_png, {"Content-Type": "image/png"}

        http = PoliteHttpClient(delay_seconds=0.0, opener=fake_open)
        cats = [{"id": "flexi-articulated", "name": "Flexi & Articulated", "queries": ["flexi"]}]

        batch1 = [
            RawModel(
                id="printables:100",
                source="Printables",
                category="Flexi & Articulated",
                title="Two-Color Flexi Frog",
                url="https://www.printables.com/model/100-frog",
                thumbnail_url="https://media.printables.com/multi-100.png",
                creator="MakerOne",
                creator_url="https://www.printables.com/@MakerOne",
                likes=120,
                downloads=800,
            ),
            RawModel(
                id="printables:101",
                source="Printables",
                category="Flexi & Articulated",
                title="AMS Green Frog (Monocolor Photo)",
                url="https://www.printables.com/model/101-single",
                thumbnail_url="https://media.printables.com/single-101.png",
                creator="MakerTwo",
                creator_url="https://www.printables.com/@MakerTwo",
                likes=90,
                downloads=400,
                mmu=True,
            ),
        ]

        with tempfile.TemporaryDirectory() as tmp:
            out_path = Path(tmp) / "catalog.json"
            cache_path = Path(tmp) / "cache.json"

            # Run 1: both images downloaded; single-color skipped; multicolor written
            cat1 = run_poll(
                output_path=out_path,
                cache_path=cache_path,
                adapters=[_FakeAdapter(http, batch1)],
                http_client=http,
                categories=cats,
            )
            self.assertEqual(len(downloaded_urls), 2)
            self.assertEqual(cat1["stats"]["totalModels"], 1)
            self.assertEqual(cat1["stats"]["skippedSingleColor"], 1)
            self.assertEqual(cat1["models"][0]["id"], "printables:100")
            self.assertEqual(cat1["models"][0]["colorMode"], "specific")
            self.assertTrue(cat1["models"][0]["verifiedMulticolor"])
            self.assertEqual(cat1["models"][0]["likes"], 120)

            # Run 2: same thumbnails, updated likes/downloads -> ZERO new image fetches!
            downloaded_urls.clear()
            batch2 = [
                RawModel(
                    id="printables:100",
                    source="Printables",
                    category="Flexi & Articulated",
                    title="Two-Color Flexi Frog",
                    url="https://www.printables.com/model/100-frog",
                    thumbnail_url="https://media.printables.com/multi-100.png",
                    creator="MakerOne",
                    creator_url="https://www.printables.com/@MakerOne",
                    likes=250,
                    downloads=1450,
                ),
                batch1[1],
            ]
            cat2 = run_poll(
                output_path=out_path,
                cache_path=cache_path,
                adapters=[_FakeAdapter(http, batch2)],
                http_client=http,
                categories=cats,
            )
            self.assertEqual(len(downloaded_urls), 0, "Cached models & single-color skips should not re-fetch images")
            self.assertEqual(cat2["stats"]["cacheHits"], 2)
            self.assertEqual(cat2["stats"]["imagesDownloaded"], 0)
            self.assertEqual(cat2["models"][0]["likes"], 250)
            self.assertEqual(cat2["models"][0]["downloads"], 1450)
            self.assertGreater(cat2["models"][0]["popularityScore"], cat1["models"][0]["popularityScore"])

            # Verify persisted JSON matches returned structure
            disk = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertEqual(disk["models"][0]["id"], "printables:100")
            self.assertEqual(disk["schemaVersion"], 2)

    def test_round_robin_balances_categories_under_image_budget(self) -> None:
        multi_png = _png_bytes(multicolor=True)

        def fake_open(req: urllib.request.Request, timeout: float) -> Tuple[int, bytes, Dict[str, str]]:
            return 200, multi_png, {"Content-Type": "image/png"}

        http = PoliteHttpClient(delay_seconds=0.0, opener=fake_open)
        cats = [
            {"id": "flexi-articulated", "name": "Flexi & Articulated", "queries": ["flexi"]},
            {"id": "gaming-pop-culture", "name": "Gaming & Pop Culture", "queries": ["gaming"]},
        ]
        models = [
            RawModel("p:1", "Printables", "Flexi & Articulated", "Multicolor Flexi Dragon A", "https://ex/1", "https://ex/1.png", "A", "https://ex/a", 500, 2000, mmu=True),
            RawModel("p:2", "Printables", "Flexi & Articulated", "Multicolor Flexi Dragon B", "https://ex/2", "https://ex/2.png", "A", "https://ex/a", 400, 1500, mmu=True),
            RawModel("p:3", "Printables", "Flexi & Articulated", "Multicolor Flexi Dragon C", "https://ex/3", "https://ex/3.png", "A", "https://ex/a", 300, 1000, mmu=True),
            RawModel("p:4", "Printables", "Gaming & Pop Culture", "Multicolor Pokeball A", "https://ex/4", "https://ex/4.png", "B", "https://ex/b", 600, 2500, mmu=True),
            RawModel("p:5", "Printables", "Gaming & Pop Culture", "Multicolor Mario Block B", "https://ex/5", "https://ex/5.png", "B", "https://ex/b", 200, 900, mmu=True),
        ]

        with tempfile.TemporaryDirectory() as tmp:
            out_path = Path(tmp) / "catalog.json"
            cache_path = Path(tmp) / "cache.json"
            cat = run_poll(
                output_path=out_path,
                cache_path=cache_path,
                adapters=[_FakeAdapter(http, models)],
                http_client=http,
                categories=cats,
                max_new_images=2,
            )
            # Budget of 2 should pick 1 top model from EACH category instead of 2 from Flexi!
            self.assertEqual(cat["categoryCounts"]["Flexi & Articulated"], 1)
            self.assertEqual(cat["categoryCounts"]["Gaming & Pop Culture"], 1)
            picked_ids = {m["id"] for m in cat["models"]}
            self.assertEqual(picked_ids, {"p:1", "p:4"})
            # p:1 is an articulated dragon ('any') and p:4 is a Pokeball ('specific')
            self.assertEqual(cat["colorModeCounts"], {"specific": 1, "any": 1})

    def test_popularity_and_multicolor_gates_reject_before_image_fetch(self) -> None:
        downloaded_urls: List[str] = []
        multi_png = _png_bytes(multicolor=True)

        def fake_open(req: urllib.request.Request, timeout: float) -> Tuple[int, bytes, Dict[str, str]]:
            downloaded_urls.append(req.full_url)
            return 200, multi_png, {"Content-Type": "image/png"}

        http = PoliteHttpClient(delay_seconds=0.0, opener=fake_open)
        cats = [{"id": "home-planters", "name": "Home & Planters", "queries": ["multicolor planter"]}]
        models = [
            # Rejected: low likes & downloads
            RawModel("p:low", "Printables", "Home & Planters", "Multicolor Hex Planter", "https://ex/low", "https://ex/low.png", "A", "https://ex/a", 8, 30, mmu=True),
            # Rejected: popular, but no multicolor proof (likely monocolor)
            RawModel("p:mono", "Printables", "Home & Planters", "Simple Geometric Planter", "https://ex/mono", "https://ex/mono.png", "A", "https://ex/a", 900, 5000, mmu=False),
            # Rejected: printer utility even if tagged MMU
            RawModel("p:util", "Printables", "Home & Planters", "Bambu AMS Poop Chute", "https://ex/util", "https://ex/util.png", "A", "https://ex/a", 1200, 8000, mmu=True),
            # Accepted: popular + verified multicolor ("any" color mode)
            RawModel("p:good", "Printables", "Home & Planters", "Dual Color Spiral Planter (AMS)", "https://ex/good", "https://ex/good.png", "B", "https://ex/b", 310, 1400, mmu=True),
        ]

        with tempfile.TemporaryDirectory() as tmp:
            out_path = Path(tmp) / "catalog.json"
            cache_path = Path(tmp) / "cache.json"
            # Seed a legacy v1 unverified model in catalog.json to verify it is purged
            out_path.write_text(
                json.dumps(
                    {
                        "schemaVersion": 1,
                        "models": [
                            {
                                "id": "p:stale",
                                "category": "Home & Planters",
                                "title": "Old Unpopular Monocolor Print",
                                "thumbnailUrl": "https://ex/stale.png",
                                "likes": 3,
                                "downloads": 12,
                                "colors": [{"hex": "#E72F1D"}, {"hex": "#0066D9"}],
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )

            cat = run_poll(
                output_path=out_path,
                cache_path=cache_path,
                adapters=[_FakeAdapter(http, models)],
                http_client=http,
                categories=cats,
            )
            self.assertEqual(downloaded_urls, ["https://ex/good.png"])
            self.assertEqual([m["id"] for m in cat["models"]], ["p:good"])
            self.assertEqual(cat["models"][0]["colorMode"], "any")
            self.assertEqual(cat["stats"]["skippedLowPopularity"], 1)
            self.assertEqual(cat["stats"]["skippedNotMulticolorMeta"], 2)

    def test_cursor_pagination_advances_and_wraps_across_runs(self) -> None:
        multi_png = _png_bytes(multicolor=True)
        seen_pages: List[int] = []

        class _PagedAdapter(BaseAdapter):
            source_name = "Printables"
            requires_secret = False

            def search_category(
                self, category_name, queries, limit_per_query=2, pages_per_query=1, page_offsets=None
            ):
                q = queries[0]
                page = (page_offsets or {}).get(q, 0)
                seen_pages.append(page)
                self.last_query_counts = {q: limit_per_query}
                return [
                    RawModel(
                        f"p:{page}_{i}",
                        "Printables",
                        category_name,
                        f"HueForge Art p{page}-{i}",
                        f"https://ex/{page}-{i}",
                        f"https://ex/{page}-{i}.png",
                        "Maker",
                        "https://ex/m",
                        100 + page,
                        500,
                        mmu=True,
                    )
                    for i in range(limit_per_query)
                ]

        http = PoliteHttpClient(delay_seconds=0.0, opener=lambda r, t: (200, multi_png, {}))
        cats = [{"id": "hueforge-art", "name": "HueForge & Art", "queries": ["hueforge"]}]

        with tempfile.TemporaryDirectory() as tmp:
            out_path = Path(tmp) / "catalog.json"
            cache_path = Path(tmp) / "cache.json"
            adapter = _PagedAdapter(http)
            # Run 4 passes with max_cursor_pages=3 -> should visit pages 0, 1, 2, then wrap to 0!
            for _ in range(4):
                cat = run_poll(
                    output_path=out_path,
                    cache_path=cache_path,
                    adapters=[adapter],
                    http_client=http,
                    categories=cats,
                    limit_per_query=2,
                    max_cursor_pages=3,
                    max_new_images=10,
                )
            self.assertEqual(seen_pages, [0, 1, 2, 0])
            # All 6 unique models from pages 0, 1, 2 should be accumulated in catalog.json
            self.assertEqual(cat["stats"]["totalModels"], 6)

    def test_auto_route_per_query_cursors_and_v1_cache_pruning(self) -> None:
        multi_png = _png_bytes(multicolor=True)

        class _MultiQueryAdapter(BaseAdapter):
            source_name = "Printables"
            requires_secret = False

            def search_category(
                self, category_name, queries, limit_per_query=2, pages_per_query=1, page_offsets=None
            ):
                self.last_query_counts = {q: limit_per_query for q in queries}
                return [
                    # Hot query 'multicolor' returns popular models for Tabletop & Functional
                    RawModel(
                        "p:chess", "Printables", category_name, "Multicolor Travel Chess Set",
                        "https://ex/chess", "https://ex/chess.png", "M", "https://ex/m",
                        400, 1500, mmu=True, source_category="Board Games", source_query="multicolor",
                    ),
                    RawModel(
                        "p:stand", "Printables", category_name, "Dual Color Phone Stand (No AMS)",
                        "https://ex/stand", "https://ex/stand.png", "M", "https://ex/m",
                        350, 1200, mmu=True, source_category="Office", source_query="multicolor",
                    ),
                    # Printer-part source category should be rejected before thumbnail fetch
                    RawModel(
                        "p:printerpart", "Printables", category_name, "Multicolor Toolhead Bracket",
                        "https://ex/part", "https://ex/part.png", "M", "https://ex/m",
                        900, 4000, mmu=True, source_category="Bambu Lab Parts & Upgrades", source_query="multicolor",
                    ),
                    # Exhausted query 'rare_query' has only low-popularity results -> its cursor should wrap to 0
                    RawModel(
                        "p:low", "Printables", category_name, "Multicolor Rare Thing",
                        "https://ex/low", "https://ex/low.png", "M", "https://ex/m",
                        5, 12, mmu=True, source_category="Gadgets", source_query="rare_query",
                    ),
                ]

        http = PoliteHttpClient(delay_seconds=0.0, opener=lambda r, t: (200, multi_png, {}))
        cats = [
            {"id": "multi-material", "name": "Multi-Material", "autoRoute": True, "queries": ["multicolor", "rare_query"]}
        ]

        with tempfile.TemporaryDirectory() as tmp:
            out_path = Path(tmp) / "catalog.json"
            cache_path = Path(tmp) / "cache.json"
            # Seed a legacy v1 cache entry that should be pruned on save_cache()
            cache_path.write_text(
                json.dumps(
                    {
                        "version": 3,
                        "cursors": {"Printables:Multi-Material:rare_query": 3},
                        "entries": {
                            "p:legacy_v1": {
                                "thumbnailUrl": "https://ex/old.png",
                                "isMulticolor": True,
                                "colors": [{"hex": "#000000"}, {"hex": "#FFFFFF"}],
                                "extractorVersion": 1,
                            }
                        },
                    }
                ),
                encoding="utf-8",
            )

            cat = run_poll(
                output_path=out_path,
                cache_path=cache_path,
                adapters=[_MultiQueryAdapter(http)],
                http_client=http,
                categories=cats,
                limit_per_query=2,
                max_cursor_pages=10,
                max_new_images=10,
            )

            by_id = {m["id"]: m for m in cat["models"]}
            self.assertEqual(set(by_id.keys()), {"p:chess", "p:stand"})
            self.assertEqual(by_id["p:chess"]["category"], "Tabletop & Minis")
            self.assertEqual(by_id["p:stand"]["category"], "Functional & Desk")

            saved_cache = json.loads(cache_path.read_text(encoding="utf-8"))
            # Legacy v1 entry pruned to keep cache.json lean
            self.assertNotIn("p:legacy_v1", saved_cache["entries"])
            # Hot query advanced to page 1; exhausted query wrapped cleanly back to 0!
            self.assertEqual(saved_cache["cursors"]["Printables:Multi-Material:multicolor"], 1)
            self.assertEqual(saved_cache["cursors"]["Printables:Multi-Material:rare_query"], 0)


if __name__ == "__main__":
    unittest.main()

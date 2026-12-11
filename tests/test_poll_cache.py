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
                title="Single Color Green Frog",
                url="https://www.printables.com/model/101-single",
                thumbnail_url="https://media.printables.com/single-101.png",
                creator="MakerTwo",
                creator_url="https://www.printables.com/@MakerTwo",
                likes=90,
                downloads=400,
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


if __name__ == "__main__":
    unittest.main()

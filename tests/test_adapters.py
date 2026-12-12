"""Unit tests for Printables, Thingiverse, Cults 3D, and MyMiniFactory adapters."""

import base64
import json
import unittest
import urllib.error
import urllib.request
from typing import Dict, List, Tuple

from poller.adapters import (
    Cults3DAdapter,
    MyMiniFactoryAdapter,
    PoliteHttpClient,
    PrintablesAdapter,
    ThingiverseAdapter,
    compute_popularity_score,
)


class AdapterTests(unittest.TestCase):
    def test_polite_pacing_enforces_1_5s_delay(self) -> None:
        slept: List[float] = []
        now = [100.0]

        def fake_clock() -> float:
            return now[0]

        def fake_sleep(sec: float) -> None:
            slept.append(sec)
            now[0] += sec

        def fake_open(req: urllib.request.Request, timeout: float) -> Tuple[int, bytes, Dict[str, str]]:
            now[0] += 0.2  # simulate 200ms request
            return 200, b"{}", {}

        client = PoliteHttpClient(
            delay_seconds=1.5,
            sleep_fn=fake_sleep,
            clock_fn=fake_clock,
            opener=fake_open,
        )
        client.get_json("https://example.test/1")
        client.get_json("https://example.test/2")
        self.assertEqual(len(slept), 1)
        self.assertAlmostEqual(slept[0], 1.3, places=2)

    def test_retry_on_429_rate_limit(self) -> None:
        calls = [0]
        slept: List[float] = []

        def fake_open(req: urllib.request.Request, timeout: float) -> Tuple[int, bytes, Dict[str, str]]:
            calls[0] += 1
            if calls[0] == 1:
                raise urllib.error.HTTPError(req.full_url, 429, "Too Many Requests", {}, None)
            return 200, b'{"ok": true}', {}

        client = PoliteHttpClient(delay_seconds=0.0, sleep_fn=slept.append, opener=fake_open)
        data = client.get_json("https://example.test/retry")
        self.assertEqual(data, {"ok": True})
        self.assertEqual(calls[0], 2)
        self.assertEqual(len(slept), 1)

    def test_printables_adapter_parses_graphql_response(self) -> None:
        seen_payloads: List[dict] = []

        def fake_open(req: urllib.request.Request, timeout: float) -> Tuple[int, bytes, Dict[str, str]]:
            seen_payloads.append(json.loads(req.data.decode("utf-8")))
            resp = {
                "data": {
                    "searchPrints2": {
                        "items": [
                            {
                                "id": "1568949",
                                "name": "Flexi Articulated Axolotl (Multicolor)",
                                "slug": "flexi-articulated-axolotl-multicolor",
                                "likesCount": 553,
                                "downloadCount": 4594,
                                "datePublished": "2026-03-10T23:00:40Z",
                                "user": {"handle": "WiggleWorks", "publicUsername": "WiggleWorks"},
                                "image": {"filePath": "media/prints/1568949/images/preview.png"},
                            }
                        ]
                    }
                }
            }
            return 200, json.dumps(resp).encode("utf-8"), {}

        http = PoliteHttpClient(delay_seconds=0.0, opener=fake_open)
        adapter = PrintablesAdapter(http)
        self.assertTrue(adapter.is_configured())
        models = adapter.search_category("Flexi & Articulated", ["multicolor flexi"], limit_per_query=5)

        self.assertEqual(len(models), 1)
        self.assertEqual(seen_payloads[0]["variables"]["ordering"], "popular")
        m = models[0]
        self.assertEqual(m.id, "printables:1568949")
        self.assertEqual(m.url, "https://www.printables.com/model/1568949-flexi-articulated-axolotl-multicolor")
        self.assertEqual(m.thumbnail_url, "https://media.printables.com/media/prints/1568949/images/preview.png")
        self.assertEqual(m.creator, "WiggleWorks")
        self.assertEqual(m.likes, 553)
        self.assertEqual(m.downloads, 4594)
        self.assertEqual(m.popularity_score, compute_popularity_score(553, 4594))

    def test_printables_adapter_offset_pagination(self) -> None:
        seen_offsets: List[int] = []

        def fake_open(req: urllib.request.Request, timeout: float) -> Tuple[int, bytes, Dict[str, str]]:
            variables = json.loads(req.data.decode("utf-8"))["variables"]
            offset = int(variables["offset"])
            seen_offsets.append(offset)
            items = [
                {
                    "id": str(offset + idx + 1),
                    "name": f"Model {offset + idx + 1}",
                    "slug": f"model-{offset + idx + 1}",
                    "likesCount": 100 - idx,
                    "downloadCount": 500,
                    "user": {"handle": "maker", "publicUsername": "Maker"},
                    "image": {"filePath": f"media/prints/{offset + idx + 1}.png"},
                }
                for idx in range(2)
            ]
            return 200, json.dumps({"data": {"searchPrints2": {"items": items}}}).encode("utf-8"), {}

        http = PoliteHttpClient(delay_seconds=0.0, opener=fake_open)
        adapter = PrintablesAdapter(http)
        models = adapter.search_category("HueForge & Art", ["hueforge"], limit_per_query=2, pages_per_query=2)
        self.assertEqual(seen_offsets, [0, 2])
        self.assertEqual([m.id for m in models], ["printables:1", "printables:2", "printables:3", "printables:4"])

    def test_optional_adapters_skip_cleanly_without_secrets(self) -> None:
        http = PoliteHttpClient(delay_seconds=0.0)
        tv = ThingiverseAdapter(http, token="")
        cults = Cults3DAdapter(http, user="", api_key="")
        mmf = MyMiniFactoryAdapter(http, api_key="")
        self.assertFalse(tv.is_configured())
        self.assertFalse(cults.is_configured())
        self.assertFalse(mmf.is_configured())
        self.assertEqual(tv.search_category("Home & Planters", ["planter"]), [])
        self.assertEqual(cults.search_category("Home & Planters", ["planter"]), [])
        self.assertEqual(mmf.search_category("Home & Planters", ["planter"]), [])

    def test_thingiverse_cults3d_and_mmf_adapters_with_credentials(self) -> None:
        recorded_reqs: List[urllib.request.Request] = []

        def fake_open(req: urllib.request.Request, timeout: float) -> Tuple[int, bytes, Dict[str, str]]:
            recorded_reqs.append(req)
            if "api.thingiverse.com" in req.full_url:
                return 200, json.dumps({
                    "hits": [{
                        "id": 98765,
                        "name": "Multicolor Desk Tray",
                        "public_url": "https://www.thingiverse.com/thing:98765",
                        "preview_image": "https://cdn.thingiverse.com/preview.jpg",
                        "creator": {"name": "MakerA", "public_url": "https://www.thingiverse.com/MakerA"},
                        "like_count": 420,
                        "download_count": 1900,
                    }]
                }).encode("utf-8"), {}
            if "cults3d.com/graphql" in req.full_url:
                return 200, json.dumps({
                    "data": {
                        "creationsSearchBatch": {
                            "results": [{
                                "id": "c-42",
                                "name": "Multicolor Dice Tower",
                                "url": "https://cults3d.com/en/3d-model/game/dice-tower",
                                "illustrationImageUrl": "https://images.cults3d.com/tower.jpg",
                                "likesCount": 310,
                                "downloadsCount": 880,
                                "creator": {"nick": "DiceForge", "url": "https://cults3d.com/en/users/DiceForge"},
                            }]
                        }
                    }
                }).encode("utf-8"), {}
            if "myminifactory.com/api/v2" in req.full_url:
                return 200, json.dumps({
                    "items": [{
                        "id": 7711,
                        "name": "Multicolor Dragon Mini",
                        "url": "https://www.myminifactory.com/object/3d-print-7711",
                        "images": [{"standard": {"url": "https://cdn.mmf.com/dragon.jpg"}}],
                        "designer": {"name": "MiniSculpt", "profile_url": "https://www.myminifactory.com/users/MiniSculpt"},
                        "likes": 250,
                        "views": 3200,
                    }]
                }).encode("utf-8"), {}
            raise AssertionError(f"Unexpected URL {req.full_url}")

        http = PoliteHttpClient(delay_seconds=0.0, opener=fake_open)

        tv = ThingiverseAdapter(http, token="tv_secret")
        tv_models = tv.search_category("Functional & Desk", ["multicolor tray"])
        self.assertEqual(len(tv_models), 1)
        self.assertEqual(tv_models[0].id, "thingiverse:98765")
        self.assertEqual(recorded_reqs[0].get_header("Authorization"), "Bearer tv_secret")

        cults = Cults3DAdapter(http, user="alice", api_key="k123")
        cults_models = cults.search_category("Tabletop & Minis", ["dice tower"])
        self.assertEqual(len(cults_models), 1)
        self.assertEqual(cults_models[0].id, "cults3d:c-42")
        expected_basic = "Basic " + base64.b64encode(b"alice:k123").decode("ascii")
        self.assertEqual(recorded_reqs[1].get_header("Authorization"), expected_basic)

        mmf = MyMiniFactoryAdapter(http, api_key="mmf_key")
        mmf_models = mmf.search_category("Tabletop & Minis", ["dragon"])
        self.assertEqual(len(mmf_models), 1)
        self.assertEqual(mmf_models[0].id, "mmf:7711")
        self.assertIn("key=mmf_key", recorded_reqs[2].full_url)


if __name__ == "__main__":
    unittest.main()

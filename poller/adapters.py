"""ToS-compliant official API adapters with polite 1.5s rate-limit pacing.

Adapters:
- PrintablesAdapter: Public GraphQL API (https://api.printables.com/graphql/,
  searchPrints2 ordering: popular — no API key required)
- ThingiverseAdapter: Official REST API v1 (optional THINGIVERSE_TOKEN)
- Cults3DAdapter: Official GraphQL API (https://cults3d.com/graphql,
  creationsSearchBatch sort: BY_LIKES — optional CULTS3D_USER + CULTS3D_API_KEY)
- MyMiniFactoryAdapter: Official REST API v2 (optional MMF_API_KEY)
"""

from __future__ import annotations

import base64
import json
import math
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Mapping, Optional, Sequence, Tuple

USER_AGENT = "SpoolMatch/1.0 (+https://github.com/reservedparking-stack/spoolmatch; polite-daily-poller)"

CATEGORIES: Tuple[Dict[str, object], ...] = (
    {
        "id": "flexi-articulated",
        "name": "Flexi & Articulated",
        "queries": [
            "multicolor flexi",
            "flexi ams",
            "articulated multicolor",
            "articulated mmu",
            "multicolor fidget",
        ],
    },
    {
        "id": "functional-desk",
        "name": "Functional & Desk",
        "queries": [
            "multicolor desk organizer",
            "multicolor coaster",
            "multicolor gridfinity",
            "multicolor box",
            "multicolor tray",
        ],
    },
    {
        "id": "gaming-pop-culture",
        "name": "Gaming & Pop Culture",
        "queries": [
            "multicolor pokemon",
            "ams pokemon",
            "pokemon mmu",
            "multicolor mario",
            "multicolor star wars",
        ],
    },
    {
        "id": "hueforge-art",
        "name": "HueForge & Art",
        "queries": [
            "hueforge",
            "hueforge bookmark",
            "multicolor wall art",
            "multicolor lightbox",
            "hueforge portrait",
        ],
    },
    {
        "id": "home-planters",
        "name": "Home & Planters",
        "queries": [
            "multicolor planter",
            "multicolor vase",
            "multicolor lamp",
            "multicolor ornament",
            "multicolor clock",
        ],
    },
    {
        "id": "tabletop-minis",
        "name": "Tabletop & Minis",
        "queries": [
            "multicolor dice",
            "multicolor chess",
            "multicolor catan",
            "catan mmu",
            "multicolor board game",
        ],
    },
    {
        "id": "keychains-quick",
        "name": "Keychains & Quick",
        "queries": [
            "multicolor keychain",
            "multicolor magnet",
            "multicolor badge",
            "multicolor bookmark",
            "ams keychain",
        ],
    },
    {
        "id": "multi-material",
        "name": "Multi-Material",
        "autoRoute": True,
        "queries": [
            "multicolor",
            "multi-color",
            "ams",
            "mmu",
            "mmu3",
            "no ams",
            "dual color",
            "two color",
            "filament swap",
            "color change",
            "color swap",
            "multi material tpu",
        ],
    },
)

CATEGORY_NAMES: Tuple[str, ...] = tuple(str(c["name"]) for c in CATEGORIES)


def compute_popularity_score(likes: int, downloads: int) -> float:
    """Compute a smooth 0..1000 popularity score from likes and downloads."""
    safe_likes = max(0, int(likes or 0))
    safe_downloads = max(0, int(downloads or 0))
    weighted = safe_likes * 6 + safe_downloads
    if weighted <= 0:
        return 0.0
    score = math.log10(1.0 + weighted) * 185.0
    return round(min(1000.0, score), 1)


def infer_materials(title: str, category: str) -> List[str]:
    """Infer likely filament material tags from title and category."""
    upper = title.upper()
    mats: List[str] = []
    if "TPU" in upper or "FLEXIBLE" in upper:
        mats.append("TPU")
    if "PETG" in upper:
        mats.append("PETG")
    if "PVA" in upper or "SOLUBLE" in upper:
        mats.append("PVA")
    if "PLA" in upper or not mats:
        if "PLA" not in mats:
            mats.insert(0, "PLA")
    if category == "Multi-Material" and len(mats) == 1:
        mats.append("TPU")
    return mats


@dataclass(frozen=True)
class RawModel:
    """Normalized model record returned by any 3D repository API adapter."""

    id: str
    source: str
    category: str
    title: str
    url: str
    thumbnail_url: str
    creator: str
    creator_url: str
    likes: int
    downloads: int
    published_at: str = ""
    materials: Tuple[str, ...] = field(default_factory=lambda: ("PLA",))
    makes: int = 0
    mmu: bool = False
    summary: str = ""
    tags: Tuple[str, ...] = field(default_factory=tuple)
    file_names: Tuple[str, ...] = field(default_factory=tuple)
    source_category: str = ""
    source_query: str = ""

    @property
    def popularity_score(self) -> float:
        return compute_popularity_score(self.likes, self.downloads)


class PoliteHttpClient:
    """Rate-limited urllib client honoring polite pacing (default 1.5s) and retry/backoff."""

    def __init__(
        self,
        delay_seconds: float = 1.5,
        timeout: float = 20.0,
        max_retries: int = 2,
        sleep_fn: Callable[[float], None] = time.sleep,
        clock_fn: Callable[[], float] = time.monotonic,
        opener: Optional[Callable[[urllib.request.Request, float], Tuple[int, bytes, Mapping[str, str]]]] = None,
    ) -> None:
        self.delay_seconds = max(0.0, float(delay_seconds))
        self.timeout = float(timeout)
        self.max_retries = max(0, int(max_retries))
        self._sleep = sleep_fn
        self._clock = clock_fn
        self._opener = opener or self._default_open
        self._last_request_at: Optional[float] = None
        self.request_count: int = 0

    @staticmethod
    def _default_open(
        req: urllib.request.Request, timeout: float
    ) -> Tuple[int, bytes, Mapping[str, str]]:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read(), dict(resp.headers.items())

    def _pace(self) -> None:
        if self._last_request_at is not None and self.delay_seconds > 0.0:
            elapsed = self._clock() - self._last_request_at
            remaining = self.delay_seconds - elapsed
            if remaining > 0.0:
                self._sleep(remaining)
        self._last_request_at = self._clock()

    def request_bytes(
        self,
        url: str,
        *,
        method: str = "GET",
        headers: Optional[Dict[str, str]] = None,
        body: Optional[bytes] = None,
    ) -> bytes:
        merged_headers = {
            "User-Agent": USER_AGENT,
            "Accept": "application/json, image/*;q=0.9, */*;q=0.8",
        }
        if headers:
            merged_headers.update(headers)

        attempt = 0
        while True:
            self._pace()
            self.request_count += 1
            req = urllib.request.Request(url, data=body, headers=merged_headers, method=method)
            try:
                status, payload, _ = self._opener(req, self.timeout)
                if 200 <= status < 300:
                    return payload
                raise urllib.error.HTTPError(url, status, f"HTTP {status}", {}, None)
            except urllib.error.HTTPError as exc:
                retryable = exc.code in (429, 500, 502, 503, 504)
                if retryable and attempt < self.max_retries:
                    attempt += 1
                    backoff = max(self.delay_seconds, 1.5) * (2 ** attempt)
                    self._sleep(backoff)
                    continue
                raise
            except urllib.error.URLError:
                if attempt < self.max_retries:
                    attempt += 1
                    backoff = max(self.delay_seconds, 1.0) * attempt
                    self._sleep(backoff)
                    continue
                raise

    def post_json(
        self,
        url: str,
        payload: Dict[str, object],
        *,
        headers: Optional[Dict[str, str]] = None,
    ) -> Dict[str, object]:
        req_headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if headers:
            req_headers.update(headers)
        raw = self.request_bytes(
            url,
            method="POST",
            headers=req_headers,
            body=json.dumps(payload).encode("utf-8"),
        )
        return json.loads(raw.decode("utf-8"))

    def get_json(
        self,
        url: str,
        *,
        headers: Optional[Dict[str, str]] = None,
    ) -> object:
        req_headers = {"Accept": "application/json"}
        if headers:
            req_headers.update(headers)
        raw = self.request_bytes(url, method="GET", headers=req_headers)
        return json.loads(raw.decode("utf-8"))


class BaseAdapter:
    """Base interface for all official 3D model repository adapters."""

    source_name: str = ""
    requires_secret: bool = False

    def __init__(self, http: PoliteHttpClient) -> None:
        self.http = http

    def is_configured(self) -> bool:
        return True

    def search_category(
        self,
        category_name: str,
        queries: Sequence[str],
        limit_per_query: int = 28,
        pages_per_query: int = 1,
        page_offsets: Optional[Mapping[str, int]] = None,
    ) -> List[RawModel]:
        raise NotImplementedError


class PrintablesAdapter(BaseAdapter):
    """Printables public GraphQL API adapter (no API key needed)."""

    source_name = "Printables"
    requires_secret = False
    ENDPOINT = "https://api.printables.com/graphql/"
    MEDIA_BASE = "https://media.printables.com/"

    QUERY = """
    query SearchPrints($query: String!, $limit: Int, $offset: Int, $ordering: SearchChoicesEnum) {
      searchPrints2(query: $query, printType: print, limit: $limit, offset: $offset, ordering: $ordering) {
        items {
          id
          name
          slug
          summary
          mmu
          likesCount
          downloadCount
          makesCount
          datePublished
          user {
            handle
            publicUsername
          }
          category {
            id
            name
          }
          image {
            filePath
          }
          tags {
            name
          }
          stls {
            name
          }
        }
      }
    }
    """

    def search_category(
        self,
        category_name: str,
        queries: Sequence[str],
        limit_per_query: int = 28,
        pages_per_query: int = 1,
        page_offsets: Optional[Mapping[str, int]] = None,
    ) -> List[RawModel]:
        results: List[RawModel] = []
        seen: set[str] = set()
        pages = max(1, int(pages_per_query))
        page_size = max(1, int(limit_per_query))
        self.last_query_counts: Dict[str, int] = {}

        for q in queries:
            start_page = max(0, int((page_offsets or {}).get(q, 0)))
            last_page_len = 0
            for page_step in range(pages):
                page_idx = start_page + page_step
                offset = page_idx * page_size
                data = self.http.post_json(
                    self.ENDPOINT,
                    {
                        "query": self.QUERY,
                        "variables": {
                            "query": q,
                            "limit": page_size,
                            "offset": offset,
                            "ordering": "popular",
                        },
                    },
                )
                items = (
                    ((data.get("data") or {}) if isinstance(data, dict) else {})
                    .get("searchPrints2", {})
                    .get("items", [])
                )
                last_page_len = len(items or [])
                if not items:
                    break
                for item in items:
                    if not isinstance(item, dict):
                        continue
                    raw_id = str(item.get("id") or "").strip()
                    slug = str(item.get("slug") or "").strip()
                    title = str(item.get("name") or "").strip()
                    img_path = ((item.get("image") or {}) if isinstance(item.get("image"), dict) else {}).get("filePath") or ""
                    if not raw_id or not title or not img_path:
                        continue
                    model_id = f"printables:{raw_id}"
                    if model_id in seen:
                        continue
                    seen.add(model_id)

                    user = item.get("user") if isinstance(item.get("user"), dict) else {}
                    handle = str(user.get("handle") or "maker").strip()
                    creator = str(user.get("publicUsername") or handle).strip()
                    cat_obj = item.get("category") if isinstance(item.get("category"), dict) else {}
                    source_category = str(cat_obj.get("name") or "").strip()
                    url = f"https://www.printables.com/model/{raw_id}-{slug}" if slug else f"https://www.printables.com/model/{raw_id}"
                    thumb = (
                        img_path
                        if str(img_path).startswith(("http://", "https://"))
                        else f"{self.MEDIA_BASE}{str(img_path).lstrip('/')}"
                    )
                    raw_tags = item.get("tags") if isinstance(item.get("tags"), list) else []
                    tags = tuple(
                        str(t.get("name") or "").strip()
                        for t in raw_tags
                        if isinstance(t, dict) and t.get("name")
                    )
                    raw_stls = item.get("stls") if isinstance(item.get("stls"), list) else []
                    file_names = tuple(
                        str(f.get("name") or "").strip()
                        for f in raw_stls
                        if isinstance(f, dict) and f.get("name")
                    )
                    results.append(
                        RawModel(
                            id=model_id,
                            source=self.source_name,
                            category=category_name,
                            title=title,
                            url=url,
                            thumbnail_url=thumb,
                            creator=creator,
                            creator_url=f"https://www.printables.com/@{handle}",
                            likes=int(item.get("likesCount") or 0),
                            downloads=int(item.get("downloadCount") or 0),
                            published_at=str(item.get("datePublished") or ""),
                            materials=tuple(infer_materials(title, category_name)),
                            makes=int(item.get("makesCount") or 0),
                            mmu=bool(item.get("mmu")),
                            summary=str(item.get("summary") or "").strip(),
                            tags=tags,
                            file_names=file_names,
                            source_category=source_category,
                            source_query=q,
                        )
                    )
                if last_page_len < page_size:
                    break
            self.last_query_counts[q] = last_page_len
        return results


class ThingiverseAdapter(BaseAdapter):
    """Thingiverse official REST API v1 adapter (optional THINGIVERSE_TOKEN)."""

    source_name = "Thingiverse"
    requires_secret = True
    API_BASE = "https://api.thingiverse.com"

    def __init__(self, http: PoliteHttpClient, token: Optional[str] = None) -> None:
        super().__init__(http)
        self.token = (token if token is not None else os.environ.get("THINGIVERSE_TOKEN", "")).strip()

    def is_configured(self) -> bool:
        return bool(self.token)

    def search_category(
        self,
        category_name: str,
        queries: Sequence[str],
        limit_per_query: int = 12,
    ) -> List[RawModel]:
        if not self.is_configured():
            return []
        results: List[RawModel] = []
        seen: set[str] = set()
        headers = {"Authorization": f"Bearer {self.token}"}

        for q in queries:
            encoded_q = urllib.parse.quote(q)
            url = (
                f"{self.API_BASE}/search/{encoded_q}"
                f"?type=things&sort=popular&per_page={int(limit_per_query)}"
            )
            payload = self.http.get_json(url, headers=headers)
            hits = payload.get("hits", []) if isinstance(payload, dict) else (payload if isinstance(payload, list) else [])
            for item in hits or []:
                if not isinstance(item, dict):
                    continue
                raw_id = str(item.get("id") or "").strip()
                title = str(item.get("name") or "").strip()
                thumb = str(item.get("preview_image") or item.get("thumbnail") or "").strip()
                if not raw_id or not title or not thumb:
                    continue
                model_id = f"thingiverse:{raw_id}"
                if model_id in seen:
                    continue
                seen.add(model_id)

                creator_obj = item.get("creator") if isinstance(item.get("creator"), dict) else {}
                creator = str(creator_obj.get("name") or "Thingiverse Maker").strip()
                creator_url = str(creator_obj.get("public_url") or f"https://www.thingiverse.com/{creator}").strip()
                public_url = str(item.get("public_url") or f"https://www.thingiverse.com/thing:{raw_id}").strip()
                likes = int(item.get("like_count") or 0)
                downloads = int(item.get("download_count") or item.get("collect_count") or 0)
                results.append(
                    RawModel(
                        id=model_id,
                        source=self.source_name,
                        category=category_name,
                        title=title,
                        url=public_url,
                        thumbnail_url=thumb,
                        creator=creator,
                        creator_url=creator_url,
                        likes=likes,
                        downloads=downloads,
                        published_at=str(item.get("created_at") or ""),
                        materials=tuple(infer_materials(title, category_name)),
                    )
                )
        return results


class Cults3DAdapter(BaseAdapter):
    """Cults 3D official GraphQL API adapter (optional CULTS3D_USER + CULTS3D_API_KEY)."""

    source_name = "Cults 3D"
    requires_secret = True
    ENDPOINT = "https://cults3d.com/graphql"

    QUERY = """
    query SearchCreations($query: String!, $limit: Int) {
      creationsSearchBatch(query: $query, sort: BY_LIKES, limit: $limit) {
        results {
          id
          name
          url(locale: EN)
          illustrationImageUrl
          downloadsCount
          likesCount
          publishedAt
          creator {
            nick
            url(locale: EN)
          }
        }
      }
    }
    """

    def __init__(
        self,
        http: PoliteHttpClient,
        user: Optional[str] = None,
        api_key: Optional[str] = None,
    ) -> None:
        super().__init__(http)
        self.user = (user if user is not None else os.environ.get("CULTS3D_USER", "")).strip()
        self.api_key = (api_key if api_key is not None else os.environ.get("CULTS3D_API_KEY", "")).strip()

    def is_configured(self) -> bool:
        return bool(self.user and self.api_key)

    def _auth_headers(self) -> Dict[str, str]:
        token = base64.b64encode(f"{self.user}:{self.api_key}".encode("utf-8")).decode("ascii")
        return {"Authorization": f"Basic {token}"}

    def search_category(
        self,
        category_name: str,
        queries: Sequence[str],
        limit_per_query: int = 12,
    ) -> List[RawModel]:
        if not self.is_configured():
            return []
        results: List[RawModel] = []
        seen: set[str] = set()
        headers = self._auth_headers()

        for q in queries:
            data = self.http.post_json(
                self.ENDPOINT,
                {
                    "query": self.QUERY,
                    "variables": {"query": q, "limit": int(limit_per_query)},
                },
                headers=headers,
            )
            batch = (
                ((data.get("data") or {}) if isinstance(data, dict) else {})
                .get("creationsSearchBatch", {})
                .get("results", [])
            )
            for item in batch or []:
                if not isinstance(item, dict):
                    continue
                raw_id = str(item.get("id") or "").strip()
                title = str(item.get("name") or "").strip()
                url = str(item.get("url") or "").strip()
                thumb = str(item.get("illustrationImageUrl") or "").strip()
                if not thumb and isinstance(item.get("illustrations"), list) and item["illustrations"]:
                    first_ill = item["illustrations"][0]
                    if isinstance(first_ill, dict):
                        thumb = str(first_ill.get("imageUrl") or "").strip()
                if not raw_id or not title or not url or not thumb:
                    continue
                model_id = f"cults3d:{raw_id}"
                if model_id in seen:
                    continue
                seen.add(model_id)

                creator_obj = item.get("creator") if isinstance(item.get("creator"), dict) else {}
                creator = str(creator_obj.get("nick") or "Cults Creator").strip()
                creator_url = str(creator_obj.get("url") or "https://cults3d.com").strip()
                results.append(
                    RawModel(
                        id=model_id,
                        source=self.source_name,
                        category=category_name,
                        title=title,
                        url=url,
                        thumbnail_url=thumb,
                        creator=creator,
                        creator_url=creator_url,
                        likes=int(item.get("likesCount") or 0),
                        downloads=int(item.get("downloadsCount") or 0),
                        published_at=str(item.get("publishedAt") or ""),
                        materials=tuple(infer_materials(title, category_name)),
                    )
                )
        return results


class MyMiniFactoryAdapter(BaseAdapter):
    """MyMiniFactory official REST API v2 adapter (optional MMF_API_KEY)."""

    source_name = "MyMiniFactory"
    requires_secret = True
    API_BASE = "https://www.myminifactory.com/api/v2"

    def __init__(self, http: PoliteHttpClient, api_key: Optional[str] = None) -> None:
        super().__init__(http)
        self.api_key = (api_key if api_key is not None else os.environ.get("MMF_API_KEY", "")).strip()

    def is_configured(self) -> bool:
        return bool(self.api_key)

    def search_category(
        self,
        category_name: str,
        queries: Sequence[str],
        limit_per_query: int = 12,
    ) -> List[RawModel]:
        if not self.is_configured():
            return []
        results: List[RawModel] = []
        seen: set[str] = set()

        for q in queries:
            params = urllib.parse.urlencode(
                {
                    "q": q,
                    "sort": "popularity",
                    "per_page": int(limit_per_query),
                    "key": self.api_key,
                }
            )
            payload = self.http.get_json(f"{self.API_BASE}/search?{params}")
            items = payload.get("items", []) if isinstance(payload, dict) else []
            for item in items or []:
                if not isinstance(item, dict):
                    continue
                raw_id = str(item.get("id") or "").strip()
                title = str(item.get("name") or "").strip()
                url = str(item.get("url") or "").strip()
                thumb = ""
                images = item.get("images")
                if isinstance(images, list) and images:
                    img0 = images[0] if isinstance(images[0], dict) else {}
                    std = img0.get("standard") if isinstance(img0.get("standard"), dict) else {}
                    tmb = img0.get("thumbnail") if isinstance(img0.get("thumbnail"), dict) else {}
                    orig = img0.get("original") if isinstance(img0.get("original"), dict) else {}
                    thumb = str(std.get("url") or tmb.get("url") or orig.get("url") or "").strip()
                if not raw_id or not title or not url or not thumb:
                    continue
                model_id = f"mmf:{raw_id}"
                if model_id in seen:
                    continue
                seen.add(model_id)

                designer = item.get("designer") if isinstance(item.get("designer"), dict) else {}
                creator = str(designer.get("name") or designer.get("username") or "MMF Designer").strip()
                creator_url = str(designer.get("profile_url") or "https://www.myminifactory.com").strip()
                results.append(
                    RawModel(
                        id=model_id,
                        source=self.source_name,
                        category=category_name,
                        title=title,
                        url=url,
                        thumbnail_url=thumb,
                        creator=creator,
                        creator_url=creator_url,
                        likes=int(item.get("likes") or 0),
                        downloads=int(item.get("views") or 0),
                        published_at=str(item.get("published_at") or ""),
                        materials=tuple(infer_materials(title, category_name)),
                    )
                )
        return results


def build_adapters(http: PoliteHttpClient) -> List[BaseAdapter]:
    """Instantiate all official adapters (optional ones stay idle if secrets are unset)."""
    return [
        PrintablesAdapter(http),
        ThingiverseAdapter(http),
        Cults3DAdapter(http),
        MyMiniFactoryAdapter(http),
    ]

"""Incremental daily multicolor 3D model catalog poller.

Polls official APIs by category with polite 1.5s pacing, reuses cached color
extractions for already-indexed thumbnails, extracts filament palettes via
CIELAB border flood-fill + k-means++ + CIEDE2000 shading merge for new models,
skips single-color prints, and atomically writes web/data/catalog.json.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import sys
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from .adapters import (
    CATEGORIES,
    CATEGORY_NAMES,
    BaseAdapter,
    PoliteHttpClient,
    RawModel,
    build_adapters,
)
from .color_extract import extract_colors_from_bytes

LOGGER = logging.getLogger("spoolmatch.poller")

DEFAULT_OUTPUT = Path("web/data/catalog.json")
DEFAULT_CACHE = Path("poller/cache.json")


def _utc_now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def load_cache(cache_path: Path, existing_catalog_path: Optional[Path] = None) -> Dict[str, Dict[str, object]]:
    """Load incremental extraction cache, seeded from existing catalog.json if present."""
    entries: Dict[str, Dict[str, object]] = {}

    if existing_catalog_path and existing_catalog_path.exists():
        try:
            existing = json.loads(existing_catalog_path.read_text(encoding="utf-8"))
            for model in existing.get("models", []):
                mid = model.get("id")
                if mid and model.get("thumbnailUrl") and model.get("colors"):
                    entries[str(mid)] = {
                        "thumbnailUrl": model["thumbnailUrl"],
                        "isMulticolor": True,
                        "colors": model["colors"],
                        "cachedModel": model,
                    }
        except Exception as exc:
            LOGGER.warning("Could not read existing catalog %s: %s", existing_catalog_path, exc)

    if cache_path.exists():
        try:
            raw = json.loads(cache_path.read_text(encoding="utf-8"))
            cached_entries = raw.get("entries", raw) if isinstance(raw, dict) else {}
            if isinstance(cached_entries, dict):
                for mid, entry in cached_entries.items():
                    if isinstance(entry, dict):
                        prior = entries.get(mid, {})
                        merged = dict(prior)
                        merged.update(entry)
                        entries[str(mid)] = merged
        except Exception as exc:
            LOGGER.warning("Could not read cache %s: %s", cache_path, exc)

    return entries


def load_cursors(cache_path: Path) -> Dict[str, int]:
    """Load persisted per-query pagination cursors from cache.json."""
    if not cache_path.exists():
        return {}
    try:
        raw = json.loads(cache_path.read_text(encoding="utf-8"))
        raw_cursors = raw.get("cursors", {}) if isinstance(raw, dict) else {}
        if isinstance(raw_cursors, dict):
            return {str(k): max(0, int(v)) for k, v in raw_cursors.items()}
    except Exception as exc:
        LOGGER.warning("Could not read cursors from %s: %s", cache_path, exc)
    return {}


def save_cache(
    cache_path: Path,
    entries: Dict[str, Dict[str, object]],
    cursors: Optional[Dict[str, int]] = None,
) -> None:
    """Persist compact incremental cache (1 JSON line per entry) and pagination cursors."""
    header = {
        "version": 2,
        "updatedAt": _utc_now_iso(),
        "cursors": dict(sorted((cursors or {}).items())),
    }
    header_json = json.dumps(header, indent=2, ensure_ascii=False)
    base = header_json[:-1].rstrip()

    entry_lines: List[str] = []
    for mid, entry in sorted(entries.items()):
        compact_entry = {
            "thumbnailUrl": entry.get("thumbnailUrl", ""),
            "isMulticolor": bool(entry.get("isMulticolor", False)),
            "colors": entry.get("colors", []),
            "skipReason": entry.get("skipReason"),
            "extractedAt": entry.get("extractedAt", ""),
        }
        entry_lines.append(
            f"    {json.dumps(mid, ensure_ascii=False)}: "
            f"{json.dumps(compact_entry, separators=(',', ':'), ensure_ascii=False)}"
        )

    if entry_lines:
        body = base + ',\n  "entries": {\n' + ",\n".join(entry_lines) + "\n  }\n}\n"
    else:
        body = base + ',\n  "entries": {}\n}\n'

    cache_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = cache_path.with_suffix(".json.tmp")
    tmp.write_text(body, encoding="utf-8")
    tmp.replace(cache_path)


def _model_to_record(raw: RawModel, colors: List[Dict[str, object]]) -> Dict[str, object]:
    return {
        "id": raw.id,
        "source": raw.source,
        "category": raw.category,
        "title": raw.title,
        "url": raw.url,
        "thumbnailUrl": raw.thumbnail_url,
        "creator": raw.creator,
        "creatorUrl": raw.creator_url,
        "attribution": f"{raw.creator} on {raw.source}",
        "likes": raw.likes,
        "downloads": raw.downloads,
        "popularityScore": raw.popularity_score,
        "colorCount": len(colors),
        "colors": colors,
        "materials": list(raw.materials),
        "publishedAt": raw.published_at,
    }


def _interleave_round_robin(
    buckets: Dict[str, List[RawModel]],
    category_order: Sequence[str],
) -> List[RawModel]:
    """Interleave uncached models round-robin across categories, highest popularity first."""
    queues: List[List[RawModel]] = []
    for cname in category_order:
        items = buckets.get(cname)
        if items:
            items.sort(key=lambda m: (m.popularity_score, m.likes, m.downloads), reverse=True)
            queues.append(items)

    ordered: List[RawModel] = []
    seen_ids: set[str] = set()
    idx = 0
    while True:
        added_any = False
        for q in queues:
            if idx < len(q):
                added_any = True
                m = q[idx]
                if m.id not in seen_ids:
                    seen_ids.add(m.id)
                    ordered.append(m)
        if not added_any:
            break
        idx += 1
    return ordered


def _format_catalog_json(catalog: Dict[str, object]) -> str:
    """Format catalog.json cleanly with 1 compact JSON line per model for fast loads & small diffs."""
    header = {k: v for k, v in catalog.items() if k != "models"}
    header_json = json.dumps(header, indent=2, ensure_ascii=False)
    # Strip closing brace so we can append compact per-line "models" array
    base = header_json[:-1].rstrip()
    models = catalog.get("models") or []
    if not models:
        return base + ',\n  "models": []\n}\n'
    model_lines = [
        "    " + json.dumps(m, separators=(",", ":"), ensure_ascii=False)
        for m in models  # type: ignore[union-attr]
    ]
    return base + ',\n  "models": [\n' + ",\n".join(model_lines) + "\n  ]\n}\n"


def run_poll(
    *,
    output_path: Path = DEFAULT_OUTPUT,
    cache_path: Path = DEFAULT_CACHE,
    adapters: Optional[Sequence[BaseAdapter]] = None,
    http_client: Optional[PoliteHttpClient] = None,
    delay_seconds: float = 1.5,
    limit_per_query: int = 28,
    pages_per_query: int = 1,
    max_cursor_pages: int = 6,
    max_per_category: int = 250,
    max_new_images: int = 180,
    categories: Sequence[Dict[str, object]] = CATEGORIES,
) -> Dict[str, object]:
    """Run one incremental poll pass across configured adapters and write catalog.json."""
    http = http_client or PoliteHttpClient(delay_seconds=delay_seconds)
    adapter_list = list(adapters) if adapters is not None else build_adapters(http)
    active_adapters = [a for a in adapter_list if a.is_configured()]

    cache = load_cache(cache_path, existing_catalog_path=output_path)
    cursors = load_cursors(cache_path)
    now_iso = _utc_now_iso()

    models_by_id: Dict[str, Dict[str, object]] = {}
    # Seed with previously valid models so transient API hiccups never wipe the catalog
    for mid, entry in cache.items():
        cached_model = entry.get("cachedModel")
        if isinstance(cached_model, dict) and cached_model.get("colors"):
            models_by_id[mid] = dict(cached_model)

    stats = {
        "polledRaw": 0,
        "cacheHits": 0,
        "imagesDownloaded": 0,
        "skippedSingleColor": 0,
        "imageErrors": 0,
        "adapterErrors": 0,
    }

    # Phase 1: Poll APIs across all categories using rotating page cursors
    uncached_by_cat: Dict[str, List[RawModel]] = {}
    polled_cat_names = [str(cat["name"]) for cat in categories]
    cursor_cycle = max(1, int(max_cursor_pages))

    for cat in categories:
        cat_name = str(cat["name"])
        queries = [str(q) for q in cat["queries"]]  # type: ignore[index]

        for adapter in active_adapters:
            page_offsets = {
                q: cursors.get(f"{adapter.source_name}:{cat_name}:{q}", 0) % cursor_cycle
                for q in queries
            }
            try:
                try:
                    raw_models = adapter.search_category(
                        cat_name,
                        queries,
                        limit_per_query=limit_per_query,
                        pages_per_query=pages_per_query,
                        page_offsets=page_offsets,
                    )
                except TypeError:
                    raw_models = adapter.search_category(
                        cat_name, queries, limit_per_query=limit_per_query
                    )
            except Exception as exc:
                stats["adapterErrors"] += 1
                LOGGER.warning(
                    "Adapter %s failed for category %s: %s",
                    adapter.source_name,
                    cat_name,
                    exc,
                )
                continue

            # Advance each query's page cursor (wrap to 0 if fewer than a full page came back)
            last_counts = getattr(adapter, "last_query_counts", None)
            for q in queries:
                ckey = f"{adapter.source_name}:{cat_name}:{q}"
                cur_page = page_offsets[q]
                returned_len = last_counts.get(q, limit_per_query) if isinstance(last_counts, dict) else limit_per_query
                if returned_len < limit_per_query:
                    cursors[ckey] = 0
                else:
                    cursors[ckey] = (cur_page + max(1, int(pages_per_query))) % cursor_cycle

            for raw in raw_models:
                stats["polledRaw"] += 1
                cached = cache.get(raw.id)

                # Incremental cache hit: same thumbnail URL -> skip photo download!
                if cached and cached.get("thumbnailUrl") == raw.thumbnail_url:
                    stats["cacheHits"] += 1
                    if not cached.get("isMulticolor"):
                        stats["skippedSingleColor"] += 1
                        continue
                    cached_colors = cached.get("colors")
                    if isinstance(cached_colors, list) and len(cached_colors) >= 2:
                        rec = _model_to_record(raw, cached_colors)
                        if raw.id not in models_by_id:
                            models_by_id[raw.id] = rec
                        else:
                            models_by_id[raw.id]["likes"] = max(
                                int(models_by_id[raw.id].get("likes", 0)), raw.likes
                            )
                            models_by_id[raw.id]["downloads"] = max(
                                int(models_by_id[raw.id].get("downloads", 0)), raw.downloads
                            )
                            models_by_id[raw.id]["popularityScore"] = max(
                                float(models_by_id[raw.id].get("popularityScore", 0.0)),
                                raw.popularity_score,
                            )
                        continue

                uncached_by_cat.setdefault(cat_name, []).append(raw)

    # Phase 2: Interleave uncached models round-robin across all categories (highest popularity first)
    to_extract = _interleave_round_robin(uncached_by_cat, polled_cat_names)

    for raw in to_extract:
        if stats["imagesDownloaded"] >= max_new_images:
            break
        # Skip if already resolved earlier in this same run under another category
        if raw.id in cache and cache[raw.id].get("thumbnailUrl") == raw.thumbnail_url:
            continue

        try:
            img_bytes = http.request_bytes(raw.thumbnail_url)
            stats["imagesDownloaded"] += 1
            extraction = extract_colors_from_bytes(img_bytes)
        except Exception as exc:
            stats["imageErrors"] += 1
            LOGGER.warning("Failed extracting image for %s: %s", raw.id, exc)
            continue

        if not extraction.is_multicolor or len(extraction.colors) < 2:
            stats["skippedSingleColor"] += 1
            cache[raw.id] = {
                "thumbnailUrl": raw.thumbnail_url,
                "isMulticolor": False,
                "colors": [],
                "skipReason": extraction.skip_reason or "single_color",
                "extractedAt": now_iso,
            }
            models_by_id.pop(raw.id, None)
            continue

        color_dicts = [c.to_dict() for c in extraction.colors]
        rec = _model_to_record(raw, color_dicts)
        models_by_id[raw.id] = rec
        cache[raw.id] = {
            "thumbnailUrl": raw.thumbnail_url,
            "isMulticolor": True,
            "colors": color_dicts,
            "skipReason": None,
            "extractedAt": now_iso,
        }

    # Cap per category while keeping the most popular models in each category
    by_cat: Dict[str, List[Dict[str, object]]] = {name: [] for name in CATEGORY_NAMES}
    for model in models_by_id.values():
        cname = str(model.get("category") or "")
        by_cat.setdefault(cname, []).append(model)

    final_models: List[Dict[str, object]] = []
    category_counts: Dict[str, int] = {}
    for cname in CATEGORY_NAMES:
        bucket = by_cat.get(cname, [])
        bucket.sort(
            key=lambda m: (
                float(m.get("popularityScore", 0.0)),
                int(m.get("likes", 0)),
                int(m.get("downloads", 0)),
            ),
            reverse=True,
        )
        trimmed = bucket[:max_per_category]
        category_counts[cname] = len(trimmed)
        final_models.extend(trimmed)

    # Sort overall catalog by popularityScore descending
    final_models.sort(
        key=lambda m: (
            float(m.get("popularityScore", 0.0)),
            int(m.get("likes", 0)),
        ),
        reverse=True,
    )

    catalog = {
        "schemaVersion": 1,
        "generatedAt": now_iso,
        "sources": [
            {
                "name": a.source_name,
                "active": a.is_configured(),
                "requiresSecret": a.requires_secret,
            }
            for a in adapter_list
        ],
        "categories": list(CATEGORY_NAMES),
        "categoryCounts": category_counts,
        "stats": {
            "totalModels": len(final_models),
            **stats,
        },
        "models": final_models,
    }

    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_out = output_path.with_suffix(".json.tmp")
    tmp_out.write_text(_format_catalog_json(catalog), encoding="utf-8")
    tmp_out.replace(output_path)

    save_cache(cache_path, cache, cursors=cursors)
    return catalog


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="SpoolMatch continuous multicolor 3D model poller")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT, help="Output catalog JSON path")
    parser.add_argument("--cache", type=Path, default=DEFAULT_CACHE, help="Incremental cache JSON path")
    parser.add_argument("--delay", type=float, default=1.5, help="Polite request pacing in seconds")
    parser.add_argument("--limit-per-query", type=int, default=28, help="Results per API query")
    parser.add_argument("--pages-per-query", type=int, default=1, help="Result pages per API query per run")
    parser.add_argument("--max-cursor-pages", type=int, default=6, help="Pagination depth before cycling back to page 0")
    parser.add_argument("--max-per-category", type=int, default=250, help="Max retained models per category")
    parser.add_argument("--max-new-images", type=int, default=180, help="Max new thumbnails to download per run")
    parser.add_argument("--verbose", action="store_true", help="Enable verbose logging")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    logging.getLogger("PIL").setLevel(logging.WARNING)

    catalog = run_poll(
        output_path=args.output,
        cache_path=args.cache,
        delay_seconds=args.delay,
        limit_per_query=args.limit_per_query,
        pages_per_query=args.pages_per_query,
        max_cursor_pages=args.max_cursor_pages,
        max_per_category=args.max_per_category,
        max_new_images=args.max_new_images,
    )
    LOGGER.info(
        "Polled catalog ready: %d multicolor models across %d categories (stats=%s)",
        catalog["stats"]["totalModels"],
        len(catalog["categories"]),
        catalog["stats"],
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())

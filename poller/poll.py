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
from dataclasses import replace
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
from .classify import (
    classify_category,
    classify_color_mode,
    has_multicolor_metadata,
    is_excluded_utility,
    is_popular_model,
)
from .color_extract import extract_colors_from_bytes

LOGGER = logging.getLogger("spoolmatch.poller")

DEFAULT_OUTPUT = Path("web/data/catalog.json")
DEFAULT_CACHE = Path("poller/cache.json")
EXTRACTOR_VERSION = 2


def _utc_now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def load_cache(cache_path: Path, existing_catalog_path: Optional[Path] = None) -> Dict[str, Dict[str, object]]:
    """Load incremental extraction cache, seeded from existing catalog.json if present."""
    entries: Dict[str, Dict[str, object]] = {}

    if existing_catalog_path and existing_catalog_path.exists():
        try:
            existing = json.loads(existing_catalog_path.read_text(encoding="utf-8"))
            schema_ver = int(existing.get("schemaVersion") or 1)
            for model in existing.get("models", []):
                mid = model.get("id")
                if mid and model.get("thumbnailUrl") and model.get("colors"):
                    entries[str(mid)] = {
                        "thumbnailUrl": model["thumbnailUrl"],
                        "isMulticolor": True,
                        "colors": model["colors"],
                        "extractorVersion": EXTRACTOR_VERSION if schema_ver >= 2 else 1,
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
    """Persist compact incremental cache (current extractorVersion only) and pagination cursors."""
    header = {
        "version": 3,
        "extractorVersion": EXTRACTOR_VERSION,
        "updatedAt": _utc_now_iso(),
        "cursors": dict(sorted((cursors or {}).items())),
    }
    header_json = json.dumps(header, indent=2, ensure_ascii=False)
    base = header_json[:-1].rstrip()

    entry_lines: List[str] = []
    for mid, entry in sorted(entries.items()):
        ver = int(entry.get("extractorVersion") or 1)
        if ver < EXTRACTOR_VERSION:
            continue
        compact_entry = {
            "thumbnailUrl": entry.get("thumbnailUrl", ""),
            "isMulticolor": bool(entry.get("isMulticolor", False)),
            "colors": entry.get("colors", []),
            "skipReason": entry.get("skipReason"),
            "extractedAt": entry.get("extractedAt", ""),
            "extractorVersion": ver,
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
    color_mode = classify_color_mode(raw.title, raw.category, raw.summary, raw.tags)
    return {
        "id": raw.id,
        "source": raw.source,
        "category": raw.category,
        "colorMode": color_mode,
        "verifiedMulticolor": True,
        "title": raw.title,
        "url": raw.url,
        "thumbnailUrl": raw.thumbnail_url,
        "creator": raw.creator,
        "creatorUrl": raw.creator_url,
        "attribution": f"{raw.creator} on {raw.source}",
        "likes": raw.likes,
        "downloads": raw.downloads,
        "makes": raw.makes,
        "popularityScore": raw.popularity_score,
        "colorCount": len(colors),
        "colors": colors,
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
    base = header_json[:-1].rstrip()
    models = catalog.get("models") or []
    if not models:
        return base + ',\n  "models": []\n}\n'
    model_lines = [
        "    " + json.dumps(m, separators=(",", ":"), ensure_ascii=False)
        for m in models  # type: ignore[union-attr]
    ]
    return base + ',\n  "models": [\n' + ",\n".join(model_lines) + "\n  ]\n}\n"


def _catalog_age_hours(output_path: Path) -> float:
    """Return hours elapsed since existing catalog.json generatedAt, or inf if unreadable."""
    if not output_path.exists():
        return float("inf")
    try:
        existing = json.loads(output_path.read_text(encoding="utf-8"))
        ts = str(existing.get("generatedAt") or "").strip()
        if not ts:
            return float("inf")
        parsed = dt.datetime.fromisoformat(ts.replace("Z", "+00:00"))
        delta = dt.datetime.now(dt.timezone.utc) - parsed
        return max(0.0, delta.total_seconds() / 3600.0)
    except Exception:
        return float("inf")


def run_poll(
    *,
    output_path: Path = DEFAULT_OUTPUT,
    cache_path: Path = DEFAULT_CACHE,
    adapters: Optional[Sequence[BaseAdapter]] = None,
    http_client: Optional[PoliteHttpClient] = None,
    delay_seconds: float = 1.5,
    limit_per_query: int = 28,
    pages_per_query: int = 1,
    max_cursor_pages: int = 25,
    max_per_category: int = 400,
    max_new_images: int = 120,
    min_likes: int = 50,
    min_downloads: int = 150,
    require_multicolor_meta: bool = True,
    reset_cursors: bool = False,
    refresh_metrics_hours: float = 0.0,
    categories: Sequence[Dict[str, object]] = CATEGORIES,
) -> Dict[str, object]:
    """Run one incremental poll pass collecting only popular, verified multicolor models."""
    http = http_client or PoliteHttpClient(delay_seconds=delay_seconds)
    adapter_list = list(adapters) if adapters is not None else build_adapters(http)
    active_adapters = [a for a in adapter_list if a.is_configured()]

    cache = load_cache(cache_path, existing_catalog_path=output_path)
    cursors = {} if reset_cursors else load_cursors(cache_path)
    now_iso = _utc_now_iso()

    prev_model_ids: set[str] = set()
    prev_cat_by_id: Dict[str, str] = {}
    models_by_id: Dict[str, Dict[str, object]] = {}
    # Seed ONLY previously verified, popular, non-utility multicolor models
    for mid, entry in cache.items():
        cached_model = entry.get("cachedModel")
        if not isinstance(cached_model, dict) or not cached_model.get("colors"):
            continue
        prev_model_ids.add(mid)
        prev_cat_by_id[mid] = str(cached_model.get("category") or "")
        if len(cached_model.get("colors", [])) < 2:
            continue
        if require_multicolor_meta and not cached_model.get("verifiedMulticolor"):
            continue
        title = str(cached_model.get("title") or "")
        if is_excluded_utility(title):
            continue
        if not is_popular_model(
            int(cached_model.get("likes") or 0),
            int(cached_model.get("downloads") or 0),
            int(cached_model.get("makes") or 0),
            min_likes=min_likes,
            min_downloads=min_downloads,
        ):
            continue
        seeded = dict(cached_model)
        if seeded.get("category") == "Multi-Material":
            seeded["category"] = classify_category(title, "Multi-Material")
        seeded["colorMode"] = classify_color_mode(
            title, str(seeded.get("category") or "")
        )
        models_by_id[mid] = seeded

    stats = {
        "polledRaw": 0,
        "skippedLowPopularity": 0,
        "skippedNotMulticolorMeta": 0,
        "cacheHits": 0,
        "imagesDownloaded": 0,
        "skippedSingleColor": 0,
        "imageErrors": 0,
        "adapterErrors": 0,
    }

    # Phase 1: Poll APIs across all categories using rotating per-query page cursors
    uncached_by_cat: Dict[str, List[RawModel]] = {}
    polled_cat_names = [str(cat["name"]) for cat in categories]
    cursor_cycle = max(1, int(max_cursor_pages))

    for cat in categories:
        cat_name = str(cat["name"])
        auto_route = bool(cat.get("autoRoute", False))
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

            # Track popularity per query (with category-wide fallback for legacy/test adapters)
            popular_in_batch = 0
            popular_by_query: Dict[str, int] = {}
            has_query_attribution = False
            for raw in raw_models:
                stats["polledRaw"] += 1
                if raw.source_query:
                    has_query_attribution = True

                # Gate 1: Strict popularity threshold ("collect only popular")
                if not is_popular_model(
                    raw.likes,
                    raw.downloads,
                    raw.makes,
                    min_likes=min_likes,
                    min_downloads=min_downloads,
                ):
                    stats["skippedLowPopularity"] += 1
                    continue
                popular_in_batch += 1
                if raw.source_query:
                    popular_by_query[raw.source_query] = popular_by_query.get(raw.source_query, 0) + 1

                # Gate 2: Structured multicolor metadata + source taxonomy verification
                if require_multicolor_meta and not has_multicolor_metadata(
                    raw.title,
                    raw.summary,
                    raw.tags,
                    raw.file_names,
                    mmu=raw.mmu,
                    source_category=raw.source_category,
                ):
                    stats["skippedNotMulticolorMeta"] += 1
                    continue

                target_cat = (
                    classify_category(
                        raw.title,
                        cat_name,
                        raw.summary,
                        raw.tags,
                        raw.source_category,
                    )
                    if auto_route
                    else cat_name
                )
                routed_raw = replace(raw, category=target_cat) if target_cat != raw.category else raw

                cached = cache.get(routed_raw.id)
                # Incremental cache hit: same thumbnail URL & current extractor version -> skip photo download!
                if (
                    cached
                    and cached.get("thumbnailUrl") == routed_raw.thumbnail_url
                    and int(cached.get("extractorVersion") or 1) == EXTRACTOR_VERSION
                ):
                    stats["cacheHits"] += 1
                    if not cached.get("isMulticolor"):
                        stats["skippedSingleColor"] += 1
                        continue
                    cached_colors = cached.get("colors")
                    if isinstance(cached_colors, list) and len(cached_colors) >= 2:
                        rec = _model_to_record(routed_raw, cached_colors)
                        if routed_raw.id not in models_by_id:
                            models_by_id[routed_raw.id] = rec
                        else:
                            models_by_id[routed_raw.id]["likes"] = max(
                                int(models_by_id[routed_raw.id].get("likes", 0)), routed_raw.likes
                            )
                            models_by_id[routed_raw.id]["downloads"] = max(
                                int(models_by_id[routed_raw.id].get("downloads", 0)), routed_raw.downloads
                            )
                            models_by_id[routed_raw.id]["makes"] = max(
                                int(models_by_id[routed_raw.id].get("makes", 0)), routed_raw.makes
                            )
                            models_by_id[routed_raw.id]["popularityScore"] = max(
                                float(models_by_id[routed_raw.id].get("popularityScore", 0.0)),
                                routed_raw.popularity_score,
                            )
                            models_by_id[routed_raw.id]["verifiedMulticolor"] = True
                            models_by_id[routed_raw.id]["colorMode"] = rec["colorMode"]
                            if models_by_id[routed_raw.id].get("category") == "Multi-Material" and target_cat != "Multi-Material":
                                models_by_id[routed_raw.id]["category"] = target_cat
                        continue

                uncached_by_cat.setdefault(target_cat, []).append(routed_raw)

            # Advance each query's cursor independently; wrap back to 0 when short OR popularity fell off
            last_counts = getattr(adapter, "last_query_counts", None)
            for q in queries:
                ckey = f"{adapter.source_name}:{cat_name}:{q}"
                cur_page = page_offsets[q]
                returned_len = (
                    last_counts.get(q, limit_per_query)
                    if isinstance(last_counts, dict)
                    else limit_per_query
                )
                q_popular = popular_by_query.get(q, 0) if has_query_attribution else popular_in_batch
                if returned_len < limit_per_query or q_popular == 0:
                    cursors[ckey] = 0
                else:
                    cursors[ckey] = (cur_page + max(1, int(pages_per_query))) % cursor_cycle

    # Phase 2: Interleave uncached popular verified models round-robin, prioritizing sparser categories first
    existing_counts: Dict[str, int] = {}
    for m in models_by_id.values():
        cname = str(m.get("category") or "")
        existing_counts[cname] = existing_counts.get(cname, 0) + 1

    all_candidate_cats = list(dict.fromkeys([*polled_cat_names, *uncached_by_cat.keys()]))
    balanced_order = sorted(
        all_candidate_cats,
        key=lambda c: (existing_counts.get(c, 0), all_candidate_cats.index(c)),
    )
    to_extract = _interleave_round_robin(uncached_by_cat, balanced_order)

    for raw in to_extract:
        if stats["imagesDownloaded"] >= max_new_images:
            break
        existing_cache = cache.get(raw.id)
        if (
            existing_cache
            and existing_cache.get("thumbnailUrl") == raw.thumbnail_url
            and int(existing_cache.get("extractorVersion") or 1) == EXTRACTOR_VERSION
        ):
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
                "extractorVersion": EXTRACTOR_VERSION,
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
            "extractorVersion": EXTRACTOR_VERSION,
        }

    # Cap per category while keeping the most popular verified multicolor models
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

    color_mode_counts = {
        "specific": sum(1 for m in final_models if m.get("colorMode") == "specific"),
        "any": sum(1 for m in final_models if m.get("colorMode") != "specific"),
    }

    catalog = {
        "schemaVersion": 2,
        "generatedAt": now_iso,
        "filters": {
            "minLikes": min_likes,
            "minDownloads": min_downloads,
            "verifiedMulticolorOnly": require_multicolor_meta,
        },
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
        "colorModeCounts": color_mode_counts,
        "stats": {
            "totalModels": len(final_models),
            **stats,
        },
        "models": final_models,
    }

    final_ids = {str(m["id"]) for m in final_models}
    categories_changed = any(
        prev_cat_by_id.get(str(m["id"])) != str(m.get("category") or "") for m in final_models
    )
    membership_changed = (final_ids != prev_model_ids) or categories_changed
    should_write_catalog = (
        not output_path.exists()
        or membership_changed
        or refresh_metrics_hours <= 0.0
        or _catalog_age_hours(output_path) >= refresh_metrics_hours
    )

    if should_write_catalog:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_out = output_path.with_suffix(".json.tmp")
        tmp_out.write_text(_format_catalog_json(catalog), encoding="utf-8")
        tmp_out.replace(output_path)
    else:
        LOGGER.info(
            "Catalog membership unchanged (%d models) and last refresh < %.1fh ago; skipping redundant catalog write",
            len(final_models),
            refresh_metrics_hours,
        )

    save_cache(cache_path, cache, cursors=cursors)
    return catalog


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="SpoolMatch popular multicolor 3D model poller")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT, help="Output catalog JSON path")
    parser.add_argument("--cache", type=Path, default=DEFAULT_CACHE, help="Incremental cache JSON path")
    parser.add_argument("--delay", type=float, default=1.5, help="Polite request pacing in seconds")
    parser.add_argument("--limit-per-query", type=int, default=28, help="Results per API query")
    parser.add_argument("--pages-per-query", type=int, default=1, help="Result pages per API query per run")
    parser.add_argument("--max-cursor-pages", type=int, default=25, help="Max pagination depth per query before wrapping to page 0")
    parser.add_argument("--max-per-category", type=int, default=400, help="Max retained models per category")
    parser.add_argument("--max-new-images", type=int, default=120, help="Max new thumbnails to download per run")
    parser.add_argument("--min-likes", type=int, default=50, help="Minimum likes required for popularity gate")
    parser.add_argument("--min-downloads", type=int, default=150, help="Minimum downloads required for popularity gate")
    parser.add_argument(
        "--refresh-metrics-hours",
        type=float,
        default=0.0,
        help="Skip rewriting catalog.json when membership is unchanged and catalog is newer than N hours (0 = always write)",
    )
    parser.add_argument("--reset-cursors", action="store_true", help="Start all query cursors from page 0")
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
        min_likes=args.min_likes,
        min_downloads=args.min_downloads,
        reset_cursors=args.reset_cursors,
        refresh_metrics_hours=args.refresh_metrics_hours,
    )
    LOGGER.info(
        "Polled catalog ready: %d popular multicolor models (specific=%d, any=%d, stats=%s)",
        catalog["stats"]["totalModels"],
        catalog["colorModeCounts"]["specific"],
        catalog["colorModeCounts"]["any"],
        catalog["stats"],
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())

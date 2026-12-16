"""Foreground isolation and multicolor filament palette extraction from preview photos.

Pipeline (stdlib + Pillow only):
1. Load & resize image (keeping alpha transparency mask if present).
2. Convert pixels to CIELAB (D65).
3. Isolate foreground via 4-connected CIELAB border flood-fill with neighbor-step
   edge preservation and full-bleed art fallback (e.g., HueForge tiles).
4. Cluster foreground CIELAB pixels with deterministic k-means++.
5. Merge shading/lighting duplicates via exact CIEDE2000 (plus same-hue highlight/shadow check).
6. Reject single-color / monochrome-shaded prints; return 2-6 normalized swatch colors.
"""

from __future__ import annotations

import hashlib
import io
import math
import random
from collections import deque
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

from PIL import Image

from .color_math import (
    Lab,
    RGB,
    ciede2000,
    lab_distance_sq,
    lab_to_rgb,
    nearest_color_name,
    rgb_to_hex,
    rgb_to_lab,
)


@dataclass(frozen=True)
class ExtractedColor:
    """One distinct filament color extracted from a model preview photo."""

    hex: str
    pct: float
    name: str
    lab: Lab

    def to_dict(self) -> Dict[str, object]:
        return {
            "hex": self.hex,
            "pct": round(self.pct, 1),
            "name": self.name,
        }


@dataclass(frozen=True)
class ExtractionResult:
    """Outcome of analyzing a model preview image."""

    colors: List[ExtractedColor]
    is_multicolor: bool
    foreground_ratio: float
    used_center_fallback: bool
    skip_reason: Optional[str] = None


def _lab_chroma(lab: Lab) -> float:
    return math.hypot(lab[1], lab[2])


def _lab_hue_deg(lab: Lab) -> float:
    angle = math.degrees(math.atan2(lab[2], lab[1]))
    return angle + 360.0 if angle < 0.0 else angle


def _hue_diff_deg(h1: float, h2: float) -> float:
    diff = abs(h1 - h2) % 360.0
    return 360.0 - diff if diff > 180.0 else diff


def _isolate_foreground_mask(
    lab_grid: List[Lab],
    alpha_grid: List[int],
    width: int,
    height: int,
    seed_tol: float = 20.0,
    step_tol: float = 11.5,
) -> Tuple[List[bool], bool]:
    """Flood-fill background inward from all 4 borders in CIELAB space.

    Returns (is_foreground_mask, used_center_fallback).
    """
    total = width * height
    bg = [False] * total
    queue: deque[Tuple[int, Lab]] = deque()

    # Collect border pixel indices
    border_indices: List[int] = []
    for x in range(width):
        border_indices.append(x)
        if height > 1:
            border_indices.append((height - 1) * width + x)
    for y in range(1, height - 1):
        border_indices.append(y * width)
        if width > 1:
            border_indices.append(y * width + (width - 1))

    # Any transparent pixel is immediately background
    for idx in range(total):
        if alpha_grid[idx] < 128:
            bg[idx] = True

    # Identify dominant border colors (greedy quantized clusters) so we only seed
    # from true backdrop regions, not a foreground part poking against one border pixel
    border_clusters: List[List[float]] = []  # [sumL, sumA, sumB, count]
    border_tol_sq = 14.0 * 14.0
    for idx in border_indices:
        if bg[idx]:
            continue
        p = lab_grid[idx]
        matched = False
        for c in border_clusters:
            cnt = c[3]
            mean_lab = (c[0] / cnt, c[1] / cnt, c[2] / cnt)
            if lab_distance_sq(p, mean_lab) <= border_tol_sq:
                c[0] += p[0]
                c[1] += p[1]
                c[2] += p[2]
                c[3] += 1.0
                matched = True
                break
        if not matched:
            border_clusters.append([p[0], p[1], p[2], 1.0])

    border_clusters.sort(key=lambda c: c[3], reverse=True)
    min_seed_count = max(3, int(len(border_indices) * 0.06))
    dominant_seeds: List[Lab] = [
        (c[0] / c[3], c[1] / c[3], c[2] / c[3])
        for c in border_clusters[:4]
        if c[3] >= min_seed_count
    ]
    if not dominant_seeds and border_clusters:
        top = border_clusters[0]
        dominant_seeds = [(top[0] / top[3], top[1] / top[3], top[2] / top[3])]

    seed_tol_sq = seed_tol * seed_tol
    step_tol_sq = step_tol * step_tol

    # Seed BFS from border pixels matching one of the dominant backdrop colors
    for idx in border_indices:
        if bg[idx]:
            queue.append((idx, lab_grid[idx]))
            continue
        p = lab_grid[idx]
        for seed in dominant_seeds:
            if lab_distance_sq(p, seed) <= seed_tol_sq:
                bg[idx] = True
                queue.append((idx, seed))
                break

    # 4-connected BFS flood fill with dual seed + neighbor edge guard
    while queue:
        idx, origin_seed = queue.popleft()
        x = idx % width
        y = idx // width
        cur_lab = lab_grid[idx]

        neighbors: List[int] = []
        if x > 0:
            neighbors.append(idx - 1)
        if x + 1 < width:
            neighbors.append(idx + 1)
        if y > 0:
            neighbors.append(idx - width)
        if y + 1 < height:
            neighbors.append(idx + width)

        for nidx in neighbors:
            if bg[nidx]:
                continue
            nlab = lab_grid[nidx]
            if (
                lab_distance_sq(nlab, origin_seed) <= seed_tol_sq
                and lab_distance_sq(nlab, cur_lab) <= step_tol_sq
            ):
                bg[nidx] = True
                queue.append((nidx, origin_seed))

    fg = [not b for b in bg]
    fg_count = sum(1 for v in fg if v)

    # Full-bleed fallback (e.g. HueForge flat art or close-up macro filling the frame)
    if fg_count < max(24, int(total * 0.07)):
        x0 = int(width * 0.14)
        x1 = max(x0 + 1, int(width * 0.86))
        y0 = int(height * 0.14)
        y1 = max(y0 + 1, int(height * 0.86))
        fallback_fg = [False] * total
        for y in range(y0, y1):
            row = y * width
            for x in range(x0, x1):
                if alpha_grid[row + x] >= 128:
                    fallback_fg[row + x] = True
        if any(fallback_fg):
            return fallback_fg, True

    return fg, False


def _kmeans_pp_lab(
    pixels: Sequence[Lab],
    k: int,
    seed: int = 42,
    max_iter: int = 25,
) -> List[Tuple[Lab, int]]:
    """Deterministic CIELAB k-means++ clustering.

    Returns a list of (centroid_lab, member_count) sorted by member_count desc.
    """
    n = len(pixels)
    if n == 0:
        return []
    k = max(1, min(k, n))
    rng = random.Random(seed)

    # k-means++ initialization
    centroids: List[Lab] = [pixels[rng.randrange(n)]]
    min_dists = [lab_distance_sq(p, centroids[0]) for p in pixels]

    for _ in range(1, k):
        total_dist = sum(min_dists)
        if total_dist <= 1e-9:
            break
        threshold = rng.random() * total_dist
        acc = 0.0
        chosen_idx = n - 1
        for i, d in enumerate(min_dists):
            acc += d
            if acc >= threshold:
                chosen_idx = i
                break
        new_c = pixels[chosen_idx]
        centroids.append(new_c)
        for i, p in enumerate(pixels):
            d = lab_distance_sq(p, new_c)
            if d < min_dists[i]:
                min_dists[i] = d

    actual_k = len(centroids)
    assignments = [0] * n

    for _ in range(max_iter):
        changed = False
        sums = [[0.0, 0.0, 0.0, 0] for _ in range(actual_k)]

        for i, p in enumerate(pixels):
            best_c = 0
            best_d = lab_distance_sq(p, centroids[0])
            for c_idx in range(1, actual_k):
                d = lab_distance_sq(p, centroids[c_idx])
                if d < best_d:
                    best_d = d
                    best_c = c_idx
            if assignments[i] != best_c:
                assignments[i] = best_c
                changed = True
            s = sums[best_c]
            s[0] += p[0]
            s[1] += p[1]
            s[2] += p[2]
            s[3] += 1

        new_centroids: List[Lab] = []
        max_shift_sq = 0.0
        for c_idx in range(actual_k):
            s = sums[c_idx]
            if s[3] > 0:
                nc = (s[0] / s[3], s[1] / s[3], s[2] / s[3])
            else:
                nc = centroids[c_idx]
            shift_sq = lab_distance_sq(nc, centroids[c_idx])
            if shift_sq > max_shift_sq:
                max_shift_sq = shift_sq
            new_centroids.append(nc)

        centroids = new_centroids
        if not changed or max_shift_sq < 0.04:
            break

    # Final counts
    counts = [0] * actual_k
    for a in assignments:
        counts[a] += 1

    clusters = [(centroids[i], counts[i]) for i in range(actual_k) if counts[i] > 0]
    clusters.sort(key=lambda item: item[1], reverse=True)
    return clusters


def _is_shading_duplicate(
    lab1: Lab,
    lab2: Lab,
    merge_de: float = 14.5,
) -> bool:
    """Decide whether two cluster centroids represent lighting/shading variations
    of the same filament color using CIEDE2000 plus same-hue plastic shading guard.
    """
    de = ciede2000(lab1, lab2)
    if de < merge_de:
        return True

    # Same-hue plastic shading guard (highlights / shadows on curved printed surfaces)
    c1 = _lab_chroma(lab1)
    c2 = _lab_chroma(lab2)
    if c1 > 16.0 and c2 > 16.0:
        hue_diff = _hue_diff_deg(_lab_hue_deg(lab1), _lab_hue_deg(lab2))
        if hue_diff < 13.0 and de < 21.0 and abs(lab1[0] - lab2[0]) < 36.0:
            return True

    return False


def _merge_shading_clusters(
    clusters: Sequence[Tuple[Lab, int]],
    merge_de: float = 14.5,
) -> List[Tuple[Lab, int]]:
    """Iteratively merge perceptually duplicate shading clusters via CIEDE2000."""
    # Start sorted by cluster size descending
    working: List[Tuple[Lab, int]] = sorted(clusters, key=lambda x: x[1], reverse=True)
    merged = True

    while merged and len(working) > 1:
        merged = False
        best_pair: Optional[Tuple[int, int, float]] = None

        for i in range(len(working)):
            for j in range(i + 1, len(working)):
                if _is_shading_duplicate(working[i][0], working[j][0], merge_de=merge_de):
                    de = ciede2000(working[i][0], working[j][0])
                    if best_pair is None or de < best_pair[2]:
                        best_pair = (i, j, de)

        if best_pair is not None:
            i, j, _ = best_pair
            lab_i, cnt_i = working[i]
            lab_j, cnt_j = working[j]
            total = cnt_i + cnt_j
            # Weighted average centroid in CIELAB
            new_lab = (
                (lab_i[0] * cnt_i + lab_j[0] * cnt_j) / total,
                (lab_i[1] * cnt_i + lab_j[1] * cnt_j) / total,
                (lab_i[2] * cnt_i + lab_j[2] * cnt_j) / total,
            )
            working[i] = (new_lab, total)
            working.pop(j)
            working.sort(key=lambda x: x[1], reverse=True)
            merged = True

    return working


def _erode_mask_once(mask: List[bool], width: int, height: int) -> List[bool]:
    """Erode foreground mask by 1px to strip anti-aliased backdrop fringes."""
    out = [False] * (width * height)
    for y in range(1, height - 1):
        row = y * width
        for x in range(1, width - 1):
            idx = row + x
            if (
                mask[idx]
                and mask[idx - 1]
                and mask[idx + 1]
                and mask[idx - width]
                and mask[idx + width]
            ):
                out[idx] = True
    return out


def extract_colors_from_image(
    image: Image.Image,
    *,
    max_dim: int = 160,
    k: int = 7,
    merge_de: float = 16.0,
    min_share_pct: float = 5.0,
    max_colors: int = 5,
    seed: Optional[int] = None,
) -> ExtractionResult:
    """Extract distinct filament colors from a PIL Image preview photo.

    Isolates foreground via CIELAB border flood-fill (+ 1px fringe erosion),
    clusters foreground pixels using CIELAB k-means++, merges shading duplicates
    via CIEDE2000, and rejects monocolor/shaded single-filament prints.
    """
    if image.mode == "RGB" and max(image.size) > max_dim * 2:
        image.draft("RGB", (max_dim * 2, max_dim * 2))
    rgba = image.convert("RGBA")
    w, h = rgba.size
    if w == 0 or h == 0:
        return ExtractionResult([], False, 0.0, False, "empty_image")

    if max(w, h) > max_dim:
        scale = max_dim / float(max(w, h))
        new_size = (max(1, int(round(w * scale))), max(1, int(round(h * scale))))
        rgba = rgba.resize(new_size, Image.Resampling.BILINEAR)
        w, h = rgba.size

    raw_pixels = list(
        rgba.get_flattened_data() if hasattr(rgba, "get_flattened_data") else rgba.getdata()
    )
    # Precompute unique RGB -> Lab cache for speed
    rgb_cache: Dict[RGB, Lab] = {}
    lab_grid: List[Lab] = []
    alpha_grid: List[int] = []
    for r, g, b, a in raw_pixels:
        alpha_grid.append(a)
        rgb = (r, g, b)
        lab = rgb_cache.get(rgb)
        if lab is None:
            lab = rgb_to_lab(rgb)
            rgb_cache[rgb] = lab
        lab_grid.append(lab)

    fg_mask, used_fallback = _isolate_foreground_mask(lab_grid, alpha_grid, w, h)
    # Strip 1px silhouette fringe where backdrop bleeds into foreground edges
    if not used_fallback and w > 8 and h > 8:
        eroded = _erode_mask_once(fg_mask, w, h)
        if sum(1 for v in eroded if v) >= max(32, int(w * h * 0.06)):
            fg_mask = eroded

    fg_pixels = [lab_grid[i] for i, is_fg in enumerate(fg_mask) if is_fg]
    fg_ratio = len(fg_pixels) / float(max(1, w * h))

    if len(fg_pixels) < 16:
        return ExtractionResult([], False, fg_ratio, used_fallback, "insufficient_foreground")

    # Deterministic strided subsampling for fast pure-Python k-means++
    max_samples = 2400
    if len(fg_pixels) > max_samples:
        step = len(fg_pixels) / float(max_samples)
        sampled = [fg_pixels[int(i * step)] for i in range(max_samples)]
    else:
        sampled = fg_pixels

    if seed is None:
        digest = hashlib.sha256(rgba.tobytes()[:4096]).digest()
        seed = int.from_bytes(digest[:4], "big")

    raw_clusters = _kmeans_pp_lab(sampled, k=k, seed=seed)
    merged = _merge_shading_clusters(raw_clusters, merge_de=merge_de)

    total_fg = sum(cnt for _, cnt in merged)
    if total_fg == 0:
        return ExtractionResult([], False, fg_ratio, used_fallback, "no_clusters")

    # Drop tiny noise specks / shadow crevices
    significant = [
        (lab, cnt)
        for lab, cnt in merged
        if (cnt * 100.0 / total_fg) >= min_share_pct
    ]
    significant = significant[:max_colors]

    if len(significant) < 2:
        single_list = _build_extracted_colors(significant or merged[:1])
        return ExtractionResult(single_list, False, fg_ratio, used_fallback, "single_color")

    # Check if top color overwhelmingly dominates (> 90%)
    sig_total = sum(cnt for _, cnt in significant)
    top_share = significant[0][1] * 100.0 / sig_total
    if top_share > 90.0:
        return ExtractionResult(
            _build_extracted_colors(significant),
            False,
            fg_ratio,
            used_fallback,
            "dominant_single_color",
        )

    # Check perceptual separation between extracted colors
    max_pair_de = 0.0
    for i in range(len(significant)):
        for j in range(i + 1, len(significant)):
            de = ciede2000(significant[i][0], significant[j][0])
            if de > max_pair_de:
                max_pair_de = de

    if max_pair_de < 18.0:
        return ExtractionResult(
            _build_extracted_colors(significant),
            False,
            fg_ratio,
            used_fallback,
            "low_color_contrast",
        )

    # Reject monochrome neutral shading (e.g. a single grey/silver/bone/stone filament
    # split only into shadow + highlight). Preserve genuine Black + White prints (ΔL* >= 46).
    all_low_chroma = all(_lab_chroma(lab) < 11.0 for lab, _ in significant)
    if all_low_chroma:
        lightnesses = [lab[0] for lab, _ in significant]
        if (max(lightnesses) - min(lightnesses)) < 46.0:
            return ExtractionResult(
                _build_extracted_colors(significant),
                False,
                fg_ratio,
                used_fallback,
                "monochrome_shading",
            )

    # Reject single-hue plastic lighting gradients (e.g. bright + dark faces of 1 spool)
    if all(_lab_chroma(lab) >= 14.0 for lab, _ in significant):
        hues = [_lab_hue_deg(lab) for lab, _ in significant]
        max_hue_span = max(
            _hue_diff_deg(hues[i], hues[j])
            for i in range(len(hues))
            for j in range(i + 1, len(hues))
        )
        if max_hue_span < 18.0 and max_pair_de < 25.0:
            return ExtractionResult(
                _build_extracted_colors(significant),
                False,
                fg_ratio,
                used_fallback,
                "single_hue_shading",
            )

    colors = _build_extracted_colors(significant)
    return ExtractionResult(
        colors=colors,
        is_multicolor=len(colors) >= 2,
        foreground_ratio=round(fg_ratio, 3),
        used_center_fallback=used_fallback,
    )


def _build_extracted_colors(clusters: Sequence[Tuple[Lab, int]]) -> List[ExtractedColor]:
    total = sum(cnt for _, cnt in clusters)
    if total <= 0:
        return []
    result: List[ExtractedColor] = []
    for lab, cnt in clusters:
        hx = rgb_to_hex(lab_to_rgb(lab))
        pct = cnt * 100.0 / total
        result.append(
            ExtractedColor(
                hex=hx,
                pct=round(pct, 1),
                name=nearest_color_name(hx),
                lab=lab,
            )
        )
    return result


def extract_colors_from_bytes(image_bytes: bytes, **kwargs: object) -> ExtractionResult:
    """Convenience helper to extract colors directly from raw image bytes."""
    with Image.open(io.BytesIO(image_bytes)) as img:
        return extract_colors_from_image(img, **kwargs)  # type: ignore[arg-type]

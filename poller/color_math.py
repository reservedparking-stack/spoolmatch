"""Pure-Python color space conversions (sRGB <-> CIELAB) and exact CIEDE2000.

Implements:
- IEC 61966-2-1 sRGB <-> CIE XYZ (D65 2-degree observer) <-> CIE L*a*b*
- Sharma, Wu & Dalal (2005) CIEDE2000 perceptual color difference (kL=kC=kH=1)
- Human-readable filament color naming via nearest perceptual anchor
"""

from __future__ import annotations

import math
from typing import Tuple

RGB = Tuple[int, int, int]
Lab = Tuple[float, float, float]

# D65 reference white point (CIE 1931 2-degree standard observer)
_REF_X = 0.95047
_REF_Y = 1.00000
_REF_Z = 1.08883

_EPSILON = 216.0 / 24389.0  # 0.008856...
_KAPPA = 24389.0 / 27.0     # 903.296...


def normalize_hex(value: str) -> str:
    """Normalize a hex color string to uppercase '#RRGGBB'.

    Supports '#RGB', '#RRGGBB', '#RRGGBBAA' (drops alpha), and bare hex strings.
    Raises ValueError on invalid input.
    """
    cleaned = value.strip().lstrip("#")
    if len(cleaned) == 3:
        cleaned = "".join(ch * 2 for ch in cleaned)
    elif len(cleaned) == 8:
        cleaned = cleaned[:6]
    if len(cleaned) != 6:
        raise ValueError(f"Invalid hex color: {value!r}")
    int(cleaned, 16)  # validate hex digits
    return f"#{cleaned.upper()}"


def hex_to_rgb(hex_color: str) -> RGB:
    """Convert '#RRGGBB' hex string to (R, G, B) integers in [0, 255]."""
    norm = normalize_hex(hex_color)[1:]
    return (int(norm[0:2], 16), int(norm[2:4], 16), int(norm[4:6], 16))


def rgb_to_hex(rgb: RGB) -> str:
    """Convert (R, G, B) integers to uppercase '#RRGGBB'."""
    r = max(0, min(255, int(round(rgb[0]))))
    g = max(0, min(255, int(round(rgb[1]))))
    b = max(0, min(255, int(round(rgb[2]))))
    return f"#{r:02X}{g:02X}{b:02X}"


def _srgb_channel_to_linear(c: float) -> float:
    if c <= 0.04045:
        return c / 12.92
    return ((c + 0.055) / 1.055) ** 2.4


def _linear_channel_to_srgb(c: float) -> float:
    c = max(0.0, min(1.0, c))
    if c <= 0.0031308:
        return 12.92 * c
    return 1.055 * (c ** (1.0 / 2.4)) - 0.055


def _lab_f(t: float) -> float:
    if t > _EPSILON:
        return t ** (1.0 / 3.0)
    return (_KAPPA * t + 16.0) / 116.0


def _lab_f_inv(t: float) -> float:
    t3 = t * t * t
    if t3 > _EPSILON:
        return t3
    return (116.0 * t - 16.0) / _KAPPA


def rgb_to_lab(rgb: RGB) -> Lab:
    """Convert sRGB (0..255) to CIE L*a*b* (D65)."""
    r = _srgb_channel_to_linear(rgb[0] / 255.0)
    g = _srgb_channel_to_linear(rgb[1] / 255.0)
    b = _srgb_channel_to_linear(rgb[2] / 255.0)

    x = (0.4124564 * r + 0.3575761 * g + 0.1804375 * b) / _REF_X
    y = (0.2126729 * r + 0.7151522 * g + 0.0721750 * b) / _REF_Y
    z = (0.0193339 * r + 0.1191920 * g + 0.9503041 * b) / _REF_Z

    fx = _lab_f(x)
    fy = _lab_f(y)
    fz = _lab_f(z)

    l_star = 116.0 * fy - 16.0
    a_star = 500.0 * (fx - fy)
    b_star = 200.0 * (fy - fz)
    return (l_star, a_star, b_star)


def lab_to_rgb(lab: Lab) -> RGB:
    """Convert CIE L*a*b* (D65) to clamped sRGB (0..255)."""
    l_star, a_star, b_star = lab
    fy = (l_star + 16.0) / 116.0
    fx = fy + (a_star / 500.0)
    fz = fy - (b_star / 200.0)

    x = _lab_f_inv(fx) * _REF_X
    y = _lab_f_inv(fy) * _REF_Y
    z = _lab_f_inv(fz) * _REF_Z

    r_lin = 3.2404542 * x - 1.5371385 * y - 0.4985314 * z
    g_lin = -0.9692660 * x + 1.8760108 * y + 0.0415560 * z
    b_lin = 0.0556434 * x - 0.2040259 * y + 1.0572252 * z

    r = int(round(_linear_channel_to_srgb(r_lin) * 255.0))
    g = int(round(_linear_channel_to_srgb(g_lin) * 255.0))
    b = int(round(_linear_channel_to_srgb(b_lin) * 255.0))
    return (max(0, min(255, r)), max(0, min(255, g)), max(0, min(255, b)))


def hex_to_lab(hex_color: str) -> Lab:
    """Convert hex color directly to CIE L*a*b*."""
    return rgb_to_lab(hex_to_rgb(hex_color))


def lab_distance_sq(lab1: Lab, lab2: Lab) -> float:
    """Fast squared Euclidean distance in CIELAB (ΔE76^2)."""
    dl = lab1[0] - lab2[0]
    da = lab1[1] - lab2[1]
    db = lab1[2] - lab2[2]
    return dl * dl + da * da + db * db


def ciede2000(
    lab1: Lab,
    lab2: Lab,
    k_l: float = 1.0,
    k_c: float = 1.0,
    k_h: float = 1.0,
) -> float:
    """Compute exact CIEDE2000 perceptual color difference (ΔE00).

    Follows Sharma, Wu & Dalal (2005), 'The CIEDE2000 Color-Difference Formula:
    Implementation Notes, Supplementary Test Data, and Mathematical Observations'.
    """
    l1, a1, b1 = lab1
    l2, a2, b2 = lab2

    c1 = math.hypot(a1, b1)
    c2 = math.hypot(a2, b2)
    c_bar = 0.5 * (c1 + c2)
    c_bar7 = c_bar ** 7
    g = 0.5 * (1.0 - math.sqrt(c_bar7 / (c_bar7 + 25.0 ** 7)))

    a1_prime = (1.0 + g) * a1
    a2_prime = (1.0 + g) * a2
    c1_prime = math.hypot(a1_prime, b1)
    c2_prime = math.hypot(a2_prime, b2)

    def _hue_angle(b_val: float, a_prime: float) -> float:
        if b_val == 0.0 and a_prime == 0.0:
            return 0.0
        angle = math.degrees(math.atan2(b_val, a_prime))
        return angle + 360.0 if angle < 0.0 else angle

    h1_prime = _hue_angle(b1, a1_prime)
    h2_prime = _hue_angle(b2, a2_prime)

    delta_l_prime = l2 - l1
    delta_c_prime = c2_prime - c1_prime

    c_prod = c1_prime * c2_prime
    if c_prod == 0.0:
        delta_h_prime_deg = 0.0
    else:
        dh = h2_prime - h1_prime
        if abs(dh) <= 180.0:
            delta_h_prime_deg = dh
        elif dh > 180.0:
            delta_h_prime_deg = dh - 360.0
        else:
            delta_h_prime_deg = dh + 360.0

    delta_big_h_prime = 2.0 * math.sqrt(c_prod) * math.sin(math.radians(delta_h_prime_deg * 0.5))

    l_bar_prime = 0.5 * (l1 + l2)
    c_bar_prime = 0.5 * (c1_prime + c2_prime)

    if c_prod == 0.0:
        h_bar_prime = h1_prime + h2_prime
    else:
        h_sum = h1_prime + h2_prime
        if abs(h1_prime - h2_prime) <= 180.0:
            h_bar_prime = 0.5 * h_sum
        elif h_sum < 360.0:
            h_bar_prime = 0.5 * (h_sum + 360.0)
        else:
            h_bar_prime = 0.5 * (h_sum - 360.0)

    t = (
        1.0
        - 0.17 * math.cos(math.radians(h_bar_prime - 30.0))
        + 0.24 * math.cos(math.radians(2.0 * h_bar_prime))
        + 0.32 * math.cos(math.radians(3.0 * h_bar_prime + 6.0))
        - 0.20 * math.cos(math.radians(4.0 * h_bar_prime - 63.0))
    )

    delta_theta = 30.0 * math.exp(-(((h_bar_prime - 275.0) / 25.0) ** 2))
    c_bar_prime7 = c_bar_prime ** 7
    r_c = 2.0 * math.sqrt(c_bar_prime7 / (c_bar_prime7 + 25.0 ** 7))

    l_minus_50_sq = (l_bar_prime - 50.0) ** 2
    s_l = 1.0 + (0.015 * l_minus_50_sq) / math.sqrt(20.0 + l_minus_50_sq)
    s_c = 1.0 + 0.045 * c_bar_prime
    s_h = 1.0 + 0.015 * c_bar_prime * t
    r_t = -math.sin(math.radians(2.0 * delta_theta)) * r_c

    term_l = delta_l_prime / (k_l * s_l)
    term_c = delta_c_prime / (k_c * s_c)
    term_h = delta_big_h_prime / (k_h * s_h)

    return math.sqrt(
        term_l * term_l
        + term_c * term_c
        + term_h * term_h
        + r_t * term_c * term_h
    )


# Reference filament palette for human-readable color labels (aligned with SnapSpeed PLA + standard shades)
_COLOR_ANCHORS = (
    ("Black", "#080A0D"),
    ("Charcoal", "#485259"),
    ("Grey", "#8C9099"),
    ("Cool White", "#D9DFE5"),
    ("Pearl White", "#E2DEDB"),
    ("Cream", "#FFF5E0"),
    ("Red", "#E72F1D"),
    ("Burgundy", "#911821"),
    ("Orange", "#F97429"),
    ("Yellow", "#F4C032"),
    ("Bright Yellow", "#F8F81C"),
    ("Olive Green", "#AFC33C"),
    ("Green", "#2D9E59"),
    ("Forest Green", "#31532E"),
    ("Mint", "#AFD6C1"),
    ("Turquoise", "#53D6D0"),
    ("Sky Blue", "#5EBDDB"),
    ("Azure Blue", "#0066D9"),
    ("Navy Blue", "#003776"),
    ("Blue Gray", "#94B7C9"),
    ("Purple", "#6C5BB1"),
    ("Plum", "#660066"),
    ("Lavender", "#D3D0EB"),
    ("Magenta", "#F24574"),
    ("Pink", "#FFC0CB"),
    ("Beige", "#C19E86"),
    ("Caramel", "#CB8748"),
    ("Brown", "#6F4C2F"),
)

_ANCHOR_LABS = tuple((name, hex_to_lab(hx)) for name, hx in _COLOR_ANCHORS)


def nearest_color_name(hex_color: str) -> str:
    """Return the closest human-readable filament color name using CIEDE2000."""
    target = hex_to_lab(hex_color)
    best_name = "Filament"
    best_de = float("inf")
    for name, anchor_lab in _ANCHOR_LABS:
        de = ciede2000(target, anchor_lab)
        if de < best_de:
            best_de = de
            best_name = name
    return best_name

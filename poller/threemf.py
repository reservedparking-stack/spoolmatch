"""Pure-Python .3mf exact filament_colour parser (stdlib only).

Supports all major multicolor slicer and 3MF color encodings:
1. Snapmaker Orca / OrcaSlicer / Bambu Studio:
   - Metadata/slice_info.config (XML <filament id=... type=... color=#... used_g=.../>)
   - Metadata/project_settings.config (JSON filament_colour, filament_type, extruder_colour)
   - Metadata/model_settings.config (XML active extruder indices)
2. PrusaSlicer / SuperSlicer:
   - Metadata/Slic3r_PE.config / Metadata/PrusaSlicer.ini (INI filament_colour / extruder_colour)
3. 3MF Core / Materials Extension:
   - 3D/3dmodel.model & 3D/Objects/*.model (<basematerials>, <m:colorgroup>)
"""

from __future__ import annotations

import io
import json
import re
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Set, Tuple, Union

from .color_math import nearest_color_name, normalize_hex


@dataclass(frozen=True)
class ThreeMFFilament:
    """One filament slot / color declared inside a .3mf archive."""

    hex: str
    extruder: int
    material: str = "PLA"
    name: str = ""
    used_grams: Optional[float] = None
    active: bool = True

    def to_dict(self) -> Dict[str, object]:
        data: Dict[str, object] = {
            "hex": self.hex,
            "extruder": self.extruder,
            "material": self.material,
            "name": self.name or nearest_color_name(self.hex),
            "active": self.active,
        }
        if self.used_grams is not None:
            data["usedGrams"] = round(self.used_grams, 2)
        return data


@dataclass(frozen=True)
class ThreeMFParseResult:
    """Structured result of parsing filament colors from a .3mf archive."""

    filaments: List[ThreeMFFilament]
    source: str
    used_extruders: List[int] = field(default_factory=list)

    @property
    def colors(self) -> List[str]:
        """Deduplicated active filament hex codes in extruder order."""
        seen: Set[str] = set()
        out: List[str] = []
        active_items = [f for f in self.filaments if f.active] or list(self.filaments)
        for item in active_items:
            if item.hex not in seen:
                seen.add(item.hex)
                out.append(item.hex)
        return out

    @property
    def is_multicolor(self) -> bool:
        return len(self.colors) >= 2

    def to_dict(self) -> Dict[str, object]:
        return {
            "source": self.source,
            "isMulticolor": self.is_multicolor,
            "colors": self.colors,
            "usedExtruders": self.used_extruders,
            "filaments": [f.to_dict() for f in self.filaments],
        }


def _safe_hex(value: str) -> Optional[str]:
    if not value or not isinstance(value, str):
        return None
    try:
        return normalize_hex(value)
    except ValueError:
        return None


def _split_slicer_list(raw: object) -> List[str]:
    if isinstance(raw, list):
        return [str(v).strip() for v in raw]
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return []
        sep = ";" if ";" in text else ","
        return [part.strip().strip('"').strip("'") for part in text.split(sep)]
    return []


def _parse_active_extruders(zf: zipfile.ZipFile, names_lower: Dict[str, str]) -> Set[int]:
    """Read Metadata/model_settings.config (and Slic3r_PE_model.config) to find used extruders."""
    active: Set[int] = set()
    for candidate in ("metadata/model_settings.config", "metadata/slic3r_pe_model.config"):
        real_name = names_lower.get(candidate)
        if not real_name:
            continue
        try:
            xml_text = zf.read(real_name).decode("utf-8", errors="ignore")
            root = ET.fromstring(xml_text)
        except Exception:
            continue
        for elem in root.iter():
            tag = elem.tag.split("}")[-1].lower()
            if tag == "metadata" and elem.attrib.get("key") == "extruder":
                val = elem.attrib.get("value", "").strip()
                if val.isdigit() and int(val) > 0:
                    active.add(int(val))
    return active


def _parse_slice_info(zf: zipfile.ZipFile, real_name: str) -> Optional[ThreeMFParseResult]:
    """Parse Metadata/slice_info.config XML (OrcaSlicer / Snapmaker Orca / Bambu Studio)."""
    try:
        xml_text = zf.read(real_name).decode("utf-8", errors="ignore")
        root = ET.fromstring(xml_text)
    except Exception:
        return None

    filaments: List[ThreeMFFilament] = []
    used_extruders: List[int] = []
    idx = 0
    for elem in root.iter():
        tag = elem.tag.split("}")[-1].lower()
        if tag != "filament":
            continue
        hx = _safe_hex(elem.attrib.get("color", ""))
        if not hx:
            continue
        idx += 1
        ext_str = elem.attrib.get("id", "").strip()
        extruder = int(ext_str) if ext_str.isdigit() else idx
        mat = elem.attrib.get("type", "PLA").strip() or "PLA"
        used_g_raw = elem.attrib.get("used_g")
        used_g: Optional[float] = None
        if used_g_raw:
            try:
                used_g = float(used_g_raw)
            except ValueError:
                used_g = None
        is_active = used_g is None or used_g > 0.0
        if is_active and extruder not in used_extruders:
            used_extruders.append(extruder)
        filaments.append(
            ThreeMFFilament(
                hex=hx,
                extruder=extruder,
                material=mat,
                name=nearest_color_name(hx),
                used_grams=used_g,
                active=is_active,
            )
        )

    if not filaments:
        return None
    return ThreeMFParseResult(
        filaments=filaments,
        source=real_name,
        used_extruders=sorted(used_extruders),
    )


def _parse_project_settings_json(
    zf: zipfile.ZipFile,
    real_name: str,
    active_extruders: Set[int],
) -> Optional[ThreeMFParseResult]:
    """Parse Metadata/project_settings.config JSON (Snapmaker Orca / OrcaSlicer / Bambu Studio)."""
    try:
        raw_text = zf.read(real_name).decode("utf-8", errors="ignore")
        data = json.loads(raw_text)
    except Exception:
        return None

    if not isinstance(data, dict):
        return None

    raw_colors = _split_slicer_list(
        data.get("filament_colour")
        or data.get("extruder_colour")
        or data.get("filament_color")
    )
    raw_types = _split_slicer_list(data.get("filament_type"))
    raw_settings = _split_slicer_list(data.get("filament_settings_id"))

    filaments: List[ThreeMFFilament] = []
    for idx, col in enumerate(raw_colors, start=1):
        hx = _safe_hex(col)
        if not hx:
            continue
        mat = raw_types[idx - 1] if idx - 1 < len(raw_types) and raw_types[idx - 1] else "PLA"
        profile_name = raw_settings[idx - 1] if idx - 1 < len(raw_settings) else ""
        is_active = (not active_extruders) or (idx in active_extruders)
        filaments.append(
            ThreeMFFilament(
                hex=hx,
                extruder=idx,
                material=mat,
                name=profile_name or nearest_color_name(hx),
                active=is_active,
            )
        )

    if not filaments:
        return None
    used = sorted(active_extruders) if active_extruders else [f.extruder for f in filaments]
    return ThreeMFParseResult(
        filaments=filaments,
        source=real_name,
        used_extruders=used,
    )


_INI_KV_RE = re.compile(r"^\s*([a-zA-Z0-9_]+)\s*=\s*(.+?)\s*$")


def _parse_slicer_ini(
    zf: zipfile.ZipFile,
    real_name: str,
    active_extruders: Set[int],
) -> Optional[ThreeMFParseResult]:
    """Parse PrusaSlicer / SuperSlicer INI-style Metadata/Slic3r_PE.config."""
    try:
        text = zf.read(real_name).decode("utf-8", errors="ignore")
    except Exception:
        return None

    kv: Dict[str, str] = {}
    for line in text.splitlines():
        stripped = line.lstrip(";").strip() if line.strip().startswith(";") else line.strip()
        m = _INI_KV_RE.match(stripped)
        if m:
            kv[m.group(1).lower()] = m.group(2)

    raw_colors = _split_slicer_list(
        kv.get("filament_colour") or kv.get("extruder_colour") or kv.get("filament_color")
    )
    raw_types = _split_slicer_list(kv.get("filament_type"))

    filaments: List[ThreeMFFilament] = []
    for idx, col in enumerate(raw_colors, start=1):
        hx = _safe_hex(col)
        if not hx:
            continue
        mat = raw_types[idx - 1] if idx - 1 < len(raw_types) and raw_types[idx - 1] else "PLA"
        is_active = (not active_extruders) or (idx in active_extruders)
        filaments.append(
            ThreeMFFilament(
                hex=hx,
                extruder=idx,
                material=mat,
                name=nearest_color_name(hx),
                active=is_active,
            )
        )

    if not filaments:
        return None
    used = sorted(active_extruders) if active_extruders else [f.extruder for f in filaments]
    return ThreeMFParseResult(
        filaments=filaments,
        source=real_name,
        used_extruders=used,
    )


def _parse_3mf_model_materials(
    zf: zipfile.ZipFile,
    model_files: Sequence[str],
) -> Optional[ThreeMFParseResult]:
    """Parse standard 3MF XML <basematerials> and <colorgroup> declarations."""
    filaments: List[ThreeMFFilament] = []
    seen_hex: Set[str] = set()
    source_used = ""

    for fname in model_files:
        try:
            xml_text = zf.read(fname).decode("utf-8", errors="ignore")
            root = ET.fromstring(xml_text)
        except Exception:
            continue
        for elem in root.iter():
            tag = elem.tag.split("}")[-1].lower()
            raw_hex: Optional[str] = None
            label = ""
            if tag == "base":
                raw_hex = elem.attrib.get("displaycolor")
                label = elem.attrib.get("name", "").strip()
            elif tag == "color":
                raw_hex = elem.attrib.get("color")
            hx = _safe_hex(raw_hex or "")
            if hx and hx not in seen_hex:
                seen_hex.add(hx)
                if not source_used:
                    source_used = fname
                filaments.append(
                    ThreeMFFilament(
                        hex=hx,
                        extruder=len(filaments) + 1,
                        material="PLA",
                        name=label or nearest_color_name(hx),
                        active=True,
                    )
                )

    if not filaments:
        return None
    return ThreeMFParseResult(
        filaments=filaments,
        source=source_used,
        used_extruders=[f.extruder for f in filaments],
    )


def parse_3mf_bytes(data: bytes) -> ThreeMFParseResult:
    """Parse exact filament colors from raw .3mf bytes."""
    try:
        zf_ctx = zipfile.ZipFile(io.BytesIO(data), "r")
    except zipfile.BadZipFile as exc:
        raise ValueError("Input is not a valid .3mf (ZIP) archive") from exc

    with zf_ctx as zf:
        names = zf.namelist()
        names_lower = {name.lower(): name for name in names}
        active_extruders = _parse_active_extruders(zf, names_lower)

        # 1. Exact sliced filament summary (highest accuracy: only printed spools + grams)
        slice_info = names_lower.get("metadata/slice_info.config")
        if slice_info:
            res = _parse_slice_info(zf, slice_info)
            if res is not None:
                return res

        # 2. OrcaSlicer / Snapmaker Orca / Bambu Studio project settings JSON
        project_cfg = names_lower.get("metadata/project_settings.config")
        if project_cfg:
            res = _parse_project_settings_json(zf, project_cfg, active_extruders)
            if res is not None:
                return res

        # 3. PrusaSlicer / SuperSlicer INI configs
        for ini_key in ("metadata/slic3r_pe.config", "metadata/prusaslicer.ini"):
            ini_file = names_lower.get(ini_key)
            if ini_file:
                res = _parse_slicer_ini(zf, ini_file, active_extruders)
                if res is not None:
                    return res

        # 4. Standard 3MF Core / Materials Extension XML
        model_files = [n for n in names if n.lower().endswith(".model")]
        if model_files:
            res = _parse_3mf_model_materials(zf, model_files)
            if res is not None:
                return res

    return ThreeMFParseResult(filaments=[], source="none", used_extruders=[])


def parse_3mf_file(path: Union[str, Path]) -> ThreeMFParseResult:
    """Parse exact filament colors from a .3mf file on disk."""
    return parse_3mf_bytes(Path(path).read_bytes())

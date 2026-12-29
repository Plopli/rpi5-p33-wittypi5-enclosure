"""Rev 4 Production-Locked Bambu Studio X1C slicer defaults & .3mf patching helpers.

Encodes:
- Cross-polymer ABS / ASA / PLA Bambu Lab X1C baselines (dried ABS/ASA <= 20% RH,
  0.94-0.95 flow ratio, 14 mm^3/s max volumetric speed; PLA on Engineering Plate @
  55 C with 0% Aux fan, anti-left-edge packing X >= 80 mm for small parts, and native
  Bambu Studio `brim_ears` mouse ears via `Metadata/brim_ear_points.txt`).
- X1C front-left cutter keepout (`X: 0..18, Y: 0..28 mm`) & front extrusion calibration /
  purge strip (`X: 18..240, Y: 1..12 mm`; `Y >= 15.0 mm` safe margin) with automatic
  single-oversized-part `machine_start_gcode` calibration bypass.
"""

from __future__ import annotations

import json
import math
import os
import re
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any

# X1C bed keepout & anti-warp zones (mm)
X1C_BED_SIZE_MM = 256.0
X1C_CUTTER_KEEPOUT = (0.0, 18.0, 0.0, 28.0)       # (xmin, xmax, ymin, ymax)
X1C_CALIBRATION_STRIP = (18.0, 240.0, 1.0, 12.0)  # (xmin, xmax, ymin, ymax)
X1C_FRONT_SAFE_Y_MIN = 15.0
X1C_SMALL_PART_X_MIN = 80.0
X1C_SMALL_PART_MAX_SPAN_MM = 65.0

BRIM_EARS_MAX_ANGLE = 125
BRIM_EARS_DETECTION_LENGTH = 1.0
CALIBRATION_BYPASS_MARKER = "; ENCLOSURE-CAD-TOOLS X1C_FRONT_CALIBRATION_BYPASSED"

X1C_SLICER_PROFILES: dict[str, dict[str, Any]] = {
    "asa": {
        "filament_type": "ASA",
        "filament_vendor": "SUNLU",
        "curr_bed_type": "Engineering Plate",
        "nozzle_temp": 262,
        "nozzle_temp_high": 275,
        "nozzle_temp_low": 240,
        "bed_temp": 100,
        "aux_fan": 0,
        "part_fan_min": 10,
        "part_fan_max": 10,
        "overhang_fan": 10,
        "close_fan_first_layers": 5,
        "max_volumetric_speed": 14,
        "flow_ratio": 0.95,  # Calibrated 0.94-0.95 range (disable LiDAR auto-flow on light-grey spools)
        "density": 1.07,
        "vitrification_temp": 95,
    },
    "abs": {
        "filament_type": "ABS",
        "filament_vendor": "Generic",
        "curr_bed_type": "Engineering Plate",
        "nozzle_temp": 250,  # Validated 248-252 C range
        "nozzle_temp_high": 270,
        "nozzle_temp_low": 230,
        "bed_temp": 100,
        "aux_fan": 0,
        "part_fan_min": 10,
        "part_fan_max": 10,
        "overhang_fan": 10,
        "close_fan_first_layers": 5,
        "max_volumetric_speed": 14,
        "flow_ratio": 0.95,  # Calibrated 0.94-0.95 range
        "density": 1.04,
        "vitrification_temp": 90,
    },
    "pla": {
        "filament_type": "PLA",
        "filament_vendor": "Generic",
        "curr_bed_type": "Engineering Plate",
        "nozzle_temp": 210,
        "nozzle_temp_slot2": 205,
        "nozzle_temp_high": 240,
        "nozzle_temp_low": 190,
        "bed_temp": 55,
        "aux_fan": 0,        # Locked OFF on Engineering Plate (eliminates left-edge warping)
        "aux_fan_slot2": 0,
        "part_fan_min": 100,
        "part_fan_max": 100,
        "overhang_fan": 100,
        "close_fan_first_layers": 1,
        "max_volumetric_speed": 21,
        "flow_ratio": 0.98,
        "density": 1.24,
        "vitrification_temp": 55,
    },
}

# Canonical Rev 4 brim rules by (part_role, mode) -> (brim_type, brim_width_mm, brim_object_gap_mm)
# PLA-on-Engineering-Plate (2026-12-28):
# - `brim_ears` (8 mm, 0.10 mm gap, max_angle=125) on sharp-cornered flat parts/shells/brackets/wings
# - `no_brim` preserved on flat precision sliding/cutting parts (D1 keys, cam pins, scraper blades, male couplers, spine rails, tower keys, TPU feet)
# - `outer_only` (8 mm, 0.10 mm gap) preserved on tall narrow round pillars (S2 standoffs/plugs)
REV4_BRIM_RULES: dict[tuple[str, str], tuple[str, float, float]] = {
    ("d1_key", "pla"): ("no_brim", 0.0, 0.10),
    ("d1_key", "asa"): ("no_brim", 0.0, 0.10),
    ("d1_key", "abs"): ("no_brim", 0.0, 0.10),
    ("d1_cam_pin", "pla"): ("no_brim", 0.0, 0.10),
    ("d1_cam_pin", "asa"): ("no_brim", 0.0, 0.10),
    ("d1_cam_pin", "abs"): ("no_brim", 0.0, 0.10),
    ("scraper_blade", "pla"): ("no_brim", 0.0, 0.10),
    ("scraper_blade", "asa"): ("no_brim", 0.0, 0.10),
    ("scraper_blade", "abs"): ("no_brim", 0.0, 0.10),
    ("s2_standoff", "pla"): ("outer_only", 8.0, 0.10),
    ("s2_standoff", "asa"): ("outer_only", 8.0, 0.10),
    ("s2_standoff", "abs"): ("outer_only", 8.0, 0.10),
    ("s2_locking_plug", "pla"): ("outer_only", 8.0, 0.10),
    ("s2_locking_plug", "asa"): ("outer_only", 8.0, 0.10),
    ("s2_locking_plug", "abs"): ("outer_only", 8.0, 0.10),
    ("shell", "pla"): ("brim_ears", 8.0, 0.10),
    ("shell", "asa"): ("outer_only", 5.0, 0.10),
    ("shell", "abs"): ("outer_only", 5.0, 0.10),
    ("wing", "pla"): ("brim_ears", 8.0, 0.10),
    ("wing", "asa"): ("outer_only", 5.0, 0.10),
    ("wing", "abs"): ("outer_only", 5.0, 0.10),
    ("small_cornered", "pla"): ("brim_ears", 8.0, 0.10),
    ("small_cornered", "asa"): ("outer_only", 5.0, 0.10),
    ("small_cornered", "abs"): ("outer_only", 5.0, 0.10),
    ("bracket", "pla"): ("brim_ears", 8.0, 0.10),
    ("bracket", "asa"): ("outer_only", 8.0, 0.10),
    ("bracket", "abs"): ("outer_only", 8.0, 0.10),
    ("tpu_foot", "pla"): ("no_brim", 0.0, 0.10),
    ("tpu_foot", "asa"): ("no_brim", 0.0, 0.10),
    ("tpu_foot", "abs"): ("no_brim", 0.0, 0.10),
    # Rev 4 Modular Split Couplers & Vertical Stacking Keys
    ("coupler_key_male", "pla"): ("no_brim", 0.0, 0.10),
    ("coupler_key_male", "asa"): ("no_brim", 0.0, 0.10),
    ("coupler_key_male", "abs"): ("no_brim", 0.0, 0.10),
    ("coupler_key_female", "pla"): ("brim_ears", 8.0, 0.10),
    ("coupler_key_female", "asa"): ("outer_only", 5.0, 0.10),
    ("coupler_key_female", "abs"): ("outer_only", 5.0, 0.10),
    ("vertical_spine_rail", "pla"): ("no_brim", 0.0, 0.10),
    ("vertical_spine_rail", "asa"): ("no_brim", 0.0, 0.10),
    ("vertical_spine_rail", "abs"): ("no_brim", 0.0, 0.10),
    ("spine_spacer", "pla"): ("no_brim", 0.0, 0.10),
    ("spine_spacer", "asa"): ("no_brim", 0.0, 0.10),
    ("spine_spacer", "abs"): ("no_brim", 0.0, 0.10),
    ("tower_key", "pla"): ("no_brim", 0.0, 0.10),
    ("tower_key", "asa"): ("no_brim", 0.0, 0.10),
    ("tower_key", "abs"): ("no_brim", 0.0, 0.10),
    ("corner_riser", "pla"): ("brim_ears", 8.0, 0.10),
    ("corner_riser", "asa"): ("outer_only", 5.0, 0.10),
    ("corner_riser", "abs"): ("outer_only", 5.0, 0.10),
}


def get_brim_rule(part_role: str, mode: str = "asa") -> tuple[str, float, float]:
    """Return `(brim_type, brim_width, brim_object_gap)` for a part role and print profile."""
    norm_mode = "asa" if mode in ("eng", "engineering", "petg_asa") else mode.lower()
    key = (part_role.lower(), norm_mode)
    if key not in REV4_BRIM_RULES:
        valid_roles = sorted({r for r, _ in REV4_BRIM_RULES})
        raise ValueError(f"Unknown (part_role, mode)={key!r}; valid roles: {valid_roles}")
    return REV4_BRIM_RULES[key]


def get_brim_ear_settings(
    width_mm: float = 8.0,
    gap_mm: float = 0.10,
    max_angle_deg: int = BRIM_EARS_MAX_ANGLE,
    detection_length_mm: float = BRIM_EARS_DETECTION_LENGTH,
) -> dict[str, str]:
    """Return canonical Bambu Studio / OrcaSlicer `brim_ears` metadata dict."""
    return {
        "brim_type": "brim_ears",
        "brim_width": f"{width_mm:g}",
        "brim_object_gap": f"{gap_mm:g}",
        "brim_ears_max_angle": str(int(max_angle_deg)),
        "brim_ears_detection_length": f"{detection_length_mm:g}",
    }


def classify_part_brim_role(part_name: str) -> str:
    """Heuristically map a CAD/STL part name to a canonical `REV4_BRIM_RULES` role."""
    n = part_name.lower()
    if "campin" in n or "bayonet_pin" in n:
        return "d1_cam_pin"
    if "scraper" in n and "blade" in n:
        return "scraper_blade"
    if "coupler_key_male" in n or "key_coupler_male" in n:
        return "coupler_key_male"
    if "coupler_key_female" in n or "key_coupler_female" in n:
        return "coupler_key_female"
    if "spine_rail" in n:
        return "vertical_spine_rail"
    if "spine_spacer" in n:
        return "spine_spacer"
    if "tower_key" in n:
        return "tower_key"
    if "corner_riser" in n:
        return "corner_riser"
    if "d1_key" in n or "dovetail_key" in n:
        return "d1_key"
    if "tpu" in n or ("foot" in n and "rigid" not in n):
        return "tpu_foot"
    if "standoff" in n:
        return "s2_standoff"
    if "locking_plug" in n or ("plug" in n and "sma" not in n):
        return "s2_locking_plug"
    if "wing" in n:
        return "wing"
    if "bracket" in n or "vesa" in n or "dock" in n or "mount" in n:
        return "bracket"
    if any(k in n for k in ("base", "mid", "lid", "shell", "enclosure", "housing", "pod")):
        return "shell"
    return "small_cornered"


def _set_non_tpu_slots(
    cfg: dict[str, Any],
    key: str,
    value: str,
    tpu_indices: set[int],
    n_slots: int,
) -> None:
    existing = cfg.get(key)
    if isinstance(existing, list) and len(existing) == n_slots:
        cfg[key] = [existing[i] if i in tpu_indices else value for i in range(n_slots)]
    elif isinstance(existing, list) and existing:
        cfg[key] = [
            existing[i] if (i in tpu_indices and i < len(existing)) else value
            for i in range(max(n_slots, len(existing)))
        ]
    else:
        cfg[key] = [value for _ in range(n_slots)]


def patch_pla_engineering_plate_settings(
    raw_bytes: bytes,
    flow_ratio: float | None = None,
    preserve_tpu_slot: bool = True,
    ear_width_mm: float = 8.0,
) -> bytes:
    """Patch Bambu Studio `Metadata/project_settings.config` for X1C PLA on Engineering Plate.

    Encodes:
    - `curr_bed_type = "Engineering Plate"`, `eng_plate_temp` / `eng_plate_temp_initial_layer = 55 C`
    - `auxiliary_fan = "0"`, `additional_cooling_fan_speed = ["0", ...]`, `optional_cooling_fan_speed = ["0", ...]`
    - `brim_ears_max_angle = "125"`, `brim_ears_detection_length = "1"`, `brim_object_gap = "0.1"`
    - Solid 6 Arachne walls, 25% Gyroid infill, registered in `different_settings_to_system[0]`
    """
    prof = X1C_SLICER_PROFILES["pla"]
    target_flow = float(prof["flow_ratio"] if flow_ratio is None else flow_ratio)

    cfg = json.loads(raw_bytes.decode("utf-8"))
    ftypes = cfg.get("filament_type", [])
    n_slots = max(3, len(ftypes) if isinstance(ftypes, list) else 3)
    tpu_indices: set[int] = set()
    if preserve_tpu_slot and isinstance(ftypes, list):
        for idx, ftype in enumerate(ftypes):
            if str(ftype).upper() == "TPU":
                tpu_indices.add(idx)

    _set_non_tpu_slots(cfg, "filament_type", "PLA", tpu_indices, n_slots)
    cfg["curr_bed_type"] = "Engineering Plate"
    bed_s = str(prof["bed_temp"])
    _set_non_tpu_slots(cfg, "eng_plate_temp", bed_s, tpu_indices, n_slots)
    _set_non_tpu_slots(cfg, "eng_plate_temp_initial_layer", bed_s, tpu_indices, n_slots)

    # Lock Aux fan completely OFF for PLA on Engineering Plate
    cfg["auxiliary_fan"] = "0"
    _set_non_tpu_slots(cfg, "additional_cooling_fan_speed", "0", tpu_indices, n_slots)
    _set_non_tpu_slots(cfg, "optional_cooling_fan_speed", "0", tpu_indices, n_slots)
    _set_non_tpu_slots(cfg, "filament_flow_ratio", f"{target_flow:.2f}", tpu_indices, n_slots)

    cfg["brim_object_gap"] = "0.1"
    cfg["brim_width"] = f"{ear_width_mm:g}"
    cfg["brim_ears_max_angle"] = str(BRIM_EARS_MAX_ANGLE)
    cfg["brim_ears_detection_length"] = f"{BRIM_EARS_DETECTION_LENGTH:g}"

    return enforce_solid_walls_project_settings(
        json.dumps(cfg, indent=4).encode("utf-8"),
        extra_process_keys=(
            "brim_type",
            "brim_width",
            "brim_object_gap",
            "brim_ears_max_angle",
            "brim_ears_detection_length",
        ),
    )


def patch_engineering_project_settings(
    raw_bytes: bytes,
    polymer: str = "asa",
    flow_ratio: float | None = None,
    preserve_tpu_slot: bool = True,
) -> bytes:
    """Patch Bambu Studio `Metadata/project_settings.config` with locked X1C ABS/ASA rules.

    Encodes:
    - ASA 262 C / ABS 250 C nozzle, 100 C bed, 0% Aux fan, 10% part fan
    - 14 mm^3/s max volumetric speed, 0.94-0.95 calibrated flow ratio (default 0.95)
    - 5 mm outer brim (0.10 mm gap) global shell default (per-object XML sets no_brim on D1 keys/pins
      and 8 mm outer brim @ 0.10 mm gap on vertical S2 standoffs/plugs)
    """
    poly_key = polymer.lower()
    if poly_key not in ("asa", "abs"):
        raise ValueError(f"Expected 'asa' or 'abs', got {polymer!r}")
    prof = X1C_SLICER_PROFILES[poly_key]
    target_flow = float(prof["flow_ratio"] if flow_ratio is None else flow_ratio)
    if not (0.94 - 1e-6 <= target_flow <= 0.95 + 1e-6):
        raise ValueError(f"Validated ABS/ASA flow_ratio must stay within 0.94-0.95 (got {target_flow})")

    cfg = json.loads(raw_bytes.decode("utf-8"))
    ftypes = cfg.get("filament_type", [])
    n_slots = max(3, len(ftypes) if isinstance(ftypes, list) else 3)
    tpu_indices: set[int] = set()
    if preserve_tpu_slot and isinstance(ftypes, list):
        for idx, ftype in enumerate(ftypes):
            if str(ftype).upper() == "TPU":
                tpu_indices.add(idx)

    _set_non_tpu_slots(cfg, "filament_type", str(prof["filament_type"]), tpu_indices, n_slots)
    _set_non_tpu_slots(cfg, "filament_vendor", str(prof["filament_vendor"]), tpu_indices, n_slots)

    existing_ids = cfg.get("filament_settings_id")
    new_ids = []
    for i in range(n_slots):
        if i in tpu_indices and isinstance(existing_ids, list) and i < len(existing_ids):
            new_ids.append(existing_ids[i])
        elif i == 0:
            new_ids.append(f"{prof['filament_vendor']} {prof['filament_type']} - Main Shells")
        elif i == 1:
            new_ids.append(f"{prof['filament_vendor']} {prof['filament_type']} - Small Pins")
        else:
            new_ids.append(f"{prof['filament_vendor']} {prof['filament_type']} - Spare")
    cfg["filament_settings_id"] = new_ids

    temp_s = str(prof["nozzle_temp"])
    bed_s = str(prof["bed_temp"])
    fan_s = str(prof["part_fan_min"])
    close_s = str(prof["close_fan_first_layers"])

    _set_non_tpu_slots(cfg, "nozzle_temperature", temp_s, tpu_indices, n_slots)
    _set_non_tpu_slots(cfg, "nozzle_temperature_initial_layer", temp_s, tpu_indices, n_slots)
    _set_non_tpu_slots(cfg, "nozzle_temperature_range_high", str(prof["nozzle_temp_high"]), tpu_indices, n_slots)
    _set_non_tpu_slots(cfg, "nozzle_temperature_range_low", str(prof["nozzle_temp_low"]), tpu_indices, n_slots)

    for bed_key in (
        "textured_plate_temp",
        "textured_plate_temp_initial_layer",
        "hot_plate_temp",
        "hot_plate_temp_initial_layer",
        "supertack_plate_temp",
        "supertack_plate_temp_initial_layer",
    ):
        _set_non_tpu_slots(cfg, bed_key, bed_s, tpu_indices, n_slots)
    for opt_bed_key in ("eng_plate_temp", "eng_plate_temp_initial_layer"):
        if opt_bed_key in cfg:
            _set_non_tpu_slots(cfg, opt_bed_key, bed_s, tpu_indices, n_slots)

    cfg["auxiliary_fan"] = "0"
    _set_non_tpu_slots(cfg, "additional_cooling_fan_speed", "0", tpu_indices, n_slots)
    _set_non_tpu_slots(cfg, "optional_cooling_fan_speed", "0", tpu_indices, n_slots)
    _set_non_tpu_slots(cfg, "fan_min_speed", fan_s, tpu_indices, n_slots)
    _set_non_tpu_slots(cfg, "fan_max_speed", str(prof["part_fan_max"]), tpu_indices, n_slots)
    _set_non_tpu_slots(cfg, "overhang_fan_speed", str(prof["overhang_fan"]), tpu_indices, n_slots)
    _set_non_tpu_slots(cfg, "close_fan_the_first_x_layers", close_s, tpu_indices, n_slots)
    _set_non_tpu_slots(cfg, "close_additional_fan_first_x_layers", close_s, tpu_indices, n_slots)
    _set_non_tpu_slots(
        cfg,
        "filament_max_volumetric_speed",
        str(prof["max_volumetric_speed"]),
        tpu_indices,
        n_slots,
    )
    _set_non_tpu_slots(cfg, "filament_flow_ratio", f"{target_flow:.2f}", tpu_indices, n_slots)
    _set_non_tpu_slots(cfg, "filament_density", str(prof["density"]), tpu_indices, n_slots)
    if "temperature_vitrification" in cfg:
        _set_non_tpu_slots(
            cfg, "temperature_vitrification", str(prof["vitrification_temp"]), tpu_indices, n_slots
        )

    cfg["brim_type"] = "outer_only"
    cfg["brim_width"] = "5"
    cfg["brim_object_gap"] = "0.1"
    return enforce_solid_walls_project_settings(
        json.dumps(cfg, indent=4).encode("utf-8"),
        extra_process_keys=("brim_type", "brim_width", "brim_object_gap"),
    )


def enforce_solid_walls_project_settings(
    raw_bytes: bytes,
    extra_process_keys: tuple[str, ...] = (),
) -> bytes:
    """Explicitly lock 6 Arachne walls, 25% Gyroid infill & register overrides in Bambu Studio.

    Populates `different_settings_to_system[0]` so Bambu Studio does not revert `wall_loops`
    to its 2-wall `"0.20mm Standard @BBL X1C"` system default upon opening the `.3mf`.
    """
    cfg = json.loads(raw_bytes.decode("utf-8"))
    locked_process = {
        "wall_loops": "6",
        "wall_generator": "arachne",
        "sparse_infill_density": "25%",
        "sparse_infill_pattern": "gyroid",
        "reduce_infill_retraction": "0",
    }
    for k, v in locked_process.items():
        cfg[k] = v

    diff_list = cfg.get("different_settings_to_system")
    if not isinstance(diff_list, list) or not diff_list:
        diff_list = ["", "", "", "", ""]
    existing_keys = [s for s in str(diff_list[0]).split(";") if s.strip()]
    for k in (*locked_process.keys(), *extra_process_keys):
        if k not in existing_keys:
            existing_keys.append(k)
    diff_list[0] = ";".join(existing_keys)
    cfg["different_settings_to_system"] = diff_list
    return json.dumps(cfg, indent=4).encode("utf-8")


def patch_disable_x1c_front_calibration(raw_bytes: bytes) -> bytes:
    """Strip X1C front-edge nozzle load line, Micro-LiDAR flow calibration & front purge strip.

    Preserves all homing, nozzle wipe, bed leveling, temperature, and fan commands, and
    inserts `CALIBRATION_BYPASS_MARKER` so Gate 2 detects and documents the bypass.
    """
    cfg = json.loads(raw_bytes.decode("utf-8"))
    start_gc = str(cfg.get("machine_start_gcode", ""))
    if not start_gc:
        return raw_bytes

    # 1. Strip `;===== nozzle load line ===...` block up to (but keeping) `;===== for Textured PEI Plate`
    start_gc = re.sub(
        r";=+\s*nozzle load line\s*=+.*?(?=;=+\s*for Textured PEI Plate|;=+\s*draw extrinsic para cali paint)",
        ";===== nozzle load line bypassed for oversized part =====\n"
        f"{CALIBRATION_BYPASS_MARKER}\n\n",
        start_gc,
        flags=re.DOTALL | re.IGNORECASE,
    )
    # 2. Strip `;===== draw extrinsic para cali paint ===...` block up to `;========turn off light`
    start_gc = re.sub(
        r";=+\s*draw extrinsic para cali paint\s*=+.*?(?=;=+\s*turn off light and wait extrude temperature)",
        ";===== front extrinsic calibration bypassed for oversized part =====\n\n",
        start_gc,
        flags=re.DOTALL | re.IGNORECASE,
    )
    # 3. Strip `;===== purge line to wipe the nozzle ===...` block to end of start G-code
    # (M109 S[nozzle_temperature_initial_layer] is already emitted immediately above.)
    start_gc = re.sub(
        r";=+\s*purge line to wipe the nozzle\s*=+.*",
        ";===== front purge line bypassed for oversized part =====\n"
        "G1 Z1.0 F18000\n",
        start_gc,
        flags=re.DOTALL | re.IGNORECASE,
    )
    if CALIBRATION_BYPASS_MARKER not in start_gc:
        start_gc = f"{CALIBRATION_BYPASS_MARKER}\n" + start_gc

    cfg["machine_start_gcode"] = start_gc
    return json.dumps(cfg, indent=4).encode("utf-8")


# ---------------------------------------------------------------------------
# Native Bambu Studio Mouse-Ear (`brim_ears`) Corner Detection & 3MF Patcher
# ---------------------------------------------------------------------------
def _convex_hull_2d(pts: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """Monotone chain 2D convex hull returning CCW unique vertices."""
    uniq = sorted(set((round(x, 4), round(y, 4)) for x, y in pts))
    if len(uniq) <= 2:
        return uniq

    def _cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower: list[tuple[float, float]] = []
    for p in uniq:
        while len(lower) >= 2 and _cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    upper: list[tuple[float, float]] = []
    for p in reversed(uniq):
        while len(upper) >= 2 and _cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return lower[:-1] + upper[:-1]


def detect_sharp_bottom_corners(
    model_xml_bytes: bytes,
    max_angle_deg: float = BRIM_EARS_MAX_ANGLE,
    ear_radius_mm: float = 8.0,
    min_corner_spacing_mm: float = 6.0,
    z_band_mm: float = 0.25,
) -> list[tuple[float, float, float, float]]:
    """Extract raw-mesh-space bottom-layer corner points `(x, y, zmin, radius)` for `brim_ear_points.txt`.

    Finds 2D convex hull vertices whose interior angle <= `max_angle_deg`. If all hull
    vertices are smoothed by large fillets (no single vertex <= `max_angle_deg`), selects
    up to 4 extreme corner vertices nearest the bottom bounding-box corners so rounded
    enclosure shells still receive anti-warp mouse ears.
    """
    text = model_xml_bytes.decode("utf-8", errors="ignore")
    verts = [
        (float(x), float(y), float(z))
        for x, y, z in re.findall(
            r'<vertex\s+[^>]*x="([^"]+)"\s+y="([^"]+)"\s+z="([^"]+)"', text
        )
    ]
    if not verts:
        return []
    zmin = min(v[2] for v in verts)
    bottom_xy = [(v[0], v[1]) for v in verts if v[2] <= zmin + z_band_mm]
    hull = _convex_hull_2d(bottom_xy)
    if len(hull) < 3:
        return []

    sharp: list[tuple[float, float]] = []
    n = len(hull)
    for i in range(n):
        p_prev = hull[(i - 1) % n]
        p_cur = hull[i]
        p_next = hull[(i + 1) % n]
        v1 = (p_prev[0] - p_cur[0], p_prev[1] - p_cur[1])
        v2 = (p_next[0] - p_cur[0], p_next[1] - p_cur[1])
        l1 = math.hypot(*v1)
        l2 = math.hypot(*v2)
        if l1 < 0.5 or l2 < 0.5:
            continue
        cos_a = max(-1.0, min(1.0, (v1[0] * v2[0] + v1[1] * v2[1]) / (l1 * l2)))
        ang = math.degrees(math.acos(cos_a))
        if ang <= max_angle_deg:
            sharp.append(p_cur)

    # Fallback for heavily filleted shells/bases: pick hull vertices closest to 4 bbox corners
    if not sharp:
        xs = [p[0] for p in hull]
        ys = [p[1] for p in hull]
        targets = [
            (min(xs), min(ys)),
            (max(xs), min(ys)),
            (max(xs), max(ys)),
            (min(xs), max(ys)),
        ]
        for tx, ty in targets:
            nearest = min(hull, key=lambda p: (p[0] - tx) ** 2 + (p[1] - ty) ** 2)
            sharp.append(nearest)

    # Deduplicate points closer than min_corner_spacing_mm.
    # Subtract 0.05 mm from zmin because Bambu Studio 2.9 loads brim_ear_points.txt
    # as float32 (Vec3f) and adds double instance transform tz, silently dropping
    # ear points where float32(zmin) + double(tz) rounds slightly above 0.0.
    dedup: list[tuple[float, float, float, float]] = []
    for px, py in sharp:
        if all(math.hypot(px - q[0], py - q[1]) >= min_corner_spacing_mm for q in dedup):
            dedup.append((px, py, zmin - 0.05, float(ear_radius_mm)))
    return dedup


def pack_x1c_plate(
    parts: list[dict[str, Any]],
    bed_size_mm: float = X1C_BED_SIZE_MM,
    gap_mm: float = 6.0,
    edge_margin_mm: float = 4.0,
) -> dict[str, Any]:
    """Keepout-aware, anti-left-edge X1C plate auto-packer reserving brim/mouse-ear footprints.

    Each part dict accepts:
      - `name`: str
      - `dx`, `dy`: float (raw XY footprint in mm)
      - `brim_type`: str (`no_brim`, `outer_only`, `brim_ears`; default `no_brim`)
      - `brim_width_mm`: float (default 0.0 / 8.0)
      - `brim_gap_mm`: float (default 0.10)
      - `is_small`: optional bool (defaults to `max(dx, dy) <= 65.0`)

    Returns `{placements, requires_calibration_bypass, notice, unplaced}` where each
    placement includes `cx`, `cy`, `rotation_deg`, `plate_index`, `bbox_with_brim`.
    """
    cx0, cx1, cy0, cy1 = X1C_CUTTER_KEEPOUT

    def _rot_dims(dx: float, dy: float, deg: float) -> tuple[float, float]:
        r = math.radians(deg)
        c, s = abs(math.cos(r)), abs(math.sin(r))
        return dx * c + dy * s, dx * s + dy * c

    def _overlaps(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> bool:
        return not (a[1] <= b[0] or a[0] >= b[1] or a[3] <= b[2] or a[2] >= b[3])

    def _margin_for(p: dict[str, Any]) -> float:
        bt = str(p.get("brim_type", "no_brim")).lower()
        if bt == "no_brim":
            return 0.0
        return float(p.get("brim_width_mm", 8.0)) + float(p.get("brim_gap_mm", 0.10))

    # Sort largest first for tighter shelf packing
    ordered = sorted(parts, key=lambda p: -(float(p["dx"]) * float(p["dy"])))
    placements: list[dict[str, Any]] = []
    placed_by_plate: dict[int, list[tuple[float, float, float, float]]] = {}
    requires_bypass = False
    notices: list[str] = []
    unplaced: list[str] = []

    def _try_place(
        p: dict[str, Any],
        plate_idx: int,
        x_floor: float,
        y_floor: float,
        rotations: tuple[float, ...],
    ) -> dict[str, Any] | None:
        m = _margin_for(p)
        existing = placed_by_plate.get(plate_idx, [])
        x_max_lim = bed_size_mm - edge_margin_mm
        y_max_lim = bed_size_mm - edge_margin_mm
        step = 4.0
        for rot in rotations:
            w_raw, h_raw = _rot_dims(float(p["dx"]), float(p["dy"]), rot)
            w = w_raw + 2.0 * m
            h = h_raw + 2.0 * m
            if w > (x_max_lim - x_floor) or h > (y_max_lim - y_floor):
                continue
            y = y_floor
            while y + h <= y_max_lim + 1e-6:
                x = x_floor
                while x + w <= x_max_lim + 1e-6:
                    cand = (x, x + w, y, y + h)
                    if not _overlaps(cand, (cx0, cx1, cy0, cy1)):
                        hit = False
                        for ex in existing:
                            ex_pad = (ex[0] - gap_mm, ex[1] + gap_mm, ex[2] - gap_mm, ex[3] + gap_mm)
                            if _overlaps(cand, ex_pad):
                                hit = True
                                x = ex_pad[1]
                                break
                        if not hit:
                            return {
                                "name": p["name"],
                                "plate_index": plate_idx,
                                "rotation_deg": rot,
                                "cx": round(x + 0.5 * w, 3),
                                "cy": round(y + 0.5 * h, 3),
                                "brim_margin_mm": round(m, 3),
                                "bbox_with_brim": [round(v, 3) for v in cand],
                                "anti_left_edge": x >= X1C_SMALL_PART_X_MIN - 1e-6,
                            }
                        continue
                    x = max(x + step, cx1 + 1.0 if y < cy1 else x + step)
                y += step
        return None

    for p in ordered:
        is_small = bool(p.get("is_small", max(float(p["dx"]), float(p["dy"])) <= X1C_SMALL_PART_MAX_SPAN_MM))
        x_floor = X1C_SMALL_PART_X_MIN if is_small else edge_margin_mm
        y_floor = X1C_FRONT_SAFE_Y_MIN

        found = None
        for pidx in range(1, max(placed_by_plate.keys(), default=1) + 2):
            found = _try_place(p, pidx, x_floor, y_floor, (0.0, 90.0, 45.0))
            if found is not None:
                break

        # Fallback 1: relax small-part X floor (still strictly keeping Y >= 15 mm)
        if found is None and is_small:
            for pidx in range(1, max(placed_by_plate.keys(), default=1) + 2):
                found = _try_place(p, pidx, edge_margin_mm, y_floor, (0.0, 90.0, 45.0))
                if found is not None:
                    break

        # Fallback 2: single oversized part cannot clear Y >= 15.0 mm -> allow Y >= edge_margin and flag calibration bypass
        if found is None:
            for rot in (0.0, 90.0, 45.0):
                found = _try_place(p, max(placed_by_plate.keys(), default=0) + 1, edge_margin_mm, edge_margin_mm, (rot,))
                if found is not None:
                    requires_bypass = True
                    msg = (
                        f"NOTICE: Oversized part '{p['name']}' intrudes into X1C front calibration strip "
                        f"(YMin={found['bbox_with_brim'][2]:.1f} mm < {X1C_FRONT_SAFE_Y_MIN:.1f} mm). "
                        "Front Micro-LiDAR flow calibration & purge lines will be auto-bypassed — "
                        "UNCHECK 'Flow Dynamics Calibration' when sending this plate to the X1C."
                    )
                    notices.append(msg)
                    found["requires_calibration_bypass"] = True
                    break

        if found is None:
            unplaced.append(p["name"])
        else:
            placements.append(found)
            placed_by_plate.setdefault(found["plate_index"], []).append(tuple(found["bbox_with_brim"]))

    return {
        "placements": placements,
        "plate_count": max((pl["plate_index"] for pl in placements), default=0),
        "requires_calibration_bypass": requires_bypass,
        "notices": notices,
        "unplaced": unplaced,
    }


def _parse_3mf_item_world_bounds(zf: zipfile.ZipFile) -> dict[str, dict[str, float]]:
    """Compute world-space XY bounds per wrapper `object_id` from `3D/3dmodel.model` & `object_N.model`."""
    obj_raw_bbox: dict[str, tuple[float, float, float, float, float, float]] = {}
    rels_map: dict[str, tuple[str, str]] = {}

    if "3D/3dmodel.model" not in zf.namelist():
        return {}
    m3d = zf.read("3D/3dmodel.model").decode("utf-8", errors="ignore")
    for obj_m in re.finditer(r'<object\s+id="([^"]+)"[^>]*>(.*?)</object>', m3d, flags=re.DOTALL):
        oid = obj_m.group(1)
        body = obj_m.group(2)
        comp = re.search(r'<component\s+[^>]*p:path="([^"]+)"[^>]*objectid="([^"]+)"', body)
        if comp:
            rels_map[oid] = (comp.group(1).lstrip("/"), comp.group(2))

    model_bboxes: dict[str, tuple[float, float, float, float, float, float]] = {}
    for oid, (mpath, _part_id) in rels_map.items():
        if mpath not in zf.namelist():
            continue
        if mpath not in model_bboxes:
            txt = zf.read(mpath).decode("utf-8", errors="ignore")
            vs = [
                (float(x), float(y), float(z))
                for x, y, z in re.findall(r'<vertex\s+[^>]*x="([^"]+)"\s+y="([^"]+)"\s+z="([^"]+)"', txt)
            ]
            if vs:
                model_bboxes[mpath] = (
                    min(v[0] for v in vs), max(v[0] for v in vs),
                    min(v[1] for v in vs), max(v[1] for v in vs),
                    min(v[2] for v in vs), max(v[2] for v in vs),
                )
        if mpath in model_bboxes:
            obj_raw_bbox[oid] = model_bboxes[mpath]

    oid_to_plate: dict[str, int] = {}
    total_plates = 1
    if "Metadata/model_settings.config" in zf.namelist():
        try:
            ms_root = ET.fromstring(zf.read("Metadata/model_settings.config"))
            plates_el = ms_root.findall("plate")
            total_plates = max(1, len(plates_el))
            for pl_el in plates_el:
                pid_str = next(
                    (md.attrib.get("value", "") for md in pl_el.findall("metadata") if md.attrib.get("key") == "plater_id"),
                    "",
                )
                if not pid_str.isdigit():
                    continue
                pid = int(pid_str)
                for mi in pl_el.findall("model_instance"):
                    mi_oid = next(
                        (md.attrib.get("value", "") for md in mi.findall("metadata") if md.attrib.get("key") == "object_id"),
                        "",
                    )
                    if mi_oid:
                        oid_to_plate[mi_oid] = pid
        except Exception:
            pass

    world: dict[str, dict[str, float]] = {}
    for im in re.finditer(r'<item\s+[^>]*objectid="([^"]+)"[^>]*transform="([^"]+)"', m3d):
        oid = im.group(1)
        tf = [float(x) for x in im.group(2).split()]
        if len(tf) != 12 or oid not in obj_raw_bbox:
            continue
        ox, oy = (0.0, 0.0)
        if oid in oid_to_plate:
            ox, oy = plate_world_origin(oid_to_plate[oid], X1C_BED_SIZE_MM, total_plates=total_plates)
        x0, x1, y0, y1, _z0, _z1 = obj_raw_bbox[oid]
        xs, ys = [], []
        for vx in (x0, x1):
            for vy in (y0, y1):
                wx = tf[0] * vx + tf[3] * vy + tf[9] - ox
                wy = tf[1] * vx + tf[4] * vy + tf[10] - oy
                xs.append(wx)
                ys.append(wy)
        cur = world.get(oid)
        b = {
            "xmin": min(xs), "xmax": max(xs),
            "ymin": min(ys), "ymax": max(ys),
        }
        if cur is None:
            world[oid] = b
        else:
            world[oid] = {
                "xmin": min(cur["xmin"], b["xmin"]),
                "xmax": max(cur["xmax"], b["xmax"]),
                "ymin": min(cur["ymin"], b["ymin"]),
                "ymax": max(cur["ymax"], b["ymax"]),
            }
    return world


def patch_3mf_pla_engineering_plate(
    src_3mf: Path | str,
    dst_3mf: Path | str,
    role_map: dict[str, str] | None = None,
    flow_ratio: float | None = None,
    ear_width_mm: float = 8.0,
    auto_bypass_oversized: bool = True,
) -> dict[str, Any]:
    """Rewrite a `.3mf` archive with full X1C PLA-on-Engineering-Plate defaults & native `brim_ears`.

    - Locks `curr_bed_type="Engineering Plate"`, `eng_plate_temp=55`, `auxiliary_fan=0`,
      `additional_cooling_fan_speed=0` for all PLA slots.
    - Classifies every object (via `role_map` or `classify_part_brim_role`) and applies
      `brim_ears` (`Metadata/brim_ear_points.txt`), `outer_only` (8 mm), or `no_brim`.
    - Checks world-space `YMin` (including brim/ear margin) against `15.0 mm`: if an
      oversized part intrudes and `auto_bypass_oversized=True`, strips the X1C front
      calibration/purge lines from `machine_start_gcode` and returns a prominent `NOTICE`.
    """
    src = Path(src_3mf).resolve()
    dst = Path(dst_3mf).resolve()
    dst.parent.mkdir(parents=True, exist_ok=True)
    rmap = {k.lower(): v for k, v in (role_map or {}).items()}

    brim_ear_lines = ["brim_points_format_version=1"]
    brim_ears_objects: list[str] = []
    object_rules: dict[str, dict[str, Any]] = {}
    min_y_with_brim = float("inf")
    bypassed = False
    notices: list[str] = []

    with zipfile.ZipFile(src, "r") as zin:
        world_bounds = _parse_3mf_item_world_bounds(zin)
        m3d_txt = zin.read("3D/3dmodel.model").decode("utf-8", errors="ignore")
        wrapper_to_model: dict[str, tuple[str, str]] = {}
        for om in re.finditer(r'<object\s+id="([^"]+)"[^>]*>(.*?)</object>', m3d_txt, flags=re.DOTALL):
            comp = re.search(r'<component\s+[^>]*p:path="([^"]+)"[^>]*objectid="([^"]+)"', om.group(2))
            if comp:
                wrapper_to_model[om.group(1)] = (comp.group(1).lstrip("/"), comp.group(2))

        ms_root = ET.fromstring(zin.read("Metadata/model_settings.config"))
        # Bambu Studio 2.9 indexes `Metadata/brim_ear_points.txt` by 1-based sequential
        # object index matching the order in `model_settings.config` / `3dmodel.model`.
        for seq_idx, obj_el in enumerate(ms_root.findall("object"), start=1):
            oid = obj_el.attrib.get("id", "")
            metas = {md.attrib.get("key", ""): md for md in obj_el.findall("metadata")}
            name = metas["name"].attrib.get("value", f"object_{oid}") if "name" in metas else f"object_{oid}"
            role = rmap.get(name.lower()) or classify_part_brim_role(name)
            b_type, b_w, b_gap = get_brim_rule(role, "pla")
            if b_type == "brim_ears":
                b_w = float(ear_width_mm)

            def _set_meta(key: str, val: str) -> None:
                if key in metas:
                    metas[key].attrib["value"] = val
                else:
                    metas[key] = ET.SubElement(obj_el, "metadata", key=key, value=val)

            _set_meta("brim_type", b_type)
            _set_meta("brim_object_gap", f"{b_gap:g}")
            if b_type == "no_brim":
                if "brim_width" in metas:
                    obj_el.remove(metas.pop("brim_width"))
                for ek in ("brim_ears_max_angle", "brim_ears_detection_length"):
                    if ek in metas:
                        obj_el.remove(metas.pop(ek))
            elif b_type == "brim_ears":
                for ek, ev in get_brim_ear_settings(b_w, b_gap).items():
                    _set_meta(ek, ev)
                mpath, _model_part_id = wrapper_to_model.get(oid, ("", ""))
                if mpath and mpath in zin.namelist():
                    corners = detect_sharp_bottom_corners(
                        zin.read(mpath),
                        max_angle_deg=BRIM_EARS_MAX_ANGLE,
                        ear_radius_mm=b_w,
                    )
                    if corners:
                        coords_s = " ".join(
                            f"{cx:.6f} {cy:.6f} {cz:.6f} {cr:.6f} 0" for cx, cy, cz, cr in corners
                        )
                        brim_ear_lines.append(f"object_id={seq_idx}|{coords_s}")
                        brim_ears_objects.append(name)
            else:
                _set_meta("brim_width", f"{b_w:g}")

            margin = 0.0 if b_type == "no_brim" else (b_w + b_gap)
            wb = world_bounds.get(oid)
            if wb is not None:
                min_y_with_brim = min(min_y_with_brim, wb["ymin"] - margin)

            object_rules[name] = {
                "object_id": oid,
                "role": role,
                "brim_type": b_type,
                "brim_width_mm": b_w,
            }

        new_ms_bytes = ET.tostring(ms_root, encoding="utf-8", xml_declaration=True)
        new_proj_bytes = patch_pla_engineering_plate_settings(
            zin.read("Metadata/project_settings.config"),
            flow_ratio=flow_ratio,
            ear_width_mm=ear_width_mm,
        )
        if auto_bypass_oversized and math.isfinite(min_y_with_brim) and min_y_with_brim < X1C_FRONT_SAFE_Y_MIN:
            new_proj_bytes = patch_disable_x1c_front_calibration(new_proj_bytes)
            bypassed = True
            notices.append(
                f"NOTICE: Part/brim footprint reaches Y={min_y_with_brim:.2f} mm "
                f"(< {X1C_FRONT_SAFE_Y_MIN:.1f} mm X1C safe margin). Front Micro-LiDAR flow calibration "
                "and purge lines were auto-bypassed — UNCHECK 'Flow Dynamics Calibration' when sending to X1C."
            )

        tmp_dst = dst.with_suffix(".3mf.patchtmp") if src == dst else dst
        with zipfile.ZipFile(tmp_dst, "w", zipfile.ZIP_DEFLATED) as zout:
            wrote_ears = False
            for item in zin.infolist():
                if item.filename == "Metadata/project_settings.config":
                    zout.writestr(item, new_proj_bytes)
                elif item.filename == "Metadata/model_settings.config":
                    zout.writestr(item, new_ms_bytes)
                elif item.filename == "Metadata/brim_ear_points.txt":
                    if len(brim_ear_lines) > 1:
                        zout.writestr(item, ("\n".join(brim_ear_lines) + "\n").encode("utf-8"))
                    wrote_ears = True
                else:
                    zout.writestr(item, zin.read(item.filename))
            if not wrote_ears and len(brim_ear_lines) > 1:
                zout.writestr(
                    "Metadata/brim_ear_points.txt",
                    ("\n".join(brim_ear_lines) + "\n").encode("utf-8"),
                )
    if src == dst:
        os.replace(tmp_dst, dst)

    return {
        "output_3mf": dst.name,
        "min_y_with_brim_mm": round(min_y_with_brim, 3) if math.isfinite(min_y_with_brim) else None,
        "brim_ears_objects": brim_ears_objects,
        "oversized_calibration_bypassed": bypassed,
        "object_rules": object_rules,
        "notices": notices,
    }


# ---------------------------------------------------------------------------
# Bambu Studio Multi-Plate 2D Grid & Strict Naming Conventions (2026-12-27)
# ---------------------------------------------------------------------------
BAMBU_PLATE_COLS = 5
BAMBU_PLATE_STRIDE_RATIO = 1.20  # 256.0 * 1.20 = 307.20 mm (verified Bambu Studio 2.9)
BAMBU_FORBIDDEN_NAME_CHARS = '<>:/\\|?*"'
_XML_ESCAPE_TOKENS = ("&lt;", "&gt;", "&quot;", "&apos;", "&amp;", "&#")


def plate_world_origin(
    plate_id: int,
    plate_size_mm: float = 256.0,
    cols: int | None = None,
    total_plates: int | None = None,
) -> tuple[float, float]:
    """Return `(x_offset, y_offset)` for a 1-indexed plate in Bambu Studio's 2D plate grid.

    Matches Bambu Studio 2.9 `PartPlate.cpp`:
    - When `cols` is omitted and `total_plates in (3, 4)`, uses a **2-column (2x2) grid**
      so Plate 3 lands at `(0.0, -307.2)` and Plate 4 at `(307.2, -307.2)`.
    - Otherwise uses a **5-column grid** (`col = (plate_id - 1) % 5`, `row = (plate_id - 1) // 5`).
    - `stride = plate_size_mm * 1.20` (`307.20 mm` for a `256 x 256 mm` X1C bed).
    """
    if plate_id < 1:
        raise ValueError(f"plate_id must be >= 1, got {plate_id}")
    if cols is None:
        eff_cols = 2 if (total_plates is not None and total_plates in (3, 4)) else BAMBU_PLATE_COLS
    else:
        eff_cols = int(cols)
    if eff_cols < 1:
        raise ValueError(f"cols must be >= 1, got {eff_cols}")
    stride = float(plate_size_mm) * BAMBU_PLATE_STRIDE_RATIO
    idx = plate_id - 1
    return (idx % eff_cols) * stride, -(idx // eff_cols) * stride


def validate_bambu_name(name: str, field: str = "name", ascii_only: bool = True) -> str:
    """Validate that a Bambu Studio `.3mf` plate/object/title/preset name is clean.

    Rejects `<>:/\\|?*\"`, `&` / XML escape sequences (`&amp;`, `&lt;`, etc.), and
    optionally non-ASCII characters (e.g. `Ø`) so Bambu Studio opens the `.3mf` with
    zero invalid-name dialogs.
    """
    text = str(name)
    if not text.strip():
        raise ValueError(f"Empty {field} is not allowed in Bambu Studio .3mf")
    bad_chars = [ch for ch in BAMBU_FORBIDDEN_NAME_CHARS if ch in text]
    if bad_chars:
        raise ValueError(
            f"Invalid {field} {text!r}: contains forbidden Bambu Studio character(s) {''.join(bad_chars)!r}"
        )
    if "&" in text or any(tok in text for tok in _XML_ESCAPE_TOKENS):
        raise ValueError(
            f"Invalid {field} {text!r}: contains '&' or XML escape sequence (use 'and' instead)"
        )
    if ascii_only and any(ord(ch) < 32 or ord(ch) > 126 for ch in text):
        raise ValueError(
            f"Invalid {field} {text!r}: contains non-ASCII character(s) (use ASCII e.g. 'D235' instead of 'Ø235')"
        )
    return text


def patch_disable_prime_tower(raw_bytes: bytes) -> bytes:
    """Disable the multi-color Prime Tower and register the override in Bambu Studio."""
    cfg = json.loads(raw_bytes.decode("utf-8"))
    cfg["enable_prime_tower"] = "0"
    diff_list = cfg.get("different_settings_to_system")
    if not isinstance(diff_list, list) or not diff_list:
        diff_list = ["", "", "", "", ""]
    keys = [s for s in str(diff_list[0]).split(";") if s.strip()]
    if "enable_prime_tower" not in keys:
        keys.append("enable_prime_tower")
    diff_list[0] = ";".join(keys)
    cfg["different_settings_to_system"] = diff_list
    return json.dumps(cfg, indent=4).encode("utf-8")

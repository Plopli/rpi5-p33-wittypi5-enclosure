"""Rev 4 Production-Locked Bambu Studio X1C slicer defaults & .3mf patching helpers.

Encodes the cross-polymer ABS / ASA / PLA Bambu Lab X1C slicer baseline validated on
2026-12-15 (dried filament <= 20% RH, 0.94-0.95 calibrated flow ratio, 14 mm^3/s max
volumetric speed, no_brim on flat-printed D1 keys & bayonet cam pins, and 8 mm outer
brims with 0.10 mm gap on tall vertical S2 standoffs & locking plugs).
"""

from __future__ import annotations

import json
from typing import Any

X1C_SLICER_PROFILES: dict[str, dict[str, Any]] = {
    "asa": {
        "filament_type": "ASA",
        "filament_vendor": "SUNLU",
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
        "nozzle_temp": 210,
        "nozzle_temp_slot2": 205,
        "nozzle_temp_high": 240,
        "nozzle_temp_low": 190,
        "bed_temp": 55,
        "aux_fan": 50,
        "aux_fan_slot2": 45,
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
REV4_BRIM_RULES: dict[tuple[str, str], tuple[str, float, float]] = {
    ("d1_key", "pla"): ("no_brim", 0.0, 0.10),
    ("d1_key", "asa"): ("no_brim", 0.0, 0.10),
    ("d1_key", "abs"): ("no_brim", 0.0, 0.10),
    ("d1_cam_pin", "pla"): ("no_brim", 0.0, 0.10),
    ("d1_cam_pin", "asa"): ("no_brim", 0.0, 0.10),
    ("d1_cam_pin", "abs"): ("no_brim", 0.0, 0.10),
    ("s2_standoff", "pla"): ("outer_only", 8.0, 0.10),
    ("s2_standoff", "asa"): ("outer_only", 8.0, 0.10),
    ("s2_standoff", "abs"): ("outer_only", 8.0, 0.10),
    ("s2_locking_plug", "pla"): ("outer_only", 8.0, 0.10),
    ("s2_locking_plug", "asa"): ("outer_only", 8.0, 0.10),
    ("s2_locking_plug", "abs"): ("outer_only", 8.0, 0.10),
    ("shell", "pla"): ("no_brim", 0.0, 0.10),
    ("shell", "asa"): ("outer_only", 5.0, 0.10),
    ("shell", "abs"): ("outer_only", 5.0, 0.10),
    ("bracket", "pla"): ("outer_only", 8.0, 0.10),
    ("bracket", "asa"): ("outer_only", 8.0, 0.10),
    ("bracket", "abs"): ("outer_only", 8.0, 0.10),
    ("tpu_foot", "pla"): ("no_brim", 0.0, 0.10),
    ("tpu_foot", "asa"): ("no_brim", 0.0, 0.10),
    ("tpu_foot", "abs"): ("no_brim", 0.0, 0.10),
}


def get_brim_rule(part_role: str, mode: str = "asa") -> tuple[str, float, float]:
    """Return `(brim_type, brim_width, brim_object_gap)` for a part role and print profile."""
    norm_mode = "asa" if mode in ("eng", "engineering", "petg_asa") else mode.lower()
    key = (part_role.lower(), norm_mode)
    if key not in REV4_BRIM_RULES:
        valid_roles = sorted({r for r, _ in REV4_BRIM_RULES})
        raise ValueError(f"Unknown (part_role, mode)={key!r}; valid roles: {valid_roles}")
    return REV4_BRIM_RULES[key]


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
    return json.dumps(cfg, indent=4).encode("utf-8")

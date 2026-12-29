#!/usr/bin/env python3
"""Gate 1 & Gate 2: Headless Bambu Studio CLI slicer & X1C calibration interference verifier.

Gate 1 — Bambu Studio CLI Slicer Gate:
  - Auto-locates Bambu Studio CLI (`BAMBU_STUDIO_CLI` or standard OS install paths).
  - Slices every plate headlessly into `.gcode.3mf`.
  - Asserts exit code `0`, zero floating/empty/out-of-bounds/collision warnings,
    zero support extrusions (unless `--allow-supports`), and override survival
    (`wall_loops`, `filament_flow_ratio`, per-object `brim_ears` / `outer_only` / `no_brim`,
    PLA Aux fan `0%` (`M106 P2 S0` after `; CHANGE_LAYER`), and Engineering Plate `55 C`).

Gate 2 — X1C Extrusion Calibration & Front-Purge Interference Gate:
  - Extracts actual Layer-1 / start-G-code bed-surface `; FEATURE: Custom` extrusions
    (`0 <= X,Y <= 256`, `0.05 <= Z <= 0.45`, excluding rear chute wipes).
  - Asserts zero intersection with the X1C front-left cutter keepout (`X: 0..18, Y: 0..28`)
    and `>= 2.0 mm` 2D clearance between every Custom calibration/purge segment and every
    Layer-1 part, brim, and mouse-ear extrusion.
  - Recognizes `X1C_FRONT_CALIBRATION_BYPASSED` oversized-part marker, asserts `0` bed-surface
    Custom segments, and emits a prominent `NOTICE` reminding the user to uncheck
    **Flow Dynamics Calibration** when sending the plate to the X1C.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any


_FLOAT_RE = re.compile(r"([XYZEIJF])([-+]?\d*\.?\d+(?:[eE][-+]?\d+)?)")
_M106_P2_RE = re.compile(r"^M106\s+P2\s+S(\d+(?:\.\d+)?)", re.IGNORECASE)
_M140_M190_RE = re.compile(r"^(M140|M190)\s+S(\d+(?:\.\d+)?)", re.IGNORECASE)

CALIBRATION_BYPASS_MARKER = "X1C_FRONT_CALIBRATION_BYPASSED"
X1C_CUTTER_KEEPOUT = (0.0, 18.0, 0.0, 28.0)  # (xmin, xmax, ymin, ymax)
X1C_FRONT_SAFE_Y_MIN = 15.0
X1C_CALIBRATION_MIN_CLR_MM = 2.0

_BAD_WARNING_TOKENS = (
    "floating",
    "empty layer",
    "out of bounds",
    "outside",
    "collision",
    "collide",
    "conflict",
    "non-manifold",
    "nonmanifold",
    "faulty",
    "error",
)


def _portable_path(raw_path: str | Path, base_dir: Path | None = None) -> str:
    candidate = Path(raw_path)
    if not candidate.is_absolute():
        return candidate.as_posix()
    if base_dir is not None:
        try:
            return candidate.resolve().relative_to(base_dir.resolve()).as_posix()
        except ValueError:
            pass
    try:
        return candidate.resolve().relative_to(Path.cwd().resolve()).as_posix()
    except ValueError:
        return candidate.name


def find_bambu_studio_cli() -> Path:
    """Locate the local Bambu Studio CLI executable or raise FileNotFoundError."""
    env_override = os.environ.get("BAMBU_STUDIO_CLI", "").strip()
    if env_override:
        cand = Path(env_override)
        if cand.is_file():
            return cand.resolve()
        raise FileNotFoundError(
            f"BAMBU_STUDIO_CLI is set to {env_override!r}, but that file does not exist."
        )

    candidates: list[Path] = []
    if sys.platform == "win32":
        for env_var, sub in (
            ("ProgramFiles", Path("Bambu Studio") / "bambu-studio.exe"),
            ("ProgramFiles", Path("BambuStudio") / "bambu-studio.exe"),
            ("ProgramFiles(x86)", Path("Bambu Studio") / "bambu-studio.exe"),
            ("LOCALAPPDATA", Path("Programs") / "Bambu Studio" / "bambu-studio.exe"),
        ):
            root = os.environ.get(env_var)
            if root:
                candidates.append(Path(root) / sub)
        for cmd in ("bambu-studio.exe", "bambu-studio"):
            found = shutil.which(cmd)
            if found:
                candidates.append(Path(found))
    elif sys.platform == "darwin":
        candidates.extend([
            Path("/Applications/BambuStudio.app/Contents/MacOS/BambuStudio"),
            Path("/Applications/Bambu Studio.app/Contents/MacOS/BambuStudio"),
        ])
        found = shutil.which("bambu-studio")
        if found:
            candidates.append(Path(found))
    else:
        for cmd in ("bambu-studio", "bambu-studio-cli", "BambuStudio"):
            found = shutil.which(cmd)
            if found:
                candidates.append(Path(found))
        candidates.extend([
            Path("/usr/bin/bambu-studio"),
            Path("/usr/local/bin/bambu-studio"),
        ])

    for cand in candidates:
        if cand.is_file():
            return cand.resolve()

    checked = ", ".join(str(p) for p in candidates) if candidates else "<none>"
    raise FileNotFoundError(
        "Unable to locate Bambu Studio CLI binary. "
        "Install Bambu Studio or set BAMBU_STUDIO_CLI to the executable path. "
        f"Checked: {checked}"
    )


def _parse_int(val: Any, default: int | None = None) -> int | None:
    if val is None or val == "":
        return default
    try:
        return int(round(float(str(val).strip())))
    except ValueError:
        return default


def _parse_float_list(raw: Any) -> list[float]:
    if raw is None:
        return []
    items = raw if isinstance(raw, list) else [s.strip() for s in str(raw).split(",") if s.strip()]
    out: list[float] = []
    for item in items:
        try:
            out.append(float(item))
        except ValueError:
            pass
    return out


def _as_bool(val: Any) -> bool:
    return str(val).strip().lower() in ("1", "true", "yes", "on")


def inspect_input_3mf(path_3mf: Path) -> dict[str, Any]:
    """Extract project settings and per-object/per-plate metadata from an input `.3mf`."""
    project_cfg: dict[str, Any] = {}
    objects: dict[str, dict[str, Any]] = {}
    plates: dict[int, list[dict[str, str]]] = {}

    with zipfile.ZipFile(path_3mf, "r") as zf:
        names = set(zf.namelist())
        if "Metadata/project_settings.config" in names:
            project_cfg = json.loads(
                zf.read("Metadata/project_settings.config").decode("utf-8", errors="replace")
            )
        if "Metadata/model_settings.config" in names:
            root = ET.fromstring(zf.read("Metadata/model_settings.config"))
            for obj_el in root.findall("object"):
                oid = obj_el.attrib.get("id", "")
                meta = {
                    md.attrib.get("key", ""): md.attrib.get("value", "")
                    for md in obj_el.findall("metadata")
                }
                objects[oid] = {
                    "object_id": oid,
                    "name": meta.get("name", f"object_{oid}"),
                    "brim_type": meta.get("brim_type", "").strip().lower() or None,
                    "brim_width": meta.get("brim_width"),
                    "wall_loops": _parse_int(meta.get("wall_loops")),
                    "extruder": _parse_int(meta.get("extruder")),
                }
            for plate_el in root.findall("plate"):
                pmeta = {
                    md.attrib.get("key", ""): md.attrib.get("value", "")
                    for md in plate_el.findall("metadata")
                }
                pidx = _parse_int(pmeta.get("plater_id"), 1) or 1
                insts: list[dict[str, str]] = []
                for inst in plate_el.findall("model_instance"):
                    imeta = {
                        md.attrib.get("key", ""): md.attrib.get("value", "")
                        for md in inst.findall("metadata")
                    }
                    insts.append({
                        "object_id": imeta.get("object_id", ""),
                        "instance_id": imeta.get("instance_id", "0"),
                        "identify_id": imeta.get("identify_id", ""),
                    })
                plates[pidx] = insts

    global_brim = str(project_cfg.get("brim_type", "no_brim")).strip().lower() or "no_brim"
    global_brim_w = float(project_cfg.get("brim_width", 0) or 0)
    ftypes_raw = project_cfg.get("filament_type", [])
    ftypes = [str(f).strip().upper() for f in ftypes_raw] if isinstance(ftypes_raw, list) else []
    start_gc = str(project_cfg.get("machine_start_gcode", ""))

    return {
        "wall_loops": _parse_int(project_cfg.get("wall_loops")),
        "wall_generator": str(project_cfg.get("wall_generator", "")).strip(),
        "curr_bed_type": str(project_cfg.get("curr_bed_type", "")).strip(),
        "auxiliary_fan": str(project_cfg.get("auxiliary_fan", "")).strip(),
        "additional_cooling_fan_speed": _parse_float_list(project_cfg.get("additional_cooling_fan_speed")),
        "eng_plate_temp": _parse_float_list(project_cfg.get("eng_plate_temp")),
        "eng_plate_temp_initial_layer": _parse_float_list(project_cfg.get("eng_plate_temp_initial_layer")),
        "filament_types": ftypes,
        "filament_flow_ratio": _parse_float_list(project_cfg.get("filament_flow_ratio")),
        "brim_type": global_brim,
        "brim_width": global_brim_w,
        "enable_support": _as_bool(project_cfg.get("enable_support", "0")),
        "sparse_infill_density": str(project_cfg.get("sparse_infill_density", "")).strip(),
        "calibration_bypassed": CALIBRATION_BYPASS_MARKER in start_gc,
        "objects": objects,
        "plates": plates,
    }


def _parse_gcode_config_and_stats(gcode_text: str) -> dict[str, Any]:
    """Parse config block, fan/bed commands, feature counts, Layer 1 points, and Custom bed segments."""
    config_kv: dict[str, str] = {}
    in_cfg = False
    relative_e = True
    cur_x = cur_y = cur_z = cur_e = 0.0
    layer_count = 0
    in_layer = False
    feature = ""
    current_obj_id = ""
    support_extrusion_lines = 0
    total_extrusion_lines = 0
    layer1_brim_pts: list[tuple[float, float]] = []
    layer1_all_pts: list[tuple[float, float]] = []
    layer1_all_segs: list[tuple[float, float, float, float]] = []
    layer1_wall_pts_by_obj: dict[str, list[tuple[float, float]]] = {}
    layer1_brim_count_by_obj: dict[str, int] = {}
    feature_counts: dict[str, int] = {}
    custom_bed_segs: list[tuple[float, float, float, float]] = []
    m106_p2_in_layers: list[float] = []
    bed_temps_set: list[float] = []
    cal_bypassed_marker = CALIBRATION_BYPASS_MARKER in gcode_text

    for raw in gcode_text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line == "; CONFIG_BLOCK_START":
            in_cfg = True
            continue
        if line == "; CONFIG_BLOCK_END":
            in_cfg = False
            continue
        if in_cfg:
            if line.startswith(";") and "=" in line:
                key, _, val = line[1:].strip().partition("=")
                config_kv[key.strip()] = val.strip()
            continue

        if line.startswith("; CHANGE_LAYER") or line.startswith("; LAYER_CHANGE"):
            layer_count += 1
            in_layer = True
            continue
        if line.startswith("; Z_HEIGHT:") or line.startswith("; Z:"):
            try:
                cur_z = float(line.split(":", 1)[1].strip())
            except ValueError:
                pass
            continue
        if line.startswith("; FEATURE:") or line.startswith("; TYPE:") or line.startswith(";TYPE:"):
            feature = line.split(":", 1)[1].strip()
            continue
        if line.startswith("; OBJECT_ID:"):
            current_obj_id = line.split(":", 1)[1].strip()
            continue
        if line.startswith(";"):
            continue

        # Strip inline comment for command parsing
        if ";" in line:
            line = line.split(";", 1)[0].strip()
            if not line:
                continue

        # Fan & bed temperature telemetry
        m_p2 = _M106_P2_RE.match(line)
        if m_p2 and in_layer:
            m106_p2_in_layers.append(float(m_p2.group(1)))
            continue
        m_bed = _M140_M190_RE.match(line)
        if m_bed:
            tv = float(m_bed.group(2))
            if tv > 0.0:
                bed_temps_set.append(tv)
            continue

        if line.startswith("M82"):
            relative_e = False
            continue
        if line.startswith("M83"):
            relative_e = True
            continue
        if line.startswith("G92"):
            for axis, val in _FLOAT_RE.findall(line[3:]):
                if axis == "E":
                    cur_e = float(val)
            continue

        if not (line.startswith("G0 ") or line.startswith("G1 ") or line.startswith("G2 ") or line.startswith("G3 ")):
            continue

        cmd = line[:2]
        params = {axis: float(val) for axis, val in _FLOAT_RE.findall(line[2:])}
        new_x = params.get("X", cur_x)
        new_y = params.get("Y", cur_y)
        new_z = params.get("Z", cur_z)
        if "E" in params:
            e_val = params["E"]
            e_delta = e_val if relative_e else (e_val - cur_e)
            cur_e = cur_e + e_val if relative_e else e_val
        else:
            e_delta = 0.0

        feat_low = feature.lower()
        moved_xy = abs(new_x - cur_x) > 1e-4 or abs(new_y - cur_y) > 1e-4

        # Capture bed-surface `; FEATURE: Custom` extrusions (calibration & front purge lines)
        if feat_low == "custom" and e_delta > 1e-6 and moved_xy:
            if (
                0.0 <= cur_x <= 256.0
                and 0.0 <= new_x <= 256.0
                and 0.0 <= cur_y <= 256.0
                and 0.0 <= new_y <= 256.0
                and 0.05 <= new_z <= 0.45
            ):
                custom_bed_segs.append((cur_x, cur_y, new_x, new_y))

        is_arc = cmd in ("G2", "G3") and ("I" in params or "J" in params)
        is_extruding = in_layer and e_delta > 1e-6 and bool(feat_low) and feat_low != "custom"
        if is_extruding and (moved_xy or is_arc):
            total_extrusion_lines += 1
            feature_counts[feature] = feature_counts.get(feature, 0) + 1
            if "support" in feat_low:
                support_extrusion_lines += 1

            if layer_count == 1:
                if cmd in ("G2", "G3") and ("I" in params or "J" in params):
                    cx = cur_x + params.get("I", 0.0)
                    cy = cur_y + params.get("J", 0.0)
                    r = math.hypot(cur_x - cx, cur_y - cy)
                    a0 = math.atan2(cur_y - cy, cur_x - cx)
                    a1 = math.atan2(new_y - cy, new_x - cx)
                    if cmd == "G2":
                        if a1 >= a0:
                            a1 -= 2.0 * math.pi
                    else:
                        if a1 <= a0:
                            a1 += 2.0 * math.pi
                    steps = 8
                    sample_pts = [
                        (
                            cx + r * math.cos(a0 + (a1 - a0) * k / steps),
                            cy + r * math.sin(a0 + (a1 - a0) * k / steps),
                        )
                        for k in range(steps + 1)
                    ]
                    segs_l1 = [
                        (sample_pts[k][0], sample_pts[k][1], sample_pts[k + 1][0], sample_pts[k + 1][1])
                        for k in range(steps)
                    ]
                else:
                    sample_pts = [(cur_x, cur_y), (new_x, new_y)]
                    segs_l1 = [(cur_x, cur_y, new_x, new_y)] if moved_xy else []

                layer1_all_pts.extend(sample_pts)
                layer1_all_segs.extend(segs_l1)

                if feat_low == "brim":
                    layer1_brim_pts.extend(sample_pts)
                    if current_obj_id:
                        layer1_brim_count_by_obj[current_obj_id] = (
                            layer1_brim_count_by_obj.get(current_obj_id, 0) + 1
                        )
                elif feat_low in ("outer wall", "inner wall") and current_obj_id:
                    layer1_wall_pts_by_obj.setdefault(current_obj_id, []).extend(sample_pts)

        cur_x, cur_y, cur_z = new_x, new_y, new_z

    return {
        "layer_count": layer_count,
        "config": config_kv,
        "total_extrusion_lines": total_extrusion_lines,
        "support_extrusion_lines": support_extrusion_lines,
        "feature_counts": feature_counts,
        "layer1_brim_pts": layer1_brim_pts,
        "layer1_all_pts": layer1_all_pts,
        "layer1_all_segs": layer1_all_segs,
        "layer1_wall_pts_by_obj": layer1_wall_pts_by_obj,
        "layer1_brim_count_by_obj": layer1_brim_count_by_obj,
        "custom_bed_segs": custom_bed_segs,
        "m106_p2_in_layers": m106_p2_in_layers,
        "bed_temps_set": bed_temps_set,
        "cal_bypassed_marker": cal_bypassed_marker,
    }


def _min_point_distance(
    pts_a: list[tuple[float, float]],
    pts_b: list[tuple[float, float]],
) -> float:
    if not pts_a or not pts_b:
        return float("inf")
    try:
        import numpy as np

        a = np.asarray(pts_a, dtype=np.float64)
        b = np.asarray(pts_b, dtype=np.float64)
        pad = 5.0
        bmin = b.min(axis=0) - pad
        bmax = b.max(axis=0) + pad
        a_mask = (a[:, 0] >= bmin[0]) & (a[:, 0] <= bmax[0]) & (a[:, 1] >= bmin[1]) & (a[:, 1] <= bmax[1])
        a = a[a_mask]
        if len(a) == 0:
            return float("inf")
        if len(a) > 2500:
            a = a[:: max(1, len(a) // 2500)]
        if len(b) > 2500:
            b = b[:: max(1, len(b) // 2500)]
        amin = a.min(axis=0) - pad
        amax = a.max(axis=0) + pad
        mask = (b[:, 0] >= amin[0]) & (b[:, 0] <= amax[0]) & (b[:, 1] >= amin[1]) & (b[:, 1] <= amax[1])
        b_near = b[mask]
        if len(b_near) == 0:
            return float("inf")
        best_sq = float("inf")
        for i in range(0, len(a), 256):
            diff = a[i : i + 256, None, :] - b_near[None, :, :]
            d2 = float(np.min(np.sum(diff * diff, axis=2)))
            if d2 < best_sq:
                best_sq = d2
        return math.sqrt(best_sq)
    except Exception:
        best_sq = float("inf")
        for ax, ay in pts_a[:: max(1, len(pts_a) // 800)]:
            for bx, by in pts_b[:: max(1, len(pts_b) // 800)]:
                d2 = (ax - bx) ** 2 + (ay - by) ** 2
                if d2 < best_sq:
                    best_sq = d2
        return math.sqrt(best_sq)


def _sample_segs_to_pts(segs: list[tuple[float, float, float, float]], step_mm: float = 1.0) -> list[tuple[float, float]]:
    pts: list[tuple[float, float]] = []
    for x0, y0, x1, y1 in segs:
        ln = math.hypot(x1 - x0, y1 - y0)
        n = max(2, min(64, int(math.ceil(ln / step_mm)) + 1))
        for k in range(n):
            u = k / (n - 1)
            pts.append((x0 + (x1 - x0) * u, y0 + (y1 - y0) * u))
    return pts


def _parse_slice_info(xml_bytes: bytes) -> list[dict[str, Any]]:
    root = ET.fromstring(xml_bytes)
    plates: list[dict[str, Any]] = []
    for plate_el in root.findall("plate"):
        meta = {
            md.attrib.get("key", ""): md.attrib.get("value", "")
            for md in plate_el.findall("metadata")
        }
        objects = [
            {
                "identify_id": el.attrib.get("identify_id", ""),
                "name": el.attrib.get("name", ""),
                "skipped": _as_bool(el.attrib.get("skipped", "false")),
            }
            for el in plate_el.findall("object")
        ]
        filaments = [
            {
                "id": el.attrib.get("id", ""),
                "type": el.attrib.get("type", ""),
                "used_m": float(el.attrib.get("used_m", "0") or 0),
                "used_g": float(el.attrib.get("used_g", "0") or 0),
                "used_for_object": _as_bool(el.attrib.get("used_for_object", "false")),
                "used_for_support": _as_bool(el.attrib.get("used_for_support", "false")),
            }
            for el in plate_el.findall("filament")
        ]
        plates.append({
            "index": _parse_int(meta.get("index"), 1) or 1,
            "prediction_sec": float(meta.get("prediction", "0") or 0),
            "weight_g": float(meta.get("weight", "0") or 0),
            "outside": _as_bool(meta.get("outside", "false")),
            "support_used": _as_bool(meta.get("support_used", "false")),
            "support_material_on_wipe_tower": _as_bool(meta.get("support_material_on_wipe_tower", "false")),
            "support_weight_g": float(meta.get("support_weight", "0") or 0),
            "objects": objects,
            "filaments": filaments,
        })
    return plates


def verify_single_3mf(
    input_3mf: Path,
    cli_exe: Path | None = None,
    allow_supports: bool = False,
    expected_wall_loops: int | None = None,
    expected_flow_ratio: float | None = None,
    require_pla_eng_plate: bool = False,
    out_gcode_3mf: Path | None = None,
    timeout_sec: int = 600,
    report_base_dir: Path | None = None,
) -> tuple[dict[str, Any], dict[str, Any], Path | None]:
    """Slice and verify a single `.3mf` for Gate 1 (slicer) and Gate 2 (X1C calibration/keepout).

    Returns `(gate1_file_result, gate2_file_result, saved_gcode_3mf_or_None)`.
    """
    src = Path(input_3mf).resolve()
    if not src.is_file():
        raise FileNotFoundError(f".3mf file not found: {src}")
    if cli_exe is None:
        cli_exe = find_bambu_studio_cli()

    input_meta = inspect_input_3mf(src)
    exp_walls = expected_wall_loops if expected_wall_loops is not None else input_meta["wall_loops"]
    exp_flow_list = input_meta["filament_flow_ratio"]

    g1_failures: list[str] = []
    g2_failures: list[str] = []
    g2_notices: list[str] = []
    warnings: list[str] = []
    g1_plates: list[dict[str, Any]] = []
    g2_plates: list[dict[str, Any]] = []
    saved_path: Path | None = None

    with tempfile.TemporaryDirectory(prefix="slice_verify_") as td:
        work_dir = Path(td)
        export_name = f"{src.stem}.gcode.3mf"
        cmd = [
            str(cli_exe),
            "--slice",
            "0",
            "--outputdir",
            str(work_dir),
            "--export-3mf",
            export_name,
            str(src),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_sec, check=False)
        result_json_path = work_dir / "result.json"
        gcode_3mf_path = work_dir / export_name

        if proc.returncode != 0:
            g1_failures.append(f"Bambu Studio CLI exited with code {proc.returncode}")

        for stream_name, stream_txt in (("stdout", (proc.stdout or "")[-2000:]), ("stderr", (proc.stderr or "")[-2000:])):
            for line in stream_txt.splitlines():
                if any(tok in line.lower() for tok in _BAD_WARNING_TOKENS):
                    warnings.append(f"[{stream_name}] {line.strip()}")

        result_data: dict[str, Any] = {}
        if result_json_path.is_file():
            result_data = json.loads(result_json_path.read_text(encoding="utf-8", errors="replace"))
            rc = result_data.get("return_code", -1)
            err_s = str(result_data.get("error_string", ""))
            if rc != 0:
                g1_failures.append(f"result.json return_code={rc} (error_string={err_s!r})")
            if err_s and err_s.lower() not in ("success.", "success"):
                g1_failures.append(f"result.json error_string={err_s!r}")
        else:
            g1_failures.append("Missing result.json from Bambu Studio CLI")

        if not gcode_3mf_path.is_file():
            msg = f"Missing sliced output archive: {gcode_3mf_path.name}"
            g1_failures.append(msg)
            g2_failures.append(msg)
            rel_f = _portable_path(src, report_base_dir)
            return (
                {"file": rel_f, "passed": False, "failures": g1_failures, "warnings": warnings, "plates": []},
                {"file": rel_f, "passed": False, "failures": g2_failures, "notices": [], "plates": []},
                None,
            )

        if out_gcode_3mf is not None:
            dest = Path(out_gcode_3mf).resolve()
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(gcode_3mf_path, dest)
            saved_path = dest

        result_plates_by_id = {
            int(p.get("id", idx + 1)): p
            for idx, p in enumerate(result_data.get("sliced_plates", []) or [])
        }
        if not result_plates_by_id:
            g1_failures.append("result.json reported zero sliced_plates")

        with zipfile.ZipFile(gcode_3mf_path, "r") as zf:
            znames = set(zf.namelist())
            si_plates = _parse_slice_info(zf.read("Metadata/slice_info.config")) if "Metadata/slice_info.config" in znames else []
            if not si_plates:
                g1_failures.append("Missing Metadata/slice_info.config in sliced .gcode.3mf")

            id_to_obj_global: dict[str, dict[str, Any]] = {}
            for _, inst_list in input_meta["plates"].items():
                for inst in inst_list:
                    oid = inst["object_id"]
                    if inst["identify_id"] and oid in input_meta["objects"]:
                        id_to_obj_global[inst["identify_id"]] = input_meta["objects"][oid]
            obj_by_name = {o["name"]: o for o in input_meta["objects"].values() if o.get("name")}

            for sp in si_plates:
                pidx = sp["index"]
                p_fails: list[str] = []
                p_g2_fails: list[str] = []
                p_g2_notices: list[str] = []
                p_warnings: list[str] = []
                rp = result_plates_by_id.get(pidx, {})

                wm = str(rp.get("warning_message", "") or "").strip()
                if wm:
                    p_warnings.append(wm)
                    warnings.append(f"plate_{pidx}: {wm}")
                    p_fails.append(f"Slicer warning: {wm}")
                if sp["outside"]:
                    p_fails.append("Plate contains out-of-bounds object(s) (outside=true)")

                ftt = rp.get("feature_type_times", {}) or {}
                sup_time = float(ftt.get("Support", 0.0) or 0.0) + float(ftt.get("Support interface", 0.0) or 0.0)

                gc_name = f"Metadata/plate_{pidx}.gcode"
                if gc_name not in znames:
                    p_fails.append(f"Missing {gc_name} inside sliced .gcode.3mf")
                    continue
                gc_stats = _parse_gcode_config_and_stats(zf.read(gc_name).decode("utf-8", errors="replace"))

                if gc_stats["layer_count"] < 1:
                    p_fails.append("Plate produced 0 sliced layers")
                if gc_stats["total_extrusion_lines"] < 1:
                    p_fails.append("Plate produced 0 extrusion moves")

                # Support assertion
                sup_lines = int(gc_stats["support_extrusion_lines"])
                sup_weight = float(sp["support_weight_g"])
                sup_used = bool(sp["support_used"])
                sup_fil = any(f["used_for_support"] for f in sp["filaments"])
                if (sup_lines > 0 or sup_weight > 0.0 or sup_used or sup_fil or sup_time > 0.0) and not allow_supports:
                    p_fails.append(
                        f"Unexpected support detected (support_used={sup_used}, support_weight_g={sup_weight}, "
                        f"support_extrusion_lines={sup_lines}, support_time_s={sup_time:.2f})"
                    )

                # Override survival: wall_loops, flow_ratio, Aux fan 0%, bed temp 55 C on PLA Engineering Plate
                gc_cfg = gc_stats["config"]
                sliced_walls = _parse_int(gc_cfg.get("wall_loops")) or _parse_int(result_data.get("wall_loops"))
                walls_ok = True
                if exp_walls is not None and exp_walls > 0 and sliced_walls != exp_walls:
                    walls_ok = False
                    p_fails.append(f"wall_loops override did not survive: expected {exp_walls}, got {sliced_walls}")

                sliced_flows = _parse_float_list(gc_cfg.get("filament_flow_ratio"))
                ftypes = input_meta["filament_types"]
                flow_ok = True
                if expected_flow_ratio is not None:
                    for idx, val in enumerate(sliced_flows):
                        if idx < len(ftypes) and ftypes[idx] == "TPU":
                            continue
                        if abs(val - expected_flow_ratio) > 0.005:
                            flow_ok = False
                            p_fails.append(f"filament_flow_ratio[{idx}] expected {expected_flow_ratio:.2f}, got {val:.3f}")
                elif exp_flow_list and sliced_flows:
                    for idx in range(min(len(exp_flow_list), len(sliced_flows))):
                        if idx < len(ftypes) and ftypes[idx] == "TPU":
                            continue
                        if abs(sliced_flows[idx] - exp_flow_list[idx]) > 0.005:
                            flow_ok = False
                            p_fails.append(
                                f"filament_flow_ratio[{idx}] override did not survive: "
                                f"expected {exp_flow_list[idx]:.2f}, got {sliced_flows[idx]:.3f}"
                            )

                # Aux fan 0% check on active PLA Engineering Plate (or when input requested auxiliary_fan=0)
                has_pla = any(f["type"].upper().startswith("PLA") for f in sp["filaments"])
                aux_check_active = has_pla and (
                    require_pla_eng_plate
                    or input_meta["auxiliary_fan"] == "0"
                    or (
                        input_meta["additional_cooling_fan_speed"]
                        and all(v == 0.0 for v in input_meta["additional_cooling_fan_speed"])
                    )
                )
                nonzero_p2 = [v for v in gc_stats["m106_p2_in_layers"] if v > 0.0]
                aux_fan_ok = True
                if aux_check_active:
                    if gc_cfg.get("auxiliary_fan", "0") != "0":
                        aux_fan_ok = False
                        p_fails.append(f"auxiliary_fan override did not survive: got {gc_cfg.get('auxiliary_fan')!r}")
                    if nonzero_p2:
                        aux_fan_ok = False
                        p_fails.append(f"Non-zero Aux fan M106 P2 commands during printing layers: {sorted(set(nonzero_p2))}")

                # Bed type check on Engineering Plate; enforce 55 C ONLY on plates actually using PLA
                # (so dedicated 95A TPU plates at 35 C pass cleanly inside mixed PLA+TPU 3MFs).
                bed_type_check_active = require_pla_eng_plate or (
                    has_pla and input_meta["curr_bed_type"] == "Engineering Plate"
                )
                bed_temp_check_active = has_pla and bed_type_check_active
                bed_temp_ok = True
                if bed_type_check_active:
                    sliced_bed_type = gc_cfg.get("curr_bed_type", "")
                    if sliced_bed_type != "Engineering Plate":
                        bed_temp_ok = False
                        p_fails.append(f"curr_bed_type expected 'Engineering Plate', got {sliced_bed_type!r}")
                if bed_temp_check_active:
                    eng_temps = _parse_float_list(gc_cfg.get("eng_plate_temp"))
                    if not eng_temps or abs(eng_temps[0] - 55.0) > 1.0:
                        bed_temp_ok = False
                        p_fails.append(f"eng_plate_temp expected 55 C, got {eng_temps}")
                    if not any(abs(t - 55.0) <= 1.0 for t in gc_stats["bed_temps_set"]):
                        bed_temp_ok = False
                        p_fails.append(f"Expected M140/M190 S55 in G-code, saw {gc_stats['bed_temps_set']}")

                # Per-object brim presence/absence (supports `no_brim`, `outer_only`, `brim_ears`, etc.)
                brim_checks: list[dict[str, Any]] = []
                l1_brim_pts = gc_stats["layer1_brim_pts"]
                l1_walls_by_id = gc_stats["layer1_wall_pts_by_obj"]
                l1_brim_cnt = gc_stats["layer1_brim_count_by_obj"]
                global_brim = input_meta["brim_type"]

                for sobj in sp["objects"]:
                    if sobj["skipped"]:
                        continue
                    iid = sobj["identify_id"]
                    oname = sobj["name"]
                    meta = id_to_obj_global.get(iid) or obj_by_name.get(oname)
                    if meta is None:
                        continue
                    eff_brim = meta["brim_type"] or global_brim
                    expect_no_brim = eff_brim == "no_brim"
                    wall_pts = l1_walls_by_id.get(iid, [])
                    direct_brim_moves = l1_brim_cnt.get(iid, 0)
                    min_brim_dist = _min_point_distance(l1_brim_pts, wall_pts) if (l1_brim_pts and wall_pts) else float("inf")

                    b_ok = True
                    reason = ""
                    if expect_no_brim:
                        if direct_brim_moves > 0:
                            b_ok = False
                            reason = f"no_brim object has {direct_brim_moves} direct Brim moves"
                        elif math.isfinite(min_brim_dist) and min_brim_dist <= 0.35:
                            b_ok = False
                            reason = f"brim approaches no_brim object at {min_brim_dist:.3f} mm (<= 0.35 mm)"
                    else:
                        if direct_brim_moves > 0:
                            b_ok = True
                        elif wall_pts:
                            if not l1_brim_pts:
                                b_ok = False
                                reason = f"expected brim ({eff_brim}) but plate has zero Brim extrusions"
                            elif not (math.isfinite(min_brim_dist) and min_brim_dist <= 1.50):
                                b_ok = False
                                reason = f"expected brim ({eff_brim}) near object, nearest brim is {min_brim_dist:.3f} mm (> 1.50 mm)"
                    if not b_ok:
                        p_fails.append(f"Brim check failed for {oname} (id={iid}): {reason}")

                    brim_checks.append({
                        "identify_id": iid,
                        "name": oname,
                        "expected_brim_type": eff_brim,
                        "direct_brim_moves": direct_brim_moves,
                        "min_brim_dist_mm": round(min_brim_dist, 4) if math.isfinite(min_brim_dist) else None,
                        "passed": b_ok,
                        "note": reason or "OK",
                    })

                # ---------------------------------------------------------------
                # Gate 2: X1C Cutter Keepout & Front Calibration/Purge Check
                # ---------------------------------------------------------------
                l1_pts = gc_stats["layer1_all_pts"]
                custom_segs = gc_stats["custom_bed_segs"]
                bypassed = bool(input_meta["calibration_bypassed"] or gc_stats["cal_bypassed_marker"])
                min_l1_y = min((pt[1] for pt in l1_pts), default=float("inf"))

                cx0, cx1, cy0, cy1 = X1C_CUTTER_KEEPOUT
                cutter_hits = [pt for pt in l1_pts if cx0 <= pt[0] <= cx1 and cy0 <= pt[1] <= cy1]
                if cutter_hits:
                    p_g2_fails.append(
                        f"{len(cutter_hits)} Layer-1 extrusion point(s) inside X1C cutter keepout "
                        f"X:{cx0}..{cx1}, Y:{cy0}..{cy1} mm"
                    )

                cal_min_clr = float("inf")
                if custom_segs and l1_pts:
                    custom_pts = _sample_segs_to_pts(custom_segs, step_mm=1.0)
                    cal_min_clr = _min_point_distance(custom_pts, l1_pts)

                if bypassed:
                    if custom_segs:
                        p_g2_fails.append(
                            f"Calibration bypass marker set, but {len(custom_segs)} bed-surface "
                            "Custom extrusion segment(s) remain in G-code"
                        )
                    notice = (
                        f"NOTICE (plate_{pidx}): Oversized part auto-bypassed X1C front calibration & purge lines "
                        f"(min Layer-1 Y={min_l1_y:.2f} mm). UNCHECK 'Flow Dynamics Calibration' when sending to X1C."
                    )
                    p_g2_notices.append(notice)
                    g2_notices.append(notice)
                else:
                    if custom_segs and math.isfinite(cal_min_clr) and cal_min_clr < X1C_CALIBRATION_MIN_CLR_MM:
                        p_g2_fails.append(
                            f"Layer-1 extrusion comes within {cal_min_clr:.2f} mm of X1C Custom calibration/purge "
                            f"lines (< {X1C_CALIBRATION_MIN_CLR_MM:.1f} mm required)"
                        )
                    if math.isfinite(min_l1_y) and min_l1_y < X1C_FRONT_SAFE_Y_MIN and custom_segs:
                        p_g2_fails.append(
                            f"Layer-1 YMin={min_l1_y:.2f} mm intrudes into front calibration margin "
                            f"(Y < {X1C_FRONT_SAFE_Y_MIN:.1f} mm) with active Custom calibration lines"
                        )

                g1_failures.extend(f"plate_{pidx}: {msg}" for msg in p_fails)
                g2_failures.extend(f"plate_{pidx}: {msg}" for msg in p_g2_fails)

                g1_plates.append({
                    "plate_index": pidx,
                    "passed": not p_fails,
                    "layer_count": gc_stats["layer_count"],
                    "weight_g": round(float(sp["weight_g"]), 2),
                    "prediction_sec": round(float(sp["prediction_sec"]), 1),
                    "prediction_min": round(float(sp["prediction_sec"]) / 60.0, 1),
                    "filaments": sp["filaments"],
                    "outside": sp["outside"],
                    "support_used": sup_used,
                    "support_weight_g": round(sup_weight, 3),
                    "support_extrusion_lines": sup_lines,
                    "support_time_sec": round(sup_time, 2),
                    "warnings": p_warnings,
                    "overrides": {
                        "expected_wall_loops": exp_walls,
                        "sliced_wall_loops": sliced_walls,
                        "wall_loops_ok": walls_ok,
                        "wall_generator": gc_cfg.get("wall_generator", ""),
                        "expected_flow_ratio": expected_flow_ratio if expected_flow_ratio is not None else exp_flow_list,
                        "sliced_flow_ratio": sliced_flows,
                        "flow_ratio_ok": flow_ok,
                        "curr_bed_type": gc_cfg.get("curr_bed_type", ""),
                        "bed_temp_55c_ok": bed_temp_ok,
                        "aux_fan_off_ok": aux_fan_ok,
                        "nonzero_m106_p2_in_layers": sorted(set(nonzero_p2)),
                        "sparse_infill_density": gc_cfg.get("sparse_infill_density", ""),
                        "global_brim_type": gc_cfg.get("brim_type", ""),
                        "global_brim_width": gc_cfg.get("brim_width", ""),
                    },
                    "brim_checks": brim_checks,
                    "failures": p_fails,
                })
                g2_plates.append({
                    "plate_index": pidx,
                    "passed": not p_g2_fails,
                    "calibration_bypassed": bypassed,
                    "custom_bed_segments": len(custom_segs),
                    "min_layer1_y_mm": round(min_l1_y, 3) if math.isfinite(min_l1_y) else None,
                    "cutter_keepout_hits": len(cutter_hits),
                    "min_calibration_clearance_mm": round(cal_min_clr, 3) if math.isfinite(cal_min_clr) else None,
                    "notices": p_g2_notices,
                    "failures": p_g2_fails,
                })

    rel_f = _portable_path(src, report_base_dir)
    rel_g3 = _portable_path(saved_path, report_base_dir) if saved_path else None
    g1_res = {
        "file": rel_f,
        "gcode_3mf": rel_g3,
        "passed": not g1_failures and bool(g1_plates),
        "cli_exit_code": proc.returncode,
        "slicer_return_code": result_data.get("return_code"),
        "allow_supports": allow_supports,
        "plate_count": len(g1_plates),
        "total_weight_g": round(sum(p["weight_g"] for p in g1_plates), 2),
        "total_prediction_min": round(sum(p["prediction_min"] for p in g1_plates), 1),
        "warnings": warnings,
        "failures": g1_failures,
        "plates": g1_plates,
    }
    g2_res = {
        "file": rel_f,
        "passed": not g2_failures and bool(g2_plates),
        "calibration_bypassed": any(p["calibration_bypassed"] for p in g2_plates),
        "notices": g2_notices,
        "failures": g2_failures,
        "plates": g2_plates,
    }
    return g1_res, g2_res, saved_path


def verify_3mf_slicing(
    paths_3mf: list[Path | str],
    allow_supports: bool = False,
    expected_wall_loops: int | None = None,
    expected_flow_ratio: float | None = None,
    require_pla_eng_plate: bool = False,
    out_gcode_dir: Path | str | None = None,
    report_base_dir: Path | None = None,
) -> tuple[dict[str, Any], list[Path]]:
    """Verify one or more `.3mf` files for Gate 1 (slicer) and Gate 2 (X1C calibration/keepout).

    Attaches Gate 2 results inside `gate_report["calibration_gate"]` for clean single-call
    integration with `verify_enclosure.py`.
    """
    cli_exe = find_bambu_studio_cli()
    g1_files: list[dict[str, Any]] = []
    g2_files: list[dict[str, Any]] = []
    saved_paths: list[Path] = []
    g1_failures: list[str] = []
    g2_failures: list[str] = []
    all_notices: list[str] = []

    gcode_dir = Path(out_gcode_dir).resolve() if out_gcode_dir else None
    if gcode_dir is not None:
        gcode_dir.mkdir(parents=True, exist_ok=True)

    for raw in paths_3mf:
        p = Path(raw).resolve()
        dest = (gcode_dir / f"{p.stem}.gcode.3mf") if gcode_dir is not None else None
        g1_r, g2_r, saved = verify_single_3mf(
            p,
            cli_exe=cli_exe,
            allow_supports=allow_supports,
            expected_wall_loops=expected_wall_loops,
            expected_flow_ratio=expected_flow_ratio,
            require_pla_eng_plate=require_pla_eng_plate,
            out_gcode_3mf=dest,
            report_base_dir=report_base_dir,
        )
        g1_files.append(g1_r)
        g2_files.append(g2_r)
        if saved is not None:
            saved_paths.append(saved)
        if not g1_r["passed"]:
            g1_failures.extend(f"{g1_r['file']}: {f}" for f in g1_r["failures"])
        if not g2_r["passed"]:
            g2_failures.extend(f"{g2_r['file']}: {f}" for f in g2_r["failures"])
        all_notices.extend(g2_r.get("notices", []))

    calibration_gate = {
        "gate": "gate2_x1c_calibration",
        "passed": not g2_failures and bool(g2_files),
        "files_checked": len(g2_files),
        "notices": all_notices,
        "failures": g2_failures,
        "files": g2_files,
    }
    gate_report = {
        "gate": "gate1_bambu_slicer",
        "slicer_binary": cli_exe.name,
        "passed": not g1_failures and bool(g1_files),
        "files_checked": len(g1_files),
        "failures": g1_failures,
        "files": g1_files,
        "calibration_gate": calibration_gate,
    }
    return gate_report, saved_paths


def _recompute_overall_passed(merged: dict[str, Any]) -> bool:
    """Recompute top-level `passed` from core geometry failure lists and present gate blocks."""
    core_ok = True
    for k in (
        "manifold_failures",
        "port_failures",
        "clearance_failures",
        "post_integrity_failures",
        "step_parity_failures",
        "conical_feature_failures",
        "d1_bayonet_failures",
        "s2_collet_failures",
        "split_coupler_failures",
        "accessibility_failures",
        "blind_pocket_failures",
    ):
        if k in merged and merged[k]:
            core_ok = False
    if merged.get("collision_count", 0):
        core_ok = False
    if isinstance(merged.get("flatness"), dict):
        for fv in merged["flatness"].values():
            if isinstance(fv, dict) and fv.get("passed") is False:
                core_ok = False
    gates_ok = True
    for gk in ("slicer_gate", "calibration_gate", "slice_visual_gate", "fem_gate", "motion_gate"):
        blk = merged.get(gk)
        if isinstance(blk, dict) and blk.get("passed") is False:
            gates_ok = False
    return core_ok and gates_ok


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Gate 1 (Slicer) & Gate 2 (X1C Calibration/Keepout) verification for .3mf files."
    )
    parser.add_argument("--input", nargs="+", required=True, help="One or more input .3mf files.")
    parser.add_argument("--allow-supports", action="store_true", help="Allow support extrusions.")
    parser.add_argument("--expected-wall-loops", type=int, help="Override expected wall_loops count.")
    parser.add_argument("--expected-flow-ratio", type=float, help="Override expected filament_flow_ratio.")
    parser.add_argument(
        "--require-pla-eng-plate",
        action="store_true",
        help="Enforce PLA Engineering Plate 55 C and Aux fan 0% assertions.",
    )
    parser.add_argument("--out-gcode-dir", help="Optional directory to keep sliced .gcode.3mf archives.")
    parser.add_argument("--output", help="Optional JSON output report path.")
    parser.add_argument("--merge-report", help="Optional verification_report.json to merge results into.")
    args = parser.parse_args(argv)

    base_dir = Path(args.output).resolve().parent if args.output else (
        Path(args.merge_report).resolve().parent if args.merge_report else Path.cwd()
    )

    try:
        gate_report, _ = verify_3mf_slicing(
            args.input,
            allow_supports=args.allow_supports,
            expected_wall_loops=args.expected_wall_loops,
            expected_flow_ratio=args.expected_flow_ratio,
            require_pla_eng_plate=args.require_pla_eng_plate,
            out_gcode_dir=args.out_gcode_dir,
            report_base_dir=base_dir,
        )
    except Exception as exc:
        print(f"ERROR (Gate 1/2): {exc}", file=sys.stderr)
        return 1

    cal_gate = gate_report["calibration_gate"]
    both_passed = gate_report["passed"] and cal_gate["passed"]

    if args.output:
        out_p = Path(args.output)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(gate_report, indent=2), encoding="utf-8")

    if args.merge_report:
        mp = Path(args.merge_report)
        merged = json.loads(mp.read_text(encoding="utf-8")) if mp.is_file() else {"passed": True}
        merged["slicer_gate"] = gate_report
        merged["calibration_gate"] = cal_gate
        if cal_gate["notices"]:
            existing_notices = merged.setdefault("notices", [])
            for n in cal_gate["notices"]:
                if n not in existing_notices:
                    existing_notices.append(n)
        merged["passed"] = _recompute_overall_passed(merged)
        mp.parent.mkdir(parents=True, exist_ok=True)
        mp.write_text(json.dumps(merged, indent=2), encoding="utf-8")

    print(
        f"Gate 1 Slicer: {'PASSED' if gate_report['passed'] else 'FAILED'} "
        f"({len(gate_report['failures'])} failure(s)) | "
        f"Gate 2 X1C Calibration: {'PASSED' if cal_gate['passed'] else 'FAILED'} "
        f"({len(cal_gate['failures'])} failure(s))."
    )
    for notice in cal_gate["notices"]:
        print(f"  {notice}")
    for f in gate_report["files"]:
        for p in f["plates"]:
            print(
                f"  - {f['file']} plate_{p['plate_index']}: "
                f"{'PASS' if p['passed'] else 'FAIL'} | {p['layer_count']} layers | "
                f"{p['weight_g']} g | {p['prediction_min']} min | "
                f"supports={p['support_extrusion_lines']} | walls={p['overrides']['sliced_wall_loops']} | "
                f"aux_ok={p['overrides']['aux_fan_off_ok']} | bed55_ok={p['overrides']['bed_temp_55c_ok']}"
            )
    return 0 if both_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())

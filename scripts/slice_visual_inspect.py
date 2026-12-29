#!/usr/bin/env python3
"""Gate 4: Automated visual analysis and rendering of sliced `.gcode.3mf` toolpaths.

Parses sliced G-code layers (supporting both Bambu Studio 2.9 `; CHANGE_LAYER` /
`; Z_HEIGHT:` / `; FEATURE:` and PrusaSlicer/Orca `; LAYER_CHANGE` / `; Z:` / `; TYPE:`),
interpolates `G2`/`G3` arcs, captures bed-surface `; FEATURE: Custom` calibration/purge
lines, and renders high-contrast color-coded inspection PNGs into `renders/slices/`:
  1. `plate_<N>_layer01_bed_brims.png` — Layer 1 bed layout, `brim_ears`/brim rules,
     X1C cutter keepout (`X: 0..18, Y: 0..28`), front calibration strip, and actual
     parsed `; FEATURE: Custom` calibration/purge extrusions.
  2. `plate_<N>_critical_z_layers.png` — Auto-selected overhangs, bridges, large area
     deltas (ceilings, rabbet seams, collet jaw roots, keyhole peaks, gear profiles),
     plus optional explicit Z heights from `--spec`.
  3. `plate_<N>_perimeter_audit.png` — Mid-height zoomed perimeter audit + synthesized
     vertical X-Z cross-section slice showing solid wall continuity.

Also runs automated G-code/raster heuristics (disconnected floating islands, calibration
line overlap `< 2.0 mm`, excessive unsupported overhang chains, brim touching `no_brim`
parts, wall-loop regression, and unexpected supports).
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
import xml.etree.ElementTree as ET
import zipfile
from collections import deque
from pathlib import Path
from typing import Any

import numpy as np

try:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.collections import LineCollection
    from matplotlib.lines import Line2D
    from matplotlib.patches import Rectangle
except Exception as exc:  # pragma: no cover
    raise RuntimeError(f"matplotlib is required for slice_visual_inspect.py: {exc}") from exc


_FLOAT_RE = re.compile(r"([XYZEIJF])([-+]?\d*\.?\d+(?:[eE][-+]?\d+)?)")

CANVAS_BG = "#0f141a"
PANEL_BG = "#141b23"
TEXT_FG = "#e6edf3"
MUTED_FG = "#8b949e"

FEATURE_COLORS: dict[str, str] = {
    "outer wall": "#ff8c00",
    "inner wall": "#ffd43b",
    "overhang wall": "#00b4ff",
    "bridge": "#c77dff",
    "sparse infill": "#ff3b30",
    "internal solid infill": "#8e9aaf",
    "bottom surface": "#8e9aaf",
    "top surface": "#adb5bd",
    "gap infill": "#ffffff",
    "brim": "#2ecc71",
    "skirt": "#27ae60",
    "support": "#ff006e",
    "support interface": "#ff4d9e",
    "floating vertical shell": "#ff1744",
    "custom calibration": "#00f5d4",
    "other": "#6c757d",
}

LEGEND_ORDER = [
    ("outer wall", "Outer wall"),
    ("inner wall", "Inner wall"),
    ("overhang wall", "Overhang wall"),
    ("bridge", "Bridge"),
    ("sparse infill", "Sparse infill"),
    ("internal solid infill", "Solid infill / surfaces"),
    ("gap infill", "Gap infill"),
    ("brim", "Brim / Ears"),
    ("custom calibration", "Custom cal / purge"),
    ("support", "Support"),
    ("floating vertical shell", "Floating shell"),
]

X1C_CUTTER_KEEPOUT = (0.0, 18.0, 0.0, 28.0)
X1C_FRONT_CAL_ZONE = (18.0, 240.0, 1.0, 15.0)
X1C_CAL_MIN_CLR_MM = 2.0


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


def _normalize_feature(raw: str) -> str:
    low = raw.strip().lower()
    if not low or low == "custom":
        return "custom"
    if "support interface" in low or "support_interface" in low:
        return "support interface"
    if "support" in low:
        return "support"
    if "outer wall" in low or "external perimeter" in low:
        return "outer wall"
    if "inner wall" in low or "perimeter" in low:
        return "inner wall"
    if "overhang" in low:
        return "overhang wall"
    if "bridge" in low:
        return "bridge"
    if "sparse infill" in low or low == "internal infill":
        return "sparse infill"
    if "internal solid" in low or "solid infill" in low:
        return "internal solid infill"
    if "bottom surface" in low:
        return "bottom surface"
    if "top surface" in low:
        return "top surface"
    if "gap infill" in low or "gap fill" in low:
        return "gap infill"
    if "brim" in low:
        return "brim"
    if "skirt" in low:
        return "skirt"
    if "floating vertical shell" in low:
        return "floating vertical shell"
    return "other"


def _parse_int(val: Any, default: int | None = None) -> int | None:
    if val is None or val == "":
        return default
    try:
        return int(round(float(str(val).strip())))
    except ValueError:
        return default


def _parse_3mf_meta(zf: zipfile.ZipFile) -> dict[str, Any]:
    """Read project_settings, model_settings, and slice_info metadata from a `.gcode.3mf`."""
    names = set(zf.namelist())
    project_cfg: dict[str, Any] = {}
    if "Metadata/project_settings.config" in names:
        project_cfg = json.loads(
            zf.read("Metadata/project_settings.config").decode("utf-8", errors="replace")
        )

    objects: dict[str, dict[str, Any]] = {}
    inst_to_obj: dict[str, dict[str, Any]] = {}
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
            }
        for plate_el in root.findall("plate"):
            for inst in plate_el.findall("model_instance"):
                imeta = {
                    md.attrib.get("key", ""): md.attrib.get("value", "")
                    for md in inst.findall("metadata")
                }
                iid = imeta.get("identify_id", "")
                oid = imeta.get("object_id", "")
                if iid and oid in objects:
                    inst_to_obj[iid] = objects[oid]

    obj_by_name = {o["name"]: o for o in objects.values() if o.get("name")}
    plates_info: dict[int, dict[str, Any]] = {}
    if "Metadata/slice_info.config" in names:
        root = ET.fromstring(zf.read("Metadata/slice_info.config"))
        for p_el in root.findall("plate"):
            pmeta = {
                md.attrib.get("key", ""): md.attrib.get("value", "")
                for md in p_el.findall("metadata")
            }
            pidx = _parse_int(pmeta.get("index"), 1) or 1
            p_objs = [
                {
                    "identify_id": el.attrib.get("identify_id", ""),
                    "name": el.attrib.get("name", ""),
                    "skipped": el.attrib.get("skipped", "false").lower() == "true",
                }
                for el in p_el.findall("object")
            ]
            plates_info[pidx] = {
                "index": pidx,
                "weight_g": float(pmeta.get("weight", "0") or 0),
                "prediction_sec": float(pmeta.get("prediction", "0") or 0),
                "support_used": pmeta.get("support_used", "false").lower() == "true",
                "objects": p_objs,
            }

    return {
        "project_cfg": project_cfg,
        "global_brim": str(project_cfg.get("brim_type", "no_brim")).strip().lower() or "no_brim",
        "wall_loops": _parse_int(project_cfg.get("wall_loops")),
        "inst_to_obj": inst_to_obj,
        "obj_by_name": obj_by_name,
        "plates_info": plates_info,
    }


def _interpolate_arc(
    x0: float, y0: float, x1: float, y1: float, i_off: float, j_off: float, cw: bool
) -> list[tuple[float, float, float, float]]:
    cx = x0 + i_off
    cy = y0 + j_off
    r = math.hypot(x0 - cx, y0 - cy)
    if r < 1e-6:
        return [(x0, y0, x1, y1)]
    a0 = math.atan2(y0 - cy, x0 - cx)
    a1 = math.atan2(y1 - cy, x1 - cx)
    if cw:
        sweep = a1 - a0
        if sweep >= -1e-9:
            sweep -= 2.0 * math.pi
    else:
        sweep = a1 - a0
        if sweep <= 1e-9:
            sweep += 2.0 * math.pi
    arc_len = abs(sweep) * r
    steps = max(4, min(32, int(math.ceil(arc_len / 0.8))))
    segs: list[tuple[float, float, float, float]] = []
    px, py = x0, y0
    for k in range(1, steps + 1):
        ang = a0 + sweep * (k / steps)
        nx = cx + r * math.cos(ang)
        ny = cy + r * math.sin(ang)
        segs.append((px, py, nx, ny))
        px, py = nx, ny
    return segs


def parse_gcode_layers(gcode_text: str) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """Parse a sliced G-code file into structured per-layer segment arrays + config dict."""
    config_kv: dict[str, str] = {}
    in_cfg = False
    relative_e = True
    cur_x = cur_y = cur_z = cur_e = 0.0
    cur_layer_idx = -1
    cur_feature = "custom"
    cur_obj_id = ""
    layers: list[dict[str, Any]] = []
    custom_bed_segs: list[tuple[float, float, float, float]] = []

    def _new_layer(idx: int, z_val: float) -> dict[str, Any]:
        return {
            "index": idx,
            "z": z_val,
            "line_width": 0.42,
            "segs_by_feat": {},  # feat -> list[(x0,y0,x1,y1)]
            "feat_len": {},      # feat -> float
            "total_len": 0.0,
            "obj_wall_pts": {},  # obj_id -> list[(x,y)]
            "obj_brim_pts": [],  # list[(x,y)]
            "obj_brim_counts": {},  # obj_id -> int
        }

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
                k, _, v = line[1:].strip().partition("=")
                config_kv[k.strip()] = v.strip()
            continue

        if line.startswith("; CHANGE_LAYER") or line.startswith("; LAYER_CHANGE"):
            cur_layer_idx += 1
            layers.append(_new_layer(cur_layer_idx, cur_z))
            continue
        if line.startswith("; Z_HEIGHT:") or line.startswith("; Z:"):
            try:
                z_val = float(line.split(":", 1)[1].strip())
                cur_z = z_val
                if layers:
                    layers[-1]["z"] = z_val
            except ValueError:
                pass
            continue
        if line.startswith("; LINE_WIDTH:"):
            try:
                lw = float(line.split(":", 1)[1].strip())
                if layers:
                    layers[-1]["line_width"] = lw
            except ValueError:
                pass
            continue
        if line.startswith("; FEATURE:") or line.startswith("; TYPE:") or line.startswith(";TYPE:"):
            cur_feature = _normalize_feature(line.split(":", 1)[1])
            continue
        if line.startswith("; OBJECT_ID:"):
            cur_obj_id = line.split(":", 1)[1].strip()
            continue
        if line.startswith(";"):
            continue

        if ";" in line:
            line = line.split(";", 1)[0].strip()
            if not line:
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

        # Capture bed-surface `; FEATURE: Custom` calibration / front-purge lines (start G-code or Layer 1)
        if cur_feature == "custom" and e_delta > 1e-6 and (abs(new_x - cur_x) > 1e-4 or abs(new_y - cur_y) > 1e-4):
            if (
                0.0 <= cur_x <= 256.0
                and 0.0 <= new_x <= 256.0
                and 0.0 <= cur_y <= 256.0
                and 0.0 <= new_y <= 256.0
                and 0.05 <= new_z <= 0.45
            ):
                custom_bed_segs.append((cur_x, cur_y, new_x, new_y))

        if layers and e_delta > 1e-6 and cur_feature != "custom":
            if cmd in ("G2", "G3") and ("I" in params or "J" in params):
                segs = _interpolate_arc(
                    cur_x,
                    cur_y,
                    new_x,
                    new_y,
                    params.get("I", 0.0),
                    params.get("J", 0.0),
                    cw=(cmd == "G2"),
                )
            elif abs(new_x - cur_x) > 1e-5 or abs(new_y - cur_y) > 1e-5:
                segs = [(cur_x, cur_y, new_x, new_y)]
            else:
                segs = []

            if segs:
                lyr = layers[-1]
                bucket = lyr["segs_by_feat"].setdefault(cur_feature, [])
                bucket.extend(segs)
                seg_len = sum(math.hypot(x1 - x0, y1 - y0) for x0, y0, x1, y1 in segs)
                lyr["feat_len"][cur_feature] = lyr["feat_len"].get(cur_feature, 0.0) + seg_len
                lyr["total_len"] += seg_len

                if lyr["index"] == 0:
                    if cur_feature == "brim":
                        for x0, y0, x1, y1 in segs:
                            lyr["obj_brim_pts"].append((x1, y1))
                        if cur_obj_id:
                            lyr["obj_brim_counts"][cur_obj_id] = (
                                lyr["obj_brim_counts"].get(cur_obj_id, 0) + len(segs)
                            )
                    elif cur_feature in ("outer wall", "inner wall") and cur_obj_id:
                        wpts = lyr["obj_wall_pts"].setdefault(cur_obj_id, [])
                        for x0, y0, x1, y1 in segs:
                            wpts.append((x1, y1))

        cur_x, cur_y, cur_z = new_x, new_y, new_z

    # Convert segment lists to compact numpy arrays (N, 4)
    for lyr in layers:
        np_map: dict[str, np.ndarray] = {}
        for feat, segs in lyr["segs_by_feat"].items():
            np_map[feat] = np.asarray(segs, dtype=np.float32)
        lyr["segs_by_feat"] = np_map
    if layers and custom_bed_segs:
        layers[0]["custom_bed_segs"] = np.asarray(custom_bed_segs, dtype=np.float32)
    elif layers:
        layers[0]["custom_bed_segs"] = np.zeros((0, 4), dtype=np.float32)

    return layers, config_kv


def _all_layer_segs(lyr: dict[str, Any], exclude: tuple[str, ...] = ()) -> np.ndarray:
    chunks = [arr for feat, arr in lyr["segs_by_feat"].items() if feat not in exclude and len(arr) > 0]
    if not chunks:
        return np.zeros((0, 4), dtype=np.float32)
    return np.vstack(chunks)


def _layer_bounds(lyr: dict[str, Any], pad: float = 4.0) -> tuple[float, float, float, float]:
    segs = _all_layer_segs(lyr)
    if len(segs) == 0:
        return (0.0, 256.0, 0.0, 256.0)
    xs = np.concatenate([segs[:, 0], segs[:, 2]])
    ys = np.concatenate([segs[:, 1], segs[:, 3]])
    return (float(xs.min()) - pad, float(xs.max()) + pad, float(ys.min()) - pad, float(ys.max()) + pad)


def _draw_layer(ax, lyr: dict[str, Any], lw: float = 0.85, skip: tuple[str, ...] = ()) -> None:
    ax.set_facecolor(PANEL_BG)
    # Draw lower-priority features first, critical walls/supports on top
    draw_order = [
        "brim",
        "skirt",
        "bottom surface",
        "internal solid infill",
        "top surface",
        "sparse infill",
        "gap infill",
        "inner wall",
        "outer wall",
        "bridge",
        "overhang wall",
        "floating vertical shell",
        "support",
        "support interface",
        "other",
    ]
    for feat in draw_order:
        if feat in skip:
            continue
        arr = lyr["segs_by_feat"].get(feat)
        if arr is None or len(arr) == 0:
            continue
        color = FEATURE_COLORS.get(feat, FEATURE_COLORS["other"])
        segs_3d = np.stack([arr[:, :2], arr[:, 2:]], axis=1)
        alpha = 0.96 if feat in ("outer wall", "overhang wall", "bridge", "support", "brim", "floating vertical shell") else 0.82
        eff_lw = lw * (1.25 if feat in ("outer wall", "overhang wall", "bridge", "support", "floating vertical shell") else 0.95)
        ax.add_collection(LineCollection(segs_3d, colors=color, linewidths=eff_lw, alpha=alpha))
    ax.set_aspect("equal", adjustable="box")
    ax.tick_params(colors=MUTED_FG, labelsize=7)
    for sp in ax.spines.values():
        sp.set_color("#30363d")


def _build_legend_handles(present_feats: set[str]) -> list[Line2D]:
    handles: list[Line2D] = []
    for key, label in LEGEND_ORDER:
        if key in present_feats or (key == "internal solid infill" and (
            "bottom surface" in present_feats or "top surface" in present_feats
        )) or (key == "support" and "support interface" in present_feats):
            handles.append(Line2D([0], [0], color=FEATURE_COLORS[key], lw=2.4, label=label))
    return handles


def _check_floating_islands(
    layers: list[dict[str, Any]],
    cell_mm: float = 0.40,
    dilate_cells: int = 3,
    min_island_len_mm: float = 2.0,
) -> list[dict[str, Any]]:
    """Detect disconnected extruded islands on layer k with 0% support from layer k-1."""
    if len(layers) < 2:
        return []

    findings: list[dict[str, Any]] = []

    def _rasterize(segs: np.ndarray, xmin: float, ymin: float, nx: int, ny: int, eff_c: float) -> np.ndarray:
        grid = np.zeros((ny, nx), dtype=bool)
        if len(segs) == 0:
            return grid
        dx = segs[:, 2] - segs[:, 0]
        dy = segs[:, 3] - segs[:, 1]
        lens = np.hypot(dx, dy)
        # Adaptive continuous sampling along every segment without dotted gaps
        max_len = float(lens.max())
        step = max(eff_c * 0.75, 0.35)
        n_steps = max(2, min(512, int(math.ceil(max_len / step)) + 1))
        # Batch short segments tightly vs long segments to stay blazingly fast
        short_mask = lens <= (step * 8.0)
        for mask, ns in ((short_mask, 8), (~short_mask, n_steps)):
            sub = segs[mask]
            if len(sub) == 0:
                continue
            u = np.linspace(0.0, 1.0, ns, dtype=np.float32)[None, :]
            xs = sub[:, 0:1] + (sub[:, 2:3] - sub[:, 0:1]) * u
            ys = sub[:, 1:2] + (sub[:, 3:4] - sub[:, 1:2]) * u
            ix = np.clip(((xs - xmin) / eff_c).astype(np.int32), 0, nx - 1)
            iy = np.clip(((ys - ymin) / eff_c).astype(np.int32), 0, ny - 1)
            grid[iy, ix] = True
        return grid

    def _dilate(grid: np.ndarray, r: int) -> np.ndarray:
        out = grid.copy()
        for dy in range(-r, r + 1):
            for dx in range(-r, r + 1):
                if dx == 0 and dy == 0:
                    continue
                if dx * dx + dy * dy > (r + 0.5) ** 2:
                    continue
                y0_src = max(0, -dy)
                y1_src = grid.shape[0] - max(0, dy)
                x0_src = max(0, -dx)
                x1_src = grid.shape[1] - max(0, dx)
                y0_dst = max(0, dy)
                y1_dst = grid.shape[0] - max(0, -dy)
                x0_dst = max(0, dx)
                x1_dst = grid.shape[1] - max(0, -dx)
                out[y0_dst:y1_dst, x0_dst:x1_dst] |= grid[y0_src:y1_src, x0_src:x1_src]
        return out

    # Step through all layers >= 1; skip pure bridges (intended horizontal spans) when checking
    # against previous layer support, and check walls/infill clusters.
    for k in range(1, len(layers)):
        prev_segs = _all_layer_segs(layers[k - 1], exclude=("brim", "skirt", "custom"))
        cur_segs = _all_layer_segs(layers[k], exclude=("brim", "skirt", "custom", "bridge"))
        if len(cur_segs) == 0:
            continue
        all_pts = np.vstack([prev_segs, cur_segs]) if len(prev_segs) else cur_segs
        xmin = float(min(all_pts[:, 0].min(), all_pts[:, 2].min())) - 2.0
        xmax = float(max(all_pts[:, 0].max(), all_pts[:, 2].max())) + 2.0
        ymin = float(min(all_pts[:, 1].min(), all_pts[:, 3].min())) - 2.0
        ymax = float(max(all_pts[:, 1].max(), all_pts[:, 3].max())) + 2.0
        nx = max(1, int(math.ceil((xmax - xmin) / cell_mm)) + 1)
        ny = max(1, int(math.ceil((ymax - ymin) / cell_mm)) + 1)
        if nx * ny > 1_200_000:
            # Coarsen slightly for very large full-bed plates
            scale_cell = math.sqrt((xmax - xmin) * (ymax - ymin) / 800_000.0)
            nx = max(1, int(math.ceil((xmax - xmin) / scale_cell)) + 1)
            ny = max(1, int(math.ceil((ymax - ymin) / scale_cell)) + 1)
            eff_cell = scale_cell
            eff_dil = max(2, int(round(1.2 / eff_cell)))
        else:
            eff_cell = cell_mm
            eff_dil = dilate_cells

        prev_grid = _rasterize(prev_segs, xmin, ymin, nx, ny, eff_cell)
        support_mask = _dilate(prev_grid, eff_dil)
        cur_grid = _rasterize(cur_segs, xmin, ymin, nx, ny, eff_cell)

        # Connected components over cur_grid (4/8-connected BFS on occupied pixels only)
        ys_occ, xs_occ = np.nonzero(cur_grid)
        if len(xs_occ) == 0:
            continue
        visited = np.zeros_like(cur_grid, dtype=bool)
        for sy, sx in zip(ys_occ.tolist(), xs_occ.tolist()):
            if visited[sy, sx]:
                continue
            q = deque([(sy, sx)])
            visited[sy, sx] = True
            has_support = False
            cells = 0
            sum_x = 0.0
            sum_y = 0.0
            while q:
                cy, cx = q.popleft()
                cells += 1
                sum_x += xmin + cx * eff_cell
                sum_y += ymin + cy * eff_cell
                if support_mask[cy, cx]:
                    has_support = True
                for nyi in (cy - 1, cy, cy + 1):
                    if nyi < 0 or nyi >= ny:
                        continue
                    for nxi in (cx - 1, cx, cx + 1):
                        if nxi < 0 or nxi >= nx:
                            continue
                        if cur_grid[nyi, nxi] and not visited[nyi, nxi]:
                            visited[nyi, nxi] = True
                            q.append((nyi, nxi))
            approx_len = cells * eff_cell
            if not has_support and approx_len >= min_island_len_mm:
                findings.append({
                    "layer_index": layers[k]["index"] + 1,
                    "z_mm": round(layers[k]["z"], 3),
                    "approx_length_mm": round(approx_len, 2),
                    "centroid_xy": [round(sum_x / cells, 2), round(sum_y / cells, 2)],
                })
    return findings


def _max_overhang_chain_mm(layers: list[dict[str, Any]]) -> tuple[float, int | None, float | None]:
    """Compute longest contiguous single-direction chain of `Overhang wall` segments.

    Breaks chains across gaps > 0.65 mm AND across > 120 deg direction reversals
    (`dot < -0.5`), preventing parallel return passes over straight bridged port headers
    from double-counting.
    """
    best_len = 0.0
    best_layer: int | None = None
    best_z: float | None = None

    for lyr in layers:
        arr = lyr["segs_by_feat"].get("overhang wall")
        if arr is None or len(arr) == 0:
            continue
        cur_chain = 0.0
        px = py = None
        ux_prev = uy_prev = None
        for x0, y0, x1, y1 in arr:
            dx, dy = float(x1 - x0), float(y1 - y0)
            seg_len = math.hypot(dx, dy)
            if seg_len < 1e-6:
                continue
            ux, uy = dx / seg_len, dy / seg_len
            connected = px is not None and math.hypot(float(x0 - px), float(y0 - py)) <= 0.65
            reversed_dir = ux_prev is not None and (ux_prev * ux + uy_prev * uy) < -0.5
            if connected and not reversed_dir:
                cur_chain += seg_len
            else:
                cur_chain = seg_len
            if cur_chain > best_len:
                best_len = cur_chain
                best_layer = lyr["index"] + 1
                best_z = round(lyr["z"], 3)
            px, py = float(x1), float(y1)
            ux_prev, uy_prev = ux, uy
    return round(best_len, 2), best_layer, best_z


def _select_critical_layers(
    layers: list[dict[str, Any]],
    explicit_z_mm: list[float],
    floating_layers: set[int],
    max_panels: int = 6,
) -> list[tuple[dict[str, Any], str]]:
    """Auto-select critical Z layers for the inspection grid."""
    selected: list[tuple[int, str]] = []
    seen: set[int] = set()

    def _add(idx: int, reason: str) -> None:
        if 0 <= idx < len(layers) and idx not in seen and len(selected) < max_panels:
            seen.add(idx)
            selected.append((idx, reason))

    # 1. Explicit Z heights from spec first
    for tz in explicit_z_mm:
        best_idx = min(range(len(layers)), key=lambda i: abs(layers[i]["z"] - tz))
        _add(best_idx, f"Spec Z={tz:.2f} mm")

    # 2. Layers with support or floating islands
    for lyr in layers:
        sup_len = lyr["feat_len"].get("support", 0.0) + lyr["feat_len"].get("support interface", 0.0)
        if sup_len > 0.0:
            _add(lyr["index"], "Support layer")
            break
    for f_idx in sorted(floating_layers):
        _add(f_idx - 1, "Floating island")

    # 3. Peak overhang wall layer
    ov_cands = [(lyr["feat_len"].get("overhang wall", 0.0), lyr["index"]) for lyr in layers]
    max_ov, idx_ov = max(ov_cands, default=(0.0, -1))
    if max_ov > 0.0:
        _add(idx_ov, f"Peak overhang ({max_ov:.1f} mm)")

    # 4. Peak bridge layer
    br_cands = [(lyr["feat_len"].get("bridge", 0.0), lyr["index"]) for lyr in layers]
    max_br, idx_br = max(br_cands, default=(0.0, -1))
    if max_br > 0.0:
        _add(idx_br, f"Peak bridge ({max_br:.1f} mm)")

    # 5. Top cross-section extrusion-length deltas (skip layer 0 -> 1 brim drop)
    deltas = []
    for i in range(2, len(layers)):
        prev_l = layers[i - 1]["total_len"] - layers[i - 1]["feat_len"].get("brim", 0.0)
        cur_l = layers[i]["total_len"] - layers[i]["feat_len"].get("brim", 0.0)
        deltas.append((abs(cur_l - prev_l), i))
    deltas.sort(reverse=True)
    for dval, didx in deltas:
        if len(selected) >= max_panels:
            break
        if any(abs(didx - s) <= 1 for s in seen):
            continue
        _add(didx, f"Area delta ({dval:.0f} mm)")

    # 6. Ensure mid-height fallback if still sparse
    if len(selected) < min(4, len(layers)):
        for frac in (0.25, 0.50, 0.75):
            _add(int(round(frac * (len(layers) - 1))), f"{int(frac * 100)}% height")

    selected.sort(key=lambda item: item[0])
    return [(layers[idx], reason) for idx, reason in selected]


def _render_layer1_bed(
    lyr0: dict[str, Any],
    plate_objs: list[dict[str, Any]],
    meta: dict[str, Any],
    plate_idx: int,
    out_png: Path,
) -> None:
    fig, ax = plt.subplots(figsize=(10.5, 9.5), dpi=150, facecolor=CANVAS_BG)
    _draw_layer(ax, lyr0, lw=1.0)
    custom_segs = lyr0.get("custom_bed_segs")
    has_custom = custom_segs is not None and len(custom_segs) > 0
    if has_custom:
        segs_3d = np.stack([custom_segs[:, :2], custom_segs[:, 2:]], axis=1)
        ax.add_collection(
            LineCollection(segs_3d, colors=FEATURE_COLORS["custom calibration"], linewidths=1.8, alpha=0.98)
        )

    # Full bed reference + X1C cutter keepout + front calibration zone overlay
    ax.add_patch(Rectangle((0, 0), 256, 256, fill=False, edgecolor="#484f58", lw=1.1, ls="--"))
    cx0, cx1, cy0, cy1 = X1C_CUTTER_KEEPOUT
    ax.add_patch(Rectangle((cx0, cy0), cx1 - cx0, cy1 - cy0, facecolor="#ff3b30", edgecolor="#ff6b6b", alpha=0.22, lw=1.2, ls="--"))
    ax.text(cx0 + 9.0, cy0 + 14.0, "CUTTER", color="#ff8787", fontsize=6, ha="center", va="center", fontweight="bold")
    fx0, fx1, fy0, fy1 = X1C_FRONT_CAL_ZONE
    ax.add_patch(Rectangle((fx0, fy0), fx1 - fx0, fy1 - fy0, facecolor="#f59f00", edgecolor="#fcc419", alpha=0.14, lw=1.0, ls="--"))
    cal_lbl = "X1C CAL / PURGE STRIP (BYPASSED)" if not has_custom else "X1C CAL / PURGE STRIP (Y<15mm)"
    ax.text(0.5 * (fx0 + fx1), 0.5 * (fy0 + fy1) + 4.5, cal_lbl, color="#ffd43b", fontsize=6.5, ha="center", va="bottom", fontweight="bold")

    ax.set_xlim(-6.0, 262.0)
    ax.set_ylim(-6.0, 262.0)

    # Label each object using its Layer 1 wall centroid + brim rule
    seen_labels: set[str] = set()
    for sobj in plate_objs:
        if sobj["skipped"]:
            continue
        iid = sobj["identify_id"]
        oname = sobj["name"]
        wpts = lyr0["obj_wall_pts"].get(iid)
        if not wpts:
            continue
        arr = np.asarray(wpts, dtype=np.float64)
        cx, cy = float(arr[:, 0].mean()), float(arr[:, 1].mean())
        ometa = meta["inst_to_obj"].get(iid) or meta["obj_by_name"].get(oname)
        eff_brim = (ometa["brim_type"] if ometa else None) or meta["global_brim"]
        if eff_brim == "no_brim":
            tag, col = "NO_BRIM", "#7ee787"
        elif eff_brim == "brim_ears":
            tag, col = "BRIM_EARS", "#74c0fc"
        else:
            tag, col = f"BRIM:{eff_brim}", "#ffa657"
        key = f"{iid}:{oname}"
        if key in seen_labels:
            continue
        seen_labels.add(key)
        ax.text(
            cx,
            cy,
            f"{oname}\n[{tag}]",
            fontsize=6.2,
            color=col,
            ha="center",
            va="center",
            bbox=dict(boxstyle="round,pad=0.2", fc="#0d1117", ec=col, lw=0.6, alpha=0.82),
        )

    present = set(lyr0["segs_by_feat"].keys())
    if has_custom:
        present.add("custom calibration")
    handles = _build_legend_handles(present)
    if handles:
        ax.legend(
            handles=handles,
            loc="upper right",
            facecolor="#0d1117",
            edgecolor="#30363d",
            labelcolor=TEXT_FG,
            fontsize=7.5,
        )
    ax.set_title(
        f"Plate {plate_idx} — Layer 1 (Z = {lyr0['z']:.2f} mm) Bed, Brim/Ears & X1C Calibration Overlay",
        color=TEXT_FG,
        fontsize=11.5,
        fontweight="bold",
        pad=10,
    )
    ax.set_xlabel("X (mm)", color=MUTED_FG, fontsize=8)
    ax.set_ylabel("Y (mm)", color=MUTED_FG, fontsize=8)
    out_png.parent.mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    fig.savefig(str(out_png), facecolor=CANVAS_BG, dpi=150)
    plt.close(fig)


def _render_critical_grid(
    critical: list[tuple[dict[str, Any], str]],
    plate_idx: int,
    out_png: Path,
) -> None:
    n = max(1, len(critical))
    cols = min(3, n)
    rows = int(math.ceil(n / cols))
    fig, axes = plt.subplots(rows, cols, figsize=(5.2 * cols, 4.6 * rows), dpi=140, facecolor=CANVAS_BG)
    axes_flat = np.atleast_1d(axes).ravel()
    present_all: set[str] = set()

    for ax, (lyr, reason) in zip(axes_flat, critical):
        _draw_layer(ax, lyr, lw=0.95)
        xmin, xmax, ymin, ymax = _layer_bounds(lyr, pad=5.0)
        ax.set_xlim(xmin, xmax)
        ax.set_ylim(ymin, ymax)
        ax.set_title(
            f"L{lyr['index'] + 1} (Z={lyr['z']:.2f} mm) — {reason}",
            color=TEXT_FG,
            fontsize=9,
            fontweight="bold",
            pad=6,
        )
        present_all.update(lyr["segs_by_feat"].keys())

    for ax in axes_flat[len(critical) :]:
        ax.set_visible(False)

    handles = _build_legend_handles(present_all)
    if handles:
        fig.legend(
            handles=handles,
            loc="lower center",
            ncol=min(6, len(handles)),
            facecolor="#0d1117",
            edgecolor="#30363d",
            labelcolor=TEXT_FG,
            fontsize=8,
            frameon=True,
        )
    fig.suptitle(
        f"Plate {plate_idx} — Critical Z Layers (Overhangs, Bridges & Cross-Section Deltas)",
        color=TEXT_FG,
        fontsize=12,
        fontweight="bold",
        y=0.98,
    )
    out_png.parent.mkdir(parents=True, exist_ok=True)
    fig.tight_layout(rect=[0, 0.06, 1, 0.94])
    fig.savefig(str(out_png), facecolor=CANVAS_BG, dpi=140)
    plt.close(fig)


def _render_perimeter_audit(
    layers: list[dict[str, Any]],
    plate_idx: int,
    sliced_walls: int | None,
    expected_walls: int | None,
    out_png: Path,
) -> None:
    mid_idx = max(0, min(len(layers) - 1, len(layers) // 2))
    mid_lyr = layers[mid_idx]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13.5, 6.2), dpi=150, facecolor=CANVAS_BG)

    # Panel 1: Zoomed mid-height layer showing perimeter wall loops vs infill
    _draw_layer(ax1, mid_lyr, lw=1.15)
    xmin, xmax, ymin, ymax = _layer_bounds(mid_lyr, pad=4.0)
    ax1.set_xlim(xmin, xmax)
    ax1.set_ylim(ymin, ymax)
    wall_tag = f"wall_loops={sliced_walls}" + (
        f" (spec {expected_walls})" if expected_walls is not None else ""
    )
    ax1.set_title(
        f"Mid-Height Layer L{mid_lyr['index'] + 1} (Z={mid_lyr['z']:.2f} mm) | {wall_tag}",
        color=TEXT_FG,
        fontsize=10,
        fontweight="bold",
        pad=8,
    )
    ax1.set_xlabel("X (mm)", color=MUTED_FG, fontsize=8)
    ax1.set_ylabel("Y (mm)", color=MUTED_FG, fontsize=8)

    # Panel 2: Synthesized vertical X-Z cross-section through densest Y row
    all_mid_segs = _all_layer_segs(mid_lyr, exclude=("brim", "skirt"))
    if len(all_mid_segs) > 0:
        ymids = 0.5 * (all_mid_segs[:, 1] + all_mid_segs[:, 3])
        hist, edges = np.histogram(ymids, bins=40)
        best_bin = int(np.argmax(hist))
        y_cut = 0.5 * float(edges[best_bin] + edges[best_bin + 1])
    else:
        y_cut = 128.0
    band_half = 0.80  # 1.60 mm slab thickness for crisp visibility

    ax2.set_facecolor(PANEL_BG)
    x_mins, x_maxs, z_vals = [], [], []
    present_feats: set[str] = set(mid_lyr["segs_by_feat"].keys())
    for lyr in layers:
        z = lyr["z"]
        for feat in ("internal solid infill", "bottom surface", "top surface", "sparse infill", "inner wall", "outer wall", "overhang wall", "bridge", "support", "support interface"):
            arr = lyr["segs_by_feat"].get(feat)
            if arr is None or len(arr) == 0:
                continue
            mask = ((arr[:, 1] >= y_cut - band_half) & (arr[:, 1] <= y_cut + band_half)) | (
                (arr[:, 3] >= y_cut - band_half) & (arr[:, 3] <= y_cut + band_half)
            )
            sub = arr[mask]
            if len(sub) == 0:
                continue
            present_feats.add(feat)
            xs = np.concatenate([sub[:, 0], sub[:, 2]])
            zs = np.full(len(xs), z, dtype=np.float32)
            ax2.scatter(xs, zs, s=3.2, c=FEATURE_COLORS.get(feat, "#6c757d"), alpha=0.85, linewidths=0)
            x_mins.append(float(xs.min()))
            x_maxs.append(float(xs.max()))
            z_vals.append(z)

    if x_mins:
        ax2.set_xlim(min(x_mins) - 3.0, max(x_maxs) + 3.0)
        ax2.set_ylim(-0.5, max(z_vals) + 1.5)
    ax2.set_title(
        f"Vertical X-Z Cross-Section Audit (Y = {y_cut:.1f} ± {band_half:.1f} mm)",
        color=TEXT_FG,
        fontsize=10,
        fontweight="bold",
        pad=8,
    )
    ax2.set_xlabel("X (mm)", color=MUTED_FG, fontsize=8)
    ax2.set_ylabel("Z (mm)", color=MUTED_FG, fontsize=8)
    ax2.tick_params(colors=MUTED_FG, labelsize=7)
    for sp in ax2.spines.values():
        sp.set_color("#30363d")

    handles = _build_legend_handles(present_feats)
    if handles:
        fig.legend(
            handles=handles,
            loc="lower center",
            ncol=min(6, len(handles)),
            facecolor="#0d1117",
            edgecolor="#30363d",
            labelcolor=TEXT_FG,
            fontsize=8,
        )
    fig.suptitle(
        f"Plate {plate_idx} — Perimeter & Vertical Wall-Continuity Audit",
        color=TEXT_FG,
        fontsize=12,
        fontweight="bold",
        y=0.98,
    )
    out_png.parent.mkdir(parents=True, exist_ok=True)
    fig.tight_layout(rect=[0, 0.08, 1, 0.94])
    fig.savefig(str(out_png), facecolor=CANVAS_BG, dpi=150)
    plt.close(fig)


def _min_brim_to_wall_dist(brim_pts: list[tuple[float, float]], wall_pts: list[tuple[float, float]]) -> float:
    if not brim_pts or not wall_pts:
        return float("inf")
    a = np.asarray(brim_pts, dtype=np.float64)
    b = np.asarray(wall_pts, dtype=np.float64)
    if len(a) > 2500:
        a = a[:: max(1, len(a) // 2500)]
    if len(b) > 2500:
        b = b[:: max(1, len(b) // 2500)]
    amin = a.min(axis=0) - 5.0
    amax = a.max(axis=0) + 5.0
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


def inspect_sliced_3mf(
    gcode_3mf_path: Path | str,
    out_dir: Path | str,
    spec: dict[str, Any] | None = None,
    allow_supports: bool = False,
    expected_wall_loops: int | None = None,
    max_overhang_chain_mm: float = 25.0,
    max_floating_shell_mm: float | None = None,
    report_base_dir: Path | None = None,
) -> dict[str, Any]:
    """Parse a sliced `.gcode.3mf`, render Gate 3 inspection PNGs, and evaluate heuristics."""
    src = Path(gcode_3mf_path).resolve()
    if not src.is_file():
        raise FileNotFoundError(f"Sliced .gcode.3mf not found: {src}")
    renders_dir = Path(out_dir).resolve()
    renders_dir.mkdir(parents=True, exist_ok=True)

    spec_cfg = spec or {}
    explicit_z = [float(z) for z in spec_cfg.get("z_heights_mm", [])]
    ov_limit = float(spec_cfg.get("max_overhang_chain_mm", max_overhang_chain_mm))
    fl_limit_raw = spec_cfg.get("max_floating_shell_mm", max_floating_shell_mm)
    fl_limit = float(fl_limit_raw) if fl_limit_raw is not None else None
    exp_walls_spec = spec_cfg.get("expected_wall_loops")
    exp_walls = expected_wall_loops if expected_wall_loops is not None else (
        int(exp_walls_spec) if exp_walls_spec is not None else None
    )

    plate_reports: list[dict[str, Any]] = []
    all_failures: list[str] = []
    rendered_pngs: list[str] = []

    with zipfile.ZipFile(src, "r") as zf:
        meta = _parse_3mf_meta(zf)
        gcode_entries = sorted(
            n for n in zf.namelist() if re.match(r"^Metadata/plate_\d+\.gcode$", n)
        )
        if not gcode_entries:
            raise RuntimeError(f"No Metadata/plate_*.gcode found inside {src.name}")

        if exp_walls is None:
            exp_walls = meta["wall_loops"]

        for gc_entry in gcode_entries:
            m = re.search(r"plate_(\d+)\.gcode$", gc_entry)
            pidx = int(m.group(1)) if m else 1
            gc_text = zf.read(gc_entry).decode("utf-8", errors="replace")
            layers, gc_cfg = parse_gcode_layers(gc_text)
            if not layers:
                msg = f"plate_{pidx}: parsed 0 layers from {gc_entry}"
                all_failures.append(msg)
                plate_reports.append({"plate_index": pidx, "passed": False, "failures": [msg]})
                continue

            p_failures: list[str] = []
            p_warnings: list[str] = []
            sliced_walls = _parse_int(gc_cfg.get("wall_loops"))

            # Heuristics
            sup_len = sum(
                lyr["feat_len"].get("support", 0.0) + lyr["feat_len"].get("support interface", 0.0)
                for lyr in layers
            )
            if sup_len > 0.0 and not allow_supports:
                p_failures.append(f"Support toolpaths detected ({sup_len:.1f} mm extruded)")

            float_shell_len = sum(lyr["feat_len"].get("floating vertical shell", 0.0) for lyr in layers)
            floating_islands = _check_floating_islands(layers)
            floating_layer_set = {f["layer_index"] for f in floating_islands}
            if floating_islands:
                p_failures.append(
                    f"Detected {len(floating_islands)} disconnected floating island(s) "
                    f"(first at L{floating_islands[0]['layer_index']} Z={floating_islands[0]['z_mm']} mm)"
                )
            elif fl_limit is not None and float_shell_len > fl_limit:
                p_failures.append(
                    f"Floating vertical shell length {float_shell_len:.1f} mm > limit {fl_limit:.1f} mm"
                )
            elif float_shell_len > 0.0:
                p_warnings.append(
                    f"Internal infill-anchor 'Floating vertical shell' ({float_shell_len:.1f} mm, "
                    f"0 disconnected floating islands)"
                )

            max_ov_len, ov_layer, ov_z = _max_overhang_chain_mm(layers)
            if max_ov_len > ov_limit:
                p_failures.append(
                    f"Contiguous overhang wall chain {max_ov_len:.1f} mm at L{ov_layer} "
                    f"(Z={ov_z} mm) exceeds limit {ov_limit:.1f} mm"
                )

            # Wall-loop check
            mid_lyr = layers[len(layers) // 2]
            inner_wall_len = sum(lyr["feat_len"].get("inner wall", 0.0) for lyr in layers)
            if exp_walls is not None and exp_walls > 0 and sliced_walls != exp_walls:
                p_failures.append(f"wall_loops mismatch: expected {exp_walls}, got {sliced_walls}")
            if exp_walls is not None and exp_walls >= 2 and inner_wall_len <= 0.0:
                p_failures.append("Expected inner walls missing (0.0 mm extruded across all layers)")

            # Layer 1 brim-touch check on no_brim objects
            pinfo = meta["plates_info"].get(pidx, {"objects": []})
            plate_objs = pinfo.get("objects", [])
            lyr0 = layers[0]
            brim_touch_failures: list[dict[str, Any]] = []
            for sobj in plate_objs:
                if sobj["skipped"]:
                    continue
                iid = sobj["identify_id"]
                oname = sobj["name"]
                ometa = meta["inst_to_obj"].get(iid) or meta["obj_by_name"].get(oname)
                eff_brim = (ometa["brim_type"] if ometa else None) or meta["global_brim"]
                if eff_brim != "no_brim":
                    continue
                if lyr0["obj_brim_counts"].get(iid, 0) > 0:
                    msg = f"no_brim object {oname} (id={iid}) received direct brim extrusions"
                    p_failures.append(msg)
                    brim_touch_failures.append({"name": oname, "identify_id": iid, "reason": msg})
                else:
                    wpts = lyr0["obj_wall_pts"].get(iid, [])
                    d_brim = _min_brim_to_wall_dist(lyr0["obj_brim_pts"], wpts)
                    if math.isfinite(d_brim) and d_brim <= 0.35:
                        msg = f"Brim touches no_brim object {oname} (id={iid}) at {d_brim:.3f} mm"
                        p_failures.append(msg)
                        brim_touch_failures.append({"name": oname, "identify_id": iid, "min_dist_mm": round(d_brim, 3)})

            # Calibration/purge line overlap heuristic on Layer 1
            custom_segs = lyr0.get("custom_bed_segs")
            cal_min_clr = float("inf")
            if custom_segs is not None and len(custom_segs) > 0:
                l1_all = _all_layer_segs(lyr0)
                if len(l1_all) > 0:
                    c_pts = [(float(s[0]), float(s[1])) for s in custom_segs] + [(float(s[2]), float(s[3])) for s in custom_segs]
                    p_pts = [(float(s[0]), float(s[1])) for s in l1_all] + [(float(s[2]), float(s[3])) for s in l1_all]
                    cal_min_clr = _min_brim_to_wall_dist(c_pts, p_pts)
                    if math.isfinite(cal_min_clr) and cal_min_clr < X1C_CAL_MIN_CLR_MM:
                        p_failures.append(
                            f"Calibration/purge overlap risk: min clearance {cal_min_clr:.2f} mm "
                            f"< {X1C_CAL_MIN_CLR_MM:.1f} mm"
                        )

            # Render the 3 required inspection PNGs per plate
            stem_prefix = f"{src.stem.replace('.gcode', '')}_plate_{pidx}"
            p1_png = renders_dir / f"{stem_prefix}_layer01_bed_brims.png"
            p2_png = renders_dir / f"{stem_prefix}_critical_z_layers.png"
            p3_png = renders_dir / f"{stem_prefix}_perimeter_audit.png"

            _render_layer1_bed(lyr0, plate_objs, meta, pidx, p1_png)
            critical = _select_critical_layers(layers, explicit_z, floating_layer_set)
            _render_critical_grid(critical, pidx, p2_png)
            _render_perimeter_audit(layers, pidx, sliced_walls, exp_walls, p3_png)

            plate_pngs = [
                _portable_path(p1_png, report_base_dir),
                _portable_path(p2_png, report_base_dir),
                _portable_path(p3_png, report_base_dir),
            ]
            rendered_pngs.extend(plate_pngs)
            all_failures.extend(f"plate_{pidx}: {f}" for f in p_failures)

            plate_reports.append({
                "plate_index": pidx,
                "passed": not p_failures,
                "layer_count": len(layers),
                "max_z_mm": round(max(lyr["z"] for lyr in layers), 3),
                "support_length_mm": round(sup_len, 2),
                "floating_vertical_shell_mm": round(float_shell_len, 2),
                "floating_islands": floating_islands[:20],
                "max_overhang_chain_mm": max_ov_len,
                "max_overhang_layer": ov_layer,
                "max_overhang_z_mm": ov_z,
                "sliced_wall_loops": sliced_walls,
                "expected_wall_loops": exp_walls,
                "inner_wall_total_mm": round(inner_wall_len, 1),
                "mid_layer_index": mid_lyr["index"] + 1,
                "critical_layers": [
                    {"layer_index": lyr["index"] + 1, "z_mm": round(lyr["z"], 3), "reason": r}
                    for lyr, r in critical
                ],
                "brim_touch_failures": brim_touch_failures,
                "custom_bed_segments": int(len(custom_segs)) if custom_segs is not None else 0,
                "min_calibration_clearance_mm": round(cal_min_clr, 3) if math.isfinite(cal_min_clr) else None,
                "warnings": p_warnings,
                "failures": p_failures,
                "renders": plate_pngs,
            })

    return {
        "gate": "gate4_slice_visual_inspect",
        "source_gcode_3mf": _portable_path(src, report_base_dir),
        "renders_dir": _portable_path(renders_dir, report_base_dir),
        "passed": not all_failures and bool(plate_reports),
        "rendered_pngs": rendered_pngs,
        "failures": all_failures,
        "plates": plate_reports,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Gate 4: Render & audit sliced .gcode.3mf toolpaths into renders/slices/."
    )
    parser.add_argument("--input", required=True, help="Path to sliced .gcode.3mf archive.")
    parser.add_argument("--out-dir", default="renders/slices", help="Directory for slice inspection PNGs.")
    parser.add_argument("--spec", help="Optional JSON spec (z_heights_mm, max_overhang_chain_mm, etc.).")
    parser.add_argument("--allow-supports", action="store_true", help="Allow support toolpaths.")
    parser.add_argument("--expected-wall-loops", type=int, help="Expected wall_loops count.")
    parser.add_argument("--max-overhang-chain-mm", type=float, default=25.0)
    parser.add_argument(
        "--max-floating-shell-mm",
        type=float,
        default=None,
        help="Optional hard limit on Bambu 'Floating vertical shell' length (default: telemetry only when 0 islands).",
    )
    parser.add_argument("--output", help="Optional JSON output report path.")
    parser.add_argument("--merge-report", help="Optional verification_report.json to merge results into.")
    args = parser.parse_args(argv)

    spec = json.loads(Path(args.spec).read_text(encoding="utf-8")) if args.spec else None
    base_dir = Path(args.output).resolve().parent if args.output else (
        Path(args.merge_report).resolve().parent if args.merge_report else Path.cwd()
    )

    try:
        report = inspect_sliced_3mf(
            args.input,
            args.out_dir,
            spec=spec,
            allow_supports=args.allow_supports,
            expected_wall_loops=args.expected_wall_loops,
            max_overhang_chain_mm=args.max_overhang_chain_mm,
            max_floating_shell_mm=args.max_floating_shell_mm,
            report_base_dir=base_dir,
        )
    except Exception as exc:
        print(f"ERROR (Gate 3): {exc}", file=sys.stderr)
        return 1

    if args.output:
        out_p = Path(args.output)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(report, indent=2), encoding="utf-8")

    if args.merge_report:
        mp = Path(args.merge_report)
        merged = json.loads(mp.read_text(encoding="utf-8")) if mp.is_file() else {"passed": True}
        merged["slice_visual_gate"] = report
        from slice_verify import _recompute_overall_passed
        merged["passed"] = _recompute_overall_passed(merged)
        mp.parent.mkdir(parents=True, exist_ok=True)
        mp.write_text(json.dumps(merged, indent=2), encoding="utf-8")

    status = "PASSED" if report["passed"] else "FAILED"
    print(
        f"Gate 4 Slice Visual Inspection {status}: "
        f"{len(report['rendered_pngs'])} PNG(s) saved to {args.out_dir}, "
        f"{len(report['failures'])} failure(s)."
    )
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

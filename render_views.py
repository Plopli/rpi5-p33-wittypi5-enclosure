#!/usr/bin/env python3
"""Multi-angle Phong-shaded 3D renderer for FreeCAD electronics enclosure assemblies."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import FreeCAD
import matplotlib
matplotlib.use("Agg")
import matplotlib.colors as mcolors
import matplotlib.pyplot as plt
from mpl_toolkits.mplot3d.art3d import Poly3DCollection
import numpy as np


BOARD_HINTS = (
    "Board", "HAT", "PCB", "SBC", "RPi", "Raspberry", "52Pi", "Witty",
    "BPI", "Rock", "Radxa", "Orange", "RFMod", "PoE", "Modem", "Heatsink",
    "Cooler", "NVMe",
)
BOARD_PALETTE = ["#27ae60", "#8e44ad", "#2c3e50", "#16a085", "#c0392b"]

SHELL_COLORS = {
    "Enclosure_Base": ("#d35400", 0.95),
    "Enclosure_Mid": ("#16a085", 0.88),
    "Enclosure_Lid": ("#2980b9", 0.88),
    "Enclosure_Base_Node2": ("#d35400", 0.95),
    "Enclosure_Mid_Node2": ("#16a085", 0.88),
    "Enclosure_Lid_Node2": ("#2980b9", 0.88),
}


def shade_polys(
    verts: np.ndarray,
    base_rgb: str,
    alpha: float = 1.0,
    light_dir: tuple[float, float, float] = (0.3, -0.6, 0.7),
) -> np.ndarray:
    """Compute directional Lambertian shading RGBA colors for triangle vertices."""
    v0, v1, v2 = verts[:, 0, :], verts[:, 1, :], verts[:, 2, :]
    normals = np.cross(v1 - v0, v2 - v0)
    norms = np.linalg.norm(normals, axis=1, keepdims=True) + 1e-9
    normals = normals / norms

    light = np.array(light_dir, dtype=float)
    light = light / np.linalg.norm(light)

    intensity = np.clip(np.sum(normals * light, axis=1), 0.0, 1.0)
    shade = 0.35 + 0.65 * intensity
    rgb = np.array(mcolors.to_rgb(base_rgb))
    face_colors = np.clip(np.outer(shade, rgb), 0.0, 1.0)
    return np.column_stack([face_colors, np.full(len(face_colors), alpha)])


def _tessellate_clean(shp, max_tris: int = 20000):
    """Tessellate `shp` cleanly without striding holes, coarsening deflection if huge."""
    for deflection in (0.25, 0.45, 0.80, 1.20):
        pts_raw, tris_raw = shp.tessellate(deflection)
        if not tris_raw:
            return None, None
        if len(tris_raw) <= max_tris or deflection == 1.20:
            return np.array(pts_raw), np.array(tris_raw)
    return None, None


def _render_scene(
    doc,
    items: list[tuple[str, float, float, float, str, float]],
    out_png: Path,
    title: str,
    elev: float,
    azim: float,
    figsize: tuple[int, int] = (12, 9),
    max_tris: int = 20000,
) -> bool:
    """Tessellate and render a list of `(obj_name, dx, dy, dz, color, alpha)` to PNG."""
    fig = plt.figure(figsize=figsize, dpi=180)
    ax = fig.add_subplot(111, projection="3d")
    all_verts = []

    for name, dx, dy, dz, col, alpha in items:
        obj = doc.getObject(name)
        if not obj or not hasattr(obj, "Shape") or obj.Shape.isNull():
            print(f"Warning: render object '{name}' not found or has null shape.", file=sys.stderr)
            continue
        shp = obj.Shape.copy()
        if dx or dy or dz:
            shp.translate(FreeCAD.Vector(dx, dy, dz))

        pts, tris = _tessellate_clean(shp, max_tris=max_tris)
        if tris is None or len(tris) == 0:
            continue
        verts = pts[tris]
        rgba = shade_polys(verts, col, alpha=alpha)
        ax.add_collection3d(Poly3DCollection(verts, facecolors=rgba, edgecolors="none"))
        all_verts.append(verts.reshape(-1, 3))

    if not all_verts:
        plt.close(fig)
        return False

    cat_pts = np.vstack(all_verts)
    xmin, ymin, zmin = cat_pts.min(axis=0)
    xmax, ymax, zmax = cat_pts.max(axis=0)
    max_range = max(xmax - xmin, ymax - ymin, zmax - zmin) / 2.0
    mid_x, mid_y, mid_z = (xmax + xmin) * 0.5, (ymax + ymin) * 0.5, (zmax + zmin) * 0.5

    ax.set_xlim(mid_x - max_range, mid_x + max_range)
    ax.set_ylim(mid_y - max_range, mid_y + max_range)
    ax.set_zlim(mid_z - max_range, mid_z + max_range)
    ax.view_init(elev=elev, azim=azim)
    ax.set_title(title, fontsize=13, fontweight="bold", pad=15)
    ax.set_xlabel("X (mm)")
    ax.set_ylabel("Y (mm)")
    ax.set_zlabel("Z (mm)")
    ax.xaxis.pane.fill = False
    ax.yaxis.pane.fill = False
    ax.zaxis.pane.fill = False
    ax.grid(True, linestyle="--", alpha=0.25)

    out_png.parent.mkdir(parents=True, exist_ok=True)
    plt.tight_layout()
    plt.savefig(out_png)
    plt.close(fig)
    return True


def _discover_single_items(doc) -> list[tuple[str, float, float, float, str, float]]:
    items = []
    for name, (col, alpha) in SHELL_COLORS.items():
        if "Node2" not in name and doc.getObject(name):
            items.append((name, 0.0, 0.0, 0.0, col, alpha))
    for obj in doc.Objects:
        if obj.Name.startswith("Dovetail_Key_") and "Docked" in obj.Name and "Dual" not in obj.Name:
            items.append((obj.Name, 0.0, 0.0, 0.0, "#f39c12", 1.0))
    return items


def _discover_exploded_items(doc) -> list[tuple[str, float, float, float, str, float]]:
    items = []
    if doc.getObject("Enclosure_Base"):
        items.append(("Enclosure_Base", 0.0, 0.0, 0.0, "#d35400", 0.95))

    boards = [
        o for o in doc.Objects
        if hasattr(o, "Shape")
        and not o.Shape.isNull()
        and "Node2" not in o.Name
        and any(h.lower() in o.Name.lower() for h in BOARD_HINTS)
    ]
    boards.sort(key=lambda o: o.Shape.BoundBox.ZMin)

    # Interleave Base -> Board0 -> Mid -> Upper Boards -> Lid dynamically
    for idx, b_obj in enumerate(boards):
        dz = 0.0 if idx == 0 else 25.0 + idx * 25.0
        col = BOARD_PALETTE[idx % len(BOARD_PALETTE)]
        items.append((b_obj.Name, 0.0, 0.0, dz, col, 0.90))

    if doc.getObject("Enclosure_Mid"):
        items.append(("Enclosure_Mid", 0.0, 0.0, 35.0, "#16a085", 0.85))
    if doc.getObject("Enclosure_Lid"):
        lid_dz = 55.0 + max(1, len(boards)) * 22.0
        items.append(("Enclosure_Lid", 0.0, 0.0, lid_dz, "#2980b9", 0.85))

    key_obj = doc.getObject("Dovetail_Key_Single")
    if key_obj:
        items.append(("Dovetail_Key_Single", 40.0, 85.0, 40.0, "#f39c12", 1.0))
    return items


def _discover_cluster_items(doc) -> list[tuple[str, float, float, float, str, float]]:
    items = []
    for name, (col, alpha) in SHELL_COLORS.items():
        if doc.getObject(name):
            items.append((name, 0.0, 0.0, 0.0, col, alpha))
    if doc.getObject("Dovetail_Key_Dual_Docked"):
        items.append(("Dovetail_Key_Dual_Docked", 0.0, 0.0, 0.0, "#e67e22", 1.0))
    return items


STANDARD_VIEWS = {
    "single": ("render_single_assembly.png", "Complete Single-Node Enclosure Assembly", 30, -50),
    "front": ("render_front_io.png", "Front I/O Perspective", 15, 25),
    "side": ("render_side_io.png", "Side I/O Perspective", 18, -75),
    "rear": ("render_rear_view.png", "Rear Access Perspective", 18, -155),
    "top": ("render_top_vents.png", "Top View (Ventilation & Interlock)", 75, -90),
}


def cmd_render(args: argparse.Namespace) -> int:
    fcstd_path = Path(args.fcstd).resolve()
    if not fcstd_path.is_file():
        print(f"Error: FreeCAD document not found: {fcstd_path}", file=sys.stderr)
        return 1

    out_dir = Path(args.out_dir).resolve()
    config = {}
    if args.config:
        with Path(args.config).open("r", encoding="utf-8") as fh:
            config = json.load(fh)

    requested = args.views
    if requested == ["all"]:
        requested = ["exploded", "single", "front", "side", "rear", "top", "cluster"]

    doc = FreeCAD.openDocument(str(fcstd_path))
    rendered_paths = []
    try:
        for view in requested:
            if view == "exploded":
                items = [tuple(x) for x in config["exploded"]] if "exploded" in config else _discover_exploded_items(doc)
                out_png = out_dir / "render_exploded_view.png"
                if _render_scene(doc, items, out_png, "Exploded Assembly Architecture", 26, -55, figsize=(15, 12)):
                    rendered_paths.append(str(out_png))
            elif view == "cluster":
                items = [tuple(x) for x in config["cluster"]] if "cluster" in config else _discover_cluster_items(doc)
                if any("Node2" in x[0] for x in items):
                    out_png = out_dir / "render_cluster_assembly.png"
                    if _render_scene(doc, items, out_png, "Dual-Node Interlocked Cluster", 32, -55, figsize=(14, 10)):
                        rendered_paths.append(str(out_png))
            elif view in STANDARD_VIEWS:
                fname, title, elev, azim = STANDARD_VIEWS[view]
                items = [tuple(x) for x in config["single"]] if "single" in config else _discover_single_items(doc)
                out_png = out_dir / fname
                if _render_scene(doc, items, out_png, title, elev, azim):
                    rendered_paths.append(str(out_png))
            else:
                print(f"Warning: unknown view '{view}' skipped.", file=sys.stderr)

        print(f"Rendered {len(rendered_paths)} view(s) to {out_dir}")
        return 0 if rendered_paths else 1
    finally:
        FreeCAD.closeDocument(doc.Name)


def main() -> int:
    parser = argparse.ArgumentParser(description="Render FreeCAD enclosure views to PNG files.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    p_ren = subparsers.add_parser("render", help="Generate multi-angle PNG renders from a .FCStd file.")
    p_ren.add_argument("--fcstd", required=True, help="Path to .FCStd document.")
    p_ren.add_argument("--out-dir", required=True, help="Directory for output PNG files.")
    p_ren.add_argument(
        "--views",
        nargs="+",
        default=["all"],
        choices=["all", "exploded", "single", "front", "side", "rear", "top", "cluster"],
        help="Views to render.",
    )
    p_ren.add_argument("--config", help="Optional JSON file overriding object lists/colors/offsets.")
    p_ren.set_defaults(func=cmd_render)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())

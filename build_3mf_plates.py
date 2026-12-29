#!/usr/bin/env python3
"""Regenerate Bambu Studio .3mf print plate packages from fresh PLA-HW STL meshes.

Preserves all X1C printer/filament/cooling profiles, per-object brim/wall/speed
overrides, height-range speed modifiers, and Plate 2 (95A TPU) while updating all
meshes for 11.60 mm flat dovetail keys and PLA-HW standoffs/plugs.
"""

from __future__ import annotations

import json
import os
import struct
import sys
import uuid
import zipfile
import zlib
from dataclasses import dataclass
from pathlib import Path

_LOCAL_SCRIPTS = Path(__file__).resolve().parent / "scripts"
_SKILL_SCRIPTS = (
    _LOCAL_SCRIPTS
    if _LOCAL_SCRIPTS.is_dir()
    else Path.home() / ".gemini" / "config" / "skills" / "freecad-electronics-enclosure" / "scripts"
)
if str(_SKILL_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SKILL_SCRIPTS))
from export_bambu_3mf import (  # noqa: E402
    enforce_solid_walls_project_settings,
    get_brim_rule,
    patch_3mf_pla_engineering_plate,
    patch_engineering_project_settings,
    plate_world_origin,
)

REPO_SLUG = "rpi5_p33_wittypi5_enclosure"
DEFAULT_DATE = "2026-12-15"
CREATION_DATE = "2026-12-03"
APP_VERSION = "BambuStudio-02.09.02.62"
PLATE_SIZE_MM = 256.0
PLATE2_WORLD_X_OFFSET = 307.2  # Bambu Studio Plate 2 canvas X offset

# Safe X1C printable margin (strictly clear of 0..18 x 0..28 cutter zone)
SAFE_X_MIN = 10.0
SAFE_X_MAX = 246.0
SAFE_Y_MIN = 20.0
SAFE_Y_MAX = 246.5
MIN_PART_GAP_MM = 2.00

EXTRUDER_COLORS = {
    1: (46, 134, 171),   # #2E86AB Main Shells
    2: (246, 174, 45),   # #F6AE2D Small Pins / Standoffs / Plugs
    3: (64, 69, 76),     # #40454C 95A TPU
}


@dataclass(frozen=True)
class MeshData:
    vertices: list[tuple[float, float, float]]
    triangles: list[tuple[int, int, int]]
    dx: float
    dy: float
    dz: float


@dataclass(frozen=True)
class PartSpec:
    name: str
    stl_stem: str
    extruder: int
    plate: int
    positions: tuple[tuple[float, float], ...]
    rotation: str = "none"
    assert_key_flat: bool = False
    brim_type: str = "no_brim"
    brim_width: float = 0.0
    brim_object_gap: float | None = None
    wall_loops: int | None = None
    tpu_slow_speed: int | None = None
    slow_pin_z_range: tuple[float, float] | None = None
    split_component: int | None = None


PART_SPECS: tuple[PartSpec, ...] = (
    # Plate 1 — All Shells (Enclosure_Mid inverted rot_x180 to eliminate +X port cantilever)
    PartSpec(
        name="Enclosure_Base",
        stl_stem="Enclosure_Base",
        extruder=1,
        plate=1,
        positions=((74.0, 72.0),),
        wall_loops=6,
    ),
    PartSpec(
        name="Enclosure_Mid",
        stl_stem="Enclosure_Mid",
        extruder=1,
        plate=1,
        positions=((190.0, 72.0),),
        rotation="rot_x180",
        wall_loops=6,
    ),
    PartSpec(
        name="Enclosure_Lid",
        stl_stem="Enclosure_Lid_PrintOrientation",
        extruder=1,
        plate=1,
        positions=((74.0, 172.0),),
        wall_loops=6,
    ),
    # Plate 2 — Single-extruder S2 Collet Hardware, D1 Keys & Cam Pins, Rigid Feet (X >= 80 mm)
    PartSpec(
        name="Standoff_20mm",
        stl_stem="Standoffs_20mm_Plate_4x",
        extruder=1,
        plate=2,
        positions=(
            (96.0, 40.0), (124.0, 40.0), (152.0, 40.0),
            (180.0, 40.0), (208.0, 40.0), (234.0, 40.0),
        ),
        brim_type="outer_only",
        brim_width=8.0,
        brim_object_gap=0.10,
        wall_loops=6,
        slow_pin_z_range=(19.80, 26.10),
        split_component=0,
    ),
    PartSpec(
        name="Standoff_15mm",
        stl_stem="Standoffs_15mm_Plate_4x",
        extruder=1,
        plate=2,
        positions=(
            (96.0, 72.0), (124.0, 72.0), (152.0, 72.0),
            (180.0, 72.0), (208.0, 72.0), (234.0, 72.0),
        ),
        brim_type="outer_only",
        brim_width=8.0,
        brim_object_gap=0.10,
        wall_loops=6,
        slow_pin_z_range=(14.80, 21.20),
        split_component=0,
    ),
    PartSpec(
        name="Locking_Plug",
        stl_stem="Locking_Plugs_Plate_4x",
        extruder=1,
        plate=2,
        positions=(
            (96.0, 104.0), (124.0, 104.0), (152.0, 104.0),
            (180.0, 104.0), (208.0, 104.0), (234.0, 104.0),
        ),
        brim_type="outer_only",
        brim_width=8.0,
        brim_object_gap=0.10,
        wall_loops=6,
        slow_pin_z_range=(2.00, 8.20),
        split_component=0,
    ),
    PartSpec(
        name="Rigid_Foot",
        stl_stem="Rigid_Feet_Plate_4x",
        extruder=1,
        plate=2,
        positions=((96.0, 136.0), (124.0, 136.0), (152.0, 136.0), (180.0, 136.0)),
        wall_loops=6,
        split_component=0,
    ),
    PartSpec(
        name="Dovetail_Key_Bayonet",
        stl_stem="Dovetail_Keys_Bayonet_Plate_3x",
        extruder=1,
        plate=2,
        positions=((116.0, 166.0), (190.0, 166.0), (116.0, 188.0)),
        rotation="rot_z90",
        assert_key_flat=True,
        wall_loops=6,
        split_component=0,
    ),
    PartSpec(
        name="Dovetail_Bayonet_CamPin",
        stl_stem="Dovetail_Bayonet_CamPins_Plate_6x",
        extruder=1,
        plate=2,
        positions=(
            (164.0, 188.0), (178.0, 188.0), (192.0, 188.0),
            (206.0, 188.0), (220.0, 188.0), (234.0, 188.0),
        ),
        brim_type="no_brim",
        brim_width=0.0,
        brim_object_gap=None,
        wall_loops=6,
        split_component=0,
    ),
    # Plate 3 — 95A TPU Flexible Feet
    PartSpec(
        name="TPU_Foot",
        stl_stem="TPU_Feet_Plate_4x",
        extruder=3,
        plate=3,
        positions=((117.0, 117.0), (139.0, 117.0), (117.0, 139.0), (139.0, 139.0)),
        tpu_slow_speed=25,
        split_component=0,
    ),
)

TARGET_3MFS: tuple[tuple[str, str, str], ...] = (
    (
        "RPi5_P33_WittyPi5_Enclosure_Plate_Engineering_PETG_ASA.3mf",
        "RPi5_P33_WittyPi5_Enclosure (X1C 0.20mm PETG/ABS/ASA + 95A TPU)",
        "Rigid Parts (PETG/ABS/ASA)",
    ),
    (
        "RPi5_P33_WittyPi5_Enclosure_Plate_PLA_Test.3mf",
        "RPi5_P33_WittyPi5_Enclosure (X1C 0.20mm PLA Fit-Test)",
        "Rigid Parts (PLA Test)",
    ),
)


def _det_uuid(seed: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"plopli.{REPO_SLUG}.{seed}"))


def _read_stl_raw(path: Path) -> tuple[list[tuple[float, float, float]], list[tuple[int, int, int]]]:
    """Parse a binary or ASCII STL into deduplicated vertices and triangle indices."""
    data = path.read_bytes()
    vertices: list[tuple[float, float, float]] = []
    triangles: list[tuple[int, int, int]] = []
    vmap: dict[tuple[float, float, float], int] = {}

    def _add_vertex(x: float, y: float, z: float) -> int:
        key = (round(x, 6), round(y, 6), round(z, 6))
        idx = vmap.get(key)
        if idx is None:
            idx = len(vertices)
            vertices.append((float(x), float(y), float(z)))
            vmap[key] = idx
        return idx

    is_binary = len(data) >= 84 and (84 + struct.unpack("<I", data[80:84])[0] * 50) == len(data)
    if is_binary:
        tri_count = struct.unpack("<I", data[80:84])[0]
        offset = 84
        for _ in range(tri_count):
            _, _, _, x1, y1, z1, x2, y2, z2, x3, y3, z3, _ = struct.unpack_from(
                "<12fH", data, offset
            )
            offset += 50
            triangles.append((_add_vertex(x1, y1, z1), _add_vertex(x2, y2, z2), _add_vertex(x3, y3, z3)))
    else:
        tri_pts: list[int] = []
        for raw_line in data.decode("utf-8", errors="ignore").splitlines():
            parts = raw_line.strip().split()
            if len(parts) == 4 and parts[0].lower() == "vertex":
                tri_pts.append(_add_vertex(float(parts[1]), float(parts[2]), float(parts[3])))
                if len(tri_pts) == 3:
                    triangles.append((tri_pts[0], tri_pts[1], tri_pts[2]))
                    tri_pts.clear()

    if not triangles:
        raise ValueError(f"Empty STL mesh: {path}")
    return vertices, triangles


def _rotate_verts(
    vertices: list[tuple[float, float, float]], rotation: str
) -> list[tuple[float, float, float]]:
    """Apply a proper right-handed (det=+1) print-orientation rotation."""
    if rotation == "none":
        return vertices
    if rotation == "rot_z90":
        return [(y, -x, z) for x, y, z in vertices]
    if rotation == "rot_x180":
        return [(x, -y, -z) for x, y, z in vertices]
    if rotation == "rot_ymin_to_zmin":
        return [(z, x, y) for x, y, z in vertices]
    if rotation == "rot_ymax_to_zmin":
        return [(z, -x, -y) for x, y, z in vertices]
    raise ValueError(f"Unsupported rotation: {rotation}")


def _center_mesh(
    vertices: list[tuple[float, float, float]],
    triangles: list[tuple[int, int, int]],
) -> MeshData:
    xs = [v[0] for v in vertices]
    ys = [v[1] for v in vertices]
    zs = [v[2] for v in vertices]
    xmin, xmax = min(xs), max(xs)
    ymin, ymax = min(ys), max(ys)
    zmin, zmax = min(zs), max(zs)
    cx = (xmin + xmax) / 2.0
    cy = (ymin + ymax) / 2.0
    cz = (zmin + zmax) / 2.0
    centered = [(x - cx, y - cy, z - cz) for x, y, z in vertices]
    return MeshData(centered, triangles, xmax - xmin, ymax - ymin, zmax - zmin)


def _split_connected_components(
    vertices: list[tuple[float, float, float]],
    triangles: list[tuple[int, int, int]],
) -> list[tuple[list[tuple[float, float, float]], list[tuple[int, int, int]]]]:
    """Split disconnected STL solids via Union-Find, sorted left-to-right by XMin."""
    n = len(vertices)
    parent = list(range(n))

    def _find(a: int) -> int:
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def _union(a: int, b: int) -> None:
        ra, rb = _find(a), _find(b)
        if ra != rb:
            parent[rb] = ra

    for a, b, c in triangles:
        _union(a, b)
        _union(b, c)

    groups: dict[int, list[tuple[int, int, int]]] = {}
    for tri in triangles:
        groups.setdefault(_find(tri[0]), []).append(tri)

    components: list[tuple[float, list[tuple[float, float, float]], list[tuple[int, int, int]]]] = []
    for tris in groups.values():
        remap: dict[int, int] = {}
        sub_verts: list[tuple[float, float, float]] = []
        sub_tris: list[tuple[int, int, int]] = []
        for tri in tris:
            new_idx = []
            for vi in tri:
                ni = remap.get(vi)
                if ni is None:
                    ni = len(sub_verts)
                    sub_verts.append(vertices[vi])
                    remap[vi] = ni
                new_idx.append(ni)
            sub_tris.append((new_idx[0], new_idx[1], new_idx[2]))
        xmin = min(v[0] for v in sub_verts)
        components.append((xmin, sub_verts, sub_tris))

    components.sort(key=lambda item: item[0])
    return [(v, t) for _, v, t in components]


def _spec_brim(spec: PartSpec, mode: str) -> tuple[str, float, float | None]:
    role_map = {
        "Enclosure_Base": "shell",
        "Enclosure_Mid": "shell",
        "Enclosure_Lid": "shell",
        "Dovetail_Key_Bayonet": "d1_key",
        "Dovetail_Bayonet_CamPin": "d1_cam_pin",
        "Rigid_Foot": "tpu_foot",
        "Standoff_20mm": "s2_standoff",
        "Standoff_15mm": "s2_standoff",
        "Locking_Plug": "s2_locking_plug",
        "TPU_Foot": "tpu_foot",
    }
    role = role_map.get(spec.name)
    if role is not None:
        bt, bw, bg = get_brim_rule(role, mode=mode)
        return (bt, bw, None if bw <= 0.0 else bg)
    return (spec.brim_type, spec.brim_width, spec.brim_object_gap)


def _assert_key_flat(name: str, mesh: MeshData) -> None:
    """Assert wide chamfered dovetail base is flat on Z=0 and narrow (<= 7.80 mm) face is up (+Z)."""
    zs = [v[2] for v in mesh.vertices]
    zmin, zmax = min(zs), max(zs)
    y_bot = [v[1] for v in mesh.vertices if abs(v[2] - zmin) < 0.05]
    y_top = [v[1] for v in mesh.vertices if abs(v[2] - zmax) < 0.05]
    w_bot = (max(y_bot) - min(y_bot)) if y_bot else 0.0
    w_top = (max(y_top) - min(y_top)) if y_top else 0.0
    assert w_bot >= 9.50 and mesh.dy >= 10.50, (
        f"{name}: wide bottom face expected >= 9.50 mm (dy >= 10.50 mm), got w_bot={w_bot:.2f}, dy={mesh.dy:.2f}"
    )
    assert w_top <= 7.80 and w_bot > w_top + 1.50, (
        f"{name}: narrow top face expected <= 7.80 mm, got w_bot={w_bot:.2f}, w_top={w_top:.2f}"
    )


def _load_meshes(stl_dir: Path) -> dict[str, MeshData]:
    cache_raw: dict[str, tuple[list[tuple[float, float, float]], list[tuple[int, int, int]]]] = {}
    cache_split: dict[str, list[tuple[list[tuple[float, float, float]], list[tuple[int, int, int]]]]] = {}
    meshes: dict[str, MeshData] = {}

    for spec in PART_SPECS:
        stl_path = stl_dir / f"{spec.stl_stem}.stl"
        if spec.stl_stem not in cache_raw:
            cache_raw[spec.stl_stem] = _read_stl_raw(stl_path)
        verts, tris = cache_raw[spec.stl_stem]
        if spec.split_component is not None:
            if spec.stl_stem not in cache_split:
                cache_split[spec.stl_stem] = _split_connected_components(verts, tris)
            parts = cache_split[spec.stl_stem]
            if not (0 <= spec.split_component < len(parts)):
                raise RuntimeError(
                    f"Component index {spec.split_component} out of range for {stl_path.name} ({len(parts)} parts)"
                )
            verts, tris = parts[spec.split_component]
        mesh = _center_mesh(_rotate_verts(verts, spec.rotation), tris)
        if spec.assert_key_flat:
            _assert_key_flat(spec.name, mesh)
        meshes[spec.name] = mesh
    return meshes


def _verify_plate_layout(meshes: dict[str, MeshData], mode: str = "pla") -> None:
    """Assert zero 2D overlaps (including brims + margin) and safe X1C bed bounds."""
    plate_boxes: dict[int, list[tuple[str, float, float, float, float]]] = {1: [], 2: [], 3: []}
    for spec in PART_SPECS:
        mesh = meshes[spec.name]
        bt, bw, _ = _spec_brim(spec, mode)
        pad = bw if bt != "no_brim" else 0.0
        for idx, (cx, cy) in enumerate(spec.positions):
            x0 = cx - mesh.dx / 2.0 - pad
            x1 = cx + mesh.dx / 2.0 + pad
            y0 = cy - mesh.dy / 2.0 - pad
            y1 = cy + mesh.dy / 2.0 + pad
            assert x0 >= SAFE_X_MIN and x1 <= SAFE_X_MAX, (
                f"P{spec.plate} {spec.name}[{idx}] X=[{x0:.2f}, {x1:.2f}] outside [{SAFE_X_MIN}, {SAFE_X_MAX}]"
            )
            assert y0 >= SAFE_Y_MIN and y1 <= SAFE_Y_MAX, (
                f"P{spec.plate} {spec.name}[{idx}] Y=[{y0:.2f}, {y1:.2f}] outside [{SAFE_Y_MIN}, {SAFE_Y_MAX}]"
            )
            assert not (x0 < 18.0 and y0 < 28.0), f"{spec.name}[{idx}] enters X1C cutter zone"
            for other, ox0, ox1, oy0, oy1 in plate_boxes[spec.plate]:
                overlap_x = min(x1, ox1) - max(x0, ox0)
                overlap_y = min(y1, oy1) - max(y0, oy0)
                assert overlap_x <= -MIN_PART_GAP_MM or overlap_y <= -MIN_PART_GAP_MM, (
                    f"Plate {spec.plate} insufficient clearance ({overlap_x:.2f} x {overlap_y:.2f} mm) between "
                    f"{spec.name}[{idx}] and {other}"
                )
            plate_boxes[spec.plate].append((f"{spec.name}[{idx}]", x0, x1, y0, y1))


def _encode_png(width: int, height: int, rgb_buf: bytearray) -> bytes:
    """Encode an RGB bytearray into a valid PNG using stdlib zlib."""
    def _chunk(tag: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + tag
            + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    stride = width * 3
    raw_rows = bytearray()
    for y in range(height):
        raw_rows.append(0)
        start = y * stride
        raw_rows.extend(rgb_buf[start : start + stride])

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    idat = zlib.compress(bytes(raw_rows), level=6)
    return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")


def _render_plate_png(plate: int, size: int, meshes: dict[str, MeshData], mode: str = "pla") -> bytes:
    """Render a top-down Bambu Studio bed-grid thumbnail for `plate`."""
    bg = (240, 244, 248)
    grid_c = (218, 224, 232)
    border_c = (150, 162, 178)
    brim_fill = (206, 220, 232)
    brim_edge = (130, 146, 164)

    buf = bytearray(bg * (size * size))

    def _set_px(px: int, py: int, col: tuple[int, int, int]) -> None:
        if 0 <= px < size and 0 <= py < size:
            idx = (py * size + px) * 3
            buf[idx] = col[0]
            buf[idx + 1] = col[1]
            buf[idx + 2] = col[2]

    def _fill_rect(
        x0_mm: float, y0_mm: float, x1_mm: float, y1_mm: float,
        fill: tuple[int, int, int], edge: tuple[int, int, int],
    ) -> None:
        px0 = max(0, min(size - 1, int(round(x0_mm / PLATE_SIZE_MM * (size - 1)))))
        px1 = max(0, min(size - 1, int(round(x1_mm / PLATE_SIZE_MM * (size - 1)))))
        py0 = max(0, min(size - 1, int(round((1.0 - y1_mm / PLATE_SIZE_MM) * (size - 1)))))
        py1 = max(0, min(size - 1, int(round((1.0 - y0_mm / PLATE_SIZE_MM) * (size - 1)))))
        for py in range(py0, py1 + 1):
            is_y_edge = py == py0 or py == py1
            for px in range(px0, px1 + 1):
                c = edge if (is_y_edge or px == px0 or px == px1) else fill
                _set_px(px, py, c)

    for mm in range(32, 256, 32):
        g = int(round(mm / PLATE_SIZE_MM * (size - 1)))
        for k in range(size):
            _set_px(g, k, grid_c)
            _set_px(k, g, grid_c)

    for k in range(size):
        _set_px(k, 0, border_c)
        _set_px(k, size - 1, border_c)
        _set_px(0, k, border_c)
        _set_px(size - 1, k, border_c)

    for spec in PART_SPECS:
        bt, bw, _ = _spec_brim(spec, mode)
        if spec.plate != plate or bt == "no_brim" or bw <= 0:
            continue
        mesh = meshes[spec.name]
        for cx, cy in spec.positions:
            _fill_rect(
                cx - mesh.dx / 2.0 - bw,
                cy - mesh.dy / 2.0 - bw,
                cx + mesh.dx / 2.0 + bw,
                cy + mesh.dy / 2.0 + bw,
                brim_fill,
                brim_edge,
            )

    for spec in PART_SPECS:
        if spec.plate != plate:
            continue
        mesh = meshes[spec.name]
        fill = EXTRUDER_COLORS[spec.extruder]
        edge = (max(0, fill[0] - 48), max(0, fill[1] - 48), max(0, fill[2] - 48))
        for cx, cy in spec.positions:
            _fill_rect(
                cx - mesh.dx / 2.0,
                cy - mesh.dy / 2.0,
                cx + mesh.dx / 2.0,
                cy + mesh.dy / 2.0,
                fill,
                edge,
            )

    return _encode_png(size, size, buf)


def _object_model_xml(obj_index: int, mesh: MeshData) -> str:
    part_id = 2 * obj_index - 1
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<model unit="millimeter" xml:lang="en-US" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02" xmlns:BambuStudio="http://schemas.bambulab.com/package/2021" xmlns:p="http://schemas.microsoft.com/3dmanufacturing/production/2015/06" requiredextensions="p">',
        ' <metadata name="BambuStudio:3mfVersion">1</metadata>',
        " <resources>",
        f'  <object id="{part_id}" p:UUID="{_det_uuid(f"mesh.{obj_index}")}" type="model">',
        "   <mesh>",
        "    <vertices>",
    ]
    lines.extend(f'     <vertex x="{x:.6f}" y="{y:.6f}" z="{z:.6f}"/>' for x, y, z in mesh.vertices)
    lines.append("    </vertices>")
    lines.append("    <triangles>")
    lines.extend(
        f'     <triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in mesh.triangles
    )
    lines.extend([
        "    </triangles>",
        "   </mesh>",
        "  </object>",
        " </resources>",
        "</model>",
        "",
    ])
    return "\n".join(lines)


def _root_model_xml(title: str, meshes: dict[str, MeshData]) -> str:
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<model unit="millimeter" xml:lang="en-US" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02" xmlns:BambuStudio="http://schemas.bambulab.com/package/2021" xmlns:p="http://schemas.microsoft.com/3dmanufacturing/production/2015/06" requiredextensions="p">',
        f' <metadata name="Application">{APP_VERSION}</metadata>',
        ' <metadata name="BambuStudio:3mfVersion">1</metadata>',
        ' <metadata name="Copyright"></metadata>',
        f' <metadata name="CreationDate">{CREATION_DATE}</metadata>',
        ' <metadata name="Description"></metadata>',
        ' <metadata name="Designer">Plopli</metadata>',
        ' <metadata name="DesignerCover"></metadata>',
        ' <metadata name="DesignerUserId"></metadata>',
        ' <metadata name="License">CC BY-NC-SA 4.0</metadata>',
        f' <metadata name="ModificationDate">{DEFAULT_DATE}</metadata>',
        ' <metadata name="Origin"></metadata>',
        ' <metadata name="ProfileCover"></metadata>',
        ' <metadata name="ProfileDescription"></metadata>',
        ' <metadata name="ProfileTitle"></metadata>',
        ' <metadata name="Thumbnail_Middle">/Metadata/plate_1.png</metadata>',
        ' <metadata name="Thumbnail_Small">/Metadata/plate_1_small.png</metadata>',
        f' <metadata name="Title">{title}</metadata>',
        " <resources>",
    ]
    for obj_index in range(1, len(PART_SPECS) + 1):
        wrap_id = 2 * obj_index
        part_id = 2 * obj_index - 1
        lines.extend([
            f'  <object id="{wrap_id}" p:UUID="{_det_uuid(f"wrap.{obj_index}")}" type="model">',
            "   <components>",
            f'    <component p:path="/3D/Objects/object_{obj_index}.model" objectid="{part_id}" p:UUID="{_det_uuid(f"comp.{obj_index}")}" transform="1 0 0 0 1 0 0 0 1 0 0 0"/>',
            "   </components>",
            "  </object>",
        ])
    lines.append(" </resources>")
    lines.append(f' <build p:UUID="{_det_uuid("build")}">')
    for obj_index, spec in enumerate(PART_SPECS, start=1):
        wrap_id = 2 * obj_index
        mesh = meshes[spec.name]
        z_center = mesh.dz / 2.0
        x_offset, y_offset = plate_world_origin(spec.plate, PLATE_SIZE_MM, total_plates=3)
        for inst_idx, (cx, cy) in enumerate(spec.positions):
            lines.append(
                f'  <item objectid="{wrap_id}" p:UUID="{_det_uuid(f"item.{obj_index}.{inst_idx}")}" '
                f'transform="1 0 0 0 1 0 0 0 1 {cx + x_offset:.6f} {cy + y_offset:.6f} {z_center:.6f}" printable="1"/>'
            )
    lines.extend([" </build>", "</model>", ""])
    return "\n".join(lines)


def _model_rels_xml(obj_count: int) -> str:
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">',
    ]
    for idx in range(1, obj_count + 1):
        lines.append(
            f' <Relationship Target="/3D/Objects/object_{idx}.model" Id="rel-{idx}" '
            'Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>'
        )
    lines.extend(["</Relationships>", ""])
    return "\n".join(lines)


def _model_settings_xml(plate1_name: str, meshes: dict[str, MeshData], mode: str = "pla") -> str:
    lines = ['<?xml version="1.0" encoding="UTF-8"?>', "<config>"]
    for obj_index, spec in enumerate(PART_SPECS, start=1):
        wrap_id = 2 * obj_index
        part_id = 2 * obj_index - 1
        mesh = meshes[spec.name]
        face_count = len(mesh.triangles)
        ox, oy, oz = mesh.dx / 2.0, mesh.dy / 2.0, mesh.dz / 2.0
        bt, bw, bg = _spec_brim(spec, mode)

        lines.extend([
            f'  <object id="{wrap_id}">',
            f'    <metadata key="name" value="{spec.name}"/>',
            f'    <metadata key="brim_type" value="{bt}"/>',
        ])
        if bg is not None:
            lines.append(f'    <metadata key="brim_object_gap" value="{bg:g}"/>')
        if bw > 0:
            lines.append(f'    <metadata key="brim_width" value="{bw:g}"/>')
        lines.append(f'    <metadata key="extruder" value="{spec.extruder}"/>')
        if spec.wall_loops is not None:
            lines.append(f'    <metadata key="wall_loops" value="{spec.wall_loops}"/>')
        if spec.tpu_slow_speed is not None:
            spd = spec.tpu_slow_speed
            lines.extend([
                f'    <metadata key="inner_wall_speed" value="{spd}"/>',
                f'    <metadata key="outer_wall_speed" value="{spd}"/>',
                f'    <metadata key="sparse_infill_speed" value="{spd}"/>',
                f'    <metadata key="internal_solid_infill_speed" value="{spd}"/>',
                f'    <metadata key="top_surface_speed" value="{spd}"/>',
            ])
        lines.extend([
            f'    <metadata face_count="{face_count}"/>',
            f'    <part id="{part_id}" subtype="normal_part" uuid="{_det_uuid(f"partmeta.{obj_index}")}">',
            f'      <metadata key="name" value="{spec.name}"/>',
            f'      <metadata key="matrix" value="1 0 0 {ox:.6f} 0 1 0 {oy:.6f} 0 0 1 {oz:.6f} 0 0 0 1"/>',
            f'      <metadata key="source_file" value="{spec.stl_stem}.stl"/>',
            '      <metadata key="source_object_id" value="0"/>',
            '      <metadata key="source_volume_id" value="0"/>',
            f'      <metadata key="source_offset_x" value="{ox:.6f}"/>',
            f'      <metadata key="source_offset_y" value="{oy:.6f}"/>',
            f'      <metadata key="source_offset_z" value="{oz:.6f}"/>',
            f'      <mesh_stat face_count="{face_count}" edges_fixed="0" degenerate_facets="0" facets_removed="0" facets_reversed="0" backwards_edges="0"/>',
            "    </part>",
            "  </object>",
        ])

    identify_id = 100
    for plate_id, plate_name in (
        (1, f"{plate1_name} - Shells"),
        (2, f"{plate1_name} - S2 Collets, D1 Keys and Cam Pins"),
        (3, "Flexible Feet (95A TPU)"),
    ):
        lines.extend([
            "  <plate>",
            f'    <metadata key="plater_id" value="{plate_id}"/>',
            f'    <metadata key="plater_name" value="{plate_name}"/>',
            '    <metadata key="locked" value="false"/>',
            '    <metadata key="filament_map_mode" value="Auto For Flush"/>',
            '    <metadata key="filament_maps" value="1 1 1"/>',
            '    <metadata key="filament_volume_maps" value="0 0 0"/>',
            f'    <metadata key="thumbnail_file" value="Metadata/plate_{plate_id}.png"/>',
            f'    <metadata key="thumbnail_no_light_file" value="Metadata/plate_no_light_{plate_id}.png"/>',
            f'    <metadata key="top_file" value="Metadata/top_{plate_id}.png"/>',
            f'    <metadata key="pick_file" value="Metadata/pick_{plate_id}.png"/>',
        ])
        for obj_index, spec in enumerate(PART_SPECS, start=1):
            if spec.plate != plate_id:
                continue
            wrap_id = 2 * obj_index
            for inst_idx in range(len(spec.positions)):
                lines.extend([
                    "    <model_instance>",
                    f'      <metadata key="object_id" value="{wrap_id}"/>',
                    f'      <metadata key="instance_id" value="{inst_idx}"/>',
                    f'      <metadata key="identify_id" value="{identify_id}"/>',
                    "    </model_instance>",
                ])
                identify_id += 1
        lines.append("  </plate>")

    lines.append("  <assemble>")
    for obj_index, spec in enumerate(PART_SPECS, start=1):
        wrap_id = 2 * obj_index
        for inst_idx in range(len(spec.positions)):
            lines.append(
                f'    <assemble_item object_id="{wrap_id}" instance_id="{inst_idx}" '
                'transform="1 0 0 0 1 0 0 0 1 0 0 0" offset="0 0 0"/>'
            )
    lines.extend(["  </assemble>", "</config>", ""])
    return "\n".join(lines)


def _layer_config_ranges_xml() -> str:
    lines = ['<?xml version="1.0" encoding="utf-8"?>', "<objects>"]
    for obj_index, spec in enumerate(PART_SPECS, start=1):
        if spec.slow_pin_z_range is None:
            continue
        z0, z1 = spec.slow_pin_z_range
        lines.extend([
            f' <object id="{obj_index}">',
            f'  <range min_z="{z0:.2f}" max_z="{z1:.2f}">',
            '   <option opt_key="extruder">0</option>',
            '   <option opt_key="inner_wall_speed">20</option>',
            '   <option opt_key="layer_height">0.2</option>',
            '   <option opt_key="outer_wall_speed">15</option>',
            "  </range>",
            " </object>",
        ])
    lines.extend(["</objects>", ""])
    return "\n".join(lines)


def _cut_information_xml(obj_count: int) -> str:
    lines = ['<?xml version="1.0" encoding="utf-8"?>', "<objects>"]
    for idx in range(1, obj_count + 1):
        lines.extend([
            f' <object id="{idx}">',
            '  <cut_id id="0" check_sum="1" connectors_cnt="0"/>',
            " </object>",
        ])
    lines.extend(["</objects>", ""])
    return "\n".join(lines)


def _plate_json(plate_id: int, meshes: dict[str, MeshData]) -> str:
    bbox_objects = []
    all_x0: list[float] = []
    all_y0: list[float] = []
    all_x1: list[float] = []
    all_y1: list[float] = []
    filament_ids_set: set[int] = set()

    for obj_index, spec in enumerate(PART_SPECS, start=1):
        if spec.plate != plate_id:
            continue
        wrap_id = 2 * obj_index
        mesh = meshes[spec.name]
        filament_ids_set.add(spec.extruder - 1)
        for cx, cy in spec.positions:
            x0 = round(cx - mesh.dx / 2.0, 5)
            y0 = round(cy - mesh.dy / 2.0, 5)
            x1 = round(cx + mesh.dx / 2.0, 5)
            y1 = round(cy + mesh.dy / 2.0, 5)
            all_x0.append(x0)
            all_y0.append(y0)
            all_x1.append(x1)
            all_y1.append(y1)
            bbox_objects.append({
                "area": round(mesh.dx * mesh.dy, 4),
                "bbox": [x0, y0, x1, y1],
                "id": wrap_id,
                "layer_height": 0.2,
                "name": spec.name,
            })

    filament_ids = sorted(filament_ids_set)
    colors_hex = {0: "#2E86AB", 1: "#F6AE2D", 2: "#2F2F2F"}
    payload = {
        "bbox_all": [min(all_x0), min(all_y0), max(all_x1), max(all_y1)],
        "bbox_objects": bbox_objects,
        "bed_type": "textured_plate",
        "filament_colors": [colors_hex[fid] for fid in filament_ids],
        "filament_ids": filament_ids,
        "first_extruder": filament_ids[0],
        "first_layer_time": 0.0,
        "is_seq_print": False,
        "nozzle_diameter": 0.4,
        "version": 2,
    }
    return json.dumps(payload, separators=(",", ":"))


def _rebuild_3mf(
    dest_path: Path,
    title: str,
    plate1_name: str,
    meshes: dict[str, MeshData],
    thumbs: dict[str, bytes],
    mode: str = "pla",
) -> None:
    preserved_files = (
        "[Content_Types].xml",
        "_rels/.rels",
        "Metadata/project_settings.config",
        "Metadata/slice_info.config",
    )
    with zipfile.ZipFile(dest_path, "r") as zin:
        preserved = {name: zin.read(name) for name in preserved_files}
    if mode != "pla":
        preserved["Metadata/project_settings.config"] = patch_engineering_project_settings(
            preserved["Metadata/project_settings.config"], polymer=mode, preserve_tpu_slot=True
        )
    else:
        preserved["Metadata/project_settings.config"] = enforce_solid_walls_project_settings(
            preserved["Metadata/project_settings.config"]
        )

    fil_seq = json.dumps({
        f"plate_{pid}": {
            "nozzle_sequence": [0],
            "optimal_assignment": [0, 0, 0],
            "sequence": sorted({spec.extruder for spec in PART_SPECS if spec.plate == pid}),
        }
        for pid in (1, 2, 3)
    }, separators=(",", ":"))

    tmp_path = dest_path.with_suffix(".3mf.tmp")
    with zipfile.ZipFile(tmp_path, "w", compression=zipfile.ZIP_DEFLATED) as zout:
        for name, data in preserved.items():
            zout.writestr(name, data)

        zout.writestr("Metadata/filament_sequence.json", fil_seq)
        zout.writestr("3D/_rels/3dmodel.model.rels", _model_rels_xml(len(PART_SPECS)))
        zout.writestr("3D/3dmodel.model", _root_model_xml(title, meshes))

        for obj_index, spec in enumerate(PART_SPECS, start=1):
            zout.writestr(f"3D/Objects/object_{obj_index}.model", _object_model_xml(obj_index, meshes[spec.name]))

        zout.writestr("Metadata/model_settings.config", _model_settings_xml(plate1_name, meshes, mode=mode))
        zout.writestr("Metadata/layer_config_ranges.xml", _layer_config_ranges_xml())
        zout.writestr("Metadata/cut_information.xml", _cut_information_xml(len(PART_SPECS)))
        for pid in (1, 2, 3):
            zout.writestr(f"Metadata/plate_{pid}.json", _plate_json(pid, meshes))

        for name, png_bytes in thumbs.items():
            zout.writestr(name, png_bytes)

    os.replace(tmp_path, dest_path)


def main() -> int:
    proj_dir = Path(__file__).resolve().parent
    meshes = _load_meshes(proj_dir / "stl")

    for filename, title, plate1_name in TARGET_3MFS:
        mode = "asa" if "Engineering" in filename else "pla"
        _verify_plate_layout(meshes, mode=mode)
        thumbs: dict[str, bytes] = {}
        for pid in (1, 2, 3):
            p_512 = _render_plate_png(pid, 512, meshes, mode=mode)
            p_128 = _render_plate_png(pid, 128, meshes, mode=mode)
            thumbs[f"Metadata/plate_{pid}.png"] = p_512
            thumbs[f"Metadata/plate_{pid}_small.png"] = p_128
            thumbs[f"Metadata/plate_no_light_{pid}.png"] = p_512
            thumbs[f"Metadata/top_{pid}.png"] = p_512
            thumbs[f"Metadata/pick_{pid}.png"] = p_128
        dest = proj_dir / filename
        _rebuild_3mf(dest, title, plate1_name, meshes, thumbs, mode=mode)
        if mode == "pla":
            role_map = {
                "Enclosure_Base": "shell",
                "Enclosure_Mid": "shell",
                "Enclosure_Lid": "shell",
                "Dovetail_Key_Bayonet": "d1_key",
                "Dovetail_Bayonet_CamPin": "d1_cam_pin",
                "Rigid_Foot": "tpu_foot",
                "Standoff_20mm": "s2_standoff",
                "Standoff_15mm": "s2_standoff",
                "Locking_Plug": "s2_locking_plug",
                "TPU_Foot": "tpu_foot",
            }
            res = patch_3mf_pla_engineering_plate(dest, dest, role_map=role_map)
            print(f"  PLA Eng Plate patched: brim_ears={res['brim_ears_objects']} min_y={res['min_y_with_brim_mm']} notices={res['notices']}")
        print(f"Updated 3MF: {dest.name} ({dest.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

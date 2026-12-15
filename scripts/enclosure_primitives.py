"""Reusable FreeCAD parametric primitives with proven FDM non-binding tolerances."""

from __future__ import annotations

import math
import os
from pathlib import Path
from typing import Any, Sequence

import FreeCAD
import Mesh
import Part

# ---------------------------------------------------------------------------
# Material Profiles (2026-12-15 Rev 4 Production-Locked Cross-Polymer Standard)
# ---------------------------------------------------------------------------
DEFAULT_MATERIAL_PROFILE = "pla_hw"

_REV4_UNIVERSAL_PARAMS: dict[str, Any] = {
    # External sliding dovetail key (inside canonical 12.00 <-> 8.00 mm, dx=5.00 mm wing)
    "dovetail_w_outer_key": 11.40,
    "dovetail_w_inner_key": 7.64,
    "dovetail_tol_k": 0.30,             # 0.4000 exact flank slope (4.70 mm thick)
    "dovetail_tol_y": 0.30,
    "dovetail_chamfer": 0.80,
    "dovetail_bed_chamfer": 0.35,       # Continuous Z=0 bed-edge chamfer
    # Rev 4 Canonical D1 — Flat-Printed Quarter-Turn Bayonet Cam Lock
    "bayonet_wing_mouth_bevel": 0.40,
    "bayonet_key_w_outer": 11.40,
    "bayonet_key_w_inner": 7.64,
    "bayonet_key_tol_k": 0.30,
    "bayonet_key_tol_y": 0.30,          # 4.70 mm thick key (0.4000 exact flank slope)
    "bayonet_key_chamfer": 0.80,
    "bayonet_key_bed_chamfer": 0.35,    # Continuous Z=0 bed-edge chamfer
    "bayonet_boss_th": 4.60,            # 2.40 mm wall + 2.20 mm 45-deg corbeled boss
    "bayonet_bridge_th": 1.80,
    "bayonet_cam_ramp": 0.35,           # 1.80 -> 2.15 mm progressive bridge ramp
    "bayonet_cavity_d": 5.40,
    "bayonet_cavity_depth": 2.00,
    "bayonet_backing_th": 0.80,
    "bayonet_slot_w": 2.50,
    "bayonet_slot_l": 4.30,
    "bayonet_slot_corner_r": 0.50,
    "bayonet_key_pocket_d": 5.70,
    "bayonet_key_pocket_depth": 1.60,
    "bayonet_pin_th": 1.60,
    "bayonet_pin_bed_chamfer": 0.25,
    "bayonet_pin_head_w": 5.00,
    "bayonet_pin_head_tip_ch": 0.35,
    "bayonet_pin_head_d": 1.50,
    "bayonet_pin_shaft_w": 1.50,
    "bayonet_pin_shaft_ch": 0.25,
    "bayonet_pin_lug_w": 3.80,
    "bayonet_pin_lug_tip_ch": 0.25,
    "bayonet_pin_lug_d": 1.60,
    "bayonet_pin_neck_len": 5.60,       # Locked N3 neck length
    # Rev 4 Canonical Hardened S2 — 3-Jaw Compliant Collet & Universal Beaded Pin
    "standoff_bore_r": 1.225,           # Dia 2.45 mm collet throat
    "standoff_funnel_r": 1.725,         # Dia 3.45 mm x 0.50 mm inner funnel
    "standoff_funnel_h": 0.50,
    "standoff_sock_depth": 6.00,
    "standoff_pin_r": 1.10,             # Dia 2.20 mm core (Dia 2.45 mm bead)
    "standoff_pin_tip_r": 0.65,         # Dia 1.30 mm tip
    "standoff_pin_cone_h": 1.20,
    "standoff_collar_r": 1.10,          # 0.00 mm clean shoulder step (<= Dia 2.48 mm)
    "standoff_collar_h": 0.00,
    "standoff_pin_engage": 4.20,
    "lid_bore_r": 1.50,
    "collet_ped_r": 3.20,               # Dia 6.40 mm Base pedestal
    "collet_standoff_r": 3.00,          # Dia 6.00 mm stacking standoff
    "collet_sock_depth": 6.00,
    "collet_slot_w": 0.60,
    "collet_slot_depth": 4.80,
    "collet_relief_hole_d": 1.10,
    "collet_outer_chamfer": 0.35,
    "collet_funnel_d": 3.45,
    "collet_funnel_h": 0.50,
    "collet_throat_d": 2.45,
    "collet_throat_len": 0.80,
    "collet_expand_h": 0.30,
    "collet_cavity_d": 2.75,
    "collet_pin_core_d": 2.20,
    "collet_pin_bead_d": 2.45,
    "collet_pin_bead_center": 3.40,
    "collet_pin_bead_span": 1.60,
    "collet_pin_len": 5.80,
    "collet_pin_tip_d": 1.30,
    "collet_pin_tip_cone_h": 1.20,
    "collet_pin_collar_max_r": 1.24,    # Dia 2.48 mm strict M2.5 guardrail
    "collet_plug_cap_r": 2.80,          # Dia 5.60 x 2.00 mm cap
    "collet_plug_cap_h": 2.00,
}
_REV3_SHARED_PARAMS = _REV4_UNIVERSAL_PARAMS  # Backward-compatible alias

# Retired 2026-12-04 straight cylindrical friction-pin constants (opt-in legacy compatibility only)
_LEGACY_STRAIGHT_PIN_KEYS: dict[str, Any] = {
    "dovetail_socket_bore_r": 1.40,     # Dia 2.80 mm blind bore
    "dovetail_socket_funnel_r": 1.90,   # Dia 3.80 mm x 1.00 mm (45-deg) funnel
    "dovetail_socket_funnel_h": 1.00,
    "dovetail_socket_depth": 4.40,
    "dovetail_socket_backing": 1.00,
    "dovetail_key_bore_r": 1.45,        # Dia 2.90 mm (+0.10 mm oversize)
    "dovetail_key_funnel_r": 1.95,
    "dovetail_key_funnel_h": 1.00,
    "dovetail_pin_r": 1.25,             # Dia 2.50 mm shaft
    "dovetail_pin_shaft_len": 6.50,
    "dovetail_pin_tip_r": 0.75,
    "dovetail_pin_cone_h": 1.20,
    "dovetail_pin_collar_h": 0.40,
    "dovetail_pocket_w": 4.80,
    "dovetail_pocket_l": 8.00,
    "dovetail_pocket_d": 2.00,
    "dovetail_head_w": 4.40,
    "dovetail_head_th": 3.00,
    "dovetail_head_h": 2.00,
}

MATERIAL_PROFILES: dict[str, dict[str, Any]] = {
    "pla_hw": {
        "label": "PLA-HW (Rev 4 Production-Locked Cross-Polymer D1 + Hardened S2)",
        "calibrated": True,
        **_REV4_UNIVERSAL_PARAMS,
    },
    "engineering_polymer": {
        "label": "Engineering Polymer (PETG / ABS / ASA - Rev 4 Production-Locked D1 + Hardened S2)",
        "calibrated": True,
        **_REV4_UNIVERSAL_PARAMS,
    },
    "rev4_universal": {
        "label": "Rev 4 Production-Locked Cross-Polymer Standard (D1 Bayonet Cam + Hardened S2 Collet)",
        "calibrated": True,
        **_REV4_UNIVERSAL_PARAMS,
    },
    "rev3_universal": {
        "label": "Rev 3/4 Locked Cross-Polymer Standard (D1 Bayonet Cam + Hardened S2 Collet)",
        "calibrated": True,
        **_REV4_UNIVERSAL_PARAMS,
    },
    "legacy_pla_hw_2026_12_04": {
        "label": "DEPRECATED Legacy PLA-HW 2026-12-04 (Straight Friction Pins — Already-Printed Bases Only)",
        "calibrated": True,
        "dovetail_w_outer_key": 11.60,
        "dovetail_w_inner_key": 7.60,
        "dovetail_tol_k": 0.20,
        "dovetail_tol_y": 0.30,
        "dovetail_chamfer": 0.80,
        "standoff_bore_r": 1.40,
        "standoff_funnel_r": 1.90,
        "standoff_funnel_h": 1.00,
        "standoff_sock_depth": 6.00,
        "standoff_pin_r": 1.30,
        "standoff_pin_tip_r": 0.80,
        "standoff_pin_cone_h": 1.20,
        "standoff_collar_r": 1.34,
        "standoff_collar_h": 0.04,
        "standoff_pin_engage": 4.20,
        "lid_bore_r": 1.50,
        **_LEGACY_STRAIGHT_PIN_KEYS,
    },
}


def get_material_profile(material_profile: str = DEFAULT_MATERIAL_PROFILE) -> dict[str, Any]:
    """Return a copy of the named material tolerance profile (default `'pla_hw'`)."""
    if material_profile not in MATERIAL_PROFILES:
        valid = ", ".join(sorted(MATERIAL_PROFILES))
        raise ValueError(f"Unknown material_profile {material_profile!r}; expected one of: {valid}")
    return dict(MATERIAL_PROFILES[material_profile])


_ACTIVE_PROF = MATERIAL_PROFILES[DEFAULT_MATERIAL_PROFILE]

# Default FDM-calibrated mechanical constants (mm) — derived from active Rev 4 profile
DEFAULT_WALL_TH = 2.40          # 6 perimeters @ 0.40 mm nozzle
DEFAULT_CORNER_FILLET_R = 3.00  # Canonical outer vertical corner fillet radius
DEFAULT_PIN_EXT = 5.00          # Extension above top surface of each PCB
DEFAULT_PIN_R = float(_ACTIVE_PROF["standoff_pin_r"])             # 1.10 (Dia 2.20 mm core)
DEFAULT_COLLAR_R = float(_ACTIVE_PROF["standoff_collar_r"])       # 1.10 (Dia 2.20 mm <= 2.48 mm)
DEFAULT_COLLAR_H = float(_ACTIVE_PROF["standoff_collar_h"])       # 0.00 mm clean shoulder step
DEFAULT_PEDESTAL_R = 3.00       # Dia 6.00 mm (matches M2.5 keepout zone)
DEFAULT_SPACER_SOCK_R = float(_ACTIVE_PROF["standoff_bore_r"])    # 1.225 (Dia 2.45 mm throat)
DEFAULT_LID_BORE_R = float(_ACTIVE_PROF["lid_bore_r"])            # 1.50 (Dia 3.00 mm)
DEFAULT_FOOT_PEG_HOLE_DEPTH = 2.00  # Legacy param kept for signature compatibility
DEFAULT_FEMALE_BORE_R = float(_ACTIVE_PROF["standoff_bore_r"])    # 1.225 (Dia 2.45 mm throat)
DEFAULT_FEMALE_FUNNEL_R = float(_ACTIVE_PROF["standoff_funnel_r"])  # 1.725 (Dia 3.45 mm)
DEFAULT_FEMALE_FUNNEL_H = float(_ACTIVE_PROF["standoff_funnel_h"])  # 0.50 mm
DEFAULT_PIN_ENGAGE = float(_ACTIVE_PROF["standoff_pin_engage"])   # 4.20 mm
DEFAULT_STACK_COLLAR_R = float(_ACTIVE_PROF["standoff_collar_r"]) # 1.10 (Dia 2.20 mm)
DEFAULT_STACK_COLLAR_H = float(_ACTIVE_PROF["standoff_collar_h"]) # 0.00 mm
DEFAULT_STACK_TIP_R = float(_ACTIVE_PROF["standoff_pin_tip_r"])   # 0.65 (Dia 1.30 mm)
DEFAULT_STACK_CONE_H = float(_ACTIVE_PROF["standoff_pin_cone_h"]) # 1.20 mm
DEFAULT_DOVETAIL_TOL_K = float(_ACTIVE_PROF["dovetail_tol_k"])    # 0.30 (11.40 <-> 7.64 mm key)
DEFAULT_DOVETAIL_TOL_Y = float(_ACTIVE_PROF["dovetail_tol_y"])    # 0.30 mm
DEFAULT_DOVETAIL_CHAMFER = float(_ACTIVE_PROF["dovetail_chamfer"])  # 0.80 mm
M25_LEGACY_COLLAR_MAX_R = 1.34            # Legacy Dia 2.68 mm ceiling (2026-12-04 Bases only)
M25_REV3_PIN_COLLAR_MAX_R = 1.24          # Dia 2.48 mm Rev 3/4 strict M2.5 guardrail (<= Dia 2.45 mm bead)
M25_REV4_PIN_COLLAR_MAX_R = 1.24
M25_PCB_PASS_THROUGH_COLLAR_MAX_R = M25_REV4_PIN_COLLAR_MAX_R


def make_rounded_rect_prism(
    x0: float,
    x1: float,
    y0: float,
    y1: float,
    z0: float,
    z1: float,
    r: float = DEFAULT_CORNER_FILLET_R,
) -> Part.Shape:
    """Extrude a rectangular prism `[x0, x1] x [y0, y1] x [z0, z1]` with vertical corner fillets."""
    box = Part.makeBox(x1 - x0, y1 - y0, z1 - z0, FreeCAD.Vector(x0, y0, z0))
    if r <= 0:
        return box
    vert_edges = [
        e for e in box.Edges
        if abs(e.Vertexes[0].Point.x - e.Vertexes[1].Point.x) < 1e-4
        and abs(e.Vertexes[0].Point.y - e.Vertexes[1].Point.y) < 1e-4
    ]
    return box.makeFillet(r, vert_edges)


def _validate_pcb_collar(
    pin_r: float,
    collar_r: float,
    pcb_hole_r: float | None,
    material_profile: str = DEFAULT_MATERIAL_PROFILE,
) -> None:
    """Enforce zero PCB hole interference and the Rev 4 <= Dia 2.48 mm M2.5 root-collar guardrail."""
    if pcb_hole_r is None:
        return
    if pin_r >= pcb_hole_r:
        raise ValueError(
            f"pin_r ({pin_r}) must be < pcb_hole_r ({pcb_hole_r}) to avoid PCB hole collision"
        )
    if collar_r >= pcb_hole_r:
        raise ValueError(
            f"collar_r ({collar_r}) must be < pcb_hole_r ({pcb_hole_r}) to avoid PCB hole collision"
        )
    max_r = (
        M25_LEGACY_COLLAR_MAX_R
        if material_profile == "legacy_pla_hw_2026_12_04"
        else M25_PCB_PASS_THROUGH_COLLAR_MAX_R
    )
    if pcb_hole_r <= 1.38 and collar_r > max_r + 1e-6:
        raise ValueError(
            f"collar_r ({collar_r}) exceeds M2.5 pass-through limit ({max_r} mm / Dia {2.0 * max_r:.2f} mm)"
        )


def make_pin(
    x: float,
    y: float,
    z_shoulder: float,
    total_h: float,
    pin_r: float | None = None,
    collar_r: float | None = None,
    collar_h: float | None = None,
    tip_r: float | None = None,
    cone_h: float | None = None,
    pcb_hole_r: float | None = None,
    material_profile: str = DEFAULT_MATERIAL_PROFILE,
) -> Part.Shape:
    """Build a vertical locator pin with optional micro root collar and true truncated conical tip."""
    prof = get_material_profile(material_profile)
    pin_r = float(prof["standoff_pin_r"] if pin_r is None else pin_r)
    collar_r = float(prof["standoff_collar_r"] if collar_r is None else collar_r)
    collar_h = float(prof["standoff_collar_h"] if collar_h is None else collar_h)
    tip_r = float(prof["standoff_pin_tip_r"] if tip_r is None else tip_r)
    cone_h = float(prof["standoff_pin_cone_h"] if cone_h is None else cone_h)

    if total_h <= cone_h:
        raise ValueError(f"total_h ({total_h}) must exceed cone_h ({cone_h})")
    _validate_pcb_collar(pin_r, collar_r, pcb_hole_r, material_profile=material_profile)

    shaft_h = total_h - cone_h
    base_pt = FreeCAD.Vector(x, y, z_shoulder)
    z_axis = FreeCAD.Vector(0, 0, 1)

    shaft = Part.makeCylinder(pin_r, shaft_h, base_pt, z_axis)
    cone = Part.makeCone(
        pin_r,
        tip_r,
        cone_h,
        FreeCAD.Vector(x, y, z_shoulder + shaft_h),
        z_axis,
    )
    solid = shaft.fuse(cone)
    if collar_r > pin_r + 1e-4 and collar_h > 1e-4:
        collar = Part.makeCone(collar_r, pin_r, collar_h, base_pt, z_axis)
        solid = solid.fuse(collar)
    return solid


def make_female_pocket(
    x: float,
    y: float,
    z_open: float,
    depth: float,
    bore_r: float | None = None,
    funnel_r: float | None = None,
    funnel_h: float | None = None,
    overshoot: float = 0.10,
    material_profile: str = DEFAULT_MATERIAL_PROFILE,
) -> Part.Shape:
    """Build a boolean cutter for a blind mating socket with conical lead-in funnel."""
    prof = get_material_profile(material_profile)
    bore_r = float(prof["standoff_bore_r"] if bore_r is None else bore_r)
    funnel_r = float(prof["standoff_funnel_r"] if funnel_r is None else funnel_r)
    funnel_h = float(prof["standoff_funnel_h"] if funnel_h is None else funnel_h)

    if depth <= funnel_h:
        raise ValueError(f"Socket depth ({depth}) must exceed funnel_h ({funnel_h})")

    start_pt = FreeCAD.Vector(x, y, z_open - overshoot)
    z_axis = FreeCAD.Vector(0, 0, 1)
    bore = Part.makeCylinder(bore_r, depth + overshoot, start_pt, z_axis)
    funnel = Part.makeCone(funnel_r, bore_r, funnel_h, start_pt, z_axis)
    return bore.fuse(funnel)


def make_pedestal_and_pin(
    x: float,
    y: float,
    z_floor: float,
    standoff_h: float,
    pcb_th: float,
    pin_ext: float = DEFAULT_PIN_EXT,
    ped_r: float = DEFAULT_PEDESTAL_R,
    pin_r: float | None = None,
    collar_r: float | None = None,
    collar_h: float | None = None,
    tip_r: float | None = None,
    cone_h: float | None = None,
    pcb_hole_r: float | None = None,
    material_profile: str = DEFAULT_MATERIAL_PROFILE,
) -> Part.Shape:
    """Build a corner mounting pedestal plus locator pin extending `pin_ext` past the PCB."""
    z_shoulder = z_floor + standoff_h
    pedestal = Part.makeCylinder(
        ped_r,
        standoff_h,
        FreeCAD.Vector(x, y, z_floor),
        FreeCAD.Vector(0, 0, 1),
    )
    pin = make_pin(
        x,
        y,
        z_shoulder,
        total_h=pcb_th + pin_ext,
        pin_r=pin_r,
        collar_r=collar_r,
        collar_h=collar_h,
        tip_r=tip_r,
        cone_h=cone_h,
        pcb_hole_r=pcb_hole_r,
        material_profile=material_profile,
    )
    return pedestal.fuse(pin)


def make_standoff_spacer(
    height: float,
    lower_pin_ext: float = DEFAULT_PIN_EXT,
    upper_pcb_th: float = 1.50,
    upper_pin_ext: float = DEFAULT_PIN_EXT,
    body_r: float = DEFAULT_PEDESTAL_R,
    sock_r: float | None = None,
    funnel_r: float | None = None,
    sock_clearance: float = 1.80,
    pin_r: float | None = None,
    collar_r: float | None = None,
    collar_h: float | None = None,
    tip_r: float | None = None,
    cone_h: float | None = None,
    pcb_hole_r: float | None = None,
    material_profile: str = DEFAULT_MATERIAL_PROFILE,
) -> Part.Shape:
    """Build a stackable 3D-printable spacer with female bottom socket and male top pin."""
    sock_depth = lower_pin_ext + sock_clearance
    if sock_depth >= height - 2.0:
        raise ValueError(
            f"Spacer height ({height} mm) is too short for {sock_depth} mm blind socket; "
            "at least 2.0 mm solid core is required."
        )

    body = Part.makeCylinder(body_r, height, FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(0, 0, 1))
    cutter = make_female_pocket(
        0.0,
        0.0,
        0.0,
        depth=sock_depth,
        bore_r=sock_r,
        funnel_r=funnel_r,
        material_profile=material_profile,
    )
    pin = make_pin(
        0.0,
        0.0,
        height,
        total_h=upper_pcb_th + upper_pin_ext,
        pin_r=pin_r,
        collar_r=collar_r,
        collar_h=collar_h,
        tip_r=tip_r,
        cone_h=cone_h,
        pcb_hole_r=pcb_hole_r,
        material_profile=material_profile,
    )
    return body.cut(cutter).fuse(pin)


def add_lid_clamping_boss(
    lid_shape: Part.Shape,
    x: float,
    y: float,
    parting_z: float,
    lid_zmax: float,
    top_pin_ext: float = DEFAULT_PIN_EXT,
    boss_r: float = DEFAULT_PEDESTAL_R,
    bore_r: float | None = None,
    funnel_r: float | None = None,
    bore_clearance: float = 2.00,
    material_profile: str = DEFAULT_MATERIAL_PROFILE,
) -> Part.Shape:
    """Fuse a clamping pillar onto `lid_shape` and bore a non-binding mating socket."""
    prof = get_material_profile(material_profile)
    bore_r = float(prof["lid_bore_r"] if bore_r is None else bore_r)
    funnel_r = float(prof["standoff_funnel_r"] if funnel_r is None else funnel_r)

    pillar_h = lid_zmax - parting_z
    bore_depth = top_pin_ext + bore_clearance
    if bore_depth >= pillar_h - 1.5:
        raise ValueError(
            f"Lid pillar height ({pillar_h} mm) leaves insufficient solid roof anchor for {bore_depth} mm bore."
        )

    pillar = Part.makeCylinder(
        boss_r,
        pillar_h,
        FreeCAD.Vector(x, y, parting_z),
        FreeCAD.Vector(0, 0, 1),
    )
    cutter = make_female_pocket(
        x,
        y,
        parting_z,
        depth=bore_depth,
        bore_r=bore_r,
        funnel_r=funnel_r,
        material_profile=material_profile,
    )
    return lid_shape.fuse(pillar).cut(cutter)


def _dovetail_slot_half_widths(
    w_inner: float,
    w_outer: float,
    dx_wing: float,
    overshoot: float = 0.50,
) -> tuple[float, float, float]:
    """Compute extrapolated inner/outer slot half-widths preserving exact flank slope."""
    slope = (w_outer - w_inner) / (2.0 * dx_wing)
    if slope > 0:
        max_overshoot = ((w_inner / 2.0) - 0.20) / slope
        overshoot = min(overshoot, max(0.0, max_overshoot))
    half_in = (w_outer / 2.0) + slope * overshoot
    half_out = (w_inner / 2.0) - slope * overshoot
    return half_in, half_out, overshoot


def make_dovetail_wing(
    x_center: float,
    y_wall: float,
    side: int,
    z_wing_min: float,
    z_slot_min: float,
    z_top: float,
    w_wing_x: float = 22.0,
    dx_wing: float = 5.0,
    w_inner: float = 8.0,
    w_outer: float = 12.0,
    mouth_bevel: float = 0.40,
) -> Part.Shape:
    """Build a sliding dovetail track wing on the +Y (side=+1) or -Y (side=-1) wall."""
    if side not in (1, -1):
        raise ValueError("side must be +1 (Y+) or -1 (Y-)")

    wing_h = z_top - z_wing_min
    slot_h = z_top - z_slot_min + 1.0
    x_min = x_center - w_wing_x / 2.0
    y_box_start = y_wall if side == 1 else y_wall - dx_wing
    wing_box = Part.makeBox(w_wing_x, dx_wing, wing_h, FreeCAD.Vector(x_min, y_box_start, z_wing_min))

    half_in, half_out, overshoot = _dovetail_slot_half_widths(w_inner, w_outer, dx_wing)
    y_face_in = y_wall - overshoot * side
    y_face_out = y_wall + (dx_wing + overshoot) * side
    p1 = FreeCAD.Vector(x_center - half_in, y_face_in, z_slot_min)
    p2 = FreeCAD.Vector(x_center - half_out, y_face_out, z_slot_min)
    p3 = FreeCAD.Vector(x_center + half_out, y_face_out, z_slot_min)
    p4 = FreeCAD.Vector(x_center + half_in, y_face_in, z_slot_min)
    slot = Part.Face(Part.makePolygon([p1, p2, p3, p4, p1])).extrude(FreeCAD.Vector(0, 0, slot_h))
    wing = wing_box.cut(slot)

    if mouth_bevel > 0:
        slope = (w_outer - w_inner) / (2.0 * dx_wing)
        over = 0.40
        y0 = y_wall - side * over
        du = dx_wing + 2.0 * over
        z_root = z_top - mouth_bevel
        z_over = z_top + 0.20
        for sx in (-1.0, 1.0):
            x_in = x_center + sx * ((w_outer / 2.0) + slope * over)
            xz_pts = [
                FreeCAD.Vector(x_in, y0, z_root),
                FreeCAD.Vector(x_in + sx * mouth_bevel, y0, z_top),
                FreeCAD.Vector(x_in + sx * mouth_bevel, y0, z_over),
                FreeCAD.Vector(x_in - sx * 0.50, y0, z_over),
                FreeCAD.Vector(x_in - sx * 0.50, y0, z_root),
                FreeCAD.Vector(x_in, y0, z_root),
            ]
            # Extrude strictly parallel to flank -> pure Plane B-Rep (zero BSplines)
            extrude_vec = FreeCAD.Vector(-sx * slope * du, side * du, 0.0)
            wing = wing.cut(Part.Face(Part.makePolygon(xz_pts)).extrude(extrude_vec))
    return wing


def make_dovetail_wing_x(
    y_center: float,
    x_wall: float,
    side: int,
    z_wing_min: float,
    z_slot_min: float,
    z_top: float,
    w_wing_y: float = 22.0,
    dx_wing: float = 5.0,
    w_inner: float = 8.0,
    w_outer: float = 12.0,
    mouth_bevel: float = 0.40,
) -> Part.Shape:
    """Build a sliding dovetail track wing on the +X (side=+1) or -X (side=-1) wall."""
    if side not in (1, -1):
        raise ValueError("side must be +1 (X+) or -1 (X-)")

    wing_h = z_top - z_wing_min
    slot_h = z_top - z_slot_min + 1.0
    y_min = y_center - w_wing_y / 2.0
    x_box_start = x_wall if side == 1 else x_wall - dx_wing
    wing_box = Part.makeBox(dx_wing, w_wing_y, wing_h, FreeCAD.Vector(x_box_start, y_min, z_wing_min))

    half_in, half_out, overshoot = _dovetail_slot_half_widths(w_inner, w_outer, dx_wing)
    x_face_in = x_wall - overshoot * side
    x_face_out = x_wall + (dx_wing + overshoot) * side
    p1 = FreeCAD.Vector(x_face_in, y_center - half_in, z_slot_min)
    p2 = FreeCAD.Vector(x_face_out, y_center - half_out, z_slot_min)
    p3 = FreeCAD.Vector(x_face_out, y_center + half_out, z_slot_min)
    p4 = FreeCAD.Vector(x_face_in, y_center + half_in, z_slot_min)
    slot = Part.Face(Part.makePolygon([p1, p2, p3, p4, p1])).extrude(FreeCAD.Vector(0, 0, slot_h))
    wing = wing_box.cut(slot)

    if mouth_bevel > 0:
        slope = (w_outer - w_inner) / (2.0 * dx_wing)
        over = 0.40
        x0 = x_wall - side * over
        du = dx_wing + 2.0 * over
        z_root = z_top - mouth_bevel
        z_over = z_top + 0.20
        for sy in (-1.0, 1.0):
            y_in = y_center + sy * ((w_outer / 2.0) + slope * over)
            yz_pts = [
                FreeCAD.Vector(x0, y_in, z_root),
                FreeCAD.Vector(x0, y_in + sy * mouth_bevel, z_top),
                FreeCAD.Vector(x0, y_in + sy * mouth_bevel, z_over),
                FreeCAD.Vector(x0, y_in - sy * 0.50, z_over),
                FreeCAD.Vector(x0, y_in - sy * 0.50, z_root),
                FreeCAD.Vector(x0, y_in, z_root),
            ]
            extrude_vec = FreeCAD.Vector(side * du, -sy * slope * du, 0.0)
            wing = wing.cut(Part.Face(Part.makePolygon(yz_pts)).extrude(extrude_vec))
    return wing


def _apply_bottom_chamfer(shape: Part.Shape, chamfer: float) -> Part.Shape:
    """Apply a lead-in chamfer to horizontal Z=0 bottom edges when valid."""
    if chamfer <= 0:
        return shape
    bot_edges = [e for e in shape.Edges if abs(e.BoundBox.ZMin) < 0.01 and abs(e.BoundBox.ZMax) < 0.01]
    if not bot_edges:
        return shape
    try:
        return shape.makeChamfer(chamfer, bot_edges)
    except Exception as exc:
        print(f"Warning: skipping bottom chamfer ({exc})")
        return shape


def make_dovetail_key_single(
    height: float,
    w_inner: float = 8.0,
    w_outer: float = 12.0,
    dx_wing: float = 5.0,
    tol_k: float | None = None,
    tol_y: float | None = None,
    chamfer: float | None = None,
    material_profile: str = DEFAULT_MATERIAL_PROFILE,
) -> Part.Shape:
    """Build a single-enclosure sliding dovetail locking key with top pull tab."""
    prof = get_material_profile(material_profile)
    tol_k = float(prof["dovetail_tol_k"] if tol_k is None else tol_k)
    tol_y = float(prof["dovetail_tol_y"] if tol_y is None else tol_y)
    chamfer = float(prof["dovetail_chamfer"] if chamfer is None else chamfer)

    pts = [
        FreeCAD.Vector(-(w_inner - 2 * tol_k) / 2.0, dx_wing - tol_y, 0.0),
        FreeCAD.Vector(-(w_outer - 2 * tol_k) / 2.0, tol_y, 0.0),
        FreeCAD.Vector((w_outer - 2 * tol_k) / 2.0, tol_y, 0.0),
        FreeCAD.Vector((w_inner - 2 * tol_k) / 2.0, dx_wing - tol_y, 0.0),
    ]
    pts.append(pts[0])
    solid = Part.Face(Part.makePolygon(pts)).extrude(FreeCAD.Vector(0, 0, height))
    solid = _apply_bottom_chamfer(solid, chamfer)
    pull_tab = Part.makeBox(8.0, 3.0, 4.5, FreeCAD.Vector(-4.0, tol_y, height))
    return solid.fuse(pull_tab)


def make_dovetail_key_dual(
    height: float,
    w_inner: float = 8.0,
    w_outer: float = 12.0,
    dx_wing: float = 5.0,
    tol_k: float | None = None,
    tol_y: float | None = None,
    chamfer: float | None = None,
    material_profile: str = DEFAULT_MATERIAL_PROFILE,
) -> Part.Shape:
    """Build a dual-bay cluster dovetail key bridging two adjacent enclosures."""
    prof = get_material_profile(material_profile)
    tol_k = float(prof["dovetail_tol_k"] if tol_k is None else tol_k)
    tol_y = float(prof["dovetail_tol_y"] if tol_y is None else tol_y)
    chamfer = float(prof["dovetail_chamfer"] if chamfer is None else chamfer)

    wi = (w_inner - 2 * tol_k) / 2.0
    wo = (w_outer - 2 * tol_k) / 2.0
    pts = [
        FreeCAD.Vector(-wi, dx_wing - tol_y, 0.0),
        FreeCAD.Vector(-wo, tol_y, 0.0),
        FreeCAD.Vector(wo, tol_y, 0.0),
        FreeCAD.Vector(wi, dx_wing - tol_y, 0.0),
        FreeCAD.Vector(wi, dx_wing + tol_y, 0.0),
        FreeCAD.Vector(wo, 2 * dx_wing - tol_y, 0.0),
        FreeCAD.Vector(-wo, 2 * dx_wing - tol_y, 0.0),
        FreeCAD.Vector(-wi, dx_wing + tol_y, 0.0),
    ]
    pts.append(pts[0])
    solid = Part.Face(Part.makePolygon(pts)).extrude(FreeCAD.Vector(0, 0, height))
    solid = _apply_bottom_chamfer(solid, chamfer)
    tab_w = min(8.0, w_inner - 2 * tol_k)
    pull_tab = Part.makeBox(tab_w, 2 * dx_wing - 2 * tol_y, 4.5, FreeCAD.Vector(-tab_w / 2.0, tol_y, height))
    return solid.fuse(pull_tab)


def dock_dovetail_key_single(
    key_local: Part.Shape,
    center: float,
    wall_coord: float,
    side: int,
    z_slot: float,
    axis: str = "y",
) -> Part.Shape:
    """Orient and dock a single dovetail key onto `axis` ('y' or 'x') wall on `side` (+1/-1)."""
    if side not in (1, -1):
        raise ValueError("side must be +1 or -1")
    if axis not in ("x", "y"):
        raise ValueError("axis must be 'x' or 'y'")

    shp = key_local.copy()
    if axis == "y":
        if side == -1:
            shp.rotate(FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(0, 0, 1), 180.0)
        shp.translate(FreeCAD.Vector(center, wall_coord, z_slot))
    else:
        angle = -90.0 if side == 1 else 90.0
        shp.rotate(FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(0, 0, 1), angle)
        shp.translate(FreeCAD.Vector(wall_coord, center, z_slot))
    return shp


def dock_dovetail_key_dual(
    key_local: Part.Shape,
    center: float,
    wall_coord: float,
    z_slot: float,
    axis: str = "y",
) -> Part.Shape:
    """Orient and dock a dual-bay cluster dovetail key bridging Node 1 (+side) and Node 2 (-side)."""
    if axis not in ("x", "y"):
        raise ValueError("axis must be 'x' or 'y'")

    shp = key_local.copy()
    if axis == "y":
        shp.translate(FreeCAD.Vector(center, wall_coord, z_slot))
    else:
        shp.rotate(FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(0, 0, 1), -90.0)
        shp.translate(FreeCAD.Vector(wall_coord, center, z_slot))
    return shp


def _make_stadium_wire(length_x: float, width_y: float, z: float = 0.0) -> Part.Wire:
    """Build a closed XY stadium (or circle) wire centered at X=0, Y=0 at height Z."""
    if length_x <= width_y + 1e-4:
        return Part.Wire([Part.makeCircle(length_x / 2.0, FreeCAD.Vector(0.0, 0.0, z))])
    r = width_y / 2.0
    half_flat = (length_x - width_y) / 2.0
    z_axis = FreeCAD.Vector(0, 0, 1)
    e1 = Part.makeLine(FreeCAD.Vector(-half_flat, -r, z), FreeCAD.Vector(half_flat, -r, z))
    a1 = Part.makeCircle(r, FreeCAD.Vector(half_flat, 0.0, z), z_axis, -90.0, 90.0)
    e2 = Part.makeLine(FreeCAD.Vector(half_flat, r, z), FreeCAD.Vector(-half_flat, r, z))
    a2 = Part.makeCircle(r, FreeCAD.Vector(-half_flat, 0.0, z), z_axis, 90.0, 270.0)
    return Part.Wire([e1, a1, e2, a2])


def _make_stadium_prism(length_x: float, width_y: float, height_z: float, z0: float = 0.0) -> Part.Shape:
    """Build a centered stadium prism `[length_x x width_y x height_z]` along `Z = [z0, z0 + height_z]`."""
    z_axis = FreeCAD.Vector(0, 0, 1)
    if length_x >= width_y:
        r = width_y / 2.0
        half_flat = (length_x - width_y) / 2.0
        parts = [
            Part.makeCylinder(r, height_z, FreeCAD.Vector(-half_flat, 0.0, z0), z_axis),
            Part.makeCylinder(r, height_z, FreeCAD.Vector(half_flat, 0.0, z0), z_axis),
        ]
        if half_flat > 1e-4:
            parts.append(
                Part.makeBox(2.0 * half_flat, 2.0 * r, height_z, FreeCAD.Vector(-half_flat, -r, z0))
            )
    else:
        r = length_x / 2.0
        half_flat = (width_y - length_x) / 2.0
        parts = [
            Part.makeCylinder(r, height_z, FreeCAD.Vector(0.0, -half_flat, z0), z_axis),
            Part.makeCylinder(r, height_z, FreeCAD.Vector(0.0, half_flat, z0), z_axis),
        ]
        if half_flat > 1e-4:
            parts.append(
                Part.makeBox(2.0 * r, 2.0 * half_flat, height_z, FreeCAD.Vector(-r, -half_flat, z0))
            )
    shp = parts[0]
    for p in parts[1:]:
        shp = shp.fuse(p)
    return shp


def make_dovetail_pin_socket(
    center_u: float,
    wall_outer: float,
    z_pin: float,
    side: int,
    axis: str = "y",
    wall_th: float = DEFAULT_WALL_TH,
    bore_r: float | None = None,
    funnel_r: float | None = None,
    funnel_h: float | None = None,
    bore_depth: float | None = None,
    rear_backing: float | None = None,
    boss_w: float = 8.00,
    boss_h: float = 5.60,
    corbel_dir: str = "down",
    z_floor_clamp: float | None = None,
    z_roof_clamp: float | None = None,
    material_profile: str = DEFAULT_MATERIAL_PROFILE,
) -> tuple[Part.Shape | None, Part.Shape]:
    """Build an internal 45-deg corbeled boss pad and horizontal blind socket cutter for flush dovetail pins.

    `corbel_dir="down"` suits upright Base shells (`+Z` up during print); `corbel_dir="up"` suits
    inverted roof-down Lid shells (`-Z` up during print).
    """
    if side not in (1, -1):
        raise ValueError("side must be +1 or -1")
    if axis not in ("x", "y"):
        raise ValueError("axis must be 'x' or 'y'")
    if corbel_dir not in ("down", "up", "none"):
        raise ValueError("corbel_dir must be 'down', 'up', or 'none'")

    prof = get_material_profile(material_profile)
    bore_r = float(prof.get("dovetail_socket_bore_r", _LEGACY_STRAIGHT_PIN_KEYS["dovetail_socket_bore_r"]) if bore_r is None else bore_r)
    funnel_r = float(prof.get("dovetail_socket_funnel_r", _LEGACY_STRAIGHT_PIN_KEYS["dovetail_socket_funnel_r"]) if funnel_r is None else funnel_r)
    funnel_h = float(prof.get("dovetail_socket_funnel_h", _LEGACY_STRAIGHT_PIN_KEYS["dovetail_socket_funnel_h"]) if funnel_h is None else funnel_h)
    bore_depth = float(prof.get("dovetail_socket_depth", _LEGACY_STRAIGHT_PIN_KEYS["dovetail_socket_depth"]) if bore_depth is None else bore_depth)
    rear_backing = float(prof.get("dovetail_socket_backing", _LEGACY_STRAIGHT_PIN_KEYS["dovetail_socket_backing"]) if rear_backing is None else rear_backing)
    if bore_depth <= funnel_h:
        raise ValueError(f"bore_depth ({bore_depth}) must exceed funnel_h ({funnel_h})")

    pad_in = max(0.0, (bore_depth + rear_backing) - wall_th)
    wall_in = wall_outer - side * wall_th
    overlap_wall = wall_in + side * 0.20
    pad_inner_face = wall_in - side * pad_in

    z_bot_flat = z_pin - boss_h / 2.0
    z_top_flat = z_pin + boss_h / 2.0
    if z_floor_clamp is not None:
        z_bot_flat = max(z_bot_flat, z_floor_clamp)
    if z_roof_clamp is not None:
        z_top_flat = min(z_top_flat, z_roof_clamp)

    boss_shape: Part.Shape | None = None
    if pad_in > 1e-4:
        # Build section in local (n, z) plane where n=0 at wall overlap, n=pad_in+0.20 inward
        n_wall = 0.0
        n_pad = pad_in + 0.20
        pts_nz: list[tuple[float, float]] = [(n_wall, z_bot_flat), (n_pad, z_bot_flat)]
        if corbel_dir == "down":
            z_corbel = z_bot_flat - pad_in
            if z_floor_clamp is not None and z_corbel < z_floor_clamp:
                dz = z_bot_flat - z_floor_clamp
                n_knee = max(0.20, n_pad - dz)
                pts_nz = [(n_wall, z_floor_clamp), (n_knee, z_floor_clamp), (n_pad, z_bot_flat)]
            else:
                pts_nz = [(n_wall, z_corbel), (n_pad, z_bot_flat)]
            pts_nz.extend([(n_pad, z_top_flat), (n_wall, z_top_flat)])
        elif corbel_dir == "up":
            z_corbel = z_top_flat + pad_in
            if z_roof_clamp is not None and z_corbel > z_roof_clamp:
                dz = z_roof_clamp - z_top_flat
                n_knee = max(0.20, n_pad - dz)
                pts_nz = [
                    (n_wall, z_bot_flat),
                    (n_pad, z_bot_flat),
                    (n_pad, z_top_flat),
                    (n_knee, z_roof_clamp),
                    (n_wall, z_roof_clamp),
                ]
            else:
                pts_nz = [
                    (n_wall, z_bot_flat),
                    (n_pad, z_bot_flat),
                    (n_pad, z_top_flat),
                    (n_wall, z_corbel),
                ]
        else:
            pts_nz.extend([(n_pad, z_top_flat), (n_wall, z_top_flat)])

        if axis == "y":
            vecs = [FreeCAD.Vector(center_u - boss_w / 2.0, overlap_wall - side * n, z) for n, z in pts_nz]
            vecs.append(vecs[0])
            boss_shape = Part.Face(Part.makePolygon(vecs)).extrude(FreeCAD.Vector(boss_w, 0.0, 0.0))
        else:
            vecs = [FreeCAD.Vector(overlap_wall - side * n, center_u - boss_w / 2.0, z) for n, z in pts_nz]
            vecs.append(vecs[0])
            boss_shape = Part.Face(Part.makePolygon(vecs)).extrude(FreeCAD.Vector(0.0, boss_w, 0.0))
        del pad_inner_face

    # Horizontal blind bore + 45-deg entry funnel cutter opening on `wall_outer`
    inward_dir = FreeCAD.Vector(0.0, -side, 0.0) if axis == "y" else FreeCAD.Vector(-side, 0.0, 0.0)
    if axis == "y":
        start_over = FreeCAD.Vector(center_u, wall_outer + side * 0.25, z_pin)
        mouth_pt = FreeCAD.Vector(center_u, wall_outer, z_pin)
    else:
        start_over = FreeCAD.Vector(wall_outer + side * 0.25, center_u, z_pin)
        mouth_pt = FreeCAD.Vector(wall_outer, center_u, z_pin)

    mouth = Part.makeCylinder(funnel_r, 0.25, start_over, inward_dir)
    funnel = Part.makeCone(funnel_r, bore_r, funnel_h, mouth_pt, inward_dir)
    bore = Part.makeCylinder(bore_r, bore_depth + 0.25, start_over, inward_dir)
    cutter = bore.fuse(funnel).fuse(mouth)
    return boss_shape, cutter


def make_dovetail_key_pinned(
    height: float,
    pin_zs: Sequence[float],
    w_inner: float = 8.0,
    w_outer: float = 12.0,
    dx_wing: float = 5.0,
    tol_k: float | None = None,
    tol_y: float | None = None,
    chamfer: float | None = None,
    pocket_w: float | None = None,
    pocket_l: float | None = None,
    pocket_d: float | None = None,
    bore_r: float | None = None,
    funnel_r: float | None = None,
    funnel_h: float | None = None,
    material_profile: str = DEFAULT_MATERIAL_PROFILE,
) -> Part.Shape:
    """Build a flush sliding dovetail key (no pull tab) with tweezer pockets and funnel bores."""
    prof = get_material_profile(material_profile)
    tol_k = float(prof["dovetail_tol_k"] if tol_k is None else tol_k)
    tol_y = float(prof["dovetail_tol_y"] if tol_y is None else tol_y)
    chamfer = float(prof["dovetail_chamfer"] if chamfer is None else chamfer)
    pocket_w = float(prof.get("dovetail_pocket_w", _LEGACY_STRAIGHT_PIN_KEYS["dovetail_pocket_w"]) if pocket_w is None else pocket_w)
    pocket_l = float(prof.get("dovetail_pocket_l", _LEGACY_STRAIGHT_PIN_KEYS["dovetail_pocket_l"]) if pocket_l is None else pocket_l)
    pocket_d = float(prof.get("dovetail_pocket_d", _LEGACY_STRAIGHT_PIN_KEYS["dovetail_pocket_d"]) if pocket_d is None else pocket_d)
    bore_r = float(prof.get("dovetail_key_bore_r", _LEGACY_STRAIGHT_PIN_KEYS["dovetail_key_bore_r"]) if bore_r is None else bore_r)
    funnel_r = float(prof.get("dovetail_key_funnel_r", _LEGACY_STRAIGHT_PIN_KEYS["dovetail_key_funnel_r"]) if funnel_r is None else funnel_r)
    funnel_h = float(prof.get("dovetail_key_funnel_h", _LEGACY_STRAIGHT_PIN_KEYS["dovetail_key_funnel_h"]) if funnel_h is None else funnel_h)

    key_depth = dx_wing - tol_y
    if pocket_d + funnel_h >= key_depth + 0.15:
        raise ValueError(f"Key depth ({key_depth} mm) insufficient for pocket ({pocket_d}) + funnel ({funnel_h})")

    pts = [
        FreeCAD.Vector(-(w_inner - 2 * tol_k) / 2.0, dx_wing, 0.0),
        FreeCAD.Vector(-(w_outer - 2 * tol_k) / 2.0, tol_y, 0.0),
        FreeCAD.Vector((w_outer - 2 * tol_k) / 2.0, tol_y, 0.0),
        FreeCAD.Vector((w_inner - 2 * tol_k) / 2.0, dx_wing, 0.0),
    ]
    pts.append(pts[0])
    solid = Part.Face(Part.makePolygon(pts)).extrude(FreeCAD.Vector(0, 0, height))
    solid = _apply_bottom_chamfer(solid, chamfer)

    y_pocket_floor = dx_wing - pocket_d
    y_neg = FreeCAD.Vector(0, -1, 0)
    for zp in pin_zs:
        # Lengthwise stadium tweezer pocket opening on Y = dx_wing outer face
        pocket = _make_stadium_prism(pocket_w, pocket_l, pocket_d + 0.30, z0=0.0)
        pocket.rotate(FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(1, 0, 0), 90.0)
        pocket.translate(FreeCAD.Vector(0.0, dx_wing + 0.30, zp))
        solid = solid.cut(pocket)

        # Oversized through-bore + 45-deg funnel starting at pocket floor
        through_bore = Part.makeCylinder(
            bore_r, key_depth + 0.40, FreeCAD.Vector(0.0, dx_wing + 0.20, zp), y_neg
        )
        funnel = Part.makeCone(
            funnel_r, bore_r, funnel_h, FreeCAD.Vector(0.0, y_pocket_floor, zp), y_neg
        )
        mouth = Part.makeCylinder(
            funnel_r, 0.25, FreeCAD.Vector(0.0, y_pocket_floor + 0.25, zp), y_neg
        )
        solid = solid.cut(through_bore.fuse(funnel).fuse(mouth))

    return solid


def orient_dovetail_key_flat(key_local: Part.Shape, tol_y: float | None = None) -> Part.Shape:
    """Orient a vertical key flat on its wide dovetail back (`ZMin = 0.00`, pockets facing `+Z`)."""
    del tol_y
    shp = key_local.copy()
    shp.rotate(FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(1, 0, 0), 90.0)
    bb = shp.BoundBox
    shp.translate(FreeCAD.Vector(0.0, -bb.YMin, -bb.ZMin))
    return shp


def make_dovetail_locking_pin(
    shaft_r: float | None = None,
    shaft_len: float | None = None,
    tip_r: float | None = None,
    cone_h: float | None = None,
    collar_h: float | None = None,
    head_w: float | None = None,
    head_th: float | None = None,
    head_h: float | None = None,
    material_profile: str = DEFAULT_MATERIAL_PROFILE,
) -> Part.Shape:
    """Build a cap-down flush tweezer-grab locking pin (`Z = 0..8.50 mm`) with lofted root collar."""
    prof = get_material_profile(material_profile)
    shaft_r = float(prof.get("dovetail_pin_r", _LEGACY_STRAIGHT_PIN_KEYS["dovetail_pin_r"]) if shaft_r is None else shaft_r)
    shaft_len = float(prof.get("dovetail_pin_shaft_len", _LEGACY_STRAIGHT_PIN_KEYS["dovetail_pin_shaft_len"]) if shaft_len is None else shaft_len)
    tip_r = float(prof.get("dovetail_pin_tip_r", _LEGACY_STRAIGHT_PIN_KEYS["dovetail_pin_tip_r"]) if tip_r is None else tip_r)
    cone_h = float(prof.get("dovetail_pin_cone_h", _LEGACY_STRAIGHT_PIN_KEYS["dovetail_pin_cone_h"]) if cone_h is None else cone_h)
    collar_h = float(prof.get("dovetail_pin_collar_h", _LEGACY_STRAIGHT_PIN_KEYS["dovetail_pin_collar_h"]) if collar_h is None else collar_h)
    head_w = float(prof.get("dovetail_head_w", _LEGACY_STRAIGHT_PIN_KEYS["dovetail_head_w"]) if head_w is None else head_w)
    head_th = float(prof.get("dovetail_head_th", _LEGACY_STRAIGHT_PIN_KEYS["dovetail_head_th"]) if head_th is None else head_th)
    head_h = float(prof.get("dovetail_head_h", _LEGACY_STRAIGHT_PIN_KEYS["dovetail_head_h"]) if head_h is None else head_h)

    if shaft_len <= cone_h:
        raise ValueError(f"shaft_len ({shaft_len}) must exceed cone_h ({cone_h})")

    z_axis = FreeCAD.Vector(0, 0, 1)
    head = _make_stadium_prism(head_w, head_th, head_h, z0=0.0)

    # Keep collar strictly inside +/-head_th/2 flat grip faces with clean B-Rep bounds (no cone.common)
    half_th = head_th / 2.0
    r_collar = shaft_r + collar_h
    collar: Part.Shape | None = None
    if collar_h > 1e-4:
        if r_collar <= half_th + 1e-6:
            collar = Part.makeCone(r_collar, shaft_r, collar_h, FreeCAD.Vector(0.0, 0.0, head_h), z_axis)
        elif shaft_r < half_th - 1e-4:
            w_bot = _make_stadium_wire(2.0 * r_collar, head_th, head_h)
            w_top = Part.Wire([Part.makeCircle(shaft_r, FreeCAD.Vector(0.0, 0.0, head_h + collar_h))])
            collar = Part.makeLoft([w_bot, w_top], True, True)
        else:
            r_inner = max(half_th - collar_h, 0.10)
            dx = r_collar - half_th
            c_left = Part.makeCone(half_th, r_inner, collar_h, FreeCAD.Vector(-dx, 0.0, head_h), z_axis)
            c_right = Part.makeCone(half_th, r_inner, collar_h, FreeCAD.Vector(dx, 0.0, head_h), z_axis)
            collar = c_left.fuse(c_right)

    cyl_h = shaft_len - cone_h
    shaft = Part.makeCylinder(shaft_r, cyl_h, FreeCAD.Vector(0.0, 0.0, head_h), z_axis)
    tip = Part.makeCone(
        shaft_r, tip_r, cone_h, FreeCAD.Vector(0.0, 0.0, head_h + cyl_h), z_axis
    )
    solid = head.fuse(shaft).fuse(tip)
    if collar is not None:
        solid = solid.fuse(collar)
    return solid


def dock_dovetail_locking_pin(
    pin_local: Part.Shape,
    center_u: float,
    wall_outer: float,
    z_pin: float,
    side: int,
    axis: str = "y",
    dx_wing: float = 5.0,
    seat_lift: float = 0.02,
) -> Part.Shape:
    """Orient and dock a flush locking pin inside a dovetail key pocket and wall socket."""
    if side not in (1, -1):
        raise ValueError("side must be +1 or -1")
    if axis not in ("x", "y"):
        raise ValueError("axis must be 'x' or 'y'")

    # Local pin has Z=0..8.50 (tip +Z), 4.40 mm along X, 3.00 mm along Y.
    # Rotate +90 deg around X -> tip -Y, 4.40 mm along X, 3.00 mm along Z (matches Y+ wing pocket).
    shp = pin_local.copy()
    shp.rotate(FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(1, 0, 0), 90.0)
    if axis == "y":
        if side == -1:
            shp.rotate(FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(0, 0, 1), 180.0)
        shp.translate(FreeCAD.Vector(center_u, wall_outer + side * (dx_wing + seat_lift), z_pin))
    else:
        angle = -90.0 if side == 1 else 90.0
        shp.rotate(FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(0, 0, 1), angle)
        shp.translate(FreeCAD.Vector(wall_outer + side * (dx_wing + seat_lift), center_u, z_pin))
    return shp


def make_tpu_foot_and_cutter(
    x: float,
    y: float,
    z_bottom: float,
    floor_th: float = DEFAULT_WALL_TH,
    cup_r: float = 5.20,
    cup_depth: float = 1.00,
    peg_hole_r: float = 2.20,
    peg_hole_depth: float = DEFAULT_FOOT_PEG_HOLE_DEPTH,
    pad_r: float = 5.00,
    pad_h: float = 2.50,
    pad_chamfer: float = 0.00,
    peg_r: float = 2.40,
    peg_shaft_h: float = 2.45,
    peg_tip_h: float = 1.00,
    hole_r: float = 2.60,
    rigid: bool = False,
) -> tuple[Part.Shape, Part.Shape]:
    """Return `(through_floor_cutter, snap_in_foot)` using zero-bridging Bay-1 snap geometry."""
    del cup_r, cup_depth, peg_hole_r, peg_hole_depth, pad_chamfer, peg_r, peg_shaft_h, peg_tip_h
    z_axis = FreeCAD.Vector(0, 0, 1)

    bore = Part.makeCylinder(hole_r, floor_th + 0.20, FreeCAD.Vector(x, y, z_bottom - 0.10), z_axis)
    bot_ch = Part.makeCone(hole_r + 0.40, hole_r, 0.40, FreeCAD.Vector(x, y, z_bottom), z_axis)
    bot_under = Part.makeCylinder(hole_r + 0.40, 0.10, FreeCAD.Vector(x, y, z_bottom - 0.10), z_axis)
    top_ch = Part.makeCone(
        hole_r, hole_r + 0.30, 0.30, FreeCAD.Vector(x, y, z_bottom + floor_th - 0.30), z_axis
    )
    top_over = Part.makeCylinder(hole_r + 0.30, 0.10, FreeCAD.Vector(x, y, z_bottom + floor_th), z_axis)
    cutter = bore.fuse(bot_ch).fuse(bot_under).fuse(top_ch).fuse(top_over)

    neck_top_z = pad_h + floor_th + 0.05
    if rigid:
        neck_r, barb_r, barb_h, tip_h = 2.35, 2.75, 0.45, 1.05
    else:
        neck_r, barb_r, barb_h, tip_h = 2.40, 2.85, 0.50, 1.00

    pad = Part.makeCylinder(pad_r, pad_h, FreeCAD.Vector(0, 0, 0), z_axis)
    neck = Part.makeCylinder(
        neck_r, neck_top_z - (pad_h - 0.10), FreeCAD.Vector(0, 0, pad_h - 0.10), z_axis
    )
    barb = Part.makeCone(neck_r, barb_r, barb_h, FreeCAD.Vector(0, 0, neck_top_z), z_axis)
    tip = Part.makeCone(barb_r, 1.60, tip_h, FreeCAD.Vector(0, 0, neck_top_z + barb_h), z_axis)
    foot = pad.fuse(neck).fuse(barb).fuse(tip)

    if rigid:
        kerf = Part.makeBox(
            1.10,
            6.40,
            (neck_top_z + barb_h + tip_h + 0.20) - 1.50,
            FreeCAD.Vector(-0.55, -3.20, 1.50),
        )
        foot = foot.cut(kerf)

    return cutter, foot


make_snap_foot_and_cutter = make_tpu_foot_and_cutter


def make_sma_d_hole_cutter(
    center_u: float,
    center_z: float,
    wall_in: float,
    wall_out: float,
    axis: str = "y",
    bore_r: float = 3.35,
    d_flat_offset: float = 2.45,
    flat_side: int = -1,
    overshoot: float = 0.60,
) -> Part.Shape:
    """Build a vertical single-D anti-rotation SMA bulkhead cutter (`Ø6.70 mm`, `5.80 mm` chord)."""
    if axis not in ("x", "y"):
        raise ValueError("axis must be 'x' or 'y'")
    if flat_side not in (1, -1):
        raise ValueError("flat_side must be +1 or -1")

    w_lo = min(wall_in, wall_out) - overshoot
    w_hi = max(wall_in, wall_out) + overshoot
    depth = w_hi - w_lo
    pad = bore_r + 0.50

    if axis == "y":
        cyl = Part.makeCylinder(
            bore_r, depth, FreeCAD.Vector(center_u, w_lo, center_z), FreeCAD.Vector(0, 1, 0)
        )
        if flat_side == -1:
            x0, x1 = center_u - pad, center_u - d_flat_offset
        else:
            x0, x1 = center_u + d_flat_offset, center_u + pad
        d_clip = Part.makeBox(
            x1 - x0, depth + 0.40, 2.0 * pad,
            FreeCAD.Vector(x0, w_lo - 0.20, center_z - pad),
        )
    else:
        cyl = Part.makeCylinder(
            bore_r, depth, FreeCAD.Vector(w_lo, center_u, center_z), FreeCAD.Vector(1, 0, 0)
        )
        if flat_side == -1:
            y0, y1 = center_u - pad, center_u - d_flat_offset
        else:
            y0, y1 = center_u + d_flat_offset, center_u + pad
        d_clip = Part.makeBox(
            depth + 0.40, y1 - y0, 2.0 * pad,
            FreeCAD.Vector(w_lo - 0.20, y0, center_z - pad),
        )
    return cyl.cut(d_clip)


def make_button_plunger(
    shaft_r: float = 1.95,
    flange_r: float = 3.00,
    flange_h: float = 1.30,
    total_h: float = 13.80,
) -> Part.Shape:
    """Build a captive drop-in tactile button plunger (`0.60 mm` diametral slip-fit in `Ø4.50` bore)."""
    if total_h <= flange_h:
        raise ValueError("total_h must exceed flange_h")
    z_axis = FreeCAD.Vector(0, 0, 1)
    flange = Part.makeCylinder(flange_r, flange_h, FreeCAD.Vector(0, 0, 0), z_axis)
    shaft = Part.makeCylinder(shaft_r, total_h - flange_h, FreeCAD.Vector(0, 0, flange_h), z_axis)
    return flange.fuse(shaft)


def make_locking_plug(
    pcb_th: float = 1.60,
    shaft_below_pcb: float | None = None,
    shaft_r: float | None = None,
    tip_r: float | None = None,
    cone_h: float | None = None,
    cap_r: float = 2.80,
    cap_h: float = 2.00,
    collar_r: float | None = None,
    collar_h: float | None = None,
    pcb_hole_r: float | None = 1.375,
    material_profile: str = DEFAULT_MATERIAL_PROFILE,
) -> Part.Shape:
    """Build an independent flanged PCB locking plug (cap at Z=0..cap_h for flat upside-down print)."""
    prof = get_material_profile(material_profile)
    shaft_below_pcb = float(
        prof["standoff_pin_engage"] if shaft_below_pcb is None else shaft_below_pcb
    )
    shaft_r = float(prof["standoff_pin_r"] if shaft_r is None else shaft_r)
    tip_r = float(prof["standoff_pin_tip_r"] if tip_r is None else tip_r)
    cone_h = float(prof["standoff_pin_cone_h"] if cone_h is None else cone_h)
    collar_r = float(prof["standoff_collar_r"] if collar_r is None else collar_r)
    collar_h = float(prof["standoff_collar_h"] if collar_h is None else collar_h)

    total_shaft_h = pcb_th + shaft_below_pcb
    if total_shaft_h <= cone_h:
        raise ValueError("pcb_th + shaft_below_pcb must exceed cone_h")
    _validate_pcb_collar(shaft_r, collar_r, pcb_hole_r, material_profile=material_profile)

    z_axis = FreeCAD.Vector(0, 0, 1)
    cap = Part.makeCylinder(cap_r, cap_h, FreeCAD.Vector(0, 0, 0), z_axis)
    shaft_h = total_shaft_h - cone_h
    shaft = Part.makeCylinder(shaft_r, shaft_h, FreeCAD.Vector(0, 0, cap_h), z_axis)
    cone = Part.makeCone(shaft_r, tip_r, cone_h, FreeCAD.Vector(0, 0, cap_h + shaft_h), z_axis)
    solid = cap.fuse(shaft).fuse(cone)
    if collar_r > shaft_r + 1e-4 and collar_h > 1e-4:
        collar = Part.makeCone(collar_r, shaft_r, collar_h, FreeCAD.Vector(0, 0, cap_h), z_axis)
        solid = solid.fuse(collar)
    return solid


def dock_locking_plug(
    plug_local: Part.Shape,
    x: float,
    y: float,
    z_pcb_top: float,
    cap_h: float = 2.20,
) -> Part.Shape:
    """Flip local locking plug upside-down so cap bottom seats flush on `z_pcb_top`."""
    shp = plug_local.copy()
    shp.rotate(FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(1, 0, 0), 180.0)
    shp.translate(FreeCAD.Vector(x, y, z_pcb_top + cap_h))
    return shp


def make_plate_grid(
    shape: Part.Shape,
    cols: int = 2,
    rows: int = 2,
    pitch_x: float = 12.0,
    pitch_y: float = 12.0,
) -> Part.Shape:
    """Arrange `cols * rows` copies of `shape` into a compact single-STL print plate."""
    instances = []
    for ix in range(cols):
        for iy in range(rows):
            inst = shape.copy()
            inst.translate(FreeCAD.Vector(ix * pitch_x, iy * pitch_y, 0.0))
            instances.append(inst)
    combined = instances[0]
    for item in instances[1:]:
        combined = combined.fuse(item)
    return combined


def _strip_cad_suffix(name: str) -> str:
    """Strip a single trailing .stl, .step, or .stp suffix without altering version dots."""
    lower = name.lower()
    for ext in (".stl", ".step", ".stp"):
        if lower.endswith(ext):
            return name[: -len(ext)]
    return name


def export_stl(shape: Part.Shape, path: str | os.PathLike[str], deflection: float = 0.08) -> int:
    """Tessellate `shape` and write binary/ASCII STL, returning byte size."""
    dest = Path(path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    mesh = Mesh.Mesh()
    mesh.addFacets(shape.tessellate(deflection))
    mesh.write(str(dest))
    return os.path.getsize(dest)


def export_step(shape: Part.Shape, path: str | os.PathLike[str]) -> int:
    """Export exact B-Rep `shape` to a STEP file (units in mm), returning byte size."""
    if shape.isNull():
        raise ValueError("Cannot export null shape to STEP.")
    dest = Path(path).resolve()
    dest.parent.mkdir(parents=True, exist_ok=True)
    prev_cwd = os.getcwd()
    try:
        os.chdir(dest.parent)
        shape.exportStep(dest.name)
    finally:
        os.chdir(prev_cwd)
    return os.path.getsize(dest)


def export_printable_part(
    shape: Part.Shape,
    stl_dir: str | os.PathLike[str],
    step_dir: str | os.PathLike[str] | None = None,
    name: str = "",
    deflection: float = 0.08,
) -> tuple[int, int]:
    """Export paired `<name>.stl` and `<name>.step` from the exact same print-oriented shape."""
    if shape.isNull():
        raise ValueError("Cannot export null shape.")
    stem = _strip_cad_suffix(name.strip())
    if not stem:
        raise ValueError("Part `name` must be a non-empty filename stem.")
    if step_dir is None:
        base_dir = Path(stl_dir)
        stl_root = base_dir / "stl"
        step_root = base_dir / "step"
    else:
        stl_root = Path(stl_dir)
        step_root = Path(step_dir)
    stl_bytes = export_stl(shape, stl_root / f"{stem}.stl", deflection=deflection)
    step_bytes = export_step(shape, step_root / f"{stem}.step")
    return stl_bytes, step_bytes


def export_assembly_step(doc_objects: Sequence[Any], path: str | os.PathLike[str]) -> int:
    """Export assembled FreeCAD document objects to AP214 STEP preserving labels and colors."""
    objs = [obj for obj in doc_objects if obj is not None]
    if not objs:
        raise ValueError("Cannot export assembly STEP from empty object list.")
    import Import

    dest = Path(path).resolve()
    dest.parent.mkdir(parents=True, exist_ok=True)
    prev_cwd = os.getcwd()
    try:
        os.chdir(dest.parent)
        Import.export(objs, dest.name)
    finally:
        os.chdir(prev_cwd)
    return os.path.getsize(dest)


def make_female_pedestal(
    x: float,
    y: float,
    z_floor: float,
    standoff_h: float,
    ped_r: float = 3.20,
    base_collar_r: float = 4.00,
    base_collar_h: float = 0.80,
    bore_r: float | None = None,
    funnel_r: float | None = None,
    funnel_h: float | None = None,
    sock_depth: float | None = None,
    material_profile: str = DEFAULT_MATERIAL_PROFILE,
) -> tuple[Part.Shape, Part.Shape]:
    """Build a Base female pedestal solid and upward-opening blind socket cutter."""
    prof = get_material_profile(material_profile)
    bore_r = float(prof["standoff_bore_r"] if bore_r is None else bore_r)
    funnel_r = float(prof["standoff_funnel_r"] if funnel_r is None else funnel_r)
    funnel_h = float(prof["standoff_funnel_h"] if funnel_h is None else funnel_h)
    sock_depth = float(prof["standoff_sock_depth"] if sock_depth is None else sock_depth)

    if sock_depth > standoff_h:
        raise ValueError(
            f"sock_depth ({sock_depth}) must be <= standoff_h ({standoff_h}) to preserve solid Base floor."
        )
    z_axis = FreeCAD.Vector(0, 0, 1)
    ped = Part.makeCylinder(
        ped_r, standoff_h + 0.10, FreeCAD.Vector(x, y, z_floor - 0.10), z_axis
    )
    if base_collar_r > ped_r and base_collar_h > 0:
        collar = Part.makeCone(
            base_collar_r, ped_r, base_collar_h, FreeCAD.Vector(x, y, z_floor), z_axis
        )
        ped = ped.fuse(collar)

    pocket = make_female_pocket(
        0.0,
        0.0,
        0.0,
        depth=sock_depth,
        bore_r=bore_r,
        funnel_r=funnel_r,
        funnel_h=funnel_h,
        material_profile=material_profile,
    )
    pocket.rotate(FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(1, 0, 0), 180.0)
    pocket.translate(FreeCAD.Vector(x, y, z_floor + standoff_h))
    return ped, pocket


def make_stacking_standoff(
    height: float,
    lower_pcb_th: float,
    pin_engage: float | None = None,
    body_r: float = DEFAULT_PEDESTAL_R,
    bore_r: float | None = None,
    funnel_r: float | None = None,
    funnel_h: float | None = None,
    sock_depth: float | None = None,
    pin_r: float | None = None,
    collar_r: float | None = None,
    collar_h: float | None = None,
    tip_r: float | None = None,
    cone_h: float | None = None,
    pcb_hole_r: float | None = 1.375,
    material_profile: str = DEFAULT_MATERIAL_PROFILE,
) -> Part.Shape:
    """Build a support-free stacking standoff (socket flat at Z=0..sock_depth, male pin on top)."""
    prof = get_material_profile(material_profile)
    pin_engage = float(prof["standoff_pin_engage"] if pin_engage is None else pin_engage)
    sock_depth = float(prof["standoff_sock_depth"] if sock_depth is None else sock_depth)

    if height - sock_depth < 2.0:
        raise ValueError(
            f"Standoff height ({height} mm) minus sock_depth ({sock_depth} mm) must be >= 2.0 mm."
        )
    z_axis = FreeCAD.Vector(0, 0, 1)
    body = Part.makeCylinder(body_r, height, FreeCAD.Vector(0, 0, 0), z_axis)
    cutter = make_female_pocket(
        0.0,
        0.0,
        0.0,
        depth=sock_depth,
        bore_r=bore_r,
        funnel_r=funnel_r,
        funnel_h=funnel_h,
        material_profile=material_profile,
    )
    pin = make_pin(
        0.0,
        0.0,
        height,
        total_h=lower_pcb_th + pin_engage,
        pin_r=pin_r,
        collar_r=collar_r,
        collar_h=collar_h,
        tip_r=tip_r,
        cone_h=cone_h,
        pcb_hole_r=pcb_hole_r,
        material_profile=material_profile,
    )
    return body.cut(cutter).fuse(pin)


def dock_stacking_standoff(
    standoff_local: Part.Shape,
    x: float,
    y: float,
    z_upper_pcb_bot: float,
) -> Part.Shape:
    """Flip local stacking standoff 180 deg so female socket opens upward at `z_upper_pcb_bot`."""
    shp = standoff_local.copy()
    shp.rotate(FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(1, 0, 0), 180.0)
    shp.translate(FreeCAD.Vector(x, y, z_upper_pcb_bot))
    return shp


def make_pin_socket_test_coupon(
    bore_radii: tuple[float, ...] = (1.40, 1.50, 1.60),
    pin_radii: tuple[float, ...] = (1.00, 1.05),
    sock_depth: float = 6.00,
    pin_total_h: float = 5.60,
) -> Part.Shape:
    """Build a compact FDM fit-test plate with 3 marked female bores and 2 marked male test pins."""
    z_axis = FreeCAD.Vector(0, 0, 1)
    block_l, block_w, block_h = 46.0, 16.0, 7.5
    block = Part.makeBox(block_l, block_w, block_h, FreeCAD.Vector(0.0, 0.0, 0.0))

    for idx, br in enumerate(bore_radii):
        cx = 10.0 + idx * 13.0
        cy = block_w / 2.0
        pocket = make_female_pocket(
            0.0, 0.0, 0.0, depth=sock_depth, bore_r=br, funnel_r=br + 0.50, funnel_h=1.00
        )
        pocket.rotate(FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(1, 0, 0), 180.0)
        pocket.translate(FreeCAD.Vector(cx, cy, block_h))
        block = block.cut(pocket)
        # Cut 1, 2, or 3 front-edge identification notches
        for n in range(idx + 1):
            nx = cx + (n - idx * 0.5) * 2.2 - 0.5
            notch = Part.makeBox(1.0, 1.5, 2.0, FreeCAD.Vector(nx, -0.2, block_h - 1.5))
            block = block.cut(notch)

    combined = block
    cap_r = 3.20
    cap_h = 2.00
    use_compact = len(pin_radii) > 2
    for idx, pr in enumerate(pin_radii):
        px = (4.0 + idx * 8.5) if use_compact else (12.0 + idx * 14.0)
        py = -10.0
        cap = Part.makeCylinder(cap_r, cap_h, FreeCAD.Vector(px, py, 0.0), z_axis)
        # Cut 1..N radial identification notches on cap outer -Y rim
        for n in range(idx + 1):
            ang = (n - idx * 0.5) * 26.0
            notch = Part.makeBox(
                0.70,
                1.10,
                cap_h + 0.20,
                FreeCAD.Vector(-0.35, -cap_r - 0.40, -0.10),
            )
            notch.rotate(FreeCAD.Vector(0.0, 0.0, 0.0), z_axis, ang)
            notch.translate(FreeCAD.Vector(px, py, 0.0))
            cap = cap.cut(notch)
        pin = make_pin(
            px,
            py,
            cap_h,
            total_h=pin_total_h,
            pin_r=pr,
            collar_r=min(pr + 0.20, 1.35),
            collar_h=0.35,
            tip_r=0.55,
            cone_h=1.20,
        )
        combined = combined.fuse(cap).fuse(pin)

    return combined


# ---------------------------------------------------------------------------
# Rev 3 Locked Retention Primitives (2026-12-10: D1 Bayonet Cam + Hardened S2)
# ---------------------------------------------------------------------------
def _transform_from_y_plus(
    shape: Part.Shape,
    center_u: float,
    wall_outer: float,
    side: int,
    axis: str = "y",
    z_shift: float = 0.0,
) -> Part.Shape:
    """Transform a geometry built in local Y+ wall frame (`Y_wall=0`) onto any X/Y wall."""
    if side not in (1, -1):
        raise ValueError("side must be +1 or -1")
    if axis not in ("x", "y"):
        raise ValueError("axis must be 'x' or 'y'")

    shp = shape.copy()
    if axis == "y":
        if side == -1:
            shp.rotate(FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(0, 0, 1), 180.0)
        shp.translate(FreeCAD.Vector(center_u, wall_outer, z_shift))
    else:
        angle = -90.0 if side == 1 else 90.0
        shp.rotate(FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(0, 0, 1), angle)
        shp.translate(FreeCAD.Vector(wall_outer, center_u, z_shift))
    return shp


def _make_rounded_rect_z(
    w_x: float,
    l_y: float,
    corner_r: float,
    height_z: float,
    z0: float = 0.0,
) -> Part.Shape:
    """Build a rounded-corner rectangular prism `[w_x x l_y x height_z]` centered at X=0, Y=0."""
    hx = w_x / 2.0
    hy = l_y / 2.0
    cx = hx - corner_r
    cy = hy - corner_r
    if cx < 0 or cy < 0:
        raise ValueError("corner_r must not exceed half of w_x or l_y")
    z_axis = FreeCAD.Vector(0, 0, 1)
    parts = [
        Part.makeBox(2.0 * cx, l_y, height_z, FreeCAD.Vector(-cx, -hy, z0)),
        Part.makeBox(w_x, 2.0 * cy, height_z, FreeCAD.Vector(-hx, -cy, z0)),
    ]
    for sx in (-1.0, 1.0):
        for sy in (-1.0, 1.0):
            parts.append(
                Part.makeCylinder(corner_r, height_z, FreeCAD.Vector(sx * cx, sy * cy, z0), z_axis)
            )
    shp = parts[0]
    for pt in parts[1:]:
        shp = shp.fuse(pt)
    return shp


def _make_teardrop_cyl_y(
    x: float,
    y_start: float,
    length: float,
    r: float,
    z_center: float,
    apex_sign: int,
) -> Part.Shape:
    """Build a horizontal -Y cylinder with a tangent 45-deg teardrop crown along `apex_sign * Z`."""
    y_dir = FreeCAD.Vector(0.0, -1.0, 0.0)
    cyl = Part.makeCylinder(r, length, FreeCAD.Vector(x, y_start, z_center), y_dir)
    rt2 = math.sqrt(2.0)
    z_tan = z_center + apex_sign * (r / rt2)
    z_apex = z_center + apex_sign * (r * rt2)
    dx = r / rt2
    pts = [
        FreeCAD.Vector(x, y_start, z_center),
        FreeCAD.Vector(x - dx, y_start, z_tan),
        FreeCAD.Vector(x, y_start, z_apex),
        FreeCAD.Vector(x + dx, y_start, z_tan),
        FreeCAD.Vector(x, y_start, z_center),
    ]
    crown = Part.Face(Part.makePolygon(pts)).extrude(FreeCAD.Vector(0.0, -length, 0.0))
    return cyl.fuse(crown)


def _make_chamfered_xy_block(
    hw: float,
    y0: float,
    y1: float,
    tip_ch: float,
    bed_ch: float,
    th: float,
) -> Part.Shape:
    """Build an XY-tip-chamfered rectangular block with a continuous `bed_ch x 45-deg` Z=0 bevel."""
    pts_top = [
        FreeCAD.Vector(-(hw - tip_ch), y0, bed_ch),
        FreeCAD.Vector(hw - tip_ch, y0, bed_ch),
        FreeCAD.Vector(hw, y0 + tip_ch, bed_ch),
        FreeCAD.Vector(hw, y1 - tip_ch, bed_ch),
        FreeCAD.Vector(hw - tip_ch, y1, bed_ch),
        FreeCAD.Vector(-(hw - tip_ch), y1, bed_ch),
        FreeCAD.Vector(-hw, y1 - tip_ch, bed_ch),
        FreeCAD.Vector(-hw, y0 + tip_ch, bed_ch),
    ]
    pts_top.append(pts_top[0])
    in_off = bed_ch * (math.sqrt(2.0) - 1.0)
    hw_i = hw - bed_ch
    y0_i = y0 + bed_ch
    y1_i = y1 - bed_ch
    ch_i = max(0.05, tip_ch - in_off)
    pts_bot = [
        FreeCAD.Vector(-(hw_i - ch_i), y0_i, 0.0),
        FreeCAD.Vector(hw_i - ch_i, y0_i, 0.0),
        FreeCAD.Vector(hw_i, y0_i + ch_i, 0.0),
        FreeCAD.Vector(hw_i, y1_i - ch_i, 0.0),
        FreeCAD.Vector(hw_i - ch_i, y1_i, 0.0),
        FreeCAD.Vector(-(hw_i - ch_i), y1_i, 0.0),
        FreeCAD.Vector(-hw_i, y1_i - ch_i, 0.0),
        FreeCAD.Vector(-hw_i, y0_i + ch_i, 0.0),
    ]
    pts_bot.append(pts_bot[0])
    bot_loft = Part.makeLoft([Part.makePolygon(pts_bot), Part.makePolygon(pts_top)], True, True)
    body = Part.Face(Part.makePolygon(pts_top)).extrude(FreeCAD.Vector(0.0, 0.0, th - bed_ch))
    return bot_loft.fuse(body)


def make_dovetail_bayonet_socket(
    center_u: float,
    wall_outer: float,
    z_lock: float,
    side: int,
    axis: str = "y",
    wall_th: float = DEFAULT_WALL_TH,
    corbel_dir: str = "down",
    boss_w: float = 11.00,
    boss_z_apex_half: float = 5.20,
    boss_z_corbel_half: float = 3.90,
    z_floor_clamp: float | None = None,
    z_roof_clamp: float | None = None,
    bridge_th: float | None = None,
    cam_ramp: float | None = None,
    cavity_d: float | None = None,
    cavity_depth: float | None = None,
    backing_th: float | None = None,
    slot_w: float | None = None,
    slot_l: float | None = None,
    slot_corner_r: float | None = None,
    material_profile: str = DEFAULT_MATERIAL_PROFILE,
) -> tuple[Part.Shape, Part.Shape, Part.Shape]:
    """Build `(boss_pad, cavity_keyhole_cutter, cam_ramps)` for a canonical Rev 3 D1 wall socket."""
    if corbel_dir not in ("down", "up", "none"):
        raise ValueError("corbel_dir must be 'down', 'up', or 'none'")

    prof = get_material_profile(material_profile)
    bridge_th = float(prof["bayonet_bridge_th"] if bridge_th is None else bridge_th)
    cam_ramp = float(prof["bayonet_cam_ramp"] if cam_ramp is None else cam_ramp)
    cavity_d = float(prof["bayonet_cavity_d"] if cavity_d is None else cavity_d)
    cavity_depth = float(prof["bayonet_cavity_depth"] if cavity_depth is None else cavity_depth)
    backing_th = float(prof["bayonet_backing_th"] if backing_th is None else backing_th)
    slot_w = float(prof["bayonet_slot_w"] if slot_w is None else slot_w)
    slot_l = float(prof["bayonet_slot_l"] if slot_l is None else slot_l)
    slot_corner_r = float(prof["bayonet_slot_corner_r"] if slot_corner_r is None else slot_corner_r)

    boss_th = bridge_th + cavity_depth + backing_th
    pad_in = max(0.0, boss_th - wall_th)
    y_overlap = -wall_th + 0.20

    n_wall = 0.0
    n_pad = pad_in + 0.20
    if corbel_dir == "down":
        apex_sign = 1
        z_bot_flat = z_lock - boss_z_corbel_half
        z_top_flat = z_lock + boss_z_apex_half
        if z_roof_clamp is not None:
            z_top_flat = min(z_top_flat, z_roof_clamp)
        z_corbel = z_bot_flat - pad_in
        if z_floor_clamp is not None and z_corbel < z_floor_clamp:
            dz = max(0.0, z_bot_flat - z_floor_clamp)
            n_knee = max(0.20, n_pad - dz)
            pts_nz = [
                (n_wall, z_floor_clamp),
                (n_knee, z_floor_clamp),
                (n_pad, max(z_bot_flat, z_floor_clamp)),
            ]
        else:
            pts_nz = [(n_wall, z_corbel), (n_pad, z_bot_flat)]
        pts_nz.extend([(n_pad, z_top_flat), (n_wall, z_top_flat)])
    elif corbel_dir == "up":
        apex_sign = -1
        z_bot_flat = z_lock - boss_z_apex_half
        z_top_flat = z_lock + boss_z_corbel_half
        if z_floor_clamp is not None:
            z_bot_flat = max(z_bot_flat, z_floor_clamp)
        z_corbel = z_top_flat + pad_in
        if z_roof_clamp is not None and z_corbel > z_roof_clamp:
            dz = max(0.0, z_roof_clamp - z_top_flat)
            n_knee = max(0.20, n_pad - dz)
            pts_nz = [
                (n_wall, z_bot_flat),
                (n_pad, z_bot_flat),
                (n_pad, min(z_top_flat, z_roof_clamp)),
                (n_knee, z_roof_clamp),
                (n_wall, z_roof_clamp),
            ]
        else:
            pts_nz = [
                (n_wall, z_bot_flat),
                (n_pad, z_bot_flat),
                (n_pad, z_top_flat),
                (n_wall, z_corbel),
            ]
    else:
        apex_sign = 1
        z_bot_flat = z_lock - boss_z_apex_half
        z_top_flat = z_lock + boss_z_apex_half
        if z_floor_clamp is not None:
            z_bot_flat = max(z_bot_flat, z_floor_clamp)
        if z_roof_clamp is not None:
            z_top_flat = min(z_top_flat, z_roof_clamp)
        pts_nz = [
            (n_wall, z_bot_flat),
            (n_pad, z_bot_flat),
            (n_pad, z_top_flat),
            (n_wall, z_top_flat),
        ]

    vecs = [FreeCAD.Vector(-boss_w / 2.0, y_overlap - n, z) for n, z in pts_nz]
    vecs.append(vecs[0])
    boss_local = Part.Face(Part.makePolygon(vecs)).extrude(FreeCAD.Vector(boss_w, 0.0, 0.0))

    # Keyhole through 1.80 mm front locking bridge with tangent 45-deg roof peak
    keyhole = _make_rounded_rect_z(slot_w, slot_l, slot_corner_r, bridge_th + 0.60, z0=0.0)
    keyhole.rotate(FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(1, 0, 0), 90.0)
    keyhole.translate(FreeCAD.Vector(0.0, 0.30, z_lock))

    r_c = slot_corner_r
    cx = slot_w / 2.0 - r_c
    cy = slot_l / 2.0 - r_c
    rt2 = math.sqrt(2.0)
    x_tan = cx + r_c / rt2
    z_tan = z_lock + apex_sign * (cy + r_c / rt2)
    z_apex = z_lock + apex_sign * (cy + r_c / rt2 + x_tan)
    peak_pts = [
        FreeCAD.Vector(-cx, 0.30, z_lock + apex_sign * cy),
        FreeCAD.Vector(-x_tan, 0.30, z_tan),
        FreeCAD.Vector(0.0, 0.30, z_apex),
        FreeCAD.Vector(x_tan, 0.30, z_tan),
        FreeCAD.Vector(cx, 0.30, z_lock + apex_sign * cy),
        FreeCAD.Vector(-cx, 0.30, z_lock + apex_sign * cy),
    ]
    peak = Part.Face(Part.makePolygon(peak_pts)).extrude(FreeCAD.Vector(0.0, -(bridge_th + 0.60), 0.0))
    cavity = _make_teardrop_cyl_y(
        0.0,
        y_start=-bridge_th,
        length=cavity_depth,
        r=cavity_d / 2.0,
        z_center=z_lock,
        apex_sign=apex_sign,
    )
    cutter_local = keyhole.fuse(peak).fuse(cavity)

    # Symmetric +0.35 mm progressive cam ramps strictly outside |X| >= 1.31 mm
    y_bridge = -bridge_th
    x_slot_clear = slot_w / 2.0 + 0.06
    r_out = cavity_d / 2.0 - 0.02
    stages = [
        (42.0, 0.02),
        (60.0, cam_ramp * 0.45),
        (78.0, cam_ramp),
        (108.0, cam_ramp),
    ]
    ramps = []
    for sign in (1.0, -1.0):
        wires_a = []
        wires_b = []
        for deg, dy in stages:
            rad = math.radians(deg)
            sx = sign * math.sin(rad)
            sz = sign * math.cos(rad)
            r_in = min(r_out - 0.15, x_slot_clear / max(0.30, math.sin(rad)))
            p_in_0 = FreeCAD.Vector(sx * r_in, y_bridge + 0.12, z_lock + sz * r_in)
            p_out_0 = FreeCAD.Vector(sx * r_out, y_bridge + 0.12, z_lock + sz * r_out)
            p_out_1 = FreeCAD.Vector(sx * r_out, y_bridge - dy, z_lock + sz * r_out)
            p_in_1 = FreeCAD.Vector(sx * r_in, y_bridge - dy, z_lock + sz * r_in)
            w = Part.makePolygon([p_in_0, p_out_0, p_out_1, p_in_1, p_in_0])
            if deg <= 78.0:
                wires_a.append(w)
            if deg >= 78.0:
                wires_b.append(w)
        ramps.append(Part.makeLoft(wires_a, True, True).fuse(Part.makeLoft(wires_b, True, True)))
    cam_local = ramps[0].fuse(ramps[1])

    return (
        _transform_from_y_plus(boss_local, center_u, wall_outer, side, axis),
        _transform_from_y_plus(cutter_local, center_u, wall_outer, side, axis),
        _transform_from_y_plus(cam_local, center_u, wall_outer, side, axis),
    )


def apply_dovetail_bayonet_socket(
    shell: Part.Shape,
    center_u: float,
    wall_outer: float,
    z_lock: float,
    side: int,
    axis: str = "y",
    wall_th: float = DEFAULT_WALL_TH,
    corbel_dir: str = "down",
    boss_w: float = 11.00,
    boss_z_apex_half: float = 5.20,
    boss_z_corbel_half: float = 3.90,
    z_floor_clamp: float | None = None,
    z_roof_clamp: float | None = None,
    verify_backing: bool = True,
    material_profile: str = DEFAULT_MATERIAL_PROFILE,
) -> Part.Shape:
    """Apply canonical D1 bayonet socket (corbel boss + keyhole/cavity cut + cam ramps) to `shell`."""
    prof = get_material_profile(material_profile)
    boss_th = (
        float(prof["bayonet_bridge_th"])
        + float(prof["bayonet_cavity_depth"])
        + float(prof["bayonet_backing_th"])
    )
    backing_th = float(prof["bayonet_backing_th"])
    boss, cutter, cam = make_dovetail_bayonet_socket(
        center_u=center_u,
        wall_outer=wall_outer,
        z_lock=z_lock,
        side=side,
        axis=axis,
        wall_th=wall_th,
        corbel_dir=corbel_dir,
        boss_w=boss_w,
        boss_z_apex_half=boss_z_apex_half,
        boss_z_corbel_half=boss_z_corbel_half,
        z_floor_clamp=z_floor_clamp,
        z_roof_clamp=z_roof_clamp,
        material_profile=material_profile,
    )
    out = shell.fuse(boss).cut(cutter).fuse(cam)
    if verify_backing and backing_th > 0.10:
        probe_local = Part.makeCylinder(
            1.80,
            backing_th - 0.05,
            FreeCAD.Vector(0.0, -boss_th, z_lock),
            FreeCAD.Vector(0.0, 1.0, 0.0),
        )
        probe = _transform_from_y_plus(probe_local, center_u, wall_outer, side, axis)
        missing = float(probe.cut(out).Volume)
        if missing > 1e-4:
            raise AssertionError(f"D1 rear backing compromised ({missing:.4f} mm^3 missing)")
    return out


def make_dovetail_key_bayonet(
    height: float,
    lock_zs: Sequence[float],
    w_outer_key: float | None = None,
    w_inner_key: float | None = None,
    dx_wing: float = 5.0,
    tol_y: float | None = None,
    chamfer: float | None = None,
    bed_chamfer: float | None = None,
    pocket_d: float | None = None,
    pocket_depth: float | None = None,
    slot_w: float | None = None,
    slot_l: float | None = None,
    slot_corner_r: float | None = None,
    material_profile: str = DEFAULT_MATERIAL_PROFILE,
) -> Part.Shape:
    """Build canonical slope-matched Rev 3 D1 key in Y+ vertical frame (`orient_dovetail_key_flat` compatible)."""
    prof = get_material_profile(material_profile)
    w_outer_key = float(prof["bayonet_key_w_outer"] if w_outer_key is None else w_outer_key)
    w_inner_key = float(prof["bayonet_key_w_inner"] if w_inner_key is None else w_inner_key)
    tol_y = float(prof["bayonet_key_tol_y"] if tol_y is None else tol_y)
    chamfer = float(prof["bayonet_key_chamfer"] if chamfer is None else chamfer)
    bed_chamfer = float(prof["bayonet_key_bed_chamfer"] if bed_chamfer is None else bed_chamfer)
    pocket_d = float(prof["bayonet_key_pocket_d"] if pocket_d is None else pocket_d)
    pocket_depth = float(prof["bayonet_key_pocket_depth"] if pocket_depth is None else pocket_depth)
    slot_w = float(prof["bayonet_slot_w"] if slot_w is None else slot_w)
    slot_l = float(prof["bayonet_slot_l"] if slot_l is None else slot_l)
    slot_corner_r = float(prof["bayonet_slot_corner_r"] if slot_corner_r is None else slot_corner_r)

    key_depth = dx_wing - tol_y
    half_out = w_outer_key / 2.0
    half_in = w_inner_key / 2.0
    slope = (half_out - half_in) / key_depth

    if bed_chamfer > 0.0:
        dy_ch = bed_chamfer / (1.0 + slope)
        x_bot = half_out - bed_chamfer
        x_hit = half_out - slope * dy_ch
        y_hit = tol_y + dy_ch
        pts = [
            FreeCAD.Vector(-x_bot, tol_y, 0.0),
            FreeCAD.Vector(x_bot, tol_y, 0.0),
            FreeCAD.Vector(x_hit, y_hit, 0.0),
            FreeCAD.Vector(half_in, dx_wing, 0.0),
            FreeCAD.Vector(-half_in, dx_wing, 0.0),
            FreeCAD.Vector(-x_hit, y_hit, 0.0),
        ]
    else:
        pts = [
            FreeCAD.Vector(-half_out, tol_y, 0.0),
            FreeCAD.Vector(half_out, tol_y, 0.0),
            FreeCAD.Vector(half_in, dx_wing, 0.0),
            FreeCAD.Vector(-half_in, dx_wing, 0.0),
        ]
    pts.append(pts[0])
    key = Part.Face(Part.makePolygon(pts)).extrude(FreeCAD.Vector(0.0, 0.0, height))

    # Insertion lead-in bevel at bottom (Z = 0.00) on outer face & flanks (preserves Y=tol_y flat back)
    if chamfer > 0.0:
        lead_yz = [
            FreeCAD.Vector(-half_out - 0.5, dx_wing - chamfer, -0.10),
            FreeCAD.Vector(-half_out - 0.5, dx_wing + 0.20, -0.10),
            FreeCAD.Vector(-half_out - 0.5, dx_wing + 0.20, chamfer + 0.10),
            FreeCAD.Vector(-half_out - 0.5, dx_wing - chamfer, -0.10),
        ]
        key = key.cut(Part.Face(Part.makePolygon(lead_yz)).extrude(FreeCAD.Vector(2.0 * (half_out + 0.5), 0.0, 0.0)))
        for sx in (-1.0, 1.0):
            side_xy = [
                FreeCAD.Vector(sx * (half_out - 0.60), tol_y, -0.10),
                FreeCAD.Vector(sx * (half_out + 0.50), tol_y, -0.10),
                FreeCAD.Vector(sx * (half_out + 0.50), tol_y, 1.10),
                FreeCAD.Vector(sx * (half_out - 0.60), tol_y, -0.10),
            ]
            key = key.cut(Part.Face(Part.makePolygon(side_xy)).extrude(FreeCAD.Vector(0.0, key_depth + 0.20, 0.0)))

    y_neg = FreeCAD.Vector(0.0, -1.0, 0.0)
    for z_lock in lock_zs:
        pocket = Part.makeCylinder(
            pocket_d / 2.0,
            pocket_depth + 0.30,
            FreeCAD.Vector(0.0, dx_wing + 0.30, z_lock),
            y_neg,
        )
        keyhole = _make_rounded_rect_z(slot_w, slot_l, slot_corner_r, key_depth + 0.60, z0=0.0)
        keyhole.rotate(FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(1, 0, 0), 90.0)
        keyhole.translate(FreeCAD.Vector(0.0, dx_wing + 0.30, z_lock))
        key = key.cut(pocket).cut(keyhole)
    return key


def make_dovetail_bayonet_pin(
    neck_len: float | None = None,
    pin_th: float | None = None,
    bed_chamfer: float | None = None,
    head_w: float | None = None,
    head_d: float | None = None,
    head_tip_ch: float | None = None,
    shaft_w: float | None = None,
    shaft_ch: float | None = None,
    lug_w: float | None = None,
    lug_d: float | None = None,
    lug_tip_ch: float | None = None,
    material_profile: str = DEFAULT_MATERIAL_PROFILE,
) -> Part.Shape:
    """Build flat-printed canonical D1 bayonet cam pin (`Z = 0..1.60 mm`, locked `5.60 mm` neck)."""
    prof = get_material_profile(material_profile)
    neck_len = float(prof["bayonet_pin_neck_len"] if neck_len is None else neck_len)
    pin_th = float(prof["bayonet_pin_th"] if pin_th is None else pin_th)
    bed_chamfer = float(prof["bayonet_pin_bed_chamfer"] if bed_chamfer is None else bed_chamfer)
    head_w = float(prof["bayonet_pin_head_w"] if head_w is None else head_w)
    head_d = float(prof["bayonet_pin_head_d"] if head_d is None else head_d)
    head_tip_ch = float(prof["bayonet_pin_head_tip_ch"] if head_tip_ch is None else head_tip_ch)
    shaft_w = float(prof["bayonet_pin_shaft_w"] if shaft_w is None else shaft_w)
    shaft_ch = float(prof["bayonet_pin_shaft_ch"] if shaft_ch is None else shaft_ch)
    lug_w = float(prof["bayonet_pin_lug_w"] if lug_w is None else lug_w)
    lug_d = float(prof["bayonet_pin_lug_d"] if lug_d is None else lug_d)
    lug_tip_ch = float(prof["bayonet_pin_lug_tip_ch"] if lug_tip_ch is None else lug_tip_ch)

    head = _make_chamfered_xy_block(
        head_w / 2.0, 0.0, head_d, head_tip_ch, bed_chamfer, pin_th
    )
    sw = shaft_w / 2.0
    sc = shaft_ch
    y_s0 = head_d - 0.15
    y_s1 = head_d + neck_len + 0.15
    xz_shaft = [
        FreeCAD.Vector(-(sw - sc), y_s0, 0.0),
        FreeCAD.Vector(sw - sc, y_s0, 0.0),
        FreeCAD.Vector(sw, y_s0, sc),
        FreeCAD.Vector(sw, y_s0, pin_th - sc),
        FreeCAD.Vector(sw - sc, y_s0, pin_th),
        FreeCAD.Vector(-(sw - sc), y_s0, pin_th),
        FreeCAD.Vector(-sw, y_s0, pin_th - sc),
        FreeCAD.Vector(-sw, y_s0, sc),
        FreeCAD.Vector(-(sw - sc), y_s0, 0.0),
    ]
    shaft = Part.Face(Part.makePolygon(xz_shaft)).extrude(FreeCAD.Vector(0.0, y_s1 - y_s0, 0.0))

    y_l0 = head_d + neck_len
    lug = _make_chamfered_xy_block(
        lug_w / 2.0, y_l0, y_l0 + lug_d, lug_tip_ch, bed_chamfer, pin_th
    )
    return head.fuse(shaft).fuse(lug)


def dock_dovetail_bayonet_pin(
    pin_flat: Part.Shape,
    center_u: float,
    wall_outer: float,
    z_lock: float,
    side: int,
    axis: str = "y",
    dx_wing: float = 5.0,
    rot_deg: float = 90.0,
    head_recess: float = 0.08,
    pin_th: float = 1.60,
) -> Part.Shape:
    """Orient and dock a flat-printed bayonet cam pin inside a docked key + wall cavity."""
    shp = pin_flat.copy()
    shp.translate(FreeCAD.Vector(0.0, 0.0, -pin_th / 2.0))
    shp.rotate(FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(0, 1, 0), 90.0)
    shp.rotate(FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(0, 0, 1), 180.0)
    if rot_deg != 0.0:
        shp.rotate(FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(0, 1, 0), rot_deg)
    shp.translate(FreeCAD.Vector(0.0, dx_wing - head_recess, z_lock))
    return _transform_from_y_plus(shp, center_u, wall_outer, side, axis)


def _make_collet_socket_cutters(
    cx: float,
    cy: float,
    z_mouth: float,
    outer_r: float,
    opens_up: bool,
    sock_depth: float,
    funnel_d: float,
    funnel_h: float,
    throat_d: float,
    throat_len: float,
    expand_h: float,
    cavity_d: float,
    slot_w: float,
    slot_depth: float,
    relief_hole_d: float,
    outer_chamfer: float,
    slot_cut_r_ext: float,
) -> Part.Shape:
    """Build combined internal axial profile + 3-jaw stress-relief slots + outer chamfer cutter."""
    z_axis = FreeCAD.Vector(0, 0, 1)
    r_fun = funnel_d / 2.0
    r_thr = throat_d / 2.0
    r_cav = cavity_d / 2.0

    d0 = 0.0
    d1 = funnel_h                      # 0.50 mm: Dia 3.45 -> Dia 2.45 (45 deg)
    d2 = d1 + throat_len               # 1.30 mm: Dia 2.45 throat (0.80 mm land)
    d3 = d2 + expand_h                 # 1.60 mm: Dia 2.45 -> Dia 2.75 (45-deg ramp)
    d4 = sock_depth                    # 6.00 mm: Dia 2.75 retention cavity

    if d3 >= d4:
        raise ValueError("Collet funnel+throat+expand depth must be < sock_depth")
    if slot_depth >= sock_depth - 0.50:
        raise ValueError("slot_depth must stop cleanly above blind socket floor")

    def _d_to_z(d: float) -> float:
        return (z_mouth - d) if opens_up else (z_mouth + d)

    seg1 = Part.makeCone(
        r_thr if opens_up else r_fun,
        r_fun if opens_up else r_thr,
        d1 - d0,
        FreeCAD.Vector(cx, cy, min(_d_to_z(d0), _d_to_z(d1))),
        z_axis,
    )
    seg2 = Part.makeCylinder(
        r_thr, d2 - d1, FreeCAD.Vector(cx, cy, min(_d_to_z(d1), _d_to_z(d2))), z_axis
    )
    seg3 = Part.makeCone(
        r_cav if opens_up else r_thr,
        r_thr if opens_up else r_cav,
        d3 - d2,
        FreeCAD.Vector(cx, cy, min(_d_to_z(d2), _d_to_z(d3))),
        z_axis,
    )
    seg4 = Part.makeCylinder(
        r_cav, d4 - d3, FreeCAD.Vector(cx, cy, min(_d_to_z(d3), _d_to_z(d4))), z_axis
    )
    ext = Part.makeCylinder(
        r_fun, 0.25, FreeCAD.Vector(cx, cy, z_mouth if opens_up else z_mouth - 0.25), z_axis
    )
    combined = seg1.fuse(seg2).fuse(seg3).fuse(seg4).fuse(ext)

    # Outer 0.35 mm x 45-deg mouth chamfer (keeps bed brim & elephant's foot off collet jaw tips)
    if outer_chamfer > 1e-4:
        if opens_up:
            z0 = z_mouth - outer_chamfer - 0.15
            inner_cone = Part.makeCone(
                outer_r + 0.15, outer_r - outer_chamfer - 0.15, outer_chamfer + 0.30,
                FreeCAD.Vector(cx, cy, z0), z_axis,
            )
        else:
            z0 = z_mouth - 0.15
            inner_cone = Part.makeCone(
                outer_r - outer_chamfer - 0.15, outer_r + 0.15, outer_chamfer + 0.30,
                FreeCAD.Vector(cx, cy, z0), z_axis,
            )
        outer_ring = Part.makeCylinder(
            outer_r + 0.40, outer_chamfer + 0.30, FreeCAD.Vector(cx, cy, z0), z_axis
        ).cut(inner_cone)
        combined = combined.fuse(outer_ring)

    # 3x vertical 0.60 mm relief slots terminating in Dia 1.10 mm circular stress-relief holes
    z_slot_lo = _d_to_z(slot_depth) if opens_up else z_mouth - 0.20
    z_slot_hi = z_mouth + 0.20 if opens_up else _d_to_z(slot_depth)
    z_hole = _d_to_z(slot_depth)
    r_hole = relief_hole_d / 2.0
    y_dir = FreeCAD.Vector(0.0, 1.0, 0.0)
    r_radial_in = max(0.50, min(r_thr, r_cav) - 0.30)

    for k in range(3):
        ang = 90.0 + k * 120.0
        slot = Part.makeBox(
            slot_w,
            slot_cut_r_ext - r_radial_in,
            z_slot_hi - z_slot_lo,
            FreeCAD.Vector(-slot_w / 2.0, r_radial_in, z_slot_lo),
        )
        hole = Part.makeCylinder(
            r_hole,
            slot_cut_r_ext - r_radial_in,
            FreeCAD.Vector(0.0, r_radial_in, z_hole),
            y_dir,
        )
        relief = slot.fuse(hole)
        relief.rotate(FreeCAD.Vector(0, 0, 0), z_axis, ang)
        relief.translate(FreeCAD.Vector(cx, cy, 0.0))
        combined = combined.fuse(relief)

    return combined


def _make_collet_beaded_pin(
    z_shoulder: float,
    pin_len: float = 5.80,
    core_d: float = 2.20,
    bead_d: float = 2.45,
    bead_center: float = 3.40,
    bead_span: float = 1.60,
    tip_d: float = 1.30,
    tip_cone_h: float = 1.20,
    pcb_reg_collar_d: float | None = None,
    pcb_reg_collar_h: float = 1.30,
    pcb_hole_r: float | None = 1.375,
) -> Part.Shape:
    """Build universal Hardened S2 beaded pin (`0.00 mm` step, Torus arc bead, `Part.Cone` tip)."""
    r_core = core_d / 2.0
    r_bead = bead_d / 2.0
    r_tip = tip_d / 2.0
    cyl_len = pin_len - tip_cone_h
    if cyl_len <= 0.0:
        raise ValueError(f"pin_len ({pin_len}) must exceed tip_cone_h ({tip_cone_h})")

    collar_check_r = max(
        r_core, r_bead, (pcb_reg_collar_d / 2.0) if pcb_reg_collar_d is not None else r_core
    )
    if pcb_hole_r is not None:
        if collar_check_r >= pcb_hole_r:
            raise ValueError(
                f"Pin max OD ({2.0 * collar_check_r:.2f} mm) must be < PCB hole ({2.0 * pcb_hole_r:.2f} mm)"
            )
        if pcb_hole_r <= 1.38 and collar_check_r > M25_REV3_PIN_COLLAR_MAX_R + 1e-6:
            raise ValueError(
                f"Pin OD ({2.0 * collar_check_r:.2f} mm) exceeds Rev 3 M2.5 guardrail (<= Dia 2.48 mm)"
            )

    z_axis = FreeCAD.Vector(0, 0, 1)
    zc = z_shoulder + bead_center
    half_span = bead_span / 2.0
    zb0 = zc - half_span
    zb1 = zc + half_span
    if zb0 < z_shoulder + 0.20 or zb1 > z_shoulder + cyl_len - 0.10:
        raise ValueError("Retention bead span exceeds straight core shaft zone")

    core_bot = Part.makeCylinder(r_core, zb0 - z_shoulder, FreeCAD.Vector(0, 0, z_shoulder), z_axis)
    if r_bead > r_core + 1e-4:
        p1 = FreeCAD.Vector(r_core, 0.0, zb0)
        p2 = FreeCAD.Vector(r_bead, 0.0, zc)
        p3 = FreeCAD.Vector(r_core, 0.0, zb1)
        e_bot = Part.makeLine(FreeCAD.Vector(0.0, 0.0, zb0), p1)
        e_arc = Part.Arc(p1, p2, p3).toShape()
        e_top = Part.makeLine(p3, FreeCAD.Vector(0.0, 0.0, zb1))
        e_ax = Part.makeLine(FreeCAD.Vector(0.0, 0.0, zb1), FreeCAD.Vector(0.0, 0.0, zb0))
        bead = Part.Face(Part.Wire([e_bot, e_arc, e_top, e_ax])).revolve(
            FreeCAD.Vector(0, 0, 0), z_axis, 360.0
        )
    else:
        bead = Part.makeCylinder(r_core, zb1 - zb0, FreeCAD.Vector(0, 0, zb0), z_axis)
    core_top = Part.makeCylinder(
        r_core, (z_shoulder + cyl_len) - zb1, FreeCAD.Vector(0, 0, zb1), z_axis
    )
    tip = Part.makeCone(
        r_core, r_tip, tip_cone_h, FreeCAD.Vector(0, 0, z_shoulder + cyl_len), z_axis
    )
    pin = core_bot.fuse(bead).fuse(core_top).fuse(tip)

    if pcb_reg_collar_d is not None and pcb_reg_collar_d > core_d + 1e-4:
        r_reg = pcb_reg_collar_d / 2.0
        step_h = min(0.30, r_reg - r_core)
        reg_cyl = Part.makeCylinder(r_reg, pcb_reg_collar_h, FreeCAD.Vector(0, 0, z_shoulder), z_axis)
        reg_step = Part.makeCone(
            r_reg, r_core, step_h, FreeCAD.Vector(0, 0, z_shoulder + pcb_reg_collar_h), z_axis
        )
        pin = pin.fuse(reg_cyl).fuse(reg_step)
    return pin


def make_collet_socket_cutter(
    cx: float,
    cy: float,
    z_mouth: float,
    outer_r: float,
    opens_up: bool = True,
    sock_depth: float | None = None,
    slot_cut_r_ext: float | None = None,
    material_profile: str = DEFAULT_MATERIAL_PROFILE,
) -> Part.Shape:
    """Public wrapper building a Hardened S2 3-jaw collet socket + slot + outer chamfer cutter."""
    prof = get_material_profile(material_profile)
    sock_depth = float(prof["collet_sock_depth"] if sock_depth is None else sock_depth)
    return _make_collet_socket_cutters(
        cx=cx,
        cy=cy,
        z_mouth=z_mouth,
        outer_r=outer_r,
        opens_up=opens_up,
        sock_depth=sock_depth,
        funnel_d=float(prof["collet_funnel_d"]),
        funnel_h=float(prof["collet_funnel_h"]),
        throat_d=float(prof["collet_throat_d"]),
        throat_len=float(prof["collet_throat_len"]),
        expand_h=float(prof["collet_expand_h"]),
        cavity_d=float(prof["collet_cavity_d"]),
        slot_w=float(prof["collet_slot_w"]),
        slot_depth=float(prof["collet_slot_depth"]),
        relief_hole_d=float(prof["collet_relief_hole_d"]),
        outer_chamfer=float(prof["collet_outer_chamfer"]),
        slot_cut_r_ext=(outer_r + 0.80) if slot_cut_r_ext is None else slot_cut_r_ext,
    )


def make_collet_female_pedestal(
    x: float,
    y: float,
    z_floor: float,
    standoff_h: float,
    ped_r: float | None = None,
    base_collar_r: float = 4.00,
    base_collar_h: float = 0.80,
    sock_depth: float | None = None,
    material_profile: str = DEFAULT_MATERIAL_PROFILE,
) -> tuple[Part.Shape, Part.Shape]:
    """Build a Hardened S2 Female-Base pedestal solid and upward-opening collet socket cutter."""
    prof = get_material_profile(material_profile)
    ped_r = float(prof["collet_ped_r"] if ped_r is None else ped_r)
    sock_depth = float(prof["collet_sock_depth"] if sock_depth is None else sock_depth)
    if sock_depth > standoff_h:
        raise ValueError(
            f"sock_depth ({sock_depth}) must be <= standoff_h ({standoff_h}) to preserve solid Base floor."
        )

    z_axis = FreeCAD.Vector(0, 0, 1)
    ped = Part.makeCylinder(ped_r, standoff_h + 0.10, FreeCAD.Vector(x, y, z_floor - 0.10), z_axis)
    if base_collar_r > ped_r and base_collar_h > 0:
        collar = Part.makeCone(base_collar_r, ped_r, base_collar_h, FreeCAD.Vector(x, y, z_floor), z_axis)
        ped = ped.fuse(collar)

    cutter = _make_collet_socket_cutters(
        cx=x,
        cy=y,
        z_mouth=z_floor + standoff_h,
        outer_r=ped_r,
        opens_up=True,
        sock_depth=sock_depth,
        funnel_d=float(prof["collet_funnel_d"]),
        funnel_h=float(prof["collet_funnel_h"]),
        throat_d=float(prof["collet_throat_d"]),
        throat_len=float(prof["collet_throat_len"]),
        expand_h=float(prof["collet_expand_h"]),
        cavity_d=float(prof["collet_cavity_d"]),
        slot_w=float(prof["collet_slot_w"]),
        slot_depth=float(prof["collet_slot_depth"]),
        relief_hole_d=float(prof["collet_relief_hole_d"]),
        outer_chamfer=float(prof["collet_outer_chamfer"]),
        slot_cut_r_ext=max(ped_r, base_collar_r) + 0.60,
    )
    return ped, cutter


def make_collet_stacking_standoff(
    height: float,
    body_r: float | None = None,
    pcb_reg_collar_d: float | None = None,
    pcb_reg_collar_h: float = 1.30,
    pcb_hole_r: float | None = 1.375,
    material_profile: str = DEFAULT_MATERIAL_PROFILE,
) -> Part.Shape:
    """Build a support-free Hardened S2 stacking standoff (socket flat at Z=0, beaded pin on top)."""
    prof = get_material_profile(material_profile)
    body_r = float(prof["collet_standoff_r"] if body_r is None else body_r)
    sock_depth = float(prof["collet_sock_depth"])
    if height - sock_depth < 2.0:
        raise ValueError(
            f"Standoff height ({height} mm) minus sock_depth ({sock_depth} mm) must be >= 2.0 mm."
        )

    z_axis = FreeCAD.Vector(0, 0, 1)
    body = Part.makeCylinder(body_r, height, FreeCAD.Vector(0, 0, 0), z_axis)
    cutter = _make_collet_socket_cutters(
        cx=0.0,
        cy=0.0,
        z_mouth=0.0,
        outer_r=body_r,
        opens_up=False,
        sock_depth=sock_depth,
        funnel_d=float(prof["collet_funnel_d"]),
        funnel_h=float(prof["collet_funnel_h"]),
        throat_d=float(prof["collet_throat_d"]),
        throat_len=float(prof["collet_throat_len"]),
        expand_h=float(prof["collet_expand_h"]),
        cavity_d=float(prof["collet_cavity_d"]),
        slot_w=float(prof["collet_slot_w"]),
        slot_depth=float(prof["collet_slot_depth"]),
        relief_hole_d=float(prof["collet_relief_hole_d"]),
        outer_chamfer=float(prof["collet_outer_chamfer"]),
        slot_cut_r_ext=body_r + 0.60,
    )
    pin = _make_collet_beaded_pin(
        z_shoulder=height,
        pin_len=float(prof["collet_pin_len"]),
        core_d=float(prof["collet_pin_core_d"]),
        bead_d=float(prof["collet_pin_bead_d"]),
        bead_center=float(prof["collet_pin_bead_center"]),
        bead_span=float(prof["collet_pin_bead_span"]),
        tip_d=float(prof["collet_pin_tip_d"]),
        tip_cone_h=float(prof["collet_pin_tip_cone_h"]),
        pcb_reg_collar_d=pcb_reg_collar_d,
        pcb_reg_collar_h=pcb_reg_collar_h,
        pcb_hole_r=pcb_hole_r,
    )
    return body.cut(cutter).fuse(pin)


def make_collet_locking_plug(
    cap_r: float | None = None,
    cap_h: float | None = None,
    pcb_reg_collar_d: float | None = None,
    pcb_reg_collar_h: float = 1.30,
    pcb_hole_r: float | None = 1.375,
    material_profile: str = DEFAULT_MATERIAL_PROFILE,
) -> Part.Shape:
    """Build a cap-down Hardened S2 beaded locking plug (`Dia 5.60 x 2.00 mm` cap at Z=0..2.00)."""
    prof = get_material_profile(material_profile)
    cap_r = float(prof["collet_plug_cap_r"] if cap_r is None else cap_r)
    cap_h = float(prof["collet_plug_cap_h"] if cap_h is None else cap_h)

    z_axis = FreeCAD.Vector(0, 0, 1)
    cap = Part.makeCylinder(cap_r, cap_h, FreeCAD.Vector(0, 0, 0), z_axis)
    pin = _make_collet_beaded_pin(
        z_shoulder=cap_h,
        pin_len=float(prof["collet_pin_len"]),
        core_d=float(prof["collet_pin_core_d"]),
        bead_d=float(prof["collet_pin_bead_d"]),
        bead_center=float(prof["collet_pin_bead_center"]),
        bead_span=float(prof["collet_pin_bead_span"]),
        tip_d=float(prof["collet_pin_tip_d"]),
        tip_cone_h=float(prof["collet_pin_tip_cone_h"]),
        pcb_reg_collar_d=pcb_reg_collar_d,
        pcb_reg_collar_h=pcb_reg_collar_h,
        pcb_hole_r=pcb_hole_r,
    )
    return cap.fuse(pin)


def dock_collet_locking_plug(
    plug_local: Part.Shape,
    x: float,
    y: float,
    z_pcb_top: float,
    cap_h: float = 2.00,
) -> Part.Shape:
    """Flip local Hardened S2 locking plug upside-down so cap bottom seats flush on `z_pcb_top`."""
    return dock_locking_plug(plug_local, x, y, z_pcb_top, cap_h=cap_h)

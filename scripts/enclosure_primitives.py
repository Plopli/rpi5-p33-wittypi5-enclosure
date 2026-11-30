"""Reusable FreeCAD parametric primitives with proven FDM non-binding tolerances."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Sequence

import FreeCAD
import Mesh
import Part

# Default FDM-calibrated mechanical constants (mm)
DEFAULT_WALL_TH = 2.40          # 6 perimeters @ 0.40 mm nozzle
DEFAULT_CORNER_FILLET_R = 3.00  # Canonical outer vertical corner fillet radius
DEFAULT_PIN_EXT = 5.00          # Extension above top surface of each PCB
DEFAULT_PIN_R = 1.15            # Dia 2.30 mm (+0.45 mm clearance in dia 2.75 mm PCB hole)
DEFAULT_COLLAR_R = 1.35         # Dia 2.70 mm (< dia 2.75 mm M2.5 PCB hole)
DEFAULT_COLLAR_H = 0.40         # 45-deg root reinforcement collar height
DEFAULT_PEDESTAL_R = 3.00       # Dia 6.00 mm (matches M2.5 keepout zone)
DEFAULT_SPACER_SOCK_R = 1.40    # Dia 2.80 mm (+0.50 mm diametral / 0.25 mm radial over pin)
DEFAULT_LID_BORE_R = 1.45       # Dia 2.90 mm (+0.60 mm diametral clearance over pin)
DEFAULT_FOOT_PEG_HOLE_DEPTH = 2.00  # Legacy param kept for signature compatibility
DEFAULT_FEMALE_BORE_R = 1.40    # Dia 2.80 mm (+0.50 mm diametral / 0.25 mm radial over Dia 2.30 mm pin)
DEFAULT_FEMALE_FUNNEL_R = 1.90  # Dia 3.80 mm mouth (45-deg lead-in)
DEFAULT_FEMALE_FUNNEL_H = 1.00  # 1.00 mm 45-deg lead-in cone
DEFAULT_PIN_ENGAGE = 4.20       # Pin engagement depth inside female socket
DEFAULT_STACK_COLLAR_R = 1.35   # Dia 2.70 mm (< Dia 2.75 mm M2.5 PCB hole)
DEFAULT_STACK_COLLAR_H = 0.35   # Root collar height
DEFAULT_STACK_TIP_R = 0.55      # Conical tip radius
DEFAULT_STACK_CONE_H = 1.20     # Conical tip length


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


def make_pin(
    x: float,
    y: float,
    z_shoulder: float,
    total_h: float,
    pin_r: float = DEFAULT_PIN_R,
    collar_r: float = DEFAULT_COLLAR_R,
    collar_h: float = DEFAULT_COLLAR_H,
    tip_r: float = 0.60,
    cone_h: float = 1.00,
    pcb_hole_r: float | None = None,
) -> Part.Shape:
    """Build a vertical locator pin with 45-deg root collar and true truncated conical tip."""
    if total_h <= cone_h:
        raise ValueError(f"total_h ({total_h}) must exceed cone_h ({cone_h})")
    if pcb_hole_r is not None and collar_r >= pcb_hole_r:
        raise ValueError(
            f"collar_r ({collar_r}) must be < pcb_hole_r ({pcb_hole_r}) to avoid PCB hole collision"
        )

    shaft_h = total_h - cone_h
    base_pt = FreeCAD.Vector(x, y, z_shoulder)
    z_axis = FreeCAD.Vector(0, 0, 1)

    collar = Part.makeCone(collar_r, pin_r, collar_h, base_pt, z_axis)
    shaft = Part.makeCylinder(pin_r, shaft_h, base_pt, z_axis)
    cone = Part.makeCone(
        pin_r,
        tip_r,
        cone_h,
        FreeCAD.Vector(x, y, z_shoulder + shaft_h),
        z_axis,
    )
    return collar.fuse(shaft).fuse(cone)


def make_female_pocket(
    x: float,
    y: float,
    z_open: float,
    depth: float,
    bore_r: float = DEFAULT_SPACER_SOCK_R,
    funnel_r: float = 1.80,
    funnel_h: float = 0.80,
    overshoot: float = 0.10,
) -> Part.Shape:
    """Build a boolean cutter for a blind mating socket with conical lead-in funnel."""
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
    pin_r: float = DEFAULT_PIN_R,
    collar_r: float = DEFAULT_COLLAR_R,
    collar_h: float = DEFAULT_COLLAR_H,
    cone_h: float = 1.00,
    pcb_hole_r: float | None = None,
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
        cone_h=cone_h,
        pcb_hole_r=pcb_hole_r,
    )
    return pedestal.fuse(pin)


def make_standoff_spacer(
    height: float,
    lower_pin_ext: float = DEFAULT_PIN_EXT,
    upper_pcb_th: float = 1.50,
    upper_pin_ext: float = DEFAULT_PIN_EXT,
    body_r: float = DEFAULT_PEDESTAL_R,
    sock_r: float = DEFAULT_SPACER_SOCK_R,
    funnel_r: float = 1.80,
    sock_clearance: float = 1.80,
    pin_r: float = DEFAULT_PIN_R,
    collar_r: float = DEFAULT_COLLAR_R,
    collar_h: float = DEFAULT_COLLAR_H,
    cone_h: float = 1.00,
    pcb_hole_r: float | None = None,
) -> Part.Shape:
    """Build a stackable 3D-printable spacer with female bottom socket and male top pin."""
    sock_depth = lower_pin_ext + sock_clearance
    if sock_depth >= height - 2.0:
        raise ValueError(
            f"Spacer height ({height} mm) is too short for {sock_depth} mm blind socket; "
            "at least 2.0 mm solid core is required."
        )

    body = Part.makeCylinder(body_r, height, FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(0, 0, 1))
    cutter = make_female_pocket(0.0, 0.0, 0.0, depth=sock_depth, bore_r=sock_r, funnel_r=funnel_r)
    pin = make_pin(
        0.0,
        0.0,
        height,
        total_h=upper_pcb_th + upper_pin_ext,
        pin_r=pin_r,
        collar_r=collar_r,
        collar_h=collar_h,
        cone_h=cone_h,
        pcb_hole_r=pcb_hole_r,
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
    bore_r: float = DEFAULT_LID_BORE_R,
    funnel_r: float = 1.90,
    bore_clearance: float = 2.00,
) -> Part.Shape:
    """Fuse a clamping pillar onto `lid_shape` and bore a non-binding mating socket."""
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
    cutter = make_female_pocket(x, y, parting_z, depth=bore_depth, bore_r=bore_r, funnel_r=funnel_r)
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
    return wing_box.cut(slot)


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
    return wing_box.cut(slot)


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
    tol_k: float = 0.40,
    tol_y: float = 0.30,
    chamfer: float = 0.80,
) -> Part.Shape:
    """Build a single-enclosure sliding dovetail locking key with top pull tab."""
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
    tol_k: float = 0.40,
    tol_y: float = 0.30,
    chamfer: float = 0.80,
) -> Part.Shape:
    """Build a dual-bay cluster dovetail key bridging two adjacent enclosures."""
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
    shaft_below_pcb: float = 5.20,
    shaft_r: float = 1.15,
    tip_r: float = 0.70,
    cone_h: float = 0.90,
    cap_r: float = 2.50,
    cap_h: float = 2.20,
    collar_r: float = DEFAULT_COLLAR_R,
    collar_h: float = 0.35,
) -> Part.Shape:
    """Build an independent flanged PCB locking plug (cap at Z=0..cap_h for flat upside-down print)."""
    total_shaft_h = pcb_th + shaft_below_pcb
    if total_shaft_h <= cone_h:
        raise ValueError("pcb_th + shaft_below_pcb must exceed cone_h")
    z_axis = FreeCAD.Vector(0, 0, 1)
    cap = Part.makeCylinder(cap_r, cap_h, FreeCAD.Vector(0, 0, 0), z_axis)
    collar = Part.makeCone(collar_r, shaft_r, collar_h, FreeCAD.Vector(0, 0, cap_h), z_axis)
    shaft_h = total_shaft_h - cone_h
    shaft = Part.makeCylinder(shaft_r, shaft_h, FreeCAD.Vector(0, 0, cap_h), z_axis)
    cone = Part.makeCone(shaft_r, tip_r, cone_h, FreeCAD.Vector(0, 0, cap_h + shaft_h), z_axis)
    return cap.fuse(collar).fuse(shaft).fuse(cone)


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
    bore_r: float = DEFAULT_FEMALE_BORE_R,
    funnel_r: float = DEFAULT_FEMALE_FUNNEL_R,
    funnel_h: float = DEFAULT_FEMALE_FUNNEL_H,
    sock_depth: float = 6.00,
) -> tuple[Part.Shape, Part.Shape]:
    """Build a Base female pedestal solid and upward-opening blind socket cutter."""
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
        0.0, 0.0, 0.0, depth=sock_depth, bore_r=bore_r, funnel_r=funnel_r, funnel_h=funnel_h
    )
    pocket.rotate(FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(1, 0, 0), 180.0)
    pocket.translate(FreeCAD.Vector(x, y, z_floor + standoff_h))
    return ped, pocket


def make_stacking_standoff(
    height: float,
    lower_pcb_th: float,
    pin_engage: float = DEFAULT_PIN_ENGAGE,
    body_r: float = DEFAULT_PEDESTAL_R,
    bore_r: float = DEFAULT_FEMALE_BORE_R,
    funnel_r: float = DEFAULT_FEMALE_FUNNEL_R,
    funnel_h: float = DEFAULT_FEMALE_FUNNEL_H,
    sock_depth: float = 6.00,
    pin_r: float = DEFAULT_PIN_R,
    collar_r: float = DEFAULT_STACK_COLLAR_R,
    collar_h: float = DEFAULT_STACK_COLLAR_H,
    tip_r: float = DEFAULT_STACK_TIP_R,
    cone_h: float = DEFAULT_STACK_CONE_H,
    pcb_hole_r: float | None = 1.375,
) -> Part.Shape:
    """Build a support-free stacking standoff (socket flat at Z=0..sock_depth, male pin on top)."""
    if height - sock_depth < 2.0:
        raise ValueError(
            f"Standoff height ({height} mm) minus sock_depth ({sock_depth} mm) must be >= 2.0 mm."
        )
    z_axis = FreeCAD.Vector(0, 0, 1)
    body = Part.makeCylinder(body_r, height, FreeCAD.Vector(0, 0, 0), z_axis)
    cutter = make_female_pocket(
        0.0, 0.0, 0.0, depth=sock_depth, bore_r=bore_r, funnel_r=funnel_r, funnel_h=funnel_h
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

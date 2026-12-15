#!/usr/bin/env python3
"""Parametric 3-tier FreeCAD enclosure for Raspberry Pi 5 + 52Pi P33 NVMe PoE+ + Witty Pi 5.

Features:
- 3-tier support-free enclosure (Enclosure_Base + Enclosure_Mid + Enclosure_Lid) with
  canonical 2.40 mm walls and R = 3.00 mm outer vertical corner fillets.
- Inverted female-base stacking architecture (`material_profile="pla_hw"` default):
  * Enclosure_Base carries 4x female pedestals (Dia 2.80 mm bore, Dia 3.80 mm 45-deg funnel).
  * 20.00 mm Tier-1 and 15.00 mm Tier-2 male-female standoffs (Dia 2.60 mm pin, <= Dia 2.68 mm collar) stack cleanly through M2.5 holes.
  * 4x independent flanged Locking Plugs retain Witty Pi 5; flat Lid clamping bosses seat above.
- External sliding dovetail interlock (asymmetric 3-wing on Y+/Y-, exact 11.60 mm PLA-HW keys + Node 2 cluster support; unpinned due to shallow 6.00 mm Base height and 1.50 mm PCB-to-wall gap).
- Dedicated stepped front I/O bay (eliminates fragile < 2.4 mm teeth), Witty Pi 5 USB-C overmold
  pocket, P33 LED window, RPi5 PSW/STAT ergonomic scallop, Witty Pi 5 KF350 & button cutouts,
  stowed external wired RTC coin-cell bay, and rectilinear ventilation slots.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import FreeCAD
import Part

for _scripts_dir in (
    os.environ.get("FREECAD_ENCLOSURE_SCRIPTS"),
    str(Path(__file__).resolve().parent / "scripts"),
    str(Path.home() / ".gemini" / "config" / "skills" / "freecad-electronics-enclosure" / "scripts"),
):
    if _scripts_dir and Path(_scripts_dir).is_dir() and _scripts_dir not in sys.path:
        sys.path.insert(0, _scripts_dir)

from enclosure_primitives import (  # noqa: E402
    DEFAULT_CORNER_FILLET_R,
    DEFAULT_WALL_TH,
    apply_dovetail_bayonet_socket,
    dock_collet_locking_plug,
    dock_dovetail_bayonet_pin,
    dock_dovetail_key_dual,
    dock_dovetail_key_single,
    dock_stacking_standoff,
    export_assembly_step,
    export_printable_part,
    get_material_profile,
    make_collet_female_pedestal,
    make_collet_locking_plug,
    make_collet_stacking_standoff,
    make_dovetail_bayonet_pin,
    make_dovetail_key_bayonet,
    make_dovetail_key_dual,
    make_dovetail_wing,
    make_pin_socket_test_coupon,
    make_plate_grid,
    make_rounded_rect_prism,
    make_tpu_foot_and_cutter,
    orient_dovetail_key_flat,
)
from verify_enclosure import (  # noqa: E402
    assert_collet_s2_geometry,
    assert_d1_bayonet_kinematics,
    assert_dovetail_key_clearance,
    assert_dovetail_wing_track,
)

# ---------------------------------------------------------------------------
# Parametric Mechanical Constants (mm) — Rev 4 Cross-Polymer Standard
# ---------------------------------------------------------------------------
MATERIAL_PROFILE = "pla_hw"  # Identical Rev 4 D1+S2 geometry across pla_hw and engineering_polymer
_PROF = get_material_profile(MATERIAL_PROFILE)

PI5_PCB_L = 85.00
PI5_PCB_W = 56.00
PI5_PCB_TH = 1.40

P33_PCB_L = 88.00               # +3.00 mm front overhang flush with Pi 5 RJ45/USB bezels
P33_PCB_W = 56.00
P33_PCB_TH = 1.50

WITTY_PCB_L = 65.00
WITTY_PCB_W = 56.00
WITTY_PCB_TH = 1.50

MOUNT_HOLES = [
    (3.50, 3.50),    # Rear, USB-C side
    (61.50, 3.50),   # Front-61.5, USB-C/RJ45 side
    (3.50, 52.50),   # Rear, GPIO side
    (61.50, 52.50),  # Front-61.5, GPIO/USB2 side
]
PCB_HOLE_R = 1.375              # Dia 2.75 mm M2.5 mounting hole

WALL_TH = DEFAULT_WALL_TH       # 2.40 mm
FLOOR_TH = DEFAULT_WALL_TH      # 2.40 mm
ROOF_TH = DEFAULT_WALL_TH       # 2.40 mm
CORNER_FILLET_R = DEFAULT_CORNER_FILLET_R  # 3.00 mm

# Internal Cavity & Outer Envelope (Base floor bottom at Z = 0.00)
X_IN_MIN = -1.50
X_IN_MAX = 88.50                # Clears 88.00 mm 52Pi P33 front edge
Y_IN_MIN = -2.30                # Clears +2.20 mm inward D1 bayonet boss (-2.30..-0.10) behind Pi5/Witty PCB (Y=0)
Y_IN_MAX = 58.50                # Clears +2.20 mm inward D1 bayonet boss (56.30..58.50) behind PCBs (Y=56.00)

X_OUT_MIN = X_IN_MIN - WALL_TH  # -3.90
X_OUT_MAX = X_IN_MAX + WALL_TH  # 90.90
Y_OUT_MIN = Y_IN_MIN - WALL_TH  # -4.70
Y_OUT_MAX = Y_IN_MAX + WALL_TH  # 60.90

OUT_DX = X_OUT_MAX - X_OUT_MIN  # 94.80
OUT_DY = Y_OUT_MAX - Y_OUT_MIN  # 65.60

# Z-Stack Elevations
Z_FLOOR_BOT = 0.00
Z_FLOOR_TOP = FLOOR_TH          # 2.40
STANDOFF_H = 6.00               # Clears underside MicroSD (2.0 mm) & cooler push-pins (2.8 mm)
Z_PI5_BOT = Z_FLOOR_TOP + STANDOFF_H        # 8.40
Z_PI5_TOP = Z_PI5_BOT + PI5_PCB_TH          # 9.80
PARTING_Z1 = Z_PI5_TOP                      # 9.80 (Base: 0.00..9.80)

SPACER1_H = 20.00               # Pi 5 -> 52Pi P33 (clears Active Cooler + 15.8 mm USB cages)
Z_P33_BOT = Z_PI5_TOP + SPACER1_H           # 29.80
Z_P33_TOP = Z_P33_BOT + P33_PCB_TH          # 31.30

SPACER2_H = 15.00               # 52Pi P33 -> Witty Pi 5 (clears PoE transformer)
Z_WITTY_BOT = Z_P33_TOP + SPACER2_H         # 46.30
Z_WITTY_TOP = Z_WITTY_BOT + WITTY_PCB_TH    # 47.80
PARTING_Z2 = Z_WITTY_TOP                    # 47.80 (Mid: 9.80..47.80)

LID_INNER_H = 14.00             # Clears 9.2 mm Witty Pi 5 GPIO pins + CR2032 + KF350
Z_LID_IN = PARTING_Z2 + LID_INNER_H         # 61.80
Z_LID_OUT = Z_LID_IN + ROOF_TH              # 64.20 (Lid: 47.80..64.20)

# Female-Base Hardened S2 Stacking Tolerances (Rev 4: <= Dia 2.48 mm M2.5 guardrail)
PED_R = 3.20                    # Dia 6.40 mm Base pedestal
PED_COLLAR_R = 4.00             # Flared floor stiffening collar
PED_COLLAR_H = 0.80
SOCK_BORE_R = float(_PROF["standoff_bore_r"])      # 1.225 mm (Dia 2.45 mm collet throat)
SOCK_FUNNEL_R = float(_PROF["standoff_funnel_r"])  # 1.725 mm (Dia 3.45 mm)
SOCK_FUNNEL_H = float(_PROF["standoff_funnel_h"])  # 0.50 mm (45-deg inner funnel)
SOCK_DEPTH = float(_PROF["standoff_sock_depth"])   # 6.00 mm

PIN_R = float(_PROF["standoff_pin_r"])             # 1.10 mm (Dia 2.20 mm core / Dia 2.45 mm bead)
PIN_COLLAR_R = float(_PROF["standoff_collar_r"])   # 1.10 mm (0.00 mm step <= Dia 2.48 mm M2.5 guardrail)
PIN_COLLAR_H = float(_PROF["standoff_collar_h"])   # 0.00 mm
PIN_TIP_R = float(_PROF["standoff_pin_tip_r"])     # 0.65 mm (Dia 1.30 mm)
PIN_CONE_H = float(_PROF["standoff_pin_cone_h"])   # 1.20 mm
PIN_ENGAGE = float(_PROF["standoff_pin_engage"])   # 4.20 mm inside socket
PLUG_CAP_R = 2.80               # Dia 5.60 mm cap
PLUG_CAP_H = 2.00
LID_BOSS_R = 2.80
LID_BOSS_CLEARANCE = 0.30       # Flat clamping boss stops 0.30 mm above Locking Plug cap

# Dovetail Wings (Asymmetric 3-wing on Y+ and Y-) + Rev 4 D1 Bayonet Cam Locks
DT_WING_W = 22.00
DT_DX = 5.00
DT_W_IN = 8.00
DT_W_OUT = 12.00
DT_BASE_STOP_Z = 1.80           # 1.80 mm stop shelf (clears Base D1 counterbore above 0.80 mm chamfer)
DT_KEY_H = Z_LID_OUT - DT_BASE_STOP_Z              # 62.40 mm flush D1 bayonet key (no pull tab)
DT_YPLUS_XS = [20.00, 68.00]
DT_YMINUS_XS = [68.00]
DT_PIN_Z_BASE = 5.50            # Local Z = 3.70; bottom > 0.80 mm chamfer, teardrop apex 9.32 < 9.80
DT_PIN_Z_LID = 56.50            # Local Z = 54.70; roof-down apex 52.68 > 47.80, top 59.20 < 61.80
CLUSTER_PITCH_Y = OUT_DY + 2.0 * DT_DX      # 75.60 mm

# TPU Foot Positions (strictly inside 2.40 mm floor, clear of pedestals and floor vents)
FOOT_POSITIONS = [
    (16.00, 12.00),
    (76.00, 12.00),
    (16.00, 44.00),
    (76.00, 44.00),
]

# Design assertions so tolerances cannot silently regress
assert SOCK_BORE_R - PIN_R >= 0.10 - 1e-6, "Diametral clearance must be >= 0.20 mm"
assert PIN_COLLAR_R <= 1.24 + 1e-6, "Rev 4 M2.5 pass-through collar must stay <= Dia 2.48 mm"
assert SOCK_DEPTH - PIN_ENGAGE >= 1.80 - 1e-6, "Axial socket headroom must be >= 1.80 mm"
assert SOCK_DEPTH <= STANDOFF_H + 1e-6, "Base socket must not pierce Base floor"


def make_box(x0: float, x1: float, y0: float, y1: float, z0: float, z1: float) -> Part.Shape:
    return Part.makeBox(x1 - x0, y1 - y0, z1 - z0, FreeCAD.Vector(x0, y0, z0))


def make_pcb_with_holes(length: float, width: float, th: float, z0: float) -> Part.Shape:
    """Build a rectangular PCB solid with 4x Dia 2.75 mm M2.5 mounting holes."""
    pcb = make_box(0.0, length, 0.0, width, z0, z0 + th)
    z_axis = FreeCAD.Vector(0, 0, 1)
    for mx, my in MOUNT_HOLES:
        if mx < length - 1.5 and my < width - 1.5:
            hole = Part.makeCylinder(PCB_HOLE_R, th + 0.4, FreeCAD.Vector(mx, my, z0 - 0.2), z_axis)
            pcb = pcb.cut(hole)
    return pcb


def build_hardware_mockups() -> dict[str, Part.Shape]:
    """Create bounding solids for RPi 5, 52Pi P33, Witty Pi 5, cooler, SSD, and wired RTC."""
    z_axis = FreeCAD.Vector(0, 0, 1)

    # 1. Raspberry Pi 5 PCB + Ports + Active Cooler
    pi5_pcb = make_pcb_with_holes(PI5_PCB_L, PI5_PCB_W, PI5_PCB_TH, Z_PI5_BOT)
    pi5_parts = [
        pi5_pcb,
        # Front (+X) RJ45, USB 3.0, USB 2.0 (overhang to X = 88.0)
        make_box(67.00, 88.00, 2.20, 18.20, Z_PI5_TOP, Z_PI5_TOP + 13.60),   # RJ45
        make_box(71.00, 88.00, 21.85, 36.35, Z_PI5_TOP, Z_PI5_TOP + 15.80),  # USB 3.0
        make_box(71.00, 88.00, 39.75, 54.25, Z_PI5_TOP, Z_PI5_TOP + 15.80),  # USB 2.0
        # Side (-Y) USB-C, Micro-HDMI0, Micro-HDMI1
        make_box(6.70, 15.70, -1.25, 7.50, Z_PI5_TOP, Z_PI5_TOP + 3.30),     # USB-C
        make_box(22.55, 29.05, -1.43, 6.50, Z_PI5_TOP, Z_PI5_TOP + 3.20),    # HDMI0
        make_box(35.95, 42.45, -1.43, 6.50, Z_PI5_TOP, Z_PI5_TOP + 3.20),    # HDMI1
        # Rear (-X) MicroSD (underside), PSW button, STAT LED
        make_box(-2.50, 13.00, 22.00, 34.00, Z_PI5_BOT - 2.00, Z_PI5_BOT),   # MicroSD card
        make_box(0.00, 3.50, 17.15, 20.35, Z_PI5_TOP, Z_PI5_TOP + 3.10),     # PSW button
        make_box(0.00, 2.00, 12.90, 15.90, Z_PI5_TOP, Z_PI5_TOP + 1.70),     # STAT LED
        # Official Active Cooler (heatsink body + diagonal underside push-pins)
        make_box(14.00, 66.00, 8.00, 48.00, Z_PI5_TOP, Z_PI5_TOP + 13.50),
        Part.makeCylinder(2.20, 2.80, FreeCAD.Vector(10.0, 10.6, Z_PI5_BOT - 2.80), z_axis),
        Part.makeCylinder(2.20, 2.80, FreeCAD.Vector(67.0, 45.4, Z_PI5_BOT - 2.80), z_axis),
    ]
    pi5_solid = pi5_parts[0]
    for p in pi5_parts[1:]:
        pi5_solid = pi5_solid.fuse(p)

    # 2. 52Pi P33 (EP-0241) M.2 NVMe M-Key 2280 + PoE+ HAT
    p33_pcb = make_pcb_with_holes(P33_PCB_L, P33_PCB_W, P33_PCB_TH, Z_P33_BOT)
    p33_parts = [
        p33_pcb,
        make_box(0.00, 84.00, 26.00, 48.00, Z_P33_TOP, Z_P33_TOP + 6.20),    # M.2 2280 SSD + socket
        make_box(28.00, 48.00, 8.00, 24.50, Z_P33_TOP, Z_P33_TOP + 10.20),   # TNK PoE transformer
        make_box(7.10, 57.90, 50.00, 55.00, Z_PI5_TOP, Z_P33_BOT),           # 40-pin GPIO riser
        make_box(65.50, 70.50, 7.00, 12.50, Z_PI5_TOP, Z_P33_BOT),           # 4-pin PoE header (inboard of 61.5, 3.5)
    ]
    p33_solid = p33_parts[0]
    for p in p33_parts[1:]:
        p33_solid = p33_solid.fuse(p)

    # 3. UUGear Witty Pi 5 HAT+
    witty_pcb = make_pcb_with_holes(WITTY_PCB_L, WITTY_PCB_W, WITTY_PCB_TH, Z_WITTY_BOT)
    witty_btn = Part.makeCylinder(
        3.50, 12.30, FreeCAD.Vector(-5.50, 43.36, Z_WITTY_TOP + 3.90), FreeCAD.Vector(1, 0, 0)
    )
    witty_parts = [
        witty_pcb,
        make_box(6.70, 15.70, -1.50, 7.50, Z_WITTY_TOP, Z_WITTY_TOP + 3.80),  # USB-C 5V IN
        make_box(-1.50, 7.00, 10.75, 18.75, Z_WITTY_TOP - 0.5, Z_WITTY_TOP + 10.00),  # KF350-2P
        witty_btn,                                                             # Rear power button
        make_box(35.00, 58.00, 20.00, 44.00, Z_WITTY_TOP, Z_WITTY_TOP + 6.70), # CR2032 holder
        make_box(7.10, 57.90, 50.00, 55.00, Z_P33_TOP, Z_WITTY_BOT),           # Lower 40-pin riser
        make_box(7.10, 57.90, 50.00, 55.00, Z_WITTY_TOP, Z_WITTY_TOP + 9.20),  # Top pass-through pins
    ]
    witty_solid = witty_parts[0]
    for p in witty_parts[1:]:
        witty_solid = witty_solid.fuse(p)

    # 4. Stowed external wired RTC coin-cell in open front bay above P33 SSD (X=65..88)
    rtc_battery = Part.makeCylinder(
        10.50, 4.80, FreeCAD.Vector(76.50, 28.00, Z_P33_TOP + 12.00), z_axis
    )

    return {
        "Board_RPi5": pi5_solid,
        "HAT_52Pi_P33": p33_solid,
        "HAT_WittyPi5": witty_solid,
        "Board_RTC_Battery_Stowed": rtc_battery,
    }


def build_base() -> tuple[Part.Shape, Part.Shape]:
    """Build Enclosure_Base with 4x female pedestals, floor vents, TPU pockets, and Y+/- wings."""
    outer = make_rounded_rect_prism(
        X_OUT_MIN, X_OUT_MAX, Y_OUT_MIN, Y_OUT_MAX, Z_FLOOR_BOT, PARTING_Z1, CORNER_FILLET_R
    )
    cavity = make_box(X_IN_MIN, X_IN_MAX, Y_IN_MIN, Y_IN_MAX, Z_FLOOR_TOP, PARTING_Z1 + 1.0)
    base = outer.cut(cavity)

    # 4x Hardened S2 Female Pedestals
    ped_solids = []
    sock_cutters = []
    for mx, my in MOUNT_HOLES:
        ped, pocket = make_collet_female_pedestal(
            mx,
            my,
            Z_FLOOR_TOP,
            STANDOFF_H,
            ped_r=PED_R,
            base_collar_r=PED_COLLAR_R,
            base_collar_h=PED_COLLAR_H,
            sock_depth=SOCK_DEPTH,
            material_profile=MATERIAL_PROFILE,
        )
        ped_solids.append(ped)
        sock_cutters.append(pocket)
    for ped in ped_solids:
        base = base.fuse(ped)
    for pocket in sock_cutters:
        base = base.cut(pocket)

    # Rear (-X) MicroSD U-slot + PSW/STAT lower lip relief
    x_r0, x_r1 = X_OUT_MIN - 0.6, X_IN_MIN + 0.15
    base = base.cut(make_box(x_r0, x_r1, 21.00, 35.00, 5.40, PARTING_Z1 + 0.5))  # MicroSD
    base = base.cut(make_box(x_r0, x_r1, 12.00, 21.00, 8.80, PARTING_Z1 + 0.5))  # PSW/STAT notch

    # Side (-Y) lower connector relief notches (USB-C, Micro-HDMI0, Micro-HDMI1)
    y_s0, y_s1 = Y_OUT_MIN - 0.6, Y_IN_MIN + 0.15
    base = base.cut(make_box(5.20, 17.20, y_s0, y_s1, 7.80, PARTING_Z1 + 0.5))
    base = base.cut(make_box(20.80, 30.80, y_s0, y_s1, 8.20, PARTING_Z1 + 0.5))
    base = base.cut(make_box(34.20, 44.20, y_s0, y_s1, 8.20, PARTING_Z1 + 0.5))

    # Bottom floor rectilinear ventilation slots (3.0 mm wide @ 5.5 mm pitch)
    for ix in range(7):
        vx = 27.00 + ix * 5.50
        base = base.cut(make_box(vx, vx + 3.00, 14.00, 42.00, -0.5, Z_FLOOR_TOP + 0.5))

    # Snap-in TPU foot pockets strictly < FLOOR_TH
    tpu_foot = None
    for fx, fy in FOOT_POSITIONS:
        foot_cutter, tpu_foot = make_tpu_foot_and_cutter(
            fx, fy, Z_FLOOR_BOT, floor_th=FLOOR_TH, peg_hole_depth=2.00
        )
        base = base.cut(foot_cutter)

    # Asymmetric 3-wing external dovetails + Rev 4 D1 Bayonet Cam sockets (stop shelf at Z = 1.80)
    for xc in DT_YPLUS_XS:
        base = base.fuse(
            make_dovetail_wing(xc, Y_OUT_MAX, side=1, z_wing_min=0.0, z_slot_min=DT_BASE_STOP_Z, z_top=PARTING_Z1)
        )
        base = apply_dovetail_bayonet_socket(
            base,
            center_u=xc,
            wall_outer=Y_OUT_MAX,
            z_lock=DT_PIN_Z_BASE,
            side=1,
            axis="y",
            wall_th=WALL_TH,
            corbel_dir="down",
            boss_w=11.00,
            boss_z_apex_half=4.30,
            boss_z_corbel_half=3.00,
            z_floor_clamp=Z_FLOOR_TOP,
            z_roof_clamp=PARTING_Z1,
            material_profile=MATERIAL_PROFILE,
        )
    for xc in DT_YMINUS_XS:
        base = base.fuse(
            make_dovetail_wing(xc, Y_OUT_MIN, side=-1, z_wing_min=0.0, z_slot_min=DT_BASE_STOP_Z, z_top=PARTING_Z1)
        )
        base = apply_dovetail_bayonet_socket(
            base,
            center_u=xc,
            wall_outer=Y_OUT_MIN,
            z_lock=DT_PIN_Z_BASE,
            side=-1,
            axis="y",
            wall_th=WALL_TH,
            corbel_dir="down",
            boss_w=11.00,
            boss_z_apex_half=4.30,
            boss_z_corbel_half=3.00,
            z_floor_clamp=Z_FLOOR_TOP,
            z_roof_clamp=PARTING_Z1,
            material_profile=MATERIAL_PROFILE,
        )

    return base, tpu_foot


def build_mid() -> Part.Shape:
    """Build Enclosure_Mid (9.80..47.80) with stepped front bay, side/rear ports, vents, and wings."""
    outer = make_rounded_rect_prism(
        X_OUT_MIN, X_OUT_MAX, Y_OUT_MIN, Y_OUT_MAX, PARTING_Z1, PARTING_Z2, CORNER_FILLET_R
    )
    cavity = make_box(X_IN_MIN, X_IN_MAX, Y_IN_MIN, Y_IN_MAX, PARTING_Z1 - 1.0, PARTING_Z2 + 1.0)
    mid = outer.cut(cavity)

    # Front (+X) Pi 5 stepped port bay (merges RJ45 + USB3 + USB2 -> zero <2.4 mm hanging teeth)
    x_f0, x_f1 = X_IN_MAX - 0.15, X_OUT_MAX + 0.6
    mid = mid.cut(make_box(x_f0, x_f1, 1.20, 19.20, PARTING_Z1 - 0.5, Z_PI5_TOP + 14.80))   # RJ45
    mid = mid.cut(make_box(x_f0, x_f1, 19.00, 55.10, PARTING_Z1 - 0.5, Z_PI5_TOP + 17.00))  # USB3 + USB2

    # Front (+X) upper cooling slots across NVMe SSD / PoE zone (Z = 33.5..43.5)
    for iy in range(6):
        vy = 13.00 + iy * 5.50
        mid = mid.cut(make_box(x_f0, x_f1, vy, vy + 3.00, 33.50, 43.50))

    # Side (-Y) Pi 5 USB-C & Micro-HDMI0/1 + P33 LEDs + Witty Pi 5 USB-C lower cradle & overmold
    y_s0, y_s1 = Y_OUT_MIN - 0.6, Y_IN_MIN + 0.15
    mid = mid.cut(make_box(5.20, 17.20, y_s0, y_s1, PARTING_Z1 - 0.5, Z_PI5_TOP + 5.40))   # Pi5 USB-C
    mid = mid.cut(make_box(20.80, 30.80, y_s0, y_s1, PARTING_Z1 - 0.5, Z_PI5_TOP + 4.80))  # Micro-HDMI0
    mid = mid.cut(make_box(34.20, 44.20, y_s0, y_s1, PARTING_Z1 - 0.5, Z_PI5_TOP + 4.80))  # Micro-HDMI1
    mid = mid.cut(make_box(4.00, 20.00, y_s0, y_s1, Z_P33_TOP, Z_P33_TOP + 3.80))          # P33 LEDs window
    mid = mid.cut(make_box(4.10, 18.30, y_s0, y_s1, Z_WITTY_BOT + 0.5, PARTING_Z2 + 0.5))  # Witty USB-C U-cradle
    mid = mid.cut(make_box(2.95, 19.45, y_s0, Y_OUT_MIN + 1.20, 45.00, PARTING_Z2 + 0.5))  # Overmold pocket

    # Rear (-X) Pi 5 PSW + STAT window + ergonomic finger scallop, plus Witty Pi 5 lower U-cradles
    x_r0, x_r1 = X_OUT_MIN - 0.6, X_IN_MIN + 0.15
    mid = mid.cut(make_box(x_r0, x_r1, 12.00, 21.00, PARTING_Z1 - 0.5, Z_PI5_TOP + 4.40))  # PSW + STAT
    mid = mid.cut(make_box(x_r0, X_OUT_MIN + 1.20, 10.50, 22.50, 8.80, 15.50))             # Finger scallop
    mid = mid.cut(make_box(x_r0, x_r1, 9.50, 20.00, Z_WITTY_BOT + 0.5, PARTING_Z2 + 0.5))  # KF350 lower U-cradle
    witty_btn_cut = Part.makeCylinder(
        4.90, WALL_TH + 1.0, FreeCAD.Vector(X_OUT_MIN - 0.5, 43.36, Z_WITTY_TOP + 3.90), FreeCAD.Vector(1, 0, 0)
    )
    mid = mid.cut(witty_btn_cut)

    # Side (+Y) cooling slots between dovetail wings (X = 36.5..50.5, clear by >= 5 mm)
    y_p0, y_p1 = Y_IN_MAX - 0.15, Y_OUT_MAX + 0.6
    for ix in range(3):
        vx = 36.50 + ix * 5.50
        mid = mid.cut(make_box(vx, vx + 3.00, y_p0, y_p1, 18.00, 42.00))

    # Dovetail wings on Y+ and Y-
    for xc in DT_YPLUS_XS:
        mid = mid.fuse(
            make_dovetail_wing(
                xc, Y_OUT_MAX, side=1, z_wing_min=PARTING_Z1, z_slot_min=PARTING_Z1 - 0.5, z_top=PARTING_Z2
            )
        )
    for xc in DT_YMINUS_XS:
        mid = mid.fuse(
            make_dovetail_wing(
                xc, Y_OUT_MIN, side=-1, z_wing_min=PARTING_Z1, z_slot_min=PARTING_Z1 - 0.5, z_top=PARTING_Z2
            )
        )

    return mid


def build_lid() -> Part.Shape:
    """Build Enclosure_Lid (47.80..64.20) with flat clamping bosses, U-slots, vents, and wings."""
    outer = make_rounded_rect_prism(
        X_OUT_MIN, X_OUT_MAX, Y_OUT_MIN, Y_OUT_MAX, PARTING_Z2, Z_LID_OUT, CORNER_FILLET_R
    )
    cavity = make_box(X_IN_MIN, X_IN_MAX, Y_IN_MIN, Y_IN_MAX, PARTING_Z2 - 1.0, Z_LID_IN)
    lid = outer.cut(cavity)

    # 4x Flat Clamping Bosses (no fragile Lid pins; stops 0.30 mm above Locking Plug caps)
    z_boss_bot = PARTING_Z2 + PLUG_CAP_H + LID_BOSS_CLEARANCE  # 50.10
    z_axis = FreeCAD.Vector(0, 0, 1)
    for mx, my in MOUNT_HOLES:
        boss = Part.makeCylinder(
            LID_BOSS_R,
            (Z_LID_IN + 0.10) - z_boss_bot,
            FreeCAD.Vector(mx, my, z_boss_bot),
            z_axis,
        )
        lid = lid.fuse(boss)

    # Side (-Y) Witty Pi 5 USB-C U-slot + outer 1.20 mm overmold relief pocket
    y_s0, y_s1 = Y_OUT_MIN - 0.6, Y_IN_MIN + 0.15
    lid = lid.cut(make_box(4.10, 18.30, y_s0, y_s1, PARTING_Z2 - 0.5, PARTING_Z2 + 7.50))
    lid = lid.cut(make_box(2.95, 19.45, y_s0, Y_OUT_MIN + 1.20, PARTING_Z2 - 0.5, PARTING_Z2 + 8.70))

    # Rear (-X) Witty Pi 5 KF350-2P terminal bay + Power Button keyhole (Dia 9.80 mm)
    x_r0, x_r1 = X_OUT_MIN - 0.6, X_IN_MIN + 0.15
    lid = lid.cut(make_box(x_r0, x_r1, 9.50, 20.00, PARTING_Z2 - 0.5, PARTING_Z2 + 11.00))
    witty_btn_cut = Part.makeCylinder(
        4.90, WALL_TH + 1.0, FreeCAD.Vector(X_OUT_MIN - 0.5, 43.36, Z_WITTY_TOP + 3.90), FreeCAD.Vector(1, 0, 0)
    )
    lid = lid.cut(witty_btn_cut)

    # Top roof rectilinear ventilation slots (10x 3.0 mm @ 5.5 mm pitch, clear of clamping bosses)
    for ix in range(10):
        vx = 14.00 + ix * 5.50
        lid = lid.cut(make_box(vx, vx + 3.00, 12.00, 44.00, Z_LID_IN - 0.5, Z_LID_OUT + 0.5))

    # Dovetail wings extending flush to Z_LID_OUT + Rev 4 D1 Bayonet Cam sockets
    for xc in DT_YPLUS_XS:
        lid = lid.fuse(
            make_dovetail_wing(
                xc, Y_OUT_MAX, side=1, z_wing_min=PARTING_Z2, z_slot_min=PARTING_Z2 - 0.5, z_top=Z_LID_OUT
            )
        )
        lid = apply_dovetail_bayonet_socket(
            lid,
            center_u=xc,
            wall_outer=Y_OUT_MAX,
            z_lock=DT_PIN_Z_LID,
            side=1,
            axis="y",
            wall_th=WALL_TH,
            corbel_dir="up",
            boss_w=11.00,
            z_floor_clamp=PARTING_Z2 + 0.50,
            z_roof_clamp=Z_LID_IN,
            material_profile=MATERIAL_PROFILE,
        )
    for xc in DT_YMINUS_XS:
        lid = lid.fuse(
            make_dovetail_wing(
                xc, Y_OUT_MIN, side=-1, z_wing_min=PARTING_Z2, z_slot_min=PARTING_Z2 - 0.5, z_top=Z_LID_OUT
            )
        )
        lid = apply_dovetail_bayonet_socket(
            lid,
            center_u=xc,
            wall_outer=Y_OUT_MIN,
            z_lock=DT_PIN_Z_LID,
            side=-1,
            axis="y",
            wall_th=WALL_TH,
            corbel_dir="up",
            boss_w=11.00,
            z_floor_clamp=PARTING_Z2 + 0.50,
            z_roof_clamp=Z_LID_IN,
            material_profile=MATERIAL_PROFILE,
        )

    return lid


def build_example_test_stack_plate(
    standoff_15: Part.Shape, plug_single: Part.Shape
) -> Part.Shape:
    """Build a compact 1-column test plate (1x Hardened S2 Base pedestal block + 1x 15 mm standoff + 1x plug)."""
    ped_block = Part.makeBox(14.0, 14.0, Z_FLOOR_TOP, FreeCAD.Vector(0.0, 0.0, 0.0))
    ped, pocket = make_collet_female_pedestal(
        7.0,
        7.0,
        Z_FLOOR_TOP,
        STANDOFF_H,
        ped_r=PED_R,
        base_collar_r=PED_COLLAR_R,
        base_collar_h=PED_COLLAR_H,
        sock_depth=SOCK_DEPTH,
        material_profile=MATERIAL_PROFILE,
    )
    ped_block = ped_block.fuse(ped).cut(pocket)

    st_copy = standoff_15.copy()
    st_copy.translate(FreeCAD.Vector(22.0, 7.0, 0.0))

    pl_copy = plug_single.copy()
    pl_copy.translate(FreeCAD.Vector(34.0, 7.0, 0.0))

    return ped_block.fuse(st_copy).fuse(pl_copy)


def main() -> int:
    out_dir = Path(__file__).resolve().parent
    out_dir.mkdir(parents=True, exist_ok=True)

    doc = FreeCAD.newDocument("RPi5_P33_WittyPi5_Enclosure")

    # 1. Hardware mockups (Node 1)
    mockups = build_hardware_mockups()
    for name, shp in mockups.items():
        obj = doc.addObject("Part::Feature", name)
        obj.Shape = shp

    # 2. Node 1 Shells & TPU Foot
    base_shp, foot_shp = build_base()
    mid_shp = build_mid()
    lid_shp = build_lid()

    obj_base = doc.addObject("Part::Feature", "Enclosure_Base")
    obj_base.Shape = base_shp
    obj_mid = doc.addObject("Part::Feature", "Enclosure_Mid")
    obj_mid.Shape = mid_shp
    obj_lid = doc.addObject("Part::Feature", "Enclosure_Lid")
    obj_lid.Shape = lid_shp

    # 3. Hardened S2 Stacking Male-Female Standoffs (Tier 1: 20 mm, Tier 2: 15 mm) & Beaded Locking Plugs
    standoff_t1 = make_collet_stacking_standoff(
        height=SPACER1_H,
        pcb_hole_r=PCB_HOLE_R,
        material_profile=MATERIAL_PROFILE,
    )
    standoff_t2 = make_collet_stacking_standoff(
        height=SPACER2_H,
        pcb_hole_r=PCB_HOLE_R,
        material_profile=MATERIAL_PROFILE,
    )
    plug_single = make_collet_locking_plug(
        cap_r=PLUG_CAP_R,
        cap_h=PLUG_CAP_H,
        pcb_hole_r=PCB_HOLE_R,
        material_profile=MATERIAL_PROFILE,
    )

    doc.addObject("Part::Feature", "Standoff_T1_Single").Shape = standoff_t1
    doc.addObject("Part::Feature", "Standoff_T2_Single").Shape = standoff_t2
    doc.addObject("Part::Feature", "Locking_Plug_Single").Shape = plug_single

    st1_plate = make_plate_grid(standoff_t1, cols=2, rows=2, pitch_x=16.0, pitch_y=16.0)
    st2_plate = make_plate_grid(standoff_t2, cols=2, rows=2, pitch_x=16.0, pitch_y=16.0)
    plug_plate = make_plate_grid(plug_single, cols=2, rows=2, pitch_x=14.0, pitch_y=14.0)

    doc.addObject("Part::Feature", "Standoffs_20mm_Plate_4x").Shape = st1_plate
    doc.addObject("Part::Feature", "Standoffs_15mm_Plate_4x").Shape = st2_plate
    doc.addObject("Part::Feature", "Locking_Plugs_Plate_4x").Shape = plug_plate

    docked_st1_names, docked_st2_names, docked_plug_names = [], [], []
    for idx, (mx, my) in enumerate(MOUNT_HOLES):
        n1 = f"Standoff_T1_Docked_{idx}"
        doc.addObject("Part::Feature", n1).Shape = dock_stacking_standoff(standoff_t1, mx, my, Z_P33_BOT)
        docked_st1_names.append(n1)

        n2 = f"Standoff_T2_Docked_{idx}"
        doc.addObject("Part::Feature", n2).Shape = dock_stacking_standoff(standoff_t2, mx, my, Z_WITTY_BOT)
        docked_st2_names.append(n2)

        np_name = f"Locking_Plug_Docked_{idx}"
        doc.addObject("Part::Feature", np_name).Shape = dock_collet_locking_plug(
            plug_single, mx, my, Z_WITTY_TOP, cap_h=PLUG_CAP_H
        )
        docked_plug_names.append(np_name)

    # 4. Rev 4 D1 Bayonet Cam Keys (3x Single + 6x CamPins + Dual Cluster)
    key_single = make_dovetail_key_bayonet(
        height=DT_KEY_H,
        lock_zs=[DT_PIN_Z_BASE - DT_BASE_STOP_Z, DT_PIN_Z_LID - DT_BASE_STOP_Z],
        dx_wing=DT_DX,
        material_profile=MATERIAL_PROFILE,
    )
    key_dual = make_dovetail_key_dual(height=DT_KEY_H, material_profile=MATERIAL_PROFILE)
    cam_pin = make_dovetail_bayonet_pin(material_profile=MATERIAL_PROFILE)
    doc.addObject("Part::Feature", "Dovetail_Key_Bayonet").Shape = key_single
    doc.addObject("Part::Feature", "Dovetail_Key_Dual").Shape = key_dual
    doc.addObject("Part::Feature", "Dovetail_Bayonet_CamPin").Shape = cam_pin

    key_single_plate = make_plate_grid(
        orient_dovetail_key_flat(key_single), cols=3, rows=1, pitch_x=16.0, pitch_y=12.0
    )
    key_dual_plate = make_plate_grid(key_dual, cols=2, rows=1, pitch_x=16.0, pitch_y=14.0)
    cam_pin_plate = make_plate_grid(cam_pin, cols=3, rows=2, pitch_x=10.0, pitch_y=12.0)
    doc.addObject("Part::Feature", "Dovetail_Keys_Bayonet_Plate_3x").Shape = key_single_plate
    doc.addObject("Part::Feature", "Dovetail_Keys_Dual_Plate_2x").Shape = key_dual_plate
    doc.addObject("Part::Feature", "Dovetail_Bayonet_CamPins_Plate_6x").Shape = cam_pin_plate

    docked_key_names: list[str] = []
    docked_key_shps: list[Part.Shape] = []
    docked_pin_names: list[str] = []
    pin_to_key_pairs: list[tuple[str, str, str]] = []
    d1_specs: list[dict] = []
    for side, wall_y, xs_list, prefix in (
        (1, Y_OUT_MAX, DT_YPLUS_XS, "YP"),
        (-1, Y_OUT_MIN, DT_YMINUS_XS, "YM"),
    ):
        for idx, xc in enumerate(xs_list):
            kn = f"Dovetail_Key_Docked_{prefix}{idx}"
            k_shp = dock_dovetail_key_single(
                key_single, xc, wall_y, side=side, z_slot=DT_BASE_STOP_Z, axis="y"
            )
            doc.addObject("Part::Feature", kn).Shape = k_shp
            docked_key_names.append(kn)
            docked_key_shps.append(k_shp)

            assert_dovetail_wing_track(
                base_shp, center_u=xc, wall_outer=wall_y, side=side, axis="y", dx_wing=DT_DX,
                z_probe=DT_PIN_Z_BASE, label=f"Base_{prefix}{idx}",
            )
            assert_dovetail_wing_track(
                lid_shp, center_u=xc, wall_outer=wall_y, side=side, axis="y", dx_wing=DT_DX,
                z_probe=DT_PIN_Z_LID, label=f"Lid_{prefix}{idx}",
            )
            assert_dovetail_key_clearance(
                k_shp, base_shp, min_clearance=0.16, label=f"{kn}_Base",
                z_slice=(DT_PIN_Z_BASE - 1.0, DT_PIN_Z_BASE + 1.0),
            )
            assert_dovetail_key_clearance(
                k_shp, {"Mid": mid_shp, "Lid": lid_shp}, min_clearance=0.16, label=kn
            )

            for tag, wall_name, wall_shp, zp in (
                ("Base", "Enclosure_Base", base_shp, DT_PIN_Z_BASE),
                ("Lid", "Enclosure_Lid", lid_shp, DT_PIN_Z_LID),
            ):
                pn = f"Dovetail_Bayonet_CamPin_Docked_{prefix}{idx}_{tag}"
                doc.addObject("Part::Feature", pn).Shape = dock_dovetail_bayonet_pin(
                    cam_pin, xc, wall_y, zp, side=side, axis="y", dx_wing=DT_DX, rot_deg=90.0
                )
                docked_pin_names.append(pn)
                pin_to_key_pairs.append((pn, kn, wall_name))
                assert_d1_bayonet_kinematics(
                    cam_pin, k_shp, wall_shp, z_lock=zp,
                    center_u=xc, wall_outer=wall_y, side=side, axis="y", dx_wing=DT_DX,
                )
                d1_specs.append({
                    "label": f"D1_{prefix}{idx}_{tag}",
                    "wing_obj": wall_name,
                    "wall_obj": wall_name,
                    "key_obj": kn,
                    "pin_obj": "Dovetail_Bayonet_CamPin",
                    "center_u": xc,
                    "wall_outer": wall_y,
                    "side": side,
                    "axis": "y",
                    "z_lock": zp,
                    "z_probe": zp,
                    "dx_wing": DT_DX,
                })

    t1_dock_origin = dock_stacking_standoff(standoff_t1, 0.0, 0.0, 0.0)
    for idx, (mx, my) in enumerate(MOUNT_HOLES):
        assert_collet_s2_geometry(
            base_shp, standoff_t1, standoff_t2, ped_xy=(mx, my), z_ped_top=Z_PI5_BOT,
            standoff_h=SPACER1_H, pcb_th=P33_PCB_TH, pcb_hole_d=2.0 * PCB_HOLE_R, cap_h=SPACER2_H,
        )
        assert_collet_s2_geometry(
            t1_dock_origin, standoff_t2, plug_single, ped_xy=(0.0, 0.0), z_ped_top=0.0,
            standoff_h=SPACER2_H, pcb_th=WITTY_PCB_TH, pcb_hole_d=2.0 * PCB_HOLE_R, cap_h=PLUG_CAP_H,
        )

    # 5. Node 2 Cluster Shells + Boards + Dual Docked Key
    for suffix, shp in [
        ("Enclosure_Base_Node2", base_shp),
        ("Enclosure_Mid_Node2", mid_shp),
        ("Enclosure_Lid_Node2", lid_shp),
    ]:
        s2 = shp.copy()
        s2.translate(FreeCAD.Vector(0.0, CLUSTER_PITCH_Y, 0.0))
        doc.addObject("Part::Feature", suffix).Shape = s2
    for bname, bshp in mockups.items():
        b2 = bshp.copy()
        b2.translate(FreeCAD.Vector(0.0, CLUSTER_PITCH_Y, 0.0))
        doc.addObject("Part::Feature", f"{bname}_Node2").Shape = b2

    dual_docked = dock_dovetail_key_dual(key_dual, 68.00, Y_OUT_MAX, DT_BASE_STOP_Z, axis="y")
    doc.addObject("Part::Feature", "Dovetail_Key_Dual_Docked").Shape = dual_docked

    # 6. Snap-In Feet (95A TPU + Rigid PLA/PETG/ABS) + Quick-Print Fit-Test STLs
    doc.addObject("Part::Feature", "TPU_Foot_Single").Shape = foot_shp
    foot_plate = make_plate_grid(foot_shp, cols=2, rows=2, pitch_x=14.0, pitch_y=14.0)
    doc.addObject("Part::Feature", "TPU_Feet_Plate_4x").Shape = foot_plate

    _, rigid_foot_shp = make_tpu_foot_and_cutter(0.0, 0.0, 0.0, floor_th=FLOOR_TH, rigid=True)
    doc.addObject("Part::Feature", "Rigid_Foot_Single").Shape = rigid_foot_shp
    rigid_foot_plate = make_plate_grid(rigid_foot_shp, cols=2, rows=2, pitch_x=14.0, pitch_y=14.0)
    doc.addObject("Part::Feature", "Rigid_Feet_Plate_4x").Shape = rigid_foot_plate

    fit_coupon = make_pin_socket_test_coupon(
        bore_radii=(1.225, 1.375, 1.50),
        pin_radii=(1.05, 1.10),
        sock_depth=SOCK_DEPTH,
        pin_total_h=PI5_PCB_TH + PIN_ENGAGE,
    )
    example_stack_plate = build_example_test_stack_plate(standoff_t2, plug_single)
    doc.addObject("Part::Feature", "Pin_Socket_Fit_Test_Coupon").Shape = fit_coupon
    doc.addObject("Part::Feature", "Example_Test_Set_Single_Stack").Shape = example_stack_plate

    doc.recompute()

    # Save .FCStd LAST after all Node-1, Node-2, docked, and plate objects exist
    fcstd_path = out_dir / "RPi5_P33_WittyPi5_Enclosure.FCStd"
    doc.saveAs(str(fcstd_path))

    step_path = out_dir / "RPi5_P33_WittyPi5_Enclosure_Assembly.step"
    export_assembly_step(
        [
            obj_base,
            obj_mid,
            obj_lid,
            doc.getObject("Standoff_T1_Single"),
            doc.getObject("Standoff_T2_Single"),
            doc.getObject("Locking_Plug_Single"),
            doc.getObject("Dovetail_Key_Bayonet"),
            doc.getObject("Dovetail_Bayonet_CamPin"),
        ],
        step_path,
    )

    # Export print-oriented STLs + STEPs (all resting flat at Z = 0.00)
    stl_dir = out_dir / "stl"
    step_dir = out_dir / "step"
    stl_dir.mkdir(parents=True, exist_ok=True)
    step_dir.mkdir(parents=True, exist_ok=True)
    for old_stem in ("Dovetail_Keys_Single_Plate_3x",):
        for folder, ext in ((stl_dir, ".stl"), (step_dir, ".step")):
            stale = folder / f"{old_stem}{ext}"
            if stale.is_file():
                stale.unlink()

    export_printable_part(base_shp, stl_dir, step_dir, "Enclosure_Base")

    mid_print = mid_shp.copy()
    mid_print.translate(FreeCAD.Vector(0.0, 0.0, -PARTING_Z1))
    export_printable_part(mid_print, stl_dir, step_dir, "Enclosure_Mid")

    lid_print = lid_shp.copy()
    lid_print.rotate(FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(1, 0, 0), 180.0)
    lid_print.translate(FreeCAD.Vector(0.0, Y_OUT_MAX + Y_OUT_MIN, Z_LID_OUT))
    export_printable_part(lid_print, stl_dir, step_dir, "Enclosure_Lid_PrintOrientation")

    export_printable_part(st1_plate, stl_dir, step_dir, "Standoffs_20mm_Plate_4x")
    export_printable_part(st2_plate, stl_dir, step_dir, "Standoffs_15mm_Plate_4x")
    export_printable_part(plug_plate, stl_dir, step_dir, "Locking_Plugs_Plate_4x")
    export_printable_part(key_single_plate, stl_dir, step_dir, "Dovetail_Keys_Bayonet_Plate_3x")
    export_printable_part(cam_pin_plate, stl_dir, step_dir, "Dovetail_Bayonet_CamPins_Plate_6x")
    export_printable_part(key_dual_plate, stl_dir, step_dir, "Dovetail_Keys_Dual_Plate_2x")
    export_printable_part(foot_plate, stl_dir, step_dir, "TPU_Feet_Plate_4x")
    export_printable_part(rigid_foot_plate, stl_dir, step_dir, "Rigid_Feet_Plate_4x")
    export_printable_part(fit_coupon, stl_dir, step_dir, "Pin_Socket_Fit_Test_Coupon")
    export_printable_part(example_stack_plate, stl_dir, step_dir, "Example_Test_Set_Single_Stack")

    # Write verification specs: pairs, ports/vents, min-clearance, post-integrity, d1, s2
    pairs = [
        ["Enclosure_Base", "Enclosure_Mid"],
        ["Enclosure_Base", "Enclosure_Lid"],
        ["Enclosure_Mid", "Enclosure_Lid"],
    ]
    shells_n1 = ["Enclosure_Base", "Enclosure_Mid", "Enclosure_Lid"]
    shells_n2 = ["Enclosure_Base_Node2", "Enclosure_Mid_Node2", "Enclosure_Lid_Node2"]
    for s in shells_n1:
        for b in mockups:
            pairs.append([s, b])
    for d in docked_key_names + docked_pin_names + docked_st1_names + docked_st2_names + docked_plug_names:
        for s in shells_n1:
            pairs.append([d, s])
        for b in mockups:
            pairs.append([d, b])
    for pn, kn, _ in pin_to_key_pairs:
        pairs.append([pn, kn])
    for idx in range(len(MOUNT_HOLES)):
        pairs.append([docked_st1_names[idx], docked_st2_names[idx]])
        pairs.append([docked_st2_names[idx], docked_plug_names[idx]])
        pairs.append([docked_st1_names[idx], docked_plug_names[idx]])
    for s2 in shells_n2:
        for s1 in shells_n1:
            pairs.append([s1, s2])
        for b in mockups:
            pairs.append([s2, f"{b}_Node2"])
        pairs.append(["Dovetail_Key_Dual_Docked", s2])
    for s1 in shells_n1:
        pairs.append(["Dovetail_Key_Dual_Docked", s1])
    (out_dir / "verify_pairs.json").write_text(json.dumps(pairs, indent=2), encoding="utf-8")

    # Port & Ventilation Wall Penetration Probes (box probes crossing full wall)
    y_m_probe0 = Y_OUT_MIN - 0.6
    y_m_probe1 = Y_IN_MIN + 0.4
    y_p_probe0 = Y_IN_MAX - 0.5
    y_p_probe1 = Y_OUT_MAX + 0.6
    ports_spec = [
        {"name": "Front_RJ45", "box_min": [87.5, 2.2, 10.2], "box_max": [91.5, 18.2, 23.8]},
        {"name": "Front_USB3", "box_min": [87.5, 21.8, 10.2], "box_max": [91.5, 36.4, 26.0]},
        {"name": "Front_USB2", "box_min": [87.5, 39.7, 10.2], "box_max": [91.5, 54.3, 26.0]},
        {"name": "Side_Pi5_USBC", "box_min": [6.5, y_m_probe0, 9.6], "box_max": [15.9, y_m_probe1, 14.5]},
        {"name": "Side_Pi5_HDMI0", "box_min": [22.2, y_m_probe0, 9.6], "box_max": [29.4, y_m_probe1, 13.8]},
        {"name": "Side_Pi5_HDMI1", "box_min": [35.6, y_m_probe0, 9.6], "box_max": [42.8, y_m_probe1, 13.8]},
        {"name": "Side_P33_LEDs", "box_min": [5.0, y_m_probe0, 31.6], "box_max": [19.0, y_m_probe1, 34.8]},
        {"name": "Side_Witty_USBC", "box_min": [5.5, y_m_probe0, 47.4], "box_max": [16.9, y_m_probe1, 54.6]},
        {"name": "Rear_MicroSD", "box_min": [-4.6, 21.8, 5.8], "box_max": [-1.2, 34.2, 9.6]},
        {"name": "Rear_Pi5_PSW_STAT", "box_min": [-4.6, 12.6, 9.6], "box_max": [-1.2, 20.4, 13.6]},
        {"name": "Rear_Witty_KF350", "box_min": [-4.6, 10.5, 47.4], "box_max": [-1.2, 19.0, 58.2]},
        {
            "name": "Rear_Witty_Button",
            "start": [-4.6, 43.36, Z_WITTY_TOP + 3.90],
            "end": [-1.2, 43.36, Z_WITTY_TOP + 3.90],
        },
    ]
    for ix in range(7):
        vx = 27.3 + ix * 5.5
        ports_spec.append(
            {"name": f"Base_Floor_Vent_{ix}", "box_min": [vx, 14.5, -0.5], "box_max": [vx + 2.4, 41.5, 2.9]}
        )
    for iy in range(6):
        vy = 13.3 + iy * 5.5
        ports_spec.append(
            {"name": f"Front_Upper_Vent_{iy}", "box_min": [88.0, vy, 34.0], "box_max": [91.5, vy + 2.4, 43.0]}
        )
    for ix in range(3):
        vx = 36.8 + ix * 5.5
        ports_spec.append(
            {"name": f"Side_YPlus_Vent_{ix}", "box_min": [vx, y_p_probe0, 18.5], "box_max": [vx + 2.4, y_p_probe1, 41.5]}
        )
    for ix in range(10):
        vx = 14.3 + ix * 5.5
        ports_spec.append(
            {"name": f"Lid_Roof_Vent_{ix}", "box_min": [vx, 12.5, 61.3], "box_max": [vx + 2.4, 43.5, 64.7]}
        )
    (out_dir / "verify_ports.json").write_text(json.dumps(ports_spec, indent=2), encoding="utf-8")

    # Min clearance checks (dovetail keys, bayonet cam pins, S2 collet stack, Lid bosses)
    clearance_checks = []
    for kn in docked_key_names:
        for s in ("Enclosure_Mid", "Enclosure_Lid"):
            clearance_checks.append([kn, s, 0.16])
    for pn, kn, sh in pin_to_key_pairs:
        clearance_checks.append([pn, sh, 0.015])
        clearance_checks.append([pn, kn, 0.015])
    clearance_checks.append(["Dovetail_Key_Dual_Docked", "Enclosure_Mid", 0.16])
    clearance_checks.append(["Dovetail_Key_Dual_Docked", "Enclosure_Mid_Node2", 0.16])
    for idx in range(len(MOUNT_HOLES)):
        clearance_checks.append([docked_st1_names[idx], "Enclosure_Base", 0.00])
        clearance_checks.append([docked_st2_names[idx], docked_st1_names[idx], 0.00])
        clearance_checks.append([docked_plug_names[idx], docked_st2_names[idx], 0.00])
        clearance_checks.append([docked_plug_names[idx], "Enclosure_Lid", 0.28])
    (out_dir / "verify_clearance.json").write_text(json.dumps(clearance_checks, indent=2), encoding="utf-8")
    (out_dir / "verify_d1.json").write_text(json.dumps(d1_specs, indent=2), encoding="utf-8")

    s2_specs = []
    for idx, (mx, my) in enumerate(MOUNT_HOLES):
        s2_specs.append({
            "label": f"S2_Base_Post_{idx}",
            "base_obj": "Enclosure_Base",
            "standoff_obj": "Standoff_T1_Single",
            "plug_obj": "Standoff_T2_Single",
            "ped_xy": [mx, my],
            "z_ped_top": Z_PI5_BOT,
            "standoff_h": SPACER1_H,
            "pcb_th": P33_PCB_TH,
            "pcb_hole_d": 2.0 * PCB_HOLE_R,
            "cap_h": SPACER2_H,
        })
        s2_specs.append({
            "label": f"S2_Mid_Post_{idx}",
            "base_obj": docked_st1_names[idx],
            "standoff_obj": "Standoff_T2_Single",
            "plug_obj": "Locking_Plug_Single",
            "ped_xy": [mx, my],
            "z_ped_top": Z_P33_BOT,
            "standoff_h": SPACER2_H,
            "pcb_th": WITTY_PCB_TH,
            "pcb_hole_d": 2.0 * PCB_HOLE_R,
            "cap_h": PLUG_CAP_H,
        })
    (out_dir / "verify_s2.json").write_text(json.dumps(s2_specs, indent=2), encoding="utf-8")

    # Floor solid integrity check beneath all 4 Base female sockets (0.0..2.40 mm solid floor)
    post_checks = [
        {"shell": "Enclosure_Base", "x": mx, "y": my, "r": 2.00, "z0": 0.00, "z1": Z_FLOOR_TOP}
        for mx, my in MOUNT_HOLES
    ]
    (out_dir / "verify_post_integrity.json").write_text(json.dumps(post_checks, indent=2), encoding="utf-8")

    print(f"Generated FCStd: {fcstd_path}")
    print(f"Generated STEP:  {step_path}")
    print(f"Exported STLs:   {stl_dir}")
    print(f"Exported STEPs:  {step_dir}")
    FreeCAD.closeDocument(doc.Name)
    return 0


if __name__ == "__main__":
    sys.exit(main())

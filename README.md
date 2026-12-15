# Raspberry Pi 5 + 52Pi P33 M.2 NVMe PoE+ + UUGear Witty Pi 5 Enclosure

Parametric, support-free 3D-printable 3-tier enclosure (`Enclosure_Base` + `Enclosure_Mid` + `Enclosure_Lid`) featuring the **Female-Base Pedestal + Stacking Male-Female Standoff** mounting architecture, external sliding dovetails, and `R = 3.00 mm` outer vertical corner fillets.

![Exploded Assembly View](renders/render_exploded_view.png)

## Hardware Stack & Z-Elevations

| Layer | Component | Z Range (mm) | Notes |
| :--- | :--- | :--- | :--- |
| **Base Floor** | `Enclosure_Base` floor | `0.00 – 2.40` | `2.40 mm` solid (6 perimeters @ `0.40 mm`); 4× TPU foot pockets (`2.00 mm` deep) |
| **Base Pedestals** | 4× Hardened S2 Female Pedestals | `2.40 – 8.40` | `Ø6.40 mm` OD, **Hardened S2 3-jaw compliant collet** (`3× 0.60 × 4.80 mm` slots + `Ø1.10 mm` relief holes, `Ø2.45 mm` throat -> `Ø2.75 mm` cavity, `Ø3.45 × 0.50 mm` `45°` inner funnel) |
| **Tier 0** | **Raspberry Pi 5** + Active Cooler | `8.40 – 9.80` | `85.0 × 56.0 × 1.40 mm`; all 4 corner M2.5 holes free; `Parting Line 1 = 9.80 mm` |
| **Tier 1 Standoffs** | 4× `20.00 mm` Hardened S2 Standoffs | `9.80 – 29.80` | Universal `Ø2.20 mm` shaft / `Ø2.45 mm` retention bead (`0.00 mm` root step, `<= Ø2.48 mm`) through Pi 5 into Base S2 collet; S2 top socket |
| **Tier 1** | **52Pi P33 (EP-0241)** + M.2 2280 NVMe + PoE+ | `29.80 – 31.30` | `88.0 × 56.0 × 1.50 mm` (`+3.00 mm` front overhang cleared by `X_in_max = 88.50 mm`) |
| **Tier 2 Standoffs** | 4× `15.00 mm` Hardened S2 Standoffs | `31.30 – 46.30` | Universal `Ø2.20 mm` shaft / `Ø2.45 mm` retention bead through P33 into Tier-1 S2 socket; S2 top socket |
| **Tier 2** | **UUGear Witty Pi 5 HAT+** | `46.30 – 47.80` | `65.0 × 56.0 × 1.50 mm`; `Parting Line 2 = 47.80 mm`; wired RTC stowed in `X = 65..88 mm` bay |
| **Top Retention** | 4× Flanged S2 Locking Plugs | `47.80 – 49.80` | `Ø5.60 × 2.00 mm` cap; `Ø2.20 mm` shaft / `Ø2.45 mm` retention bead through Witty Pi 5 into Tier-2 S2 socket |
| **Lid Roof** | `Enclosure_Lid` + Flat Clamping Bosses | `47.80 – 64.20` | `14.00 mm` headroom (`9.2 mm` GPIO pins + CR2032); flat bosses sit `0.30 mm` above plug caps |

![Female-Base Stacking Column Section](renders/render_stacking_column_detail.png)

## Rev 4 Cross-Polymer Retention Standard (Verified PLA & Dried ABS/ASA)

Single unified nominal CAD geometry locked across both **PLA-HW** and **Engineering Polymers (PETG / ABS / ASA)** with zero per-material diameter forks:

- **Hardened S2 3-Jaw Compliant Collet:**
  - **Male Pin (Standoffs & Locking Plugs):** Universal `Ø2.20 mm` shaft (`R = 1.10 mm`) with `Ø2.45 mm` rounded retention bead at `3.40 mm` (`0.00 mm` root step, `<= Ø2.48 mm` M2.5 pass-through guardrail), tapered `1.20 mm` tip `Ø2.20 -> Ø1.30 mm`, `5.80 mm` pin length.
  - **Female Collet Bore (`Ø6.40 mm` Base / `Ø6.00 mm` Standoff):** `3× 0.60 × 4.80 mm` vertical flex slots with `Ø1.10 mm` circular root relief holes, `Ø3.45 × 0.50 mm` (`45°`) inner lead-in funnel, `Ø2.45 mm` snapping throat (`z: 0.50..1.30 mm`) expanding into `Ø2.75 mm` retention cavity (`z: 1.60..6.00 mm`).
- **D1 Quarter-Turn Bayonet Cam Locks (`2×` on `Y+`, `1×` on `Y-`):**
  - Canonical `12.00 <-> 8.00 mm` wings (`0.40 mm × 45°` top mouth bevel) + slope-matched `11.40 <-> 7.64 mm` `Dovetail_Key_Bayonet` (`0.35 mm × 45°` bed-edge chamfers, `no_brim`).
  - `2.50 × 4.30 mm` (`R = 0.50`) rounded-rect keyhole (`45°` peak) + `Ø5.40 × 2.00 mm` teardrop rear cavity + `+0.35 mm` cam ramp inside corbeled `+2.20 mm` internal wall bosses (`Y_IN` shifted `0.30 mm` to clear internal PCBs), locked by flat-printed `1.60 mm` `Dovetail_Bayonet_CamPin` keys (`no_brim`, rotated `90°`).
- **X1C Print Baseline (ABS/ASA & PLA `.3mf` Plates):** `262 °C` ASA (`248–252 °C` ABS), `100 °C` bed, `0%` Aux, `10%` part fan, `14 mm³/s`, **`0.95` flow ratio**, **`no_brim`** on flat D1 keys/cam pins, **`8 mm` brim (`0.10 mm` gap)** on S2 standoffs & locking plugs, **`5 mm` brim** on ABS/ASA shells.

## Quick Fit-Test STLs ([enclosure-test-prints](https://github.com/Plopli/enclosure-test-prints) — Print First!)

Before printing the full enclosure, print one of these ~8–15 minute test plates (also maintained in the standalone **[enclosure-test-prints](https://github.com/Plopli/enclosure-test-prints)** library) to confirm slip-fit engagement on your printer:

- `stl/Pin_Socket_Fit_Test_Coupon.stl` ([`Pin_Socket_Fit_Test_Coupon.stl`](https://github.com/Plopli/enclosure-test-prints/blob/main/stl/Pin_Socket_Fit_Test_Coupon.stl)) — Marked block with 3 female bores (`Ø2.80 / 3.00 / 3.20 mm`) + 6 test pins (`Ø2.00 – Ø2.50 mm`).
- `stl/Example_Test_Set_Single_Stack.stl` ([`Example_Test_Set_Single_Stack.stl`](https://github.com/Plopli/enclosure-test-prints/blob/main/stl/Example_Test_Set_Single_Stack.stl)) — Complete 1-column mating test (`1×` Base female pedestal block + `1×` `15.00 mm` stacking standoff + `1×` Locking Plug).
- **Snap-In Feet Calibration (95A TPU & Rigid PLA/PETG/ABS):** [`Feet_Pocket_Test_Block.stl`](https://github.com/Plopli/enclosure-test-prints/blob/main/stl/Feet_Pocket_Test_Block.stl), [`Feet_Test_TPU_95A.stl`](https://github.com/Plopli/enclosure-test-prints/blob/main/stl/Feet_Test_TPU_95A.stl), and [`Feet_Test_Rigid_PLA_PETG_ABS.stl`](https://github.com/Plopli/enclosure-test-prints/blob/main/stl/Feet_Test_Rigid_PLA_PETG_ABS.stl).

## Full Print Plates (`stl/` + `step/`)

All 12 printable plates rest flat at `Z = 0.00 mm` with zero supports required and export as paired `stl/<name>.stl` (`0.08 mm` mesh) and `step/<name>.step` (exact B-Rep, mm) files alongside the AP214 `RPi5_P33_WittyPi5_Enclosure_Assembly.step` reference:

| Part Stem (`stl/<name>.stl` + `step/<name>.step`) | Orientation | Material | Notes |
| :--- | :--- | :--- | :--- |
| `Enclosure_Base` | Upright (floor down) | PETG / ABS / ASA | Zero supports; 4× `Ø5.20 mm` through-floor snap-foot bores |
| `Enclosure_Mid` | Lower flange (`Z=0`) down | PETG / ABS / ASA | Zero supports |
| `Enclosure_Lid_PrintOrientation` | Inverted (roof down) | PETG / ABS / ASA | Zero supports |
| `Standoffs_20mm_Plate_4x` | Female socket down | PETG / ABS / ASA | `0.12 – 0.16 mm` layers |
| `Standoffs_15mm_Plate_4x` | Female socket down | PETG / ABS / ASA | `0.12 – 0.16 mm` layers |
| `Locking_Plugs_Plate_4x` | Flat cap down | PETG / ABS / ASA | `0.12 – 0.16 mm` layers |
| `Dovetail_Keys_Bayonet_Plate_3x` | Flat on `11.40 mm` base | PETG / ABS / ASA | Rev 4 slope-matched D1 bayonet keys (`no_brim`) |
| `Dovetail_Bayonet_CamPins_Plate_6x` | Flat on `1.60 mm` face | PETG / ABS / ASA | Quarter-turn D1 bayonet cam pins (`no_brim`) |
| `Dovetail_Keys_Dual_Plate_2x` | Vertical / back face | PETG / ABS / ASA | Optional 2-node cluster bridging |
| `TPU_Feet_Plate_4x` | Flat pad down | 95A TPU | Barbed through-floor snap feet (`Ø4.80 mm` neck in `Ø5.20 mm` bore) |
| `Rigid_Feet_Plate_4x` | Flat pad down | PLA / PETG / ABS / ASA | Print-verified split-prong through-floor snap clips (`Ø4.70 mm` neck, `1.10 mm` kerf) |
| `Pin_Socket_Fit_Test_Coupon` | Flat down | PETG / ABS / ASA | Marked 3-bore / 6-pin fit-test coupon |
| `Example_Test_Set_Single_Stack` | Flat down | PETG / ABS / ASA | 1-column Female-Base stacking calibration plate |

## Verification Summary

Verified via `verify_enclosure.py check` (`verification_report.json`):
- **Manifold Errors:** `0`
- **Boolean Collisions:** `0` (across all Node-1/Node-2 shells, boards, docked standoffs, locking plugs, and dovetail keys)
- **Blocked Ports / Vents:** `0` (all 12 I/O ports + 26 ventilation corridors)
- **Bed-Adhesion Flatness:** `Base.ZMin = 0.0000 mm`, `Lid.ZMax = 64.2000 mm`
- **D1 Bayonet & Hardened S2 Kinematics:** `0` D1-bayonet errors (`0.0000 mm³` entry collision, `>= 0.20 mm` corner clearance, `0.35 mm`/end head stop, `90°` cavity spin + `>= 0.65 mm`/ear deadbolt overlap, `0.1671 mm` key flank clearance); `0` S2-collet errors (`Ø2.45 mm` bead/throat across Base + Tier-1 + Tier-2 + Plug); Lid clamping bosses `0.3000 mm` (`≥ 0.28 mm`).
- **Base Floor Integrity:** `0.0000 mm³` missing beneath all 4 female sockets
- **STL ↔ STEP Parity:** `13/13` paired `stl/` + `step/` files (`isValid() = true`, `Volume > 0`, bounding-box delta `≤ 0.05 mm` across all plates)

## Regenerate & Verify

Shared FreeCAD runner, primitives, verifier, and renderer scripts are vendored in `scripts/` from [enclosure-cad-tools](https://github.com/Plopli/enclosure-cad-tools) (requires Python 3.10+ and FreeCAD 1.0+):

```bash
python scripts/freecad_runner.py run --script build_rpi5_p33_wittypi5_enclosure.py
python scripts/freecad_runner.py run --script scripts/verify_enclosure.py -- check \
  --fcstd RPi5_P33_WittyPi5_Enclosure.FCStd \
  --pairs-json verify_pairs.json \
  --ports-spec verify_ports.json \
  --min-clearance-json verify_clearance.json \
  --post-integrity-json verify_post_integrity.json \
  --d1-spec-json verify_d1.json \
  --s2-spec-json verify_s2.json \
  --stl-dir stl --step-dir step \
  --base-zmin 0.0 --lid-zmax 64.2 \
  --output verification_report.json
python scripts/freecad_runner.py run --script scripts/render_views.py -- render \
  --fcstd RPi5_P33_WittyPi5_Enclosure.FCStd --out-dir renders --views exploded single front side rear top cluster
python scripts/freecad_runner.py run --script render_stacking_detail.py
```

## AI-Assisted Creation

The artifacts in this repository (parametric CAD scripts, 3D models, STL/STEP exports, verification scripts, renders, and documentation) were created using AI — specifically **Antigravity** with **Gemini** — under human direction and review.

## License & Support

Copyright © 2026 **Plopli**

This enclosure design (CAD models, STLs, renders, and generation scripts) is licensed under the **[Creative Commons Attribution-NonCommercial-ShareAlike 4.0 International (CC BY-NC-SA 4.0)](LICENSE)** license:

- **Free for personal use & non-commercial remixes:** You may download, 3D-print, modify, and share derivatives for non-commercial purposes, provided you give appropriate credit to **Plopli** and distribute any derivatives under the same **CC BY-NC-SA 4.0** license.
- **Commercial licensing:** Commercial reproduction, sales of prints/kits/files, or commercial adaptations are **not** permitted under this license. Companies or individuals interested in a paid commercial license (with attribution) are welcome to contact [@Plopli](https://github.com/Plopli) on GitHub.
- **Support the project:** This design is shared free of charge. If you print it and find it useful, you can support future enclosure designs and test prints via [GitHub Sponsors](https://github.com/sponsors/Plopli) or [Ko-fi](https://ko-fi.com/plopli).

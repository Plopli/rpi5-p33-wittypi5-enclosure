# Raspberry Pi 5 + 52Pi P33 M.2 NVMe PoE+ + UUGear Witty Pi 5 Enclosure

Parametric, support-free 3D-printable 3-tier enclosure (`Enclosure_Base` + `Enclosure_Mid` + `Enclosure_Lid`) featuring the **Female-Base Pedestal + Stacking Male-Female Standoff** mounting architecture, external sliding dovetails, and `R = 3.00 mm` outer vertical corner fillets.

![Exploded Assembly View](renders/render_exploded_view.png)

## Hardware Stack & Z-Elevations

| Layer | Component | Z Range (mm) | Notes |
| :--- | :--- | :--- | :--- |
| **Base Floor** | `Enclosure_Base` floor | `0.00 – 2.40` | `2.40 mm` solid (6 perimeters @ `0.40 mm`); 4× TPU foot pockets (`2.00 mm` deep) |
| **Base Pedestals** | 4× Female Pedestals | `2.40 – 8.40` | `Ø6.40 mm` OD, upward `Ø3.00 × 6.00 mm` blind sockets with `Ø4.00 × 1.00 mm` `45°` funnel |
| **Tier 0** | **Raspberry Pi 5** + Active Cooler | `8.40 – 9.80` | `85.0 × 56.0 × 1.40 mm`; all 4 corner M2.5 holes free; `Parting Line 1 = 9.80 mm` |
| **Tier 1 Standoffs** | 4× `20.00 mm` Male-Female Standoffs | `9.80 – 29.80` | `Ø2.10 mm` bottom pin through Pi 5 into Base socket; `Ø3.00 mm` top female socket |
| **Tier 1** | **52Pi P33 (EP-0241)** + M.2 2280 NVMe + PoE+ | `29.80 – 31.30` | `88.0 × 56.0 × 1.50 mm` (`+3.00 mm` front overhang cleared by `X_in_max = 88.50 mm`) |
| **Tier 2 Standoffs** | 4× `15.00 mm` Male-Female Standoffs | `31.30 – 46.30` | `Ø2.10 mm` bottom pin through P33 into Tier-1 socket; `Ø3.00 mm` top female socket |
| **Tier 2** | **UUGear Witty Pi 5 HAT+** | `46.30 – 47.80` | `65.0 × 56.0 × 1.50 mm`; `Parting Line 2 = 47.80 mm`; wired RTC stowed in `X = 65..88 mm` bay |
| **Top Retention** | 4× Flanged Locking Plugs | `47.80 – 49.80` | `Ø5.60 × 2.00 mm` cap; `Ø2.10 mm` pin through Witty Pi 5 into Tier-2 socket |
| **Lid Roof** | `Enclosure_Lid` + Flat Clamping Bosses | `47.80 – 64.20` | `14.00 mm` headroom (`9.2 mm` GPIO pins + CR2032); flat bosses sit `0.30 mm` above plug caps |

![Female-Base Stacking Column Section](renders/render_stacking_column_detail.png)

## Pin & Female Socket Tolerances (`0.40 mm` FDM Nozzle, Print-Verified)

- **Male Pin:** **`Ø2.30 mm`** (`R = 1.15 mm`), root collar `Ø2.70 → 2.30 mm` (`0.35 mm`, `< Ø2.75 mm` M2.5 PCB hole), tapered tip `Ø2.30 → 1.10 mm` over `1.20 mm`
- **Female Socket Bore:** **`Ø2.80 mm`** (`R = 1.40 mm`) → **`+0.50 mm` diametral (`0.25 mm` radial) slip-fit** (print-verified on v2 coupon)
- **Socket Lead-In Funnel:** `Ø3.80 mm × 1.00 mm` (`45°`) to prevent first-layer elephant's foot snagging
- **Axial Engagement:** `4.20 mm` pin depth inside `6.00 mm` blind bore (`+1.80 mm` axial headroom)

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
| `Dovetail_Keys_Single_Plate_3x` | Flat on back face | PETG / ABS / ASA | `0.12 – 0.16 mm` layers |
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
- **Clearance Checks:** Dovetail flanks `0.2600 mm` (`≥ 0.25 mm`); pin-to-socket radial `0.2500 mm` (`≥ 0.24 mm`); Lid clamping bosses `0.3000 mm` (`≥ 0.28 mm`)
- **Base Floor Integrity:** `0.0000 mm³` missing beneath all 4 female sockets
- **STL ↔ STEP Parity:** `12/12` paired `stl/` + `step/` files (`isValid() = true`, `Volume > 0`, bounding-box delta `≤ 0.05 mm` across all plates)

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

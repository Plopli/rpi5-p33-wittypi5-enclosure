# Enclosure CAD Tools

Shared FreeCAD 1.0+ parametric primitives, headless script runner, geometry/collision verifier, and multi-angle 3D renderer used across the **Plopli** 3D-printable SBC and router enclosure repositories.

## Contents

| Script | Purpose |
| :--- | :--- |
| `freecad_runner.py` | Cross-platform headless FreeCAD Python locator (`Windows` / `macOS` / `Linux`, `FREECAD_PYTHON` override) and script dispatcher |
| `enclosure_primitives.py` | Parametric FreeCAD `Part` builders (rounded shells, female pedestals, stacking standoffs, locking plugs, dovetail wings/keys, SMA D-holes, button plungers, TPU/rigid feet, calibration coupons) and paired `export_printable_part` / `export_step` / `export_assembly_step` exporters |
| `verify_enclosure.py` | Automated manifold, boolean collision (`0.000 mm³`), port/vent corridor penetration, bed-adhesion flatness, minimum clearance, floor/post integrity, and `--stl-dir` / `--step-dir` parity checker |
| `render_views.py` | Multi-angle Lambertian-shaded 3D PNG renderer (`exploded`, `single`, `front`, `side`, `rear`, `top`, `cluster`) |

## Prerequisites

- **FreeCAD 1.0+** (verified on FreeCAD 1.1)
- **Python 3.10+** (standard library only for `freecad_runner.py`; `matplotlib` and `numpy` bundled inside FreeCAD's Python for `render_views.py`)

## Standalone Usage

```bash
# Locate FreeCAD's Python interpreter
python freecad_runner.py locate

# Run any enclosure generator, verifier, or renderer
python freecad_runner.py run --script /path/to/build_enclosure.py
python freecad_runner.py run --script verify_enclosure.py -- check --fcstd Enclosure.FCStd --output verification_report.json
python freecad_runner.py run --script render_views.py -- render --fcstd Enclosure.FCStd --out-dir renders
```

Set `FREECAD_PYTHON=/path/to/freecad-python` if FreeCAD is installed in a non-standard location.

## Using Inside Enclosure Repositories (`git subtree`)

Each enclosure repository vendors this toolkit under `scripts/` via `git subtree` so users can clone or download any enclosure repo and regenerate models offline without extra submodules or external paths:

```bash
# Initial add (from an enclosure repo root)
git subtree add --prefix=scripts https://github.com/Plopli/enclosure-cad-tools.git main --squash

# Pull updates later
git subtree pull --prefix=scripts https://github.com/Plopli/enclosure-cad-tools.git main --squash
```

## Used By (Enclosure Repositories)

- [Plopli/rpi5-p33-monitor-mount-enclosure](https://github.com/Plopli/rpi5-p33-monitor-mount-enclosure) — Raspberry Pi 5 + 52Pi P33 (EP-0241) Monitor-Mount Enclosure (BenQ PD2720U VESA 100×100 twin-rail cradle)
- [Plopli/rpi5-p33-wittypi5-enclosure](https://github.com/Plopli/rpi5-p33-wittypi5-enclosure) — Raspberry Pi 5 + 52Pi P33 + UUGear Witty Pi 5 3-tier enclosure
- [Plopli/bpi-r4-enclosure](https://github.com/Plopli/bpi-r4-enclosure) — Banana Pi BPI-R4 (Main V1.1) 2-tier enclosure
- [Plopli/enclosure-test-prints](https://github.com/Plopli/enclosure-test-prints) — Support-free FDM pin/socket, rabbet, dovetail, feet, and VESA fit-test calibration library

## License & Support

Copyright © 2026 **Plopli**

Licensed under the **[Creative Commons Attribution-NonCommercial-ShareAlike 4.0 International (CC BY-NC-SA 4.0)](LICENSE)** license. Support future enclosure designs and test prints via [GitHub Sponsors](https://github.com/sponsors/Plopli) or [Ko-fi](https://ko-fi.com/plopli).

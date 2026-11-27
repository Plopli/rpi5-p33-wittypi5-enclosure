#!/usr/bin/env python3
"""Render cutaway/exploded detail of the female-base stacking column."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import FreeCAD
import Part

for _scripts_dir in (
    os.environ.get("FREECAD_ENCLOSURE_SCRIPTS"),
    str(Path(__file__).resolve().parent / "scripts"),
):
    if _scripts_dir and Path(_scripts_dir).is_dir() and _scripts_dir not in sys.path:
        sys.path.insert(0, _scripts_dir)

import render_views  # noqa: E402


def main() -> int:
    proj = Path(__file__).resolve().parent
    doc = FreeCAD.openDocument(str(proj / "RPi5_P33_WittyPi5_Enclosure.FCStd"))
    try:
        # Quarter-section cutaway box around the rear-side corner (3.5, 3.5) so internal female sockets
        # and mating male pins are directly visible in 3D!
        cut_box = Part.makeBox(22.0, 22.0, 80.0, FreeCAD.Vector(-6.0, -6.0, -5.0))
        slice_box = Part.makeBox(14.0, 9.5, 80.0, FreeCAD.Vector(3.5, -6.0, -5.0))

        def add_cut(src_name: str, dst_name: str, clip_half: bool = True) -> None:
            shp = doc.getObject(src_name).Shape.common(cut_box)
            if clip_half:
                shp = shp.cut(slice_box)
            obj = doc.addObject("Part::Feature", dst_name)
            obj.Shape = shp

        add_cut("Enclosure_Base", "Detail_Base", clip_half=True)
        add_cut("Board_RPi5", "Detail_Pi5", clip_half=False)
        add_cut("Standoff_T1_Docked_0", "Detail_ST1", clip_half=True)
        add_cut("HAT_52Pi_P33", "Detail_P33", clip_half=False)
        add_cut("Standoff_T2_Docked_0", "Detail_ST2", clip_half=True)
        add_cut("HAT_WittyPi5", "Detail_Witty", clip_half=False)
        add_cut("Locking_Plug_Docked_0", "Detail_Plug", clip_half=False)
        add_cut("Enclosure_Lid", "Detail_Lid", clip_half=True)
        doc.recompute()

        items = [
            ("Detail_Base", 0.0, 0.0, 0.0, "#d35400", 0.95),
            ("Detail_Pi5", 0.0, 0.0, 6.0, "#27ae60", 0.70),
            ("Detail_ST1", 0.0, 0.0, 14.0, "#f39c12", 0.95),
            ("Detail_P33", 0.0, 0.0, 22.0, "#8e44ad", 0.70),
            ("Detail_ST2", 0.0, 0.0, 30.0, "#e67e22", 0.95),
            ("Detail_Witty", 0.0, 0.0, 38.0, "#2c3e50", 0.70),
            ("Detail_Plug", 0.0, 0.0, 48.0, "#f1c40f", 1.0),
            ("Detail_Lid", 0.0, 0.0, 56.0, "#2980b9", 0.85),
        ]
        out_png = proj / "renders" / "render_stacking_column_detail.png"
        ok = render_views._render_scene(
            doc,
            items,
            out_png,
            "Female-Base Pedestal + Stacking Standoff + Locking Plug (Sectioned)",
            elev=20,
            azim=-35,
            figsize=(11, 12),
        )
        print(f"Detail render saved={ok}: {out_png}")
        return 0 if ok else 1
    finally:
        FreeCAD.closeDocument(doc.Name)


if __name__ == "__main__":
    sys.exit(main())

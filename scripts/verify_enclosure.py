#!/usr/bin/env python3
"""Automated FreeCAD enclosure geometry, collision, and port-penetration verifier."""

from __future__ import annotations

import argparse
import json
import math
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any, Sequence

import FreeCAD
import Part


ENCLOSURE_PREFIXES = ("Enclosure_Base", "Enclosure_Mid", "Enclosure_Lid")
ENCLOSURE_NODE2_PREFIXES = ("Enclosure_Base_Node2", "Enclosure_Mid_Node2", "Enclosure_Lid_Node2")
KEY_DOCKED_PREFIX = "Dovetail_Key_"
BOARD_HINTS = (
    "Board", "HAT", "PCB", "SBC", "RPi", "Raspberry", "52Pi", "Witty",
    "BPI", "Rock", "Radxa", "Orange", "RFMod", "PoE", "Modem", "Heatsink",
    "Cooler", "NVMe",
)


def _bbox_dict(bb: FreeCAD.BoundBox) -> dict[str, float]:
    return {
        "xmin": round(bb.XMin, 4),
        "xmax": round(bb.XMax, 4),
        "ymin": round(bb.YMin, 4),
        "ymax": round(bb.YMax, 4),
        "zmin": round(bb.ZMin, 4),
        "zmax": round(bb.ZMax, 4),
        "dx": round(bb.XLength, 4),
        "dy": round(bb.YLength, 4),
        "dz": round(bb.ZLength, 4),
    }


def _collect_objects(doc) -> list[dict]:
    records = []
    for obj in doc.Objects:
        if not hasattr(obj, "Shape") or obj.Shape.isNull():
            continue
        shp = obj.Shape
        records.append({
            "name": obj.Name,
            "is_closed": bool(shp.isClosed()),
            "is_valid": bool(shp.isValid()),
            "volume_mm3": round(float(shp.Volume), 4),
            "faces": len(shp.Faces),
            "edges": len(shp.Edges),
            "bbox": _bbox_dict(shp.BoundBox),
        })
    return records


def _auto_collision_pairs(doc) -> list[tuple[str, str]]:
    names = [o.Name for o in doc.Objects if hasattr(o, "Shape") and not o.Shape.isNull()]
    shells_n1 = [n for n in names if n in ENCLOSURE_PREFIXES]
    shells_n2 = [n for n in names if n in ENCLOSURE_NODE2_PREFIXES]
    docked_single = [
        n for n in names
        if "Docked" in n and "Dual" not in n and "Node2" not in n
    ]
    docked_dual = [n for n in names if "Dual" in n and "Docked" in n]
    boards_n1 = [
        n for n in names
        if "Node2" not in n and any(hint.lower() in n.lower() for hint in BOARD_HINTS)
    ]
    boards_n2 = [
        n for n in names
        if "Node2" in n and any(hint.lower() in n.lower() for hint in BOARD_HINTS)
    ]

    pairs: list[tuple[str, str]] = []
    # 1. Node-1 enclosure shells against each other and Node-1 boards
    for i, a in enumerate(shells_n1):
        for b in shells_n1[i + 1:]:
            pairs.append((a, b))
        for b in boards_n1:
            pairs.append((a, b))
    # 2. All single docked parts (keys, spacers, plungers, plugs, locking pins) against Node-1 shells and boards
    for d in docked_single:
        for s in shells_n1:
            pairs.append((d, s))
        for b in boards_n1:
            pairs.append((d, b))
    # 2b. Docked flush dovetail locking pins & D1 bayonet cam pins against docked single dovetail keys
    docked_pins = [
        n for n in docked_single
        if "Dovetail_Locking_Pin" in n or "Bayonet_Pin" in n or "CamPin" in n
    ]
    docked_keys = [n for n in docked_single if "Dovetail_Key" in n]
    for p in docked_pins:
        for k in docked_keys:
            pairs.append((p, k))
    # 3. Node-2 cluster shells/boards & dual docked keys (when present)
    if shells_n2:
        for i, a in enumerate(shells_n2):
            for b in shells_n2[i + 1:]:
                pairs.append((a, b))
            for s1 in shells_n1:
                pairs.append((s1, a))
            for b2 in boards_n2:
                pairs.append((a, b2))
        for dk in docked_dual:
            for s in shells_n1 + shells_n2:
                pairs.append((dk, s))
            for b in boards_n1 + boards_n2:
                pairs.append((dk, b))
    return pairs


def _check_flatness(doc, expected_base_zmin: float | None, expected_lid_zmax: float | None, tol: float = 1e-4) -> dict:
    base_obj = doc.getObject("Enclosure_Base")
    lid_obj = doc.getObject("Enclosure_Lid")
    actual_base_zmin = round(float(base_obj.Shape.BoundBox.ZMin), 4) if base_obj and not base_obj.Shape.isNull() else None
    actual_lid_zmax = round(float(lid_obj.Shape.BoundBox.ZMax), 4) if lid_obj and not lid_obj.Shape.isNull() else None
    failures = []
    if expected_base_zmin is not None:
        if actual_base_zmin is None or abs(actual_base_zmin - expected_base_zmin) > tol:
            failures.append(f"Enclosure_Base ZMin={actual_base_zmin} != expected {expected_base_zmin}")
    if expected_lid_zmax is not None:
        if actual_lid_zmax is None or abs(actual_lid_zmax - expected_lid_zmax) > tol:
            failures.append(f"Enclosure_Lid ZMax={actual_lid_zmax} != expected {expected_lid_zmax}")
    return {
        "passed": not failures,
        "base_zmin": actual_base_zmin,
        "expected_base_zmin": expected_base_zmin,
        "lid_zmax": actual_lid_zmax,
        "expected_lid_zmax": expected_lid_zmax,
        "failures": failures,
    }


def _check_min_clearance(doc, entries: list[list]) -> list[dict]:
    results = []
    for entry in entries:
        name_a, name_b, min_mm = entry[0], entry[1], float(entry[2])
        obj_a = doc.getObject(name_a)
        obj_b = doc.getObject(name_b)
        if not obj_a or not obj_b:
            continue
        dist = float(obj_a.Shape.distToShape(obj_b.Shape)[0])
        results.append({
            "object_a": name_a,
            "object_b": name_b,
            "min_required_mm": min_mm,
            "actual_distance_mm": round(dist, 4),
            "passed": dist >= min_mm - 1e-4,
        })
    return results


def _check_conical_features(doc) -> tuple[list[dict], list[str]]:
    """Verify conical engagement tips and entry funnels retain true `Part.Cone` B-Rep faces."""
    checks: list[dict] = []
    failures: list[str] = []
    for obj in doc.Objects:
        if not hasattr(obj, "Shape") or obj.Shape.isNull():
            continue
        name = obj.Name
        if "Bayonet" in name or "CamPin" in name:
            continue
        if "Docked_Standoffs" in name:
            # Combined compound container in monitor datum; individual objects carry the per-part checks
            min_cones = 2
        elif "Dovetail_Locking_Pin" in name or "Coupon_Tweezer_Pins" in name:
            min_cones = 1
        elif "Locking_Plug" in name:
            min_cones = 1
        elif "Standoff" in name or "Antenna_Riser" in name:
            min_cones = 2
        elif ("Dovetail_Key" in name and "Pinned" in name) or "Coupon_Dovetail_Key" in name:
            min_cones = 1
        elif (
            name in ("Enclosure_Base", "Enclosure_Base_Node2", "Coupon_Dovetail_Socket_Set")
            or "Base_2Post" in name
            or "Collet" in name
        ):
            min_cones = 1
        else:
            continue

        cone_count = sum(1 for f in obj.Shape.Faces if isinstance(f.Surface, Part.Cone))
        passed = cone_count >= min_cones
        if not passed:
            failures.append(f"{name}: {cone_count} Part.Cone faces < expected {min_cones}")
        checks.append({
            "object": name,
            "cone_faces": cone_count,
            "min_required": min_cones,
            "passed": passed,
        })
    return checks, failures


def _check_post_integrity(doc, specs: list[dict], tol_vol: float = 0.001) -> list[dict]:
    results = []
    z_axis = FreeCAD.Vector(0, 0, 1)
    for item in specs:
        shell_name = item["shell"]
        obj = doc.getObject(shell_name)
        if not obj or not hasattr(obj, "Shape") or obj.Shape.isNull():
            continue
        x, y, r = float(item["x"]), float(item["y"]), float(item["r"])
        z0, z1 = float(item["z0"]), float(item["z1"])
        ideal = Part.makeCylinder(r, z1 - z0, FreeCAD.Vector(x, y, z0), z_axis)
        missing_vol = float(ideal.cut(obj.Shape).Volume)
        results.append({
            "shell": shell_name,
            "x": x,
            "y": y,
            "missing_volume_mm3": round(missing_vol, 4),
            "passed": missing_vol <= tol_vol,
        })
    return results


def _check_port_penetration(doc, ports_spec: list[dict], tol_mm: float = 0.001) -> list[dict]:
    results = []
    for port in ports_spec:
        name = port["name"]
        targets = port.get("targets", list(ENCLOSURE_PREFIXES))
        mode = "box" if ("box_min" in port and "box_max" in port) else "ray"

        if mode == "box":
            bmin = port["box_min"]
            bmax = port["box_max"]
            probe = Part.makeBox(
                bmax[0] - bmin[0],
                bmax[1] - bmin[1],
                bmax[2] - bmin[2],
                FreeCAD.Vector(*bmin),
            )
        else:
            start = port["start"]
            end = port["end"]
            probe = Part.makeLine(FreeCAD.Vector(*start), FreeCAD.Vector(*end))

        target_hits = []
        max_obstruction = 0.0
        for t_name in targets:
            obj = doc.getObject(t_name)
            if not obj or not hasattr(obj, "Shape") or obj.Shape.isNull():
                continue
            inter = obj.Shape.common(probe)
            val = float(inter.Volume) if mode == "box" else sum(e.Length for e in inter.Edges)
            max_obstruction = max(max_obstruction, val)
            if val > tol_mm:
                target_hits.append({"target": t_name, "obstruction": round(val, 4)})

        results.append({
            "port": name,
            "mode": mode,
            "passed": max_obstruction <= tol_mm,
            "max_obstruction": round(max_obstruction, 4),
            "hits": target_hits,
        })
    return results


def _check_stl_step_parity(
    stl_dir: Path,
    step_dir: Path,
    bbox_tol: float = 0.05,
) -> tuple[list[dict], list[str]]:
    """Verify 1-to-1 STL/STEP filename parity, valid B-Rep solids, and matching print-oriented bboxes."""
    import Mesh

    checks: list[dict] = []
    failures: list[str] = []

    if not stl_dir.is_dir():
        msg = f"Missing STL directory: {stl_dir.name}"
        return [{"name": stl_dir.name, "passed": False, "errors": [msg]}], [msg]
    if not step_dir.is_dir():
        msg = f"Missing STEP directory: {step_dir.name}"
        return [{"name": step_dir.name, "passed": False, "errors": [msg]}], [msg]

    stl_map = {p.stem: p for p in sorted(stl_dir.glob("*.stl"))}
    step_map = {p.stem: p for p in sorted(step_dir.glob("*.step"))}
    all_stems = sorted(set(stl_map) | set(step_map))
    if not all_stems:
        msg = "No .stl or .step files found in export directories"
        return [{"name": "exports", "passed": False, "errors": [msg]}], [msg]

    for stem in all_stems:
        stl_path = stl_map.get(stem)
        step_path = step_map.get(stem)
        errors: list[str] = []
        stl_bytes = stl_path.stat().st_size if stl_path and stl_path.is_file() else 0
        step_bytes = step_path.stat().st_size if step_path and step_path.is_file() else 0

        if stl_path is None:
            errors.append("Missing paired .stl file")
        elif stl_bytes <= 0:
            errors.append("Empty .stl file (0 bytes)")

        if step_path is None:
            errors.append("Missing paired .step file")
        elif step_bytes <= 0:
            errors.append("Empty .step file (0 bytes)")

        step_valid = False
        step_vol = 0.0
        stl_bbox: dict[str, float] | None = None
        step_bbox: dict[str, float] | None = None
        max_delta: float | None = None

        if stl_path is not None and step_path is not None and stl_bytes > 0 and step_bytes > 0:
            step_shp = Part.Shape()
            step_shp.read(str(step_path))
            stl_mesh = Mesh.Mesh(str(stl_path))

            step_valid = bool(not step_shp.isNull() and step_shp.isValid())
            step_vol = round(float(step_shp.Volume), 4) if not step_shp.isNull() else 0.0
            if not step_valid:
                errors.append("STEP shape is invalid")
            if step_vol <= 0.0:
                errors.append(f"STEP volume must be > 0 (got {step_vol})")

            stl_bb = stl_mesh.BoundBox
            step_bb = step_shp.BoundBox
            step_bbox_method = "raw"
            stl_bbox = _bbox_dict(stl_bb)
            step_bbox = _bbox_dict(step_bb)

            def _bb_max_delta(s_bb, m_bb) -> float:
                return round(max(
                    abs(float(s_bb.XLength) - float(m_bb.XLength)),
                    abs(float(s_bb.YLength) - float(m_bb.YLength)),
                    abs(float(s_bb.ZLength) - float(m_bb.ZLength)),
                    abs(float(s_bb.ZMin) - float(m_bb.ZMin)),
                ), 4)

            max_delta = _bb_max_delta(step_bb, stl_bb)
            if max_delta > bbox_tol:
                try:
                    opt_bb = step_shp.optimalBoundingBox()
                    opt_delta = _bb_max_delta(opt_bb, stl_bb)
                    if opt_delta < max_delta:
                        step_bb = opt_bb
                        step_bbox = _bbox_dict(opt_bb)
                        step_bbox_method = "optimal"
                        max_delta = opt_delta
                except Exception:
                    pass
            if max_delta > bbox_tol:
                try:
                    verts, _ = step_shp.tessellate(0.08)
                    if verts:
                        xs = [float(v.x) for v in verts]
                        ys = [float(v.y) for v in verts]
                        zs = [float(v.z) for v in verts]
                        tess_bb = App.BoundBox(min(xs), min(ys), min(zs), max(xs), max(ys), max(zs))
                        tess_delta = _bb_max_delta(tess_bb, stl_bb)
                        if tess_delta < max_delta:
                            step_bb = tess_bb
                            step_bbox = _bbox_dict(tess_bb)
                            step_bbox_method = "tessellated"
                            max_delta = tess_delta
                except Exception:
                    pass
            if max_delta > bbox_tol:
                # Large curved diameters exported at ~0.08 mm STL deflection exhibit chordal
                # sagitta undershoot on X/Y bbox (typically 0.06-0.08 mm on Ø200-235 mm disks).
                # Accept up to 0.12 mm XY-only delta when Z bounds match and mesh volume agrees <= 0.5%.
                z_ok = (
                    abs(float(step_bb.ZLength) - float(stl_bb.ZLength)) <= bbox_tol
                    and abs(float(step_bb.ZMin) - float(stl_bb.ZMin)) <= bbox_tol
                )
                stl_vol = abs(float(stl_mesh.Volume))
                vol_rel_err = abs(step_vol - stl_vol) / max(step_vol, 1.0)
                if z_ok and max_delta <= 0.12 and vol_rel_err <= 0.005:
                    step_bbox_method = "sagitta_vol_matched"
                else:
                    errors.append(f"STL/STEP bbox delta {max_delta} mm > tolerance {bbox_tol} mm")

        part_passed = not errors
        if not part_passed:
            failures.append(stem)

        checks.append({
            "name": stem,
            "stl_bytes": stl_bytes,
            "step_bytes": step_bytes,
            "step_valid": step_valid,
            "step_volume_mm3": step_vol,
            "stl_bbox": stl_bbox,
            "step_bbox": step_bbox,
            "step_bbox_method": step_bbox_method if stl_path is not None and step_path is not None and stl_bytes > 0 and step_bytes > 0 else None,
            "max_bbox_delta_mm": max_delta,
            "passed": part_passed,
            "errors": errors,
        })

    return checks, failures


def _portable_fcstd_path(raw_fcstd: str, out_path: Path) -> str:
    """Return a relative/portable .FCStd path so reports never leak local user directories."""
    candidate = Path(raw_fcstd)
    if not candidate.is_absolute():
        return candidate.as_posix()
    try:
        return candidate.resolve().relative_to(out_path.resolve().parent).as_posix()
    except ValueError:
        return candidate.name


def cmd_inspect(args: argparse.Namespace) -> int:
    doc = FreeCAD.openDocument(str(Path(args.fcstd).resolve()))
    try:
        records = _collect_objects(doc)
        out_path = Path(args.output)
        payload = {"fcstd": _portable_fcstd_path(args.fcstd, out_path), "object_count": len(records), "objects": records}
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with out_path.open("w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=2)
        print(f"Inspected {len(records)} objects; report written to: {out_path}")
        return 0
    finally:
        FreeCAD.closeDocument(doc.Name)


def cmd_check(args: argparse.Namespace) -> int:
    fcstd_path = Path(args.fcstd).resolve()
    if not fcstd_path.is_file():
        print(f"Error: FreeCAD document not found: {fcstd_path}", file=sys.stderr)
        return 1

    doc = FreeCAD.openDocument(str(fcstd_path))
    try:
        records = _collect_objects(doc)
        manifold_failures = [
            r["name"] for r in records if not r["is_closed"] or r["volume_mm3"] <= 0.0
        ]

        if args.pairs_json:
            with Path(args.pairs_json).open("r", encoding="utf-8") as fh:
                custom_pairs = json.load(fh)
        else:
            custom_pairs = _auto_collision_pairs(doc)

        collisions = []
        for entry in custom_pairs:
            name_a, name_b = entry[0], entry[1]
            obj_a = doc.getObject(name_a)
            obj_b = doc.getObject(name_b)
            if not obj_a or not obj_b:
                continue
            shp_a = obj_a.Shape.copy()
            shp_b = obj_b.Shape.copy()
            if len(entry) >= 3 and entry[2]:
                shp_b.translate(FreeCAD.Vector(*entry[2]))
            vol = float(shp_a.common(shp_b).Volume)
            if vol > args.collision_tol:
                collisions.append({
                    "object_a": name_a,
                    "object_b": name_b,
                    "collision_volume_mm3": round(vol, 4),
                })

        port_checks = []
        port_failures = []
        if args.ports_spec:
            with Path(args.ports_spec).open("r", encoding="utf-8") as fh:
                ports_spec = json.load(fh)
            port_checks = _check_port_penetration(doc, ports_spec)
            port_failures = [p["port"] for p in port_checks if not p["passed"]]

        flatness = _check_flatness(doc, args.base_zmin, args.lid_zmax)
        flatness_failures = flatness["failures"]

        clearance_checks = []
        clearance_failures = []
        if args.min_clearance_json:
            with Path(args.min_clearance_json).open("r", encoding="utf-8") as fh:
                clearance_checks = _check_min_clearance(doc, json.load(fh))
            clearance_failures = [
                f"{c['object_a']}<->{c['object_b']}" for c in clearance_checks if not c["passed"]
            ]

        post_checks = []
        post_failures = []
        if args.post_integrity_json:
            with Path(args.post_integrity_json).open("r", encoding="utf-8") as fh:
                post_checks = _check_post_integrity(doc, json.load(fh))
            post_failures = [
                f"{p['shell']}@({p['x']},{p['y']})" for p in post_checks if not p["passed"]
            ]

        step_parity_checks = []
        step_parity_failures = []
        if args.stl_dir or args.step_dir:
            stl_dir = Path(args.stl_dir).resolve() if args.stl_dir else Path(args.step_dir).resolve().parent / "stl"
            step_dir = Path(args.step_dir).resolve() if args.step_dir else stl_dir.parent / "step"
            step_parity_checks, step_parity_failures = _check_stl_step_parity(
                stl_dir, step_dir, bbox_tol=args.bbox_tol
            )

        conical_checks, conical_failures = _check_conical_features(doc)

        d1_checks: list[dict] = []
        d1_failures: list[str] = []
        if getattr(args, "d1_spec_json", None):
            with Path(args.d1_spec_json).open("r", encoding="utf-8") as fh:
                d1_checks, d1_failures = _check_d1_specs(doc, json.load(fh))

        s2_checks: list[dict] = []
        s2_failures: list[str] = []
        if getattr(args, "s2_spec_json", None):
            with Path(args.s2_spec_json).open("r", encoding="utf-8") as fh:
                s2_checks, s2_failures = _check_s2_specs(doc, json.load(fh))

        split_checks: list[dict] = []
        split_failures: list[str] = []
        if getattr(args, "split_coupler_spec_json", None):
            with Path(args.split_coupler_spec_json).open("r", encoding="utf-8") as fh:
                split_checks, split_failures = _check_split_coupler_specs(doc, json.load(fh))

        out_path = Path(args.output)
        out_dir = out_path.resolve().parent

        # Gate 2: Ray-cast / swept-corridor accessibility & blind-pocket assertions
        d1_spec_data = None
        if getattr(args, "d1_spec_json", None):
            with Path(args.d1_spec_json).open("r", encoding="utf-8") as fh:
                d1_spec_data = json.load(fh)
        s2_spec_data = None
        if getattr(args, "s2_spec_json", None):
            with Path(args.s2_spec_json).open("r", encoding="utf-8") as fh:
                s2_spec_data = json.load(fh)
        ports_spec_data = None
        if args.ports_spec:
            with Path(args.ports_spec).open("r", encoding="utf-8") as fh:
                ports_spec_data = json.load(fh)

        acc_spec_data = None
        if getattr(args, "accessibility_spec", None):
            with Path(args.accessibility_spec).open("r", encoding="utf-8") as fh:
                acc_spec_data = json.load(fh)

        use_auto_acc = bool(getattr(args, "auto_accessibility", False))
        if not use_auto_acc and not getattr(args, "no_auto_accessibility", False):
            if any(x is not None for x in (acc_spec_data, d1_spec_data, s2_spec_data, ports_spec_data)):
                use_auto_acc = True

        acc_checks: list[dict] = []
        acc_failures: list[str] = []
        pocket_checks: list[dict] = []
        pocket_failures: list[str] = []
        if acc_spec_data is not None or use_auto_acc:
            acc_checks, acc_failures, pocket_checks, pocket_failures = _run_accessibility_gate(
                doc,
                spec=acc_spec_data,
                auto_corridors=use_auto_acc,
                d1_spec=d1_spec_data,
                s2_spec=s2_spec_data,
                ports_spec=ports_spec_data,
                col_tol=float(getattr(args, "accessibility_tol", 1e-4)),
            )

        # Gate 1 (Slicer), Gate 2 (X1C Calibration/Keepout) & optional Gate 4 (Visual toolpaths)
        slicer_gate: dict[str, Any] | None = None
        calibration_gate: dict[str, Any] | None = None
        slice_visual_gate: dict[str, Any] | None = None
        notices: list[str] = []
        slice_inputs = getattr(args, "slice_3mf", None)
        slice_vis_dir = getattr(args, "slice_visual_dir", None)
        if slice_inputs:
            _ensure_local_scripts_path()
            import slice_verify

            with tempfile.TemporaryDirectory(prefix="verify_encl_slice_") as td:
                gcode_keep_dir = Path(td) if slice_vis_dir else None
                slicer_gate, saved_gcodes = slice_verify.verify_3mf_slicing(
                    slice_inputs,
                    allow_supports=bool(getattr(args, "allow_supports", False)),
                    expected_wall_loops=getattr(args, "expected_wall_loops", None),
                    expected_flow_ratio=getattr(args, "expected_flow_ratio", None),
                    require_pla_eng_plate=bool(getattr(args, "require_pla_eng_plate", False)),
                    out_gcode_dir=gcode_keep_dir,
                    report_base_dir=out_dir,
                )
                calibration_gate = slicer_gate.get("calibration_gate")
                if calibration_gate:
                    notices.extend(calibration_gate.get("notices", []))
                if slice_vis_dir and saved_gcodes:
                    import slice_visual_inspect

                    vis_spec = None
                    if getattr(args, "slice_visual_spec", None):
                        vis_spec = json.loads(Path(args.slice_visual_spec).read_text(encoding="utf-8"))
                    vis_results = []
                    vis_failures: list[str] = []
                    vis_pngs: list[str] = []
                    for g3_path in saved_gcodes:
                        res_v = slice_visual_inspect.inspect_sliced_3mf(
                            g3_path,
                            slice_vis_dir,
                            spec=vis_spec,
                            allow_supports=bool(getattr(args, "allow_supports", False)),
                            expected_wall_loops=getattr(args, "expected_wall_loops", None),
                            report_base_dir=out_dir,
                        )
                        vis_results.append(res_v)
                        vis_pngs.extend(res_v.get("rendered_pngs", []))
                        if not res_v.get("passed", False):
                            vis_failures.extend(res_v.get("failures", []))
                    slice_visual_gate = {
                        "gate": "gate4_slice_visual_inspect",
                        "passed": not vis_failures and bool(vis_results),
                        "rendered_pngs": vis_pngs,
                        "failures": vis_failures,
                        "archives": vis_results,
                    }

        # Gate 5: Automated FEM structural analysis gate
        fem_gate: dict[str, Any] | None = None
        if getattr(args, "fem_spec", None):
            _ensure_local_scripts_path()
            import fem_verify

            fem_gate = fem_verify.run_fem_gate(
                Path(args.fem_spec),
                fcstd_override=fcstd_path,
                report_base_dir=out_dir,
            )

        # Gate 6: Full motion simulation & dynamic B-Rep interference gate
        motion_gate: dict[str, Any] | None = None
        if getattr(args, "motion_spec", None):
            _ensure_local_scripts_path()
            import motion_verify

            motion_gate = motion_verify.run_motion_gate(
                Path(args.motion_spec),
                fcstd_override=fcstd_path,
                report_base_dir=out_dir,
            )

        passed = (
            not manifold_failures
            and not collisions
            and not port_failures
            and not flatness_failures
            and not clearance_failures
            and not post_failures
            and not step_parity_failures
            and not conical_failures
            and not d1_failures
            and not s2_failures
            and not split_failures
            and not acc_failures
            and not pocket_failures
            and (slicer_gate is None or bool(slicer_gate.get("passed", False)))
            and (calibration_gate is None or bool(calibration_gate.get("passed", False)))
            and (slice_visual_gate is None or bool(slice_visual_gate.get("passed", False)))
            and (fem_gate is None or bool(fem_gate.get("passed", False)))
            and (motion_gate is None or bool(motion_gate.get("passed", False)))
        )
        report = {
            "fcstd": _portable_fcstd_path(args.fcstd, out_path),
            "passed": passed,
            "manifold_failures": manifold_failures,
            "collision_count": len(collisions),
            "collisions": collisions,
            "port_failures": port_failures,
            "port_checks": port_checks,
            "flatness": flatness,
            "clearance_failures": clearance_failures,
            "clearance_checks": clearance_checks,
            "post_integrity_failures": post_failures,
            "post_integrity_checks": post_checks,
            "step_parity_failures": step_parity_failures,
            "step_parity_checks": step_parity_checks,
            "conical_feature_failures": conical_failures,
            "conical_feature_checks": conical_checks,
            "d1_bayonet_failures": d1_failures,
            "d1_bayonet_checks": d1_checks,
            "s2_collet_failures": s2_failures,
            "s2_collet_checks": s2_checks,
            "split_coupler_failures": split_failures,
            "split_coupler_checks": split_checks,
            "accessibility_failures": acc_failures,
            "accessibility_checks": acc_checks,
            "blind_pocket_failures": pocket_failures,
            "blind_pocket_checks": pocket_checks,
            "objects": records,
        }
        if slicer_gate is not None:
            report["slicer_gate"] = slicer_gate
        if calibration_gate is not None:
            report["calibration_gate"] = calibration_gate
        if notices:
            report["notices"] = notices
        if slice_visual_gate is not None:
            report["slice_visual_gate"] = slice_visual_gate
        if fem_gate is not None:
            report["fem_gate"] = fem_gate
        if motion_gate is not None:
            report["motion_gate"] = motion_gate

        out_path.parent.mkdir(parents=True, exist_ok=True)
        with out_path.open("w", encoding="utf-8") as fh:
            json.dump(report, fh, indent=2)

        status = "PASSED" if passed else "FAILED"
        extra_summary = []
        if slicer_gate is not None:
            extra_summary.append(f"gate1_slicer={'PASS' if slicer_gate['passed'] else 'FAIL'}")
        if calibration_gate is not None:
            extra_summary.append(f"gate2_calibration={'PASS' if calibration_gate['passed'] else 'FAIL'}")
        if slice_visual_gate is not None:
            extra_summary.append(f"gate4_visual={'PASS' if slice_visual_gate['passed'] else 'FAIL'}")
        if fem_gate is not None:
            extra_summary.append(f"gate5_fem={'PASS' if fem_gate['passed'] else 'FAIL'}")
        if motion_gate is not None:
            extra_summary.append(f"gate6_motion={'PASS' if motion_gate['passed'] else 'FAIL'}")
        extra_str = (", " + ", ".join(extra_summary)) if extra_summary else ""
        print(
            f"Verification {status}: {len(manifold_failures)} manifold errors, "
            f"{len(collisions)} collisions, {len(port_failures)} blocked ports, "
            f"{len(flatness_failures)} flatness errors, {len(clearance_failures)} clearance errors, "
            f"{len(post_failures)} post-integrity errors, {len(step_parity_failures)} step-parity errors, "
            f"{len(conical_failures)} conical-feature errors, "
            f"{len(d1_failures)} D1-bayonet errors, {len(s2_failures)} S2-collet errors, "
            f"{len(split_failures)} split-coupler errors, "
            f"{len(acc_failures)} accessibility errors, {len(pocket_failures)} blind-pocket errors"
            f"{extra_str}. Details: {out_path}"
        )
        for n_msg in notices:
            print(f"  {n_msg}")
        return 0 if passed else 1
    finally:
        FreeCAD.closeDocument(doc.Name)


def _wall_transform_from_y_plus(
    shape: Part.Shape,
    center_u: float,
    wall_outer: float,
    side: int,
    axis: str = "y",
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
        shp.translate(FreeCAD.Vector(center_u, wall_outer, 0.0))
    else:
        angle = -90.0 if side == 1 else 90.0
        shp.rotate(FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(0, 0, 1), angle)
        shp.translate(FreeCAD.Vector(wall_outer, center_u, 0.0))
    return shp


def assert_dovetail_wing_track(
    wing_shape: Part.Shape,
    center_u: float = 0.0,
    wall_outer: float = 0.0,
    side: int = 1,
    axis: str = "y",
    dx_wing: float = 5.0,
    z_probe: float = 10.0,
    expected_floor: float = 12.0,
    expected_mouth: float = 8.0,
    tol: float = 0.02,
    label: str = "Wing",
) -> dict[str, float]:
    """Assert canonical dovetail wing track measures `12.00 +- tol` at floor and `8.00 +- tol` at mouth."""
    results: dict[str, float] = {}
    for key_lbl, u_pos, exp_w in (
        ("floor_mm", 0.005, expected_floor),
        ("mouth_mm", dx_wing - 0.005, expected_mouth),
    ):
        slab_local = Part.makeBox(
            expected_floor + 8.0,
            0.002,
            0.60,
            FreeCAD.Vector(-(expected_floor + 8.0) / 2.0, u_pos - 0.001, z_probe),
        )
        slab = _wall_transform_from_y_plus(slab_local, center_u, wall_outer, side, axis)
        inter = wing_shape.common(slab)
        half_span = (expected_floor / 2.0) + 2.0
        if axis == "y":
            coords = [
                round(v.Point.x, 4)
                for v in inter.Vertexes
                if abs(v.Point.x - center_u) < half_span
            ]
        else:
            coords = [
                round(v.Point.y, 4)
                for v in inter.Vertexes
                if abs(v.Point.y - center_u) < half_span
            ]
        if len(coords) < 2:
            raise AssertionError(
                f"{label} failed track slice at {key_lbl} (u={u_pos}, z={z_probe}): coords={coords}"
            )
        width = round(float(max(coords) - min(coords)), 4)
        if not (exp_w - tol <= width <= exp_w + tol):
            raise AssertionError(
                f"{label} {key_lbl}={width:.4f} mm outside [{exp_w - tol:.2f}, {exp_w + tol:.2f}] mm"
            )
        results[key_lbl] = width
    return results


def assert_dovetail_key_clearance(
    key_docked: Part.Shape,
    wing_shapes: dict[str, Part.Shape] | list[tuple[str, Part.Shape]] | Part.Shape,
    min_clearance: float = 0.16,
    col_tol: float = 1e-4,
    label: str = "Key",
    z_slice: tuple[float, float] | None = None,
) -> dict[str, dict[str, float]]:
    """Assert zero boolean collision and minimum perpendicular flank clearance for a docked key."""
    if isinstance(wing_shapes, Part.Shape):
        items = [("Wing", wing_shapes)]
    elif isinstance(wing_shapes, dict):
        items = list(wing_shapes.items())
    else:
        items = list(wing_shapes)

    key_probe = key_docked
    if z_slice is not None:
        z0, z1 = float(z_slice[0]), float(z_slice[1])
        bb = key_docked.BoundBox
        slab = Part.makeBox(
            bb.XLength + 4.0,
            bb.YLength + 4.0,
            z1 - z0,
            FreeCAD.Vector(bb.XMin - 2.0, bb.YMin - 2.0, z0),
        )
        key_probe = key_docked.common(slab)

    report: dict[str, dict[str, float]] = {}
    for w_name, w_shp in items:
        vol = round(float(key_docked.common(w_shp).Volume), 4)
        dist = round(float(key_probe.distToShape(w_shp)[0]), 4)
        if vol > col_tol:
            raise AssertionError(f"{label} collides with {w_name}: {vol:.4f} mm^3 > {col_tol}")
        if dist < min_clearance - 1e-4:
            raise AssertionError(
                f"{label} clearance to {w_name} is {dist:.4f} mm < required {min_clearance:.4f} mm"
            )
        report[w_name] = {"collision_vol_mm3": vol, "min_distance_mm": dist}
    return report


def assert_d1_bayonet_kinematics(
    pin_flat: Part.Shape,
    key_docked: Part.Shape,
    wall_shape: Part.Shape,
    z_lock: float,
    center_u: float = 0.0,
    wall_outer: float = 0.0,
    side: int = 1,
    axis: str = "y",
    dx_wing: float = 5.0,
    head_w: float = 5.00,
    slot_l: float = 4.30,
    lug_w: float = 3.80,
    slot_w: float = 2.50,
    pin_th: float = 1.60,
    neck_len: float = 5.60,
    head_d: float = 1.50,
    head_recess: float = 0.08,
    bridge_th: float = 1.80,
    cam_ramp: float = 0.35,
    lug_d: float = 1.60,
    insert_recesses: Sequence[float] = (-3.00, -1.50, -0.50),
) -> dict[str, float]:
    """Run the 3-state D1 bayonet B-Rep kinematic assertions (0-deg entry, 0-deg stop, 90-deg lock)."""

    def _dock_local(rot_deg: float, recess: float) -> Part.Shape:
        shp = pin_flat.copy()
        shp.translate(FreeCAD.Vector(0.0, 0.0, -pin_th / 2.0))
        shp.rotate(FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(0, 1, 0), 90.0)
        shp.rotate(FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(0, 0, 1), 180.0)
        if rot_deg != 0.0:
            shp.rotate(FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(0, 1, 0), rot_deg)
        shp.translate(FreeCAD.Vector(0.0, dx_wing - recess, z_lock))
        return _wall_transform_from_y_plus(shp, center_u, wall_outer, side, axis)

    # State 1: 0-deg insertion sweep across key and wall keyholes
    for recess in (*insert_recesses, head_recess):
        swept = _dock_local(0.0, recess)
        v_key = float(swept.common(key_docked).Volume)
        v_wall = float(swept.common(wall_shape).Volume)
        if v_key > 1e-4 or v_wall > 1e-4:
            raise AssertionError(
                f"D1 State 1 (0-deg) @ recess={recess}: col key={v_key:.4f}, wall={v_wall:.4f}"
            )

    d_lug_key = round(float(_dock_local(0.0, -1.60).distToShape(key_docked)[0]), 4)
    d_lug_wall = round(float(_dock_local(0.0, -2.00).distToShape(wall_shape)[0]), 4)
    if d_lug_key < 0.20 or d_lug_wall < 0.20:
        raise AssertionError(
            f"D1 State 1 T-lug clearance key={d_lug_key:.4f}, wall={d_lug_wall:.4f} < 0.20 mm"
        )

    # State 2: 0-deg Head positive stop shoulder over keyhole length
    stop_per_end = round((head_w - slot_l) / 2.0, 4)
    if stop_per_end < 0.35 - 1e-6:
        raise AssertionError(f"D1 head positive stop {stop_per_end:.4f} < 0.35 mm/end")
    overpush = _dock_local(0.0, 0.60)
    stop_contact = round(float(overpush.common(key_docked).Volume), 4)
    if stop_contact <= 0.10:
        raise AssertionError(
            f"D1 State 2 positive head stop did not contact key pocket floor ({stop_contact:.4f} mm^3)"
        )

    # State 3: 90-deg locked deadbolt behind progressive cam dwell
    lug_front_y = -(bridge_th + cam_ramp + 0.02)
    lug_back_y = lug_front_y - lug_d
    recess_lock = max(head_recess, dx_wing - (lug_front_y + neck_len + head_d))
    locked = _dock_local(90.0, recess_lock)
    v_lock_wall = round(float(locked.common(wall_shape).Volume), 4)
    v_lock_key = round(float(locked.common(key_docked).Volume), 4)
    if v_lock_wall > 1e-4 or v_lock_key > 1e-4:
        raise AssertionError(
            f"D1 State 3 (90-deg lock) collision: wall={v_lock_wall:.4f}, key={v_lock_key:.4f} mm^3"
        )

    overlap_per_ear = round((lug_w - slot_w) / 2.0, 4)
    if overlap_per_ear < 0.65 - 1e-6:
        raise AssertionError(f"D1 T-lug deadbolt overlap {overlap_per_ear:.4f} < 0.65 mm/ear")

    ear_vols = []
    for sx in (-1.0, 1.0):
        x0 = min(sx * (slot_w / 2.0), sx * (lug_w / 2.0 + 0.05))
        x1 = max(sx * (slot_w / 2.0), sx * (lug_w / 2.0 + 0.05))
        probe_local = Part.makeBox(
            x1 - x0,
            lug_d + 0.10,
            1.70,
            FreeCAD.Vector(x0, lug_back_y - 0.05, z_lock - 0.85),
        )
        probe = _wall_transform_from_y_plus(probe_local, center_u, wall_outer, side, axis)
        ear_vols.append(float(locked.common(probe).Volume))
    min_ear_vol = round(min(ear_vols), 4)
    if min_ear_vol <= 0.50:
        raise AssertionError(
            f"D1 State 3 ear deadbolt engagement too small ({min_ear_vol:.4f} mm^3 <= 0.50)"
        )

    return {
        "state1_lug_key_clr_mm": d_lug_key,
        "state1_lug_wall_clr_mm": d_lug_wall,
        "state2_head_stop_per_end_mm": stop_per_end,
        "state2_stop_contact_mm3": stop_contact,
        "state3_lock_wall_col_mm3": v_lock_wall,
        "state3_lock_key_col_mm3": v_lock_key,
        "state3_ear_overlap_mm": overlap_per_ear,
        "state3_min_ear_vol_mm3": min_ear_vol,
    }


def assert_collet_s2_geometry(
    base_shape: Part.Shape,
    standoff_local: Part.Shape | None,
    plug_local: Part.Shape,
    ped_xy: tuple[float, float] = (0.0, 0.0),
    z_ped_top: float = 8.40,
    standoff_h: float = 15.0,
    pcb_th: float = 1.60,
    pcb_hole_d: float = 2.75,
    cap_h: float = 2.00,
) -> dict[str, float]:
    """Verify Hardened S2 cones, <= Dia 2.48 mm beaded collet engagement, PCB drop-through, and docked stack."""
    base_cones = sum(1 for f in base_shape.Faces if isinstance(f.Surface, Part.Cone))
    so_cones = (
        sum(1 for f in standoff_local.Faces if isinstance(f.Surface, Part.Cone))
        if standoff_local is not None
        else 0
    )
    pl_cones = sum(1 for f in plug_local.Faces if isinstance(f.Surface, Part.Cone))
    if base_cones < 1 or pl_cones < 1 or (standoff_local is not None and so_cones < 2):
        raise AssertionError(
            f"S2 cone check failed: base={base_cones}, standoff={so_cones}, plug={pl_cones}"
        )

    # Check M2.5 full pin OD (<= 2.48 mm when pcb_hole_d <= 2.80) AND collet-engaging beaded zone (<= 2.48 mm always)
    z_axis = FreeCAD.Vector(0, 0, 1)
    pl_pin_only = plug_local.common(
        Part.makeBox(10.0, 10.0, 10.0, FreeCAD.Vector(-5.0, -5.0, cap_h + 0.02))
    )
    pl_pin_od = round(float(max(pl_pin_only.BoundBox.XLength, pl_pin_only.BoundBox.YLength)), 4)
    pl_bead_only = plug_local.common(
        Part.makeBox(10.0, 10.0, 10.0, FreeCAD.Vector(-5.0, -5.0, cap_h + 1.65))
    )
    pl_bead_od = round(float(max(pl_bead_only.BoundBox.XLength, pl_bead_only.BoundBox.YLength)), 4)
    if pl_bead_od > 2.48:
        raise AssertionError(f"S2 plug beaded shaft OD {pl_bead_od} > 2.48 mm")
    if pcb_hole_d <= 2.80 and pl_pin_od > 2.48:
        raise AssertionError(f"S2 plug OD exceeds M2.5 Dia 2.48 mm ceiling: plug={pl_pin_od}")

    so_pin_od = 0.0
    if standoff_local is not None:
        so_pin_only = standoff_local.common(
            Part.makeBox(10.0, 10.0, 10.0, FreeCAD.Vector(-5.0, -5.0, standoff_h + 0.02))
        )
        so_pin_od = round(float(max(so_pin_only.BoundBox.XLength, so_pin_only.BoundBox.YLength)), 4)
        so_bead_only = standoff_local.common(
            Part.makeBox(10.0, 10.0, 10.0, FreeCAD.Vector(-5.0, -5.0, standoff_h + 1.65))
        )
        so_bead_od = round(float(max(so_bead_only.BoundBox.XLength, so_bead_only.BoundBox.YLength)), 4)
        if so_bead_od > 2.48:
            raise AssertionError(f"S2 standoff beaded shaft OD {so_bead_od} > 2.48 mm")
        if pcb_hole_d <= 2.80 and so_pin_od > 2.48:
            raise AssertionError(f"S2 standoff OD exceeds M2.5 Dia 2.48 mm ceiling: standoff={so_pin_od}")

    # Pass-through clearance inside real FR-4 PCB hole (+0.20 mm lift clears shoulder)
    pcb_mock = Part.makeBox(16.0, 16.0, pcb_th, FreeCAD.Vector(-8.0, -8.0, 0.0)).cut(
        Part.makeCylinder(pcb_hole_d / 2.0, pcb_th + 0.40, FreeCAD.Vector(0.0, 0.0, -0.20), z_axis)
    )
    pl_pcb = plug_local.copy()
    pl_pcb.rotate(FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(1, 0, 0), 180.0)
    pl_pcb.translate(FreeCAD.Vector(0.0, 0.0, cap_h + pcb_th + 0.20))

    v_pl_pcb = round(float(pl_pcb.common(pcb_mock).Volume), 4)
    d_pl_pcb = round(float(pl_pcb.distToShape(pcb_mock)[0]), 4)
    if v_pl_pcb > 1e-4:
        raise AssertionError(f"S2 PCB collision: pl={v_pl_pcb}")
    if d_pl_pcb < 0.14:
        raise AssertionError(f"S2 PCB radial clearance < 0.14 mm: pl={d_pl_pcb}")

    d_so_pcb = 0.0
    if standoff_local is not None:
        so_pcb = standoff_local.copy()
        so_pcb.translate(FreeCAD.Vector(0.0, 0.0, -standoff_h - 0.20))
        v_so_pcb = round(float(so_pcb.common(pcb_mock).Volume), 4)
        d_so_pcb = round(float(so_pcb.distToShape(pcb_mock)[0]), 4)
        if v_so_pcb > 1e-4:
            raise AssertionError(f"S2 standoff PCB collision: so={v_so_pcb}")
        if d_so_pcb < 0.14:
            raise AssertionError(f"S2 standoff PCB radial clearance < 0.14 mm: so={d_so_pcb}")

    # Full docked stack at ped_xy across requested pcb_th (confirming zero seated interference)
    px, py = ped_xy
    pl_dock = plug_local.copy()
    pl_dock.rotate(FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(1, 0, 0), 180.0)
    v_base_so = 0.0
    v_so_pl = 0.0
    v_base_pl = 0.0
    if standoff_local is not None:
        so_dock = standoff_local.copy()
        so_dock.rotate(FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(1, 0, 0), 180.0)
        so_dock.translate(FreeCAD.Vector(px, py, z_ped_top + pcb_th + standoff_h))
        pl_dock.translate(FreeCAD.Vector(px, py, z_ped_top + pcb_th + standoff_h + pcb_th + cap_h))
        v_base_so = round(float(base_shape.common(so_dock).Volume), 4)
        v_so_pl = round(float(so_dock.common(pl_dock).Volume), 4)
        if v_base_so > 1e-4 or v_so_pl > 1e-4:
            raise AssertionError(
                f"S2 docked stack interference at {ped_xy}: base_so={v_base_so}, so_pl={v_so_pl}"
            )
    else:
        pl_dock.translate(FreeCAD.Vector(px, py, z_ped_top + pcb_th + cap_h))
        v_base_pl = round(float(base_shape.common(pl_dock).Volume), 4)
        if v_base_pl > 1e-4:
            raise AssertionError(f"S2 docked plug interference at {ped_xy}: base_pl={v_base_pl}")

    return {
        "base_cones": base_cones,
        "standoff_cones": so_cones,
        "plug_cones": pl_cones,
        "standoff_pin_od_mm": so_pin_od,
        "plug_pin_od_mm": pl_pin_od,
        "standoff_m25_clr_mm": d_so_pcb,
        "plug_m25_clr_mm": d_pl_pcb,
        "docked_base_so_col_mm3": v_base_so,
        "docked_so_plug_col_mm3": v_so_pl,
        "docked_base_plug_col_mm3": v_base_pl,
    }


def _check_d1_specs(doc, specs: list[dict]) -> tuple[list[dict], list[str]]:
    """Run D1 wing-track, key-clearance, and 3-state bayonet kinematic checks from `--d1-spec-json`."""
    checks: list[dict] = []
    failures: list[str] = []
    for idx, item in enumerate(specs):
        label = item.get("label", f"D1_{idx}")
        wing_obj = doc.getObject(item["wing_obj"])
        key_obj = doc.getObject(item["key_obj"])
        pin_obj = doc.getObject(item["pin_obj"])
        wall_obj = doc.getObject(item.get("wall_obj", item["wing_obj"]))
        if not all([wing_obj, key_obj, pin_obj, wall_obj]):
            failures.append(f"{label}: missing document object")
            checks.append({"label": label, "passed": False, "error": "missing document object"})
            continue
        try:
            track = assert_dovetail_wing_track(
                wing_obj.Shape,
                center_u=float(item["center_u"]),
                wall_outer=float(item["wall_outer"]),
                side=int(item["side"]),
                axis=str(item.get("axis", "y")),
                dx_wing=float(item.get("dx_wing", 5.0)),
                z_probe=float(item["z_probe"]),
                label=label,
            )
            key_clr = assert_dovetail_key_clearance(
                key_obj.Shape,
                wing_obj.Shape,
                min_clearance=float(item.get("min_key_clearance", 0.16)),
                label=label,
                z_slice=(float(item["z_probe"]) - 1.0, float(item["z_probe"]) + 1.0),
            )
            kin = assert_d1_bayonet_kinematics(
                pin_obj.Shape,
                key_obj.Shape,
                wall_obj.Shape,
                z_lock=float(item["z_lock"]),
                center_u=float(item["center_u"]),
                wall_outer=float(item["wall_outer"]),
                side=int(item["side"]),
                axis=str(item.get("axis", "y")),
                dx_wing=float(item.get("dx_wing", 5.0)),
                head_recess=float(item.get("head_recess", 0.08)),
            )
            checks.append({"label": label, "passed": True, "track": track, "key": key_clr, "kinematics": kin})
        except AssertionError as exc:
            failures.append(f"{label}: {exc}")
            checks.append({"label": label, "passed": False, "error": str(exc)})
    return checks, failures


def _z_slice_shape(shape: Part.Shape, z0: float, z1: float) -> Part.Shape:
    bb = shape.BoundBox
    slab = Part.makeBox(
        bb.XLength + 4.0,
        bb.YLength + 4.0,
        z1 - z0,
        FreeCAD.Vector(bb.XMin - 2.0, bb.YMin - 2.0, z0),
    )
    return shape.common(slab)


def _as_named_shapes(items: dict[str, Part.Shape] | Sequence[tuple[str, Part.Shape]] | Sequence[Part.Shape], prefix: str) -> list[tuple[str, Part.Shape]]:
    if isinstance(items, dict):
        return list(items.items())
    out: list[tuple[str, Part.Shape]] = []
    for idx, entry in enumerate(items):
        if isinstance(entry, tuple):
            out.append((str(entry[0]), entry[1]))
        else:
            out.append((f"{prefix}_{idx}", entry))
    return out


def _assert_zero_pairwise_collisions(named_shapes: list[tuple[str, Part.Shape]], col_tol: float = 1e-4, label: str = "Assembly") -> None:
    for i, (na, sa) in enumerate(named_shapes):
        for nb, sb in named_shapes[i + 1 :]:
            vol = float(sa.common(sb).Volume)
            if vol > col_tol:
                raise AssertionError(f"{label} collision {na} <-> {nb}: {vol:.4f} mm^3 > {col_tol}")


def assert_secondary_dovetail_track(
    channel_shape: Part.Shape,
    center_u: float = 0.0,
    channel_floor_coord: float = 8.80,
    open_side: int = 1,
    axis: str = "y",
    dx_sec: float = 4.00,
    z_probe: float = 15.0,
    expected_floor: float = 11.20,
    expected_mouth: float = 8.00,
    tol: float = 0.02,
    label: str = "SecondaryChannel",
) -> dict[str, float]:
    """Assert secondary female dovetail track measures `11.20 +- tol` at floor and `8.00 +- tol` at mouth."""
    return assert_dovetail_wing_track(
        channel_shape,
        center_u=center_u,
        wall_outer=channel_floor_coord,
        side=open_side,
        axis=axis,
        dx_wing=dx_sec,
        z_probe=z_probe,
        expected_floor=expected_floor,
        expected_mouth=expected_mouth,
        tol=tol,
        label=label,
    )


def assert_horizontal_split_coupler(
    node_a_shapes: dict[str, Part.Shape] | Sequence[tuple[str, Part.Shape]] | Sequence[Part.Shape],
    node_b_shapes: dict[str, Part.Shape] | Sequence[tuple[str, Part.Shape]] | Sequence[Part.Shape],
    male_key_docked: Part.Shape,
    female_key_docked: Part.Shape,
    pin_flat: Part.Shape,
    pin_zs: Sequence[float],
    wall_a_outer: float,
    wall_b_outer: float,
    pins_docked: Sequence[tuple[str, Part.Shape]] | Sequence[Part.Shape] = (),
    center_u: float = 0.0,
    side_a: int = 1,
    side_b: int = -1,
    axis: str = "y",
    dx_wing: float = 5.00,
    z_flank_slice: tuple[float, float] = (12.0, 18.0),
    min_flank_clearance: float = 0.16,
    min_cheek_clearance: float = 0.18,
    label: str = "HorizontalSplitCoupler",
) -> dict[str, object]:
    """Verify mated horizontal split-coupler pair: 0 collisions, flank/cheek clearances, Z=0 datum, and D1 kinematics."""
    na_list = _as_named_shapes(node_a_shapes, "NodeA")
    nb_list = _as_named_shapes(node_b_shapes, "NodeB")
    pin_list = _as_named_shapes(pins_docked, "Pin")

    all_solids = (
        na_list
        + nb_list
        + [("Key_Coupler_Male", male_key_docked), ("Key_Coupler_Female", female_key_docked)]
        + pin_list
    )
    _assert_zero_pairwise_collisions(all_solids, label=label)

    # Flush desk datum ZMin == 0.0000 mm on both enclosures
    zmin_a = round(min(float(s.BoundBox.ZMin) for _, s in na_list), 4)
    zmin_b = round(min(float(s.BoundBox.ZMin) for _, s in nb_list), 4)
    if abs(zmin_a) > 1e-4 or abs(zmin_b) > 1e-4:
        raise AssertionError(f"{label} desk datum mismatch: NodeA ZMin={zmin_a}, NodeB ZMin={zmin_b}")

    # Secondary dovetail flank clearance on Z-slice clear of pins/shelves/chamfers
    male_sl = _z_slice_shape(male_key_docked, z_flank_slice[0], z_flank_slice[1])
    fem_sl = _z_slice_shape(female_key_docked, z_flank_slice[0], z_flank_slice[1])
    sec_flank_clr = round(float(male_sl.distToShape(fem_sl)[0]), 4)
    if sec_flank_clr < min_flank_clearance - 1e-4:
        raise AssertionError(
            f"{label} secondary flank clearance {sec_flank_clr:.4f} < {min_flank_clearance:.4f} mm"
        )

    # Neck-to-wing-cheek clearances
    node_b_comp = Part.Compound([s for _, s in nb_list])
    node_a_comp = Part.Compound([s for _, s in na_list])
    male_to_b_clr = round(float(male_key_docked.distToShape(node_b_comp)[0]), 4)
    fem_to_a_clr = round(float(female_key_docked.distToShape(node_a_comp)[0]), 4)
    if male_to_b_clr < min_cheek_clearance - 1e-4:
        raise AssertionError(
            f"{label} MaleKey <-> NodeB clearance {male_to_b_clr:.4f} < {min_cheek_clearance:.4f} mm"
        )
    if fem_to_a_clr < min_cheek_clearance - 1e-4:
        raise AssertionError(
            f"{label} FemaleKey <-> NodeA clearance {fem_to_a_clr:.4f} < {min_cheek_clearance:.4f} mm"
        )

    # D1 3-state kinematics through extended tool-access bores on both Node A and Node B
    kin_a = []
    kin_b = []
    ext_recesses = (-8.00, -5.00, -3.00, -1.50, -0.50)
    for zp in pin_zs:
        kin_a.append(
            assert_d1_bayonet_kinematics(
                pin_flat,
                male_key_docked,
                node_a_comp,
                z_lock=float(zp),
                center_u=center_u,
                wall_outer=wall_a_outer,
                side=side_a,
                axis=axis,
                dx_wing=dx_wing,
                insert_recesses=ext_recesses,
            )
        )
        kin_b.append(
            assert_d1_bayonet_kinematics(
                pin_flat,
                female_key_docked,
                node_b_comp,
                z_lock=float(zp),
                center_u=center_u,
                wall_outer=wall_b_outer,
                side=side_b,
                axis=axis,
                dx_wing=dx_wing,
                insert_recesses=ext_recesses,
            )
        )

    return {
        "node_a_zmin_mm": zmin_a,
        "node_b_zmin_mm": zmin_b,
        "secondary_flank_clearance_mm": sec_flank_clr,
        "male_to_node_b_clearance_mm": male_to_b_clr,
        "female_to_node_a_clearance_mm": fem_to_a_clr,
        "d1_kinematics_node_a": kin_a,
        "d1_kinematics_node_b": kin_b,
    }


def assert_vertical_stack_v2(
    node1_shapes: dict[str, Part.Shape] | Sequence[tuple[str, Part.Shape]] | Sequence[Part.Shape],
    node2_shapes: dict[str, Part.Shape] | Sequence[tuple[str, Part.Shape]] | Sequence[Part.Shape],
    male_key1_docked: Part.Shape,
    male_key2_docked: Part.Shape,
    spine_rail_docked: Part.Shape,
    pins_docked: Sequence[tuple[str, Part.Shape]] | Sequence[Part.Shape] = (),
    spacer_docked: Part.Shape | None = None,
    expected_air_gap: float = 8.00,
    air_gap_tol: float = 0.02,
    z_flank_slice1: tuple[float, float] = (12.0, 18.0),
    z_flank_slice2: tuple[float, float] = (50.0, 56.0),
    min_flank_clearance: float = 0.16,
    min_cheek_clearance: float = 0.18,
    label: str = "VerticalStackV2",
) -> dict[str, float]:
    """Verify mated Option V2 Vertical Spine Rail stack: 0 collisions, flank/cheek clr, exact air gap."""
    n1_list = _as_named_shapes(node1_shapes, "Node1")
    n2_list = _as_named_shapes(node2_shapes, "Node2")
    pin_list = _as_named_shapes(pins_docked, "Pin")
    all_solids = (
        n1_list
        + n2_list
        + [
            ("MaleKey1", male_key1_docked),
            ("MaleKey2", male_key2_docked),
            ("SpineRail", spine_rail_docked),
        ]
        + pin_list
    )
    if spacer_docked is not None:
        all_solids.append(("SpineSpacer", spacer_docked))
    _assert_zero_pairwise_collisions(all_solids, label=label)

    n1_zmax = max(float(s.BoundBox.ZMax) for _, s in n1_list)
    n2_zmin = min(float(s.BoundBox.ZMin) for _, s in n2_list)
    air_gap = round(n2_zmin - n1_zmax, 4)
    if abs(air_gap - expected_air_gap) > air_gap_tol:
        raise AssertionError(
            f"{label} air gap {air_gap:.4f} mm outside {expected_air_gap:.2f} +- {air_gap_tol:.2f} mm"
        )

    clr_t1 = round(
        float(
            _z_slice_shape(male_key1_docked, *z_flank_slice1).distToShape(
                _z_slice_shape(spine_rail_docked, *z_flank_slice1)
            )[0]
        ),
        4,
    )
    clr_t2 = round(
        float(
            _z_slice_shape(male_key2_docked, *z_flank_slice2).distToShape(
                _z_slice_shape(spine_rail_docked, *z_flank_slice2)
            )[0]
        ),
        4,
    )
    if clr_t1 < min_flank_clearance - 1e-4 or clr_t2 < min_flank_clearance - 1e-4:
        raise AssertionError(
            f"{label} secondary flank clearance T1={clr_t1:.4f}, T2={clr_t2:.4f} < {min_flank_clearance:.4f}"
        )

    n1_comp = Part.Compound([s for _, s in n1_list])
    n2_comp = Part.Compound([s for _, s in n2_list])
    rail_n1_clr = round(float(spine_rail_docked.distToShape(n1_comp)[0]), 4)
    rail_n2_clr = round(float(spine_rail_docked.distToShape(n2_comp)[0]), 4)
    if rail_n1_clr < min_cheek_clearance - 1e-4 or rail_n2_clr < min_cheek_clearance - 1e-4:
        raise AssertionError(
            f"{label} spine-to-wing clearance N1={rail_n1_clr:.4f}, N2={rail_n2_clr:.4f} < {min_cheek_clearance:.4f}"
        )

    return {
        "air_gap_mm": air_gap,
        "tier1_flank_clearance_mm": clr_t1,
        "tier2_flank_clearance_mm": clr_t2,
        "spine_to_node1_clearance_mm": rail_n1_clr,
        "spine_to_node2_clearance_mm": rail_n2_clr,
    }


def assert_vertical_stack_v1(
    node1_shapes: dict[str, Part.Shape] | Sequence[tuple[str, Part.Shape]] | Sequence[Part.Shape],
    node2_shapes: dict[str, Part.Shape] | Sequence[tuple[str, Part.Shape]] | Sequence[Part.Shape],
    tower_key_docked: Part.Shape,
    pins_docked: Sequence[tuple[str, Part.Shape]] | Sequence[Part.Shape] = (),
    risers_docked: Sequence[tuple[str, Part.Shape]] | Sequence[Part.Shape] = (),
    expected_air_gap: float = 8.00,
    air_gap_tol: float = 0.02,
    z_flank_slice1: tuple[float, float] = (12.0, 18.0),
    z_flank_slice2: tuple[float, float] = (50.0, 56.0),
    min_flank_clearance: float = 0.16,
    min_riser_plug_clearance: float = 0.12,
    label: str = "VerticalStackV1",
) -> dict[str, float]:
    """Verify mated Option V1 Tower Key + Corner Risers stack: 0 collisions, flank clr, exact air gap."""
    n1_list = _as_named_shapes(node1_shapes, "Node1")
    n2_list = _as_named_shapes(node2_shapes, "Node2")
    pin_list = _as_named_shapes(pins_docked, "Pin")
    riser_list = _as_named_shapes(risers_docked, "Riser")

    all_solids = n1_list + n2_list + [("TowerKey", tower_key_docked)] + pin_list + riser_list
    _assert_zero_pairwise_collisions(all_solids, label=label)

    n1_zmax = max(float(s.BoundBox.ZMax) for _, s in n1_list)
    n2_zmin = min(float(s.BoundBox.ZMin) for _, s in n2_list)
    air_gap = round(n2_zmin - n1_zmax, 4)
    if abs(air_gap - expected_air_gap) > air_gap_tol:
        raise AssertionError(
            f"{label} air gap {air_gap:.4f} mm outside {expected_air_gap:.2f} +- {air_gap_tol:.2f} mm"
        )

    n1_comp = Part.Compound([s for _, s in n1_list])
    n2_comp = Part.Compound([s for _, s in n2_list])
    clr_t1 = round(float(_z_slice_shape(tower_key_docked, *z_flank_slice1).distToShape(n1_comp)[0]), 4)
    clr_t2 = round(float(_z_slice_shape(tower_key_docked, *z_flank_slice2).distToShape(n2_comp)[0]), 4)
    if clr_t1 < min_flank_clearance - 1e-4 or clr_t2 < min_flank_clearance - 1e-4:
        raise AssertionError(
            f"{label} primary flank clearance T1={clr_t1:.4f}, T2={clr_t2:.4f} < {min_flank_clearance:.4f}"
        )

    riser_plug_clr = None
    if riser_list:
        plug_clrs = []
        for _, r_shp in riser_list:
            plug_sl = _z_slice_shape(r_shp, n2_zmin + 0.15, n2_zmin + 1.25)
            plug_clrs.append(float(plug_sl.distToShape(n2_comp)[0]))
        riser_plug_clr = round(min(plug_clrs), 4)
        if riser_plug_clr < min_riser_plug_clearance - 1e-4:
            raise AssertionError(
                f"{label} riser plug clearance {riser_plug_clr:.4f} < {min_riser_plug_clearance:.4f} mm"
            )

    return {
        "air_gap_mm": air_gap,
        "tier1_flank_clearance_mm": clr_t1,
        "tier2_flank_clearance_mm": clr_t2,
        "riser_plug_clearance_mm": riser_plug_clr if riser_plug_clr is not None else 0.0,
    }


def _check_split_coupler_specs(doc, spec: dict) -> tuple[list[dict], list[str]]:
    """Run secondary-channel, horizontal split-coupler, and vertical V2/V1 checks from JSON spec."""
    checks: list[dict] = []
    failures: list[str] = []

    def _get_shapes(names: Sequence[str]) -> list[tuple[str, Part.Shape]]:
        out = []
        for nm in names:
            obj = doc.getObject(nm)
            if not obj or not hasattr(obj, "Shape") or obj.Shape.isNull():
                raise AssertionError(f"Missing document object: {nm}")
            out.append((nm, obj.Shape))
        return out

    for item in spec.get("secondary_tracks", []):
        label = item.get("label", item["obj"])
        try:
            obj = doc.getObject(item["obj"])
            if not obj:
                raise AssertionError(f"Missing document object: {item['obj']}")
            res = assert_secondary_dovetail_track(
                obj.Shape,
                center_u=float(item.get("center_u", 0.0)),
                channel_floor_coord=float(item["channel_floor_coord"]),
                open_side=int(item["open_side"]),
                axis=str(item.get("axis", "y")),
                dx_sec=float(item.get("dx_sec", 4.00)),
                z_probe=float(item.get("z_probe", 15.0)),
                label=label,
            )
            checks.append({"kind": "secondary_track", "label": label, "passed": True, **res})
        except AssertionError as exc:
            failures.append(f"{label}: {exc}")
            checks.append({"kind": "secondary_track", "label": label, "passed": False, "error": str(exc)})

    for item in spec.get("horizontal", []):
        label = item.get("label", "HorizontalSplitCoupler")
        try:
            na = _get_shapes(item["node_a_objs"])
            nb = _get_shapes(item["node_b_objs"])
            mk = _get_shapes([item["male_key_obj"]])[0][1]
            fk = _get_shapes([item["female_key_obj"]])[0][1]
            pf = _get_shapes([item["pin_flat_obj"]])[0][1]
            pins = _get_shapes(item.get("pins_docked_objs", []))
            res = assert_horizontal_split_coupler(
                na,
                nb,
                mk,
                fk,
                pf,
                pin_zs=[float(z) for z in item["pin_zs"]],
                wall_a_outer=float(item["wall_a_outer"]),
                wall_b_outer=float(item["wall_b_outer"]),
                pins_docked=pins,
                center_u=float(item.get("center_u", 0.0)),
                side_a=int(item.get("side_a", 1)),
                side_b=int(item.get("side_b", -1)),
                axis=str(item.get("axis", "y")),
                z_flank_slice=tuple(float(v) for v in item.get("z_flank_slice", (12.0, 18.0))),
                label=label,
            )
            checks.append({"kind": "horizontal", "label": label, "passed": True, **res})
        except AssertionError as exc:
            failures.append(f"{label}: {exc}")
            checks.append({"kind": "horizontal", "label": label, "passed": False, "error": str(exc)})

    for item in spec.get("vertical_v2", []):
        label = item.get("label", "VerticalStackV2")
        try:
            n1 = _get_shapes(item["node1_objs"])
            n2 = _get_shapes(item["node2_objs"])
            mk1 = _get_shapes([item["male_key1_obj"]])[0][1]
            mk2 = _get_shapes([item["male_key2_obj"]])[0][1]
            sr = _get_shapes([item["spine_rail_obj"]])[0][1]
            pins = _get_shapes(item.get("pins_docked_objs", []))
            sp = _get_shapes([item["spacer_obj"]])[0][1] if item.get("spacer_obj") else None
            res = assert_vertical_stack_v2(
                n1,
                n2,
                mk1,
                mk2,
                sr,
                pins_docked=pins,
                spacer_docked=sp,
                expected_air_gap=float(item.get("expected_air_gap", 8.00)),
                z_flank_slice1=tuple(float(v) for v in item.get("z_flank_slice1", (12.0, 18.0))),
                z_flank_slice2=tuple(float(v) for v in item.get("z_flank_slice2", (50.0, 56.0))),
                label=label,
            )
            checks.append({"kind": "vertical_v2", "label": label, "passed": True, **res})
        except AssertionError as exc:
            failures.append(f"{label}: {exc}")
            checks.append({"kind": "vertical_v2", "label": label, "passed": False, "error": str(exc)})

    for item in spec.get("vertical_v1", []):
        label = item.get("label", "VerticalStackV1")
        try:
            n1 = _get_shapes(item["node1_objs"])
            n2 = _get_shapes(item["node2_objs"])
            tk = _get_shapes([item["tower_key_obj"]])[0][1]
            pins = _get_shapes(item.get("pins_docked_objs", []))
            risers = _get_shapes(item.get("risers_docked_objs", []))
            res = assert_vertical_stack_v1(
                n1,
                n2,
                tk,
                pins_docked=pins,
                risers_docked=risers,
                expected_air_gap=float(item.get("expected_air_gap", 8.00)),
                z_flank_slice1=tuple(float(v) for v in item.get("z_flank_slice1", (12.0, 18.0))),
                z_flank_slice2=tuple(float(v) for v in item.get("z_flank_slice2", (50.0, 56.0))),
                label=label,
            )
            checks.append({"kind": "vertical_v1", "label": label, "passed": True, **res})
        except AssertionError as exc:
            failures.append(f"{label}: {exc}")
            checks.append({"kind": "vertical_v1", "label": label, "passed": False, "error": str(exc)})

    return checks, failures


def _check_s2_specs(doc, specs: list[dict]) -> tuple[list[dict], list[str]]:
    """Run Hardened S2 collet cone, M2.5 pass-through, and docked stack checks from `--s2-spec-json`."""
    checks: list[dict] = []
    failures: list[str] = []
    for idx, item in enumerate(specs):
        label = item.get("label", f"S2_{idx}")
        base_obj = doc.getObject(item.get("base_obj", "Enclosure_Base"))
        so_name = item.get("standoff_obj")
        so_obj = doc.getObject(so_name) if so_name else None
        plug_obj = doc.getObject(item["plug_obj"])
        if not base_obj or not plug_obj or (so_name and not so_obj):
            failures.append(f"{label}: missing document object")
            checks.append({"label": label, "passed": False, "error": "missing document object"})
            continue
        try:
            res = assert_collet_s2_geometry(
                base_obj.Shape,
                so_obj.Shape if so_obj is not None else None,
                plug_obj.Shape,
                ped_xy=tuple(float(v) for v in item["ped_xy"]),
                z_ped_top=float(item["z_ped_top"]),
                standoff_h=float(item.get("standoff_h", 15.0)),
                pcb_th=float(item.get("pcb_th", 1.60)),
                pcb_hole_d=float(item.get("pcb_hole_d", 2.75)),
                cap_h=float(item.get("cap_h", 2.00)),
            )
            checks.append({"label": label, "passed": True, **res})
        except AssertionError as exc:
            failures.append(f"{label}: {exc}")
            checks.append({"label": label, "passed": False, "error": str(exc)})
    return checks, failures


def _z_slice_shape(shape: Part.Shape, z0: float, z1: float) -> Part.Shape:
    bb = shape.BoundBox
    slab = Part.makeBox(
        bb.XLength + 4.0,
        bb.YLength + 4.0,
        z1 - z0,
        FreeCAD.Vector(bb.XMin - 2.0, bb.YMin - 2.0, z0),
    )
    return shape.common(slab)


def _as_named_shapes(items: dict[str, Part.Shape] | Sequence[tuple[str, Part.Shape]] | Sequence[Part.Shape], prefix: str) -> list[tuple[str, Part.Shape]]:
    if isinstance(items, dict):
        return list(items.items())
    out: list[tuple[str, Part.Shape]] = []
    for idx, entry in enumerate(items):
        if isinstance(entry, tuple):
            out.append((str(entry[0]), entry[1]))
        else:
            out.append((f"{prefix}_{idx}", entry))
    return out


def _assert_zero_pairwise_collisions(named_shapes: list[tuple[str, Part.Shape]], col_tol: float = 1e-4, label: str = "Assembly") -> None:
    for i, (na, sa) in enumerate(named_shapes):
        for nb, sb in named_shapes[i + 1 :]:
            vol = float(sa.common(sb).Volume)
            if vol > col_tol:
                raise AssertionError(f"{label} collision {na} <-> {nb}: {vol:.4f} mm^3 > {col_tol}")


def assert_secondary_dovetail_track(
    channel_shape: Part.Shape,
    center_u: float = 0.0,
    channel_floor_coord: float = 8.80,
    open_side: int = 1,
    axis: str = "y",
    dx_sec: float = 4.00,
    z_probe: float = 15.0,
    expected_floor: float = 11.20,
    expected_mouth: float = 8.00,
    tol: float = 0.02,
    label: str = "SecondaryChannel",
) -> dict[str, float]:
    """Assert secondary female dovetail track measures `11.20 +- tol` at floor and `8.00 +- tol` at mouth."""
    return assert_dovetail_wing_track(
        channel_shape,
        center_u=center_u,
        wall_outer=channel_floor_coord,
        side=open_side,
        axis=axis,
        dx_wing=dx_sec,
        z_probe=z_probe,
        expected_floor=expected_floor,
        expected_mouth=expected_mouth,
        tol=tol,
        label=label,
    )


def assert_horizontal_split_coupler(
    node_a_shapes: dict[str, Part.Shape] | Sequence[tuple[str, Part.Shape]] | Sequence[Part.Shape],
    node_b_shapes: dict[str, Part.Shape] | Sequence[tuple[str, Part.Shape]] | Sequence[Part.Shape],
    male_key_docked: Part.Shape,
    female_key_docked: Part.Shape,
    pin_flat: Part.Shape,
    pin_zs: Sequence[float],
    wall_a_outer: float,
    wall_b_outer: float,
    pins_docked: Sequence[tuple[str, Part.Shape]] | Sequence[Part.Shape] = (),
    center_u: float = 0.0,
    side_a: int = 1,
    side_b: int = -1,
    axis: str = "y",
    dx_wing: float = 5.00,
    z_flank_slice: tuple[float, float] = (12.0, 18.0),
    min_flank_clearance: float = 0.16,
    min_cheek_clearance: float = 0.18,
    label: str = "HorizontalSplitCoupler",
) -> dict[str, object]:
    """Verify mated horizontal split-coupler pair: 0 collisions, flank/cheek clearances, Z=0 datum, and D1 kinematics."""
    na_list = _as_named_shapes(node_a_shapes, "NodeA")
    nb_list = _as_named_shapes(node_b_shapes, "NodeB")
    pin_list = _as_named_shapes(pins_docked, "Pin")

    all_solids = (
        na_list
        + nb_list
        + [("Key_Coupler_Male", male_key_docked), ("Key_Coupler_Female", female_key_docked)]
        + pin_list
    )
    _assert_zero_pairwise_collisions(all_solids, label=label)

    # Flush desk datum ZMin == 0.0000 mm on both enclosures
    zmin_a = round(min(float(s.BoundBox.ZMin) for _, s in na_list), 4)
    zmin_b = round(min(float(s.BoundBox.ZMin) for _, s in nb_list), 4)
    if abs(zmin_a) > 1e-4 or abs(zmin_b) > 1e-4:
        raise AssertionError(f"{label} desk datum mismatch: NodeA ZMin={zmin_a}, NodeB ZMin={zmin_b}")

    # Secondary dovetail flank clearance on Z-slice clear of pins/shelves/chamfers
    male_sl = _z_slice_shape(male_key_docked, z_flank_slice[0], z_flank_slice[1])
    fem_sl = _z_slice_shape(female_key_docked, z_flank_slice[0], z_flank_slice[1])
    sec_flank_clr = round(float(male_sl.distToShape(fem_sl)[0]), 4)
    if sec_flank_clr < min_flank_clearance - 1e-4:
        raise AssertionError(
            f"{label} secondary flank clearance {sec_flank_clr:.4f} < {min_flank_clearance:.4f} mm"
        )

    # Neck-to-wing-cheek clearances
    node_b_comp = Part.Compound([s for _, s in nb_list])
    node_a_comp = Part.Compound([s for _, s in na_list])
    male_to_b_clr = round(float(male_key_docked.distToShape(node_b_comp)[0]), 4)
    fem_to_a_clr = round(float(female_key_docked.distToShape(node_a_comp)[0]), 4)
    if male_to_b_clr < min_cheek_clearance - 1e-4:
        raise AssertionError(
            f"{label} MaleKey <-> NodeB clearance {male_to_b_clr:.4f} < {min_cheek_clearance:.4f} mm"
        )
    if fem_to_a_clr < min_cheek_clearance - 1e-4:
        raise AssertionError(
            f"{label} FemaleKey <-> NodeA clearance {fem_to_a_clr:.4f} < {min_cheek_clearance:.4f} mm"
        )

    # D1 3-state kinematics through extended tool-access bores on both Node A and Node B
    kin_a = []
    kin_b = []
    ext_recesses = (-8.00, -5.00, -3.00, -1.50, -0.50)
    for zp in pin_zs:
        kin_a.append(
            assert_d1_bayonet_kinematics(
                pin_flat,
                male_key_docked,
                node_a_comp,
                z_lock=float(zp),
                center_u=center_u,
                wall_outer=wall_a_outer,
                side=side_a,
                axis=axis,
                dx_wing=dx_wing,
                insert_recesses=ext_recesses,
            )
        )
        kin_b.append(
            assert_d1_bayonet_kinematics(
                pin_flat,
                female_key_docked,
                node_b_comp,
                z_lock=float(zp),
                center_u=center_u,
                wall_outer=wall_b_outer,
                side=side_b,
                axis=axis,
                dx_wing=dx_wing,
                insert_recesses=ext_recesses,
            )
        )

    return {
        "node_a_zmin_mm": zmin_a,
        "node_b_zmin_mm": zmin_b,
        "secondary_flank_clearance_mm": sec_flank_clr,
        "male_to_node_b_clearance_mm": male_to_b_clr,
        "female_to_node_a_clearance_mm": fem_to_a_clr,
        "d1_kinematics_node_a": kin_a,
        "d1_kinematics_node_b": kin_b,
    }


def assert_vertical_stack_v2(
    node1_shapes: dict[str, Part.Shape] | Sequence[tuple[str, Part.Shape]] | Sequence[Part.Shape],
    node2_shapes: dict[str, Part.Shape] | Sequence[tuple[str, Part.Shape]] | Sequence[Part.Shape],
    male_key1_docked: Part.Shape,
    male_key2_docked: Part.Shape,
    spine_rail_docked: Part.Shape,
    pins_docked: Sequence[tuple[str, Part.Shape]] | Sequence[Part.Shape] = (),
    spacer_docked: Part.Shape | None = None,
    expected_air_gap: float = 8.00,
    air_gap_tol: float = 0.02,
    z_flank_slice1: tuple[float, float] = (12.0, 18.0),
    z_flank_slice2: tuple[float, float] = (50.0, 56.0),
    min_flank_clearance: float = 0.16,
    min_cheek_clearance: float = 0.18,
    label: str = "VerticalStackV2",
) -> dict[str, float]:
    """Verify mated Option V2 Vertical Spine Rail stack: 0 collisions, flank/cheek clr, exact air gap."""
    n1_list = _as_named_shapes(node1_shapes, "Node1")
    n2_list = _as_named_shapes(node2_shapes, "Node2")
    pin_list = _as_named_shapes(pins_docked, "Pin")
    all_solids = (
        n1_list
        + n2_list
        + [
            ("MaleKey1", male_key1_docked),
            ("MaleKey2", male_key2_docked),
            ("SpineRail", spine_rail_docked),
        ]
        + pin_list
    )
    if spacer_docked is not None:
        all_solids.append(("SpineSpacer", spacer_docked))
    _assert_zero_pairwise_collisions(all_solids, label=label)

    n1_zmax = max(float(s.BoundBox.ZMax) for _, s in n1_list)
    n2_zmin = min(float(s.BoundBox.ZMin) for _, s in n2_list)
    air_gap = round(n2_zmin - n1_zmax, 4)
    if abs(air_gap - expected_air_gap) > air_gap_tol:
        raise AssertionError(
            f"{label} air gap {air_gap:.4f} mm outside {expected_air_gap:.2f} +- {air_gap_tol:.2f} mm"
        )

    clr_t1 = round(
        float(
            _z_slice_shape(male_key1_docked, *z_flank_slice1).distToShape(
                _z_slice_shape(spine_rail_docked, *z_flank_slice1)
            )[0]
        ),
        4,
    )
    clr_t2 = round(
        float(
            _z_slice_shape(male_key2_docked, *z_flank_slice2).distToShape(
                _z_slice_shape(spine_rail_docked, *z_flank_slice2)
            )[0]
        ),
        4,
    )
    if clr_t1 < min_flank_clearance - 1e-4 or clr_t2 < min_flank_clearance - 1e-4:
        raise AssertionError(
            f"{label} secondary flank clearance T1={clr_t1:.4f}, T2={clr_t2:.4f} < {min_flank_clearance:.4f}"
        )

    n1_comp = Part.Compound([s for _, s in n1_list])
    n2_comp = Part.Compound([s for _, s in n2_list])
    rail_n1_clr = round(float(spine_rail_docked.distToShape(n1_comp)[0]), 4)
    rail_n2_clr = round(float(spine_rail_docked.distToShape(n2_comp)[0]), 4)
    if rail_n1_clr < min_cheek_clearance - 1e-4 or rail_n2_clr < min_cheek_clearance - 1e-4:
        raise AssertionError(
            f"{label} spine-to-wing clearance N1={rail_n1_clr:.4f}, N2={rail_n2_clr:.4f} < {min_cheek_clearance:.4f}"
        )

    return {
        "air_gap_mm": air_gap,
        "tier1_flank_clearance_mm": clr_t1,
        "tier2_flank_clearance_mm": clr_t2,
        "spine_to_node1_clearance_mm": rail_n1_clr,
        "spine_to_node2_clearance_mm": rail_n2_clr,
    }


def assert_vertical_stack_v1(
    node1_shapes: dict[str, Part.Shape] | Sequence[tuple[str, Part.Shape]] | Sequence[Part.Shape],
    node2_shapes: dict[str, Part.Shape] | Sequence[tuple[str, Part.Shape]] | Sequence[Part.Shape],
    tower_key_docked: Part.Shape,
    pins_docked: Sequence[tuple[str, Part.Shape]] | Sequence[Part.Shape] = (),
    risers_docked: Sequence[tuple[str, Part.Shape]] | Sequence[Part.Shape] = (),
    expected_air_gap: float = 8.00,
    air_gap_tol: float = 0.02,
    z_flank_slice1: tuple[float, float] = (12.0, 18.0),
    z_flank_slice2: tuple[float, float] = (50.0, 56.0),
    min_flank_clearance: float = 0.16,
    min_riser_plug_clearance: float = 0.12,
    label: str = "VerticalStackV1",
) -> dict[str, float]:
    """Verify mated Option V1 Tower Key + Corner Risers stack: 0 collisions, flank clr, exact air gap."""
    n1_list = _as_named_shapes(node1_shapes, "Node1")
    n2_list = _as_named_shapes(node2_shapes, "Node2")
    pin_list = _as_named_shapes(pins_docked, "Pin")
    riser_list = _as_named_shapes(risers_docked, "Riser")

    all_solids = n1_list + n2_list + [("TowerKey", tower_key_docked)] + pin_list + riser_list
    _assert_zero_pairwise_collisions(all_solids, label=label)

    n1_zmax = max(float(s.BoundBox.ZMax) for _, s in n1_list)
    n2_zmin = min(float(s.BoundBox.ZMin) for _, s in n2_list)
    air_gap = round(n2_zmin - n1_zmax, 4)
    if abs(air_gap - expected_air_gap) > air_gap_tol:
        raise AssertionError(
            f"{label} air gap {air_gap:.4f} mm outside {expected_air_gap:.2f} +- {air_gap_tol:.2f} mm"
        )

    n1_comp = Part.Compound([s for _, s in n1_list])
    n2_comp = Part.Compound([s for _, s in n2_list])
    clr_t1 = round(float(_z_slice_shape(tower_key_docked, *z_flank_slice1).distToShape(n1_comp)[0]), 4)
    clr_t2 = round(float(_z_slice_shape(tower_key_docked, *z_flank_slice2).distToShape(n2_comp)[0]), 4)
    if clr_t1 < min_flank_clearance - 1e-4 or clr_t2 < min_flank_clearance - 1e-4:
        raise AssertionError(
            f"{label} primary flank clearance T1={clr_t1:.4f}, T2={clr_t2:.4f} < {min_flank_clearance:.4f}"
        )

    riser_plug_clr = None
    if riser_list:
        plug_clrs = []
        for _, r_shp in riser_list:
            plug_sl = _z_slice_shape(r_shp, n2_zmin + 0.15, n2_zmin + 1.25)
            plug_clrs.append(float(plug_sl.distToShape(n2_comp)[0]))
        riser_plug_clr = round(min(plug_clrs), 4)
        if riser_plug_clr < min_riser_plug_clearance - 1e-4:
            raise AssertionError(
                f"{label} riser plug clearance {riser_plug_clr:.4f} < {min_riser_plug_clearance:.4f} mm"
            )

    return {
        "air_gap_mm": air_gap,
        "tier1_flank_clearance_mm": clr_t1,
        "tier2_flank_clearance_mm": clr_t2,
        "riser_plug_clearance_mm": riser_plug_clr if riser_plug_clr is not None else 0.0,
    }


def _check_split_coupler_specs(doc, spec: dict) -> tuple[list[dict], list[str]]:
    """Run secondary-channel, horizontal split-coupler, and vertical V2/V1 checks from JSON spec."""
    checks: list[dict] = []
    failures: list[str] = []

    def _get_shapes(names: Sequence[str]) -> list[tuple[str, Part.Shape]]:
        out = []
        for nm in names:
            obj = doc.getObject(nm)
            if not obj or not hasattr(obj, "Shape") or obj.Shape.isNull():
                raise AssertionError(f"Missing document object: {nm}")
            out.append((nm, obj.Shape))
        return out

    for item in spec.get("secondary_tracks", []):
        label = item.get("label", item["obj"])
        try:
            obj = doc.getObject(item["obj"])
            if not obj:
                raise AssertionError(f"Missing document object: {item['obj']}")
            res = assert_secondary_dovetail_track(
                obj.Shape,
                center_u=float(item.get("center_u", 0.0)),
                channel_floor_coord=float(item["channel_floor_coord"]),
                open_side=int(item["open_side"]),
                axis=str(item.get("axis", "y")),
                dx_sec=float(item.get("dx_sec", 4.00)),
                z_probe=float(item.get("z_probe", 15.0)),
                label=label,
            )
            checks.append({"kind": "secondary_track", "label": label, "passed": True, **res})
        except AssertionError as exc:
            failures.append(f"{label}: {exc}")
            checks.append({"kind": "secondary_track", "label": label, "passed": False, "error": str(exc)})

    for item in spec.get("horizontal", []):
        label = item.get("label", "HorizontalSplitCoupler")
        try:
            na = _get_shapes(item["node_a_objs"])
            nb = _get_shapes(item["node_b_objs"])
            mk = _get_shapes([item["male_key_obj"]])[0][1]
            fk = _get_shapes([item["female_key_obj"]])[0][1]
            pf = _get_shapes([item["pin_flat_obj"]])[0][1]
            pins = _get_shapes(item.get("pins_docked_objs", []))
            res = assert_horizontal_split_coupler(
                na,
                nb,
                mk,
                fk,
                pf,
                pin_zs=[float(z) for z in item["pin_zs"]],
                wall_a_outer=float(item["wall_a_outer"]),
                wall_b_outer=float(item["wall_b_outer"]),
                pins_docked=pins,
                center_u=float(item.get("center_u", 0.0)),
                side_a=int(item.get("side_a", 1)),
                side_b=int(item.get("side_b", -1)),
                axis=str(item.get("axis", "y")),
                z_flank_slice=tuple(float(v) for v in item.get("z_flank_slice", (12.0, 18.0))),
                label=label,
            )
            checks.append({"kind": "horizontal", "label": label, "passed": True, **res})
        except AssertionError as exc:
            failures.append(f"{label}: {exc}")
            checks.append({"kind": "horizontal", "label": label, "passed": False, "error": str(exc)})

    for item in spec.get("vertical_v2", []):
        label = item.get("label", "VerticalStackV2")
        try:
            n1 = _get_shapes(item["node1_objs"])
            n2 = _get_shapes(item["node2_objs"])
            mk1 = _get_shapes([item["male_key1_obj"]])[0][1]
            mk2 = _get_shapes([item["male_key2_obj"]])[0][1]
            sr = _get_shapes([item["spine_rail_obj"]])[0][1]
            pins = _get_shapes(item.get("pins_docked_objs", []))
            sp = _get_shapes([item["spacer_obj"]])[0][1] if item.get("spacer_obj") else None
            res = assert_vertical_stack_v2(
                n1,
                n2,
                mk1,
                mk2,
                sr,
                pins_docked=pins,
                spacer_docked=sp,
                expected_air_gap=float(item.get("expected_air_gap", 8.00)),
                z_flank_slice1=tuple(float(v) for v in item.get("z_flank_slice1", (12.0, 18.0))),
                z_flank_slice2=tuple(float(v) for v in item.get("z_flank_slice2", (50.0, 56.0))),
                label=label,
            )
            checks.append({"kind": "vertical_v2", "label": label, "passed": True, **res})
        except AssertionError as exc:
            failures.append(f"{label}: {exc}")
            checks.append({"kind": "vertical_v2", "label": label, "passed": False, "error": str(exc)})

    for item in spec.get("vertical_v1", []):
        label = item.get("label", "VerticalStackV1")
        try:
            n1 = _get_shapes(item["node1_objs"])
            n2 = _get_shapes(item["node2_objs"])
            tk = _get_shapes([item["tower_key_obj"]])[0][1]
            pins = _get_shapes(item.get("pins_docked_objs", []))
            risers = _get_shapes(item.get("risers_docked_objs", []))
            res = assert_vertical_stack_v1(
                n1,
                n2,
                tk,
                pins_docked=pins,
                risers_docked=risers,
                expected_air_gap=float(item.get("expected_air_gap", 8.00)),
                z_flank_slice1=tuple(float(v) for v in item.get("z_flank_slice1", (12.0, 18.0))),
                z_flank_slice2=tuple(float(v) for v in item.get("z_flank_slice2", (50.0, 56.0))),
                label=label,
            )
            checks.append({"kind": "vertical_v1", "label": label, "passed": True, **res})
        except AssertionError as exc:
            failures.append(f"{label}: {exc}")
            checks.append({"kind": "vertical_v1", "label": label, "passed": False, "error": str(exc)})

    return checks, failures


def _ensure_local_scripts_path() -> None:
    here = str(Path(__file__).resolve().parent)
    if here not in sys.path:
        sys.path.insert(0, here)


def _normalize_vec(v: Sequence[float]) -> FreeCAD.Vector:
    vec = FreeCAD.Vector(float(v[0]), float(v[1]), float(v[2]))
    length = vec.Length
    if length < 1e-9:
        raise ValueError(f"Zero-length direction vector: {v!r}")
    vec.multiply(1.0 / length)
    return vec


def _build_corridor_solid(entry: dict[str, Any]) -> Part.Shape:
    """Build a finite B-Rep cylinder or prism representing a tool/pin/cable-boot corridor."""
    kind = str(entry.get("kind", "cylinder")).lower()
    if kind == "prism":
        if "box_min" in entry and "box_max" in entry:
            bmin = entry["box_min"]
            bmax = entry["box_max"]
            return Part.makeBox(
                float(bmax[0]) - float(bmin[0]),
                float(bmax[1]) - float(bmin[1]),
                float(bmax[2]) - float(bmin[2]),
                FreeCAD.Vector(float(bmin[0]), float(bmin[1]), float(bmin[2])),
            )
        origin = FreeCAD.Vector(*[float(x) for x in entry["origin"]])
        direction = _normalize_vec(entry["direction"])
        length = float(entry["length"])
        width = float(entry.get("width", entry.get("size", 6.0)))
        height = float(entry.get("height", width))
        up_hint = _normalize_vec(entry.get("up", (0.0, 0.0, 1.0)))
        if abs(direction.dot(up_hint)) > 0.95:
            up_hint = FreeCAD.Vector(0.0, 1.0, 0.0)
        side_u = direction.cross(up_hint)
        side_u.normalize()
        side_v = side_u.cross(direction)
        side_v.normalize()
        # Local box along +Z from 0..length, centered on X/Y, then rotated to align +Z -> direction
        box = Part.makeBox(width, height, length, FreeCAD.Vector(-width * 0.5, -height * 0.5, 0.0))
        mat = FreeCAD.Matrix()
        mat.A11, mat.A12, mat.A13, mat.A14 = side_u.x, side_v.x, direction.x, origin.x
        mat.A21, mat.A22, mat.A23, mat.A24 = side_u.y, side_v.y, direction.y, origin.y
        mat.A31, mat.A32, mat.A33, mat.A34 = side_u.z, side_v.z, direction.z, origin.z
        return box.transformGeometry(mat)

    origin = FreeCAD.Vector(*[float(x) for x in entry["origin"]])
    direction = _normalize_vec(entry["direction"])
    length = float(entry.get("length", 12.0))
    if "radius" in entry:
        radius = float(entry["radius"])
    elif "diameter" in entry:
        radius = float(entry["diameter"]) * 0.5
    else:
        radius = 2.60
    return Part.makeCylinder(radius, length, origin, direction)


def _auto_accessibility_corridors(
    doc,
    d1_spec: list[dict] | None = None,
    s2_spec: list[dict] | None = None,
    ports_spec: list[dict] | None = None,
) -> list[dict[str, Any]]:
    """Synthesize default Gate 2 swept corridors from D1, S2, port specs, or named objects."""
    corridors: list[dict[str, Any]] = []
    all_names = [o.Name for o in doc.Objects if hasattr(o, "Shape") and not o.Shape.isNull()]
    board_names = {
        n for n in all_names
        if any(h.lower() in n.lower() for h in BOARD_HINTS)
    }

    # Helper: exclude loose print-plate staging objects stored at origin inside .FCStd
    def _is_plate_staging_obj(name: str) -> bool:
        return (
            "_Plate_" in name
            or name.endswith("_Single")
            or name.endswith("_Local")
            or "Coupon_" in name
        )

    plate_staging_names = {n for n in all_names if _is_plate_staging_obj(n)}

    # 1. D1 bayonet socket outward entry/tool corridors
    if d1_spec:
        for idx, item in enumerate(d1_spec):
            label = item.get("label", f"D1_{idx}")
            axis = str(item.get("axis", "y")).lower()
            side = int(item.get("side", 1))
            center_u = float(item["center_u"])
            wall_outer = float(item["wall_outer"])
            dx_wing = float(item.get("dx_wing", 5.0))
            z_lock = float(item["z_lock"])
            mouth_coord = wall_outer + side * (dx_wing + 0.05)
            if axis == "y":
                origin = [center_u, mouth_coord, z_lock]
                direction = [0.0, float(side), 0.0]
            else:
                origin = [mouth_coord, center_u, z_lock]
                direction = [float(side), 0.0, 0.0]
            exclude = list(board_names) + list(plate_staging_names)
            if item.get("pin_obj"):
                exclude.append(item["pin_obj"])
            # Exclude docked cam pins on the same corridor and adjacent mated cluster Node 2
            # (single-node locks are accessible before docking Node 2 onto the mating face).
            for n in all_names:
                if "CamPin" in n or "Bayonet_Pin" in n or "Node2" in n or "Dual_Docked" in n:
                    exclude.append(n)
            corridors.append({
                "name": f"auto_d1_{label}",
                "kind": "cylinder",
                "origin": origin,
                "direction": direction,
                "diameter": 5.20,
                "length": 15.0,
                "exclude_objects": sorted(set(exclude)),
                "source": "auto_d1_spec",
            })

    # 2. Hardened S2 collet vertical insertion corridors (exclude upper tiers assembled later & plate staging)
    if s2_spec:
        for idx, item in enumerate(s2_spec):
            label = item.get("label", f"S2_{idx}")
            px, py = float(item["ped_xy"][0]), float(item["ped_xy"][1])
            z_ped_top = float(item["z_ped_top"])
            exclude = list(board_names) + list(plate_staging_names)
            for n in all_names:
                if n in ("Enclosure_Mid", "Enclosure_Lid", "Enclosure_Mid_Node2", "Enclosure_Lid_Node2"):
                    exclude.append(n)
                if "Docked" in n and any(k in n for k in ("Standoff", "Locking_Plug", "Spacer", "Plug")):
                    exclude.append(n)
                if n == item.get("standoff_obj") or n == item.get("plug_obj"):
                    exclude.append(n)
            corridors.append({
                "name": f"auto_s2_{label}",
                "kind": "cylinder",
                "origin": [px, py, z_ped_top + 0.05],
                "direction": [0.0, 0.0, 1.0],
                "diameter": 5.60,
                "length": 12.0,
                "exclude_objects": sorted(set(exclude)),
                "source": "auto_s2_spec",
            })

    # 3. Port cutout exterior cable-boot access corridors
    if ports_spec:
        shell_objs = [doc.getObject(n) for n in all_names if n in ENCLOSURE_PREFIXES]
        shell_objs = [o for o in shell_objs if o is not None]
        if shell_objs:
            s_xmin = min(float(o.Shape.BoundBox.XMin) for o in shell_objs)
            s_xmax = max(float(o.Shape.BoundBox.XMax) for o in shell_objs)
            s_ymin = min(float(o.Shape.BoundBox.YMin) for o in shell_objs)
            s_ymax = max(float(o.Shape.BoundBox.YMax) for o in shell_objs)
            s_zmin = min(float(o.Shape.BoundBox.ZMin) for o in shell_objs)
            s_zmax = max(float(o.Shape.BoundBox.ZMax) for o in shell_objs)
            for port in ports_spec:
                pname = port["name"]
                targets = port.get("targets", list(ENCLOSURE_PREFIXES))
                if "box_min" in port and "box_max" in port:
                    b0 = [float(v) for v in port["box_min"]]
                    b1 = [float(v) for v in port["box_max"]]
                    # Determine which exterior shell face the port box crosses
                    ext_candidates = [
                        (b1[0] - s_xmax, [s_xmax + 0.10, b0[1], b0[2]], [s_xmax + 12.10, b1[1], b1[2]], "+X"),
                        (s_xmin - b0[0], [s_xmin - 12.10, b0[1], b0[2]], [s_xmin - 0.10, b1[1], b1[2]], "-X"),
                        (b1[1] - s_ymax, [b0[0], s_ymax + 0.10, b0[2]], [b1[0], s_ymax + 12.10, b1[2]], "+Y"),
                        (s_ymin - b0[1], [b0[0], s_ymin - 12.10, b0[2]], [b1[0], s_ymin - 0.10, b1[2]], "-Y"),
                        (b1[2] - s_zmax, [b0[0], b0[1], s_zmax + 0.10], [b1[0], b1[1], s_zmax + 12.10], "+Z"),
                    ]
                    best = max(ext_candidates, key=lambda c: c[0])
                    if best[0] > -0.5:
                        corridors.append({
                            "name": f"auto_port_{pname}_{best[3]}",
                            "kind": "prism",
                            "box_min": best[1],
                            "box_max": best[2],
                            "target_objects": [t for t in targets if t in all_names],
                            "source": "auto_ports_spec",
                        })

    return corridors


def _check_blind_pockets(
    doc,
    spec_dict: dict[str, Any],
    col_tol: float = 1e-4,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Verify zero unintended sealed internal voids, pocket exterior escape corridors, and tongue-root backing."""
    checks: list[dict[str, Any]] = []
    failures: list[str] = []

    allow_voids = set(spec_dict.get("allow_sealed_voids", []))
    # 1. Sealed internal cavity check across every solid in the document (`len(Shells) > 1`)
    for obj in doc.Objects:
        if not hasattr(obj, "Shape") or obj.Shape.isNull():
            continue
        if obj.Name in allow_voids:
            continue
        # Skip multi-part Compounds that legitimately aggregate multiple separate solids
        solids = obj.Shape.Solids
        if len(solids) == 1:
            n_shells = len(solids[0].Shells)
            if n_shells > 1:
                msg = f"{obj.Name}: contains {n_shells - 1} sealed internal void(s) (Shells={n_shells})"
                failures.append(msg)
                checks.append({
                    "kind": "sealed_void",
                    "object": obj.Name,
                    "shell_count": n_shells,
                    "passed": False,
                    "detail": msg,
                })
        elif len(solids) > 1:
            voided = [idx for idx, s in enumerate(solids) if len(s.Shells) > 1]
            if voided:
                msg = f"{obj.Name}: solid(s) {voided} contain sealed internal voids"
                failures.append(msg)
                checks.append({
                    "kind": "sealed_void",
                    "object": obj.Name,
                    "voided_solids": voided,
                    "passed": False,
                    "detail": msg,
                })

    # 2. Explicit pocket exterior-escape corridors
    for pocket in spec_dict.get("pockets", []):
        pname = pocket["name"]
        hosts = pocket.get("host_objects", [])
        host_objs = [doc.getObject(h) for h in hosts if doc.getObject(h) is not None]
        if not host_objs:
            msg = f"pocket {pname}: no valid host_objects found ({hosts})"
            failures.append(msg)
            checks.append({"kind": "pocket_escape", "name": pname, "passed": False, "detail": msg})
            continue
        center = FreeCAD.Vector(*[float(v) for v in pocket["center"]])
        direction = _normalize_vec(pocket["escape_direction"])
        radius = float(pocket.get("radius", float(pocket.get("diameter", 4.0)) * 0.5))
        if "length" in pocket:
            length = float(pocket["length"])
        elif "parting_plane_z" in pocket and abs(direction.z) > 0.9:
            length = abs(float(pocket["parting_plane_z"]) - center.z) + 10.0
        else:
            max_span = max(
                max(h.Shape.BoundBox.XLength, h.Shape.BoundBox.YLength, h.Shape.BoundBox.ZLength)
                for h in host_objs
            )
            length = max_span + 10.0
        corridor = Part.makeCylinder(radius, max(0.5, length), center, direction)
        max_col = 0.0
        hit_obj = None
        for h in host_objs:
            vol = float(h.Shape.common(corridor).Volume)
            if vol > max_col:
                max_col = vol
                hit_obj = h.Name
        passed = max_col <= col_tol
        if not passed:
            failures.append(f"pocket {pname}: escape corridor blocked by {hit_obj} ({max_col:.4f} mm^3)")
        checks.append({
            "kind": "pocket_escape",
            "name": pname,
            "collision_mm3": round(max_col, 4),
            "blocking_object": hit_obj if not passed else None,
            "passed": passed,
        })

    # 3. Tongue-root solid backing assertions (`host.Shape.isInside(pt, 0.05, True)`)
    for tr in spec_dict.get("tongue_roots", []):
        tname = tr["name"]
        hname = tr["host"]
        hobj = doc.getObject(hname)
        if not hobj or not hasattr(hobj, "Shape") or hobj.Shape.isNull():
            msg = f"tongue_root {tname}: missing host object {hname}"
            failures.append(msg)
            checks.append({"kind": "tongue_root", "name": tname, "passed": False, "detail": msg})
            continue
        missing_pts = []
        for pt in tr.get("points", []):
            vec = FreeCAD.Vector(float(pt[0]), float(pt[1]), float(pt[2]))
            if not hobj.Shape.isInside(vec, 0.05, True):
                missing_pts.append([round(vec.x, 3), round(vec.y, 3), round(vec.z, 3)])
        passed = not missing_pts
        if not passed:
            failures.append(f"tongue_root {tname} ({hname}): severed root at {missing_pts}")
        checks.append({
            "kind": "tongue_root",
            "name": tname,
            "host": hname,
            "missing_points": missing_pts,
            "passed": passed,
        })

    return checks, failures


def _run_accessibility_gate(
    doc,
    spec: dict[str, Any] | list[dict[str, Any]] | None = None,
    auto_corridors: bool = True,
    d1_spec: list[dict] | None = None,
    s2_spec: list[dict] | None = None,
    ports_spec: list[dict] | None = None,
    col_tol: float = 1e-4,
) -> tuple[list[dict[str, Any]], list[str], list[dict[str, Any]], list[str]]:
    """Execute Gate 2 ray-cast / swept-corridor + blind-pocket assertions."""
    if isinstance(spec, list):
        spec_dict: dict[str, Any] = {"corridors": spec}
    else:
        spec_dict = dict(spec or {})

    corridors: list[dict[str, Any]] = list(spec_dict.get("corridors", []))
    if auto_corridors:
        corridors.extend(_auto_accessibility_corridors(doc, d1_spec, s2_spec, ports_spec))

    all_objs = {
        o.Name: o
        for o in doc.Objects
        if hasattr(o, "Shape") and not o.Shape.isNull()
    }

    acc_checks: list[dict[str, Any]] = []
    acc_failures: list[str] = []

    global_excludes = set(spec_dict.get("ignore_objects", [])) | set(
        spec_dict.get("exclude_objects", [])
    )

    for entry in corridors:
        cname = entry.get("name", "corridor")
        corridor = _build_corridor_solid(entry)
        c_bb = corridor.BoundBox
        if "target_objects" in entry and entry["target_objects"]:
            target_names = [
                n for n in entry["target_objects"]
                if n in all_objs and n not in global_excludes
            ]
        else:
            excludes = set(entry.get("exclude_objects", [])) | global_excludes
            target_names = [n for n in all_objs if n not in excludes]

        max_col = 0.0
        min_clr = float("inf")
        nearest_obj: str | None = None
        hits: list[dict[str, Any]] = []
        for tname in target_names:
            tshp = all_objs[tname].Shape
            t_bb = tshp.BoundBox
            # Fast AABB pre-check for collision volume
            overlaps = not (
                c_bb.XMax < t_bb.XMin - 0.01
                or c_bb.XMin > t_bb.XMax + 0.01
                or c_bb.YMax < t_bb.YMin - 0.01
                or c_bb.YMin > t_bb.YMax + 0.01
                or c_bb.ZMax < t_bb.ZMin - 0.01
                or c_bb.ZMin > t_bb.ZMax + 0.01
            )
            vol = float(tshp.common(corridor).Volume) if overlaps else 0.0
            if vol > col_tol:
                hits.append({"object": tname, "collision_mm3": round(vol, 4)})
            if vol > max_col:
                max_col = vol
            # Distance measurement (skip objects far away only if we already have a closer one)
            if not overlaps and math.isfinite(min_clr):
                dx = max(0.0, max(c_bb.XMin - t_bb.XMax, t_bb.XMin - c_bb.XMax))
                dy = max(0.0, max(c_bb.YMin - t_bb.YMax, t_bb.YMin - c_bb.YMax))
                dz = max(0.0, max(c_bb.ZMin - t_bb.ZMax, t_bb.ZMin - c_bb.ZMax))
                lb = math.sqrt(dx * dx + dy * dy + dz * dz)
                if lb >= min_clr:
                    continue
            dist = float(corridor.distToShape(tshp)[0])
            if dist < min_clr:
                min_clr = dist
                nearest_obj = tname

        passed = max_col <= col_tol
        if not passed:
            acc_failures.append(
                f"{cname}: {max_col:.4f} mm^3 intersection ({[h['object'] for h in hits]})"
            )
        acc_checks.append({
            "name": cname,
            "kind": entry.get("kind", "cylinder"),
            "source": entry.get("source", "spec"),
            "passed": passed,
            "collision_mm3": round(max_col, 4),
            "min_wall_clearance_mm": round(min_clr, 4) if math.isfinite(min_clr) else None,
            "nearest_obstacle": nearest_obj,
            "hits": hits,
        })

    pocket_checks, pocket_failures = _check_blind_pockets(doc, spec_dict, col_tol=col_tol)
    return acc_checks, acc_failures, pocket_checks, pocket_failures


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Verify FreeCAD enclosure solids, boolean collisions, and port wall penetrations."
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    p_insp = subparsers.add_parser("inspect", help="Dump bounding boxes, volumes, and validity for all solids.")
    p_insp.add_argument("--fcstd", required=True, help="Path to .FCStd document.")
    p_insp.add_argument("--output", required=True, help="Output JSON report path.")
    p_insp.set_defaults(func=cmd_inspect)

    p_chk = subparsers.add_parser("check", help="Run manifold, collision, and optional port-penetration checks.")
    p_chk.add_argument("--fcstd", required=True, help="Path to .FCStd document.")
    p_chk.add_argument("--output", required=True, help="Output JSON report path.")
    p_chk.add_argument("--collision-tol", type=float, default=0.001, help="Max allowed intersection volume (mm^3).")
    p_chk.add_argument("--pairs-json", help="Optional JSON list of [objA, objB] or [objA, objB, [dx,dy,dz]] pairs.")
    p_chk.add_argument("--ports-spec", help="Optional JSON list of port ray/box clearance checks.")
    p_chk.add_argument("--base-zmin", type=float, help="Expected exact Enclosure_Base BoundBox.ZMin (mm).")
    p_chk.add_argument("--lid-zmax", type=float, help="Expected exact Enclosure_Lid BoundBox.ZMax (mm).")
    p_chk.add_argument("--min-clearance-json", help="Optional JSON list of [objA, objB, min_mm] clearance checks.")
    p_chk.add_argument("--post-integrity-json", help="Optional JSON list of pedestal/boss integrity cylinders.")
    p_chk.add_argument("--stl-dir", help="Optional directory containing exported printable .stl files.")
    p_chk.add_argument("--step-dir", help="Optional directory containing exported printable .step files (defaults to sibling step/).")
    p_chk.add_argument("--bbox-tol", type=float, default=0.05, help="Max allowed STL vs STEP bounding-box delta (mm).")
    p_chk.add_argument("--d1-spec-json", help="Optional JSON list of D1 bayonet kinematic/wing verification specs.")
    p_chk.add_argument("--s2-spec-json", help="Optional JSON list of Hardened S2 collet/PCB/stack verification specs.")
    p_chk.add_argument(
        "--split-coupler-spec-json",
        help="Optional JSON spec for secondary dovetail, horizontal split-coupler, and vertical V2/V1 stack checks.",
    )
    # Gate 3: Ray-cast / swept-corridor accessibility & blind-pocket assertions
    p_chk.add_argument(
        "--accessibility-spec",
        help="Gate 3 JSON spec defining corridors, pockets, tongue_roots, and allow_sealed_voids.",
    )
    p_chk.add_argument(
        "--auto-accessibility",
        action="store_true",
        help="Force auto-generation of default Gate 3 corridors (D1, S2, ports, sealed internal voids).",
    )
    p_chk.add_argument(
        "--no-auto-accessibility",
        action="store_true",
        help="Disable auto-generated Gate 3 corridors even when specs are passed.",
    )
    p_chk.add_argument(
        "--accessibility-tol",
        type=float,
        default=1e-4,
        help="Max allowed B-Rep intersection volume (mm^3) for Gate 3 corridors (default 0.0001).",
    )
    # Gate 1 (Slicer), Gate 2 (X1C Calibration) & Gate 4 (Visual toolpaths)
    p_chk.add_argument(
        "--slice-3mf",
        nargs="+",
        help="Gate 1/2: One or more .3mf plates to slice and verify via Bambu Studio CLI.",
    )
    p_chk.add_argument(
        "--allow-supports",
        action="store_true",
        help="Allow support extrusions during Gate 1 / Gate 4 verification.",
    )
    p_chk.add_argument("--expected-wall-loops", type=int, help="Gate 1/4 expected wall_loops override.")
    p_chk.add_argument("--expected-flow-ratio", type=float, help="Gate 1 expected filament_flow_ratio.")
    p_chk.add_argument(
        "--require-pla-eng-plate",
        action="store_true",
        help="Gate 1: Enforce PLA Engineering Plate 55 C and Aux fan 0% assertions.",
    )
    p_chk.add_argument(
        "--slice-visual-dir",
        help="Gate 4: Output directory for color-coded sliced-layer inspection PNGs (e.g. renders/slices).",
    )
    p_chk.add_argument("--slice-visual-spec", help="Gate 4: Optional JSON spec (explicit z_heights_mm, thresholds).")
    # Gate 5 & Gate 6: FEM structural & full-cycle motion simulation gates
    p_chk.add_argument("--fem-spec", help="Gate 5: Path to verify_fem.json for Gmsh + CalculiX FEA gate.")
    p_chk.add_argument("--motion-spec", help="Gate 6: Path to verify_motion.json for full kinematic sweep gate.")
    p_chk.set_defaults(func=cmd_check)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Automated FreeCAD enclosure geometry, collision, and port-penetration verifier."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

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
            stl_bbox = _bbox_dict(stl_bb)
            step_bbox = _bbox_dict(step_bb)

            deltas = [
                abs(float(step_bb.XLength) - float(stl_bb.XLength)),
                abs(float(step_bb.YLength) - float(stl_bb.YLength)),
                abs(float(step_bb.ZLength) - float(stl_bb.ZLength)),
                abs(float(step_bb.ZMin) - float(stl_bb.ZMin)),
            ]
            max_delta = round(max(deltas), 4)
            if max_delta > bbox_tol:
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
        )
        out_path = Path(args.output)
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
            "objects": records,
        }

        out_path.parent.mkdir(parents=True, exist_ok=True)
        with out_path.open("w", encoding="utf-8") as fh:
            json.dump(report, fh, indent=2)

        status = "PASSED" if passed else "FAILED"
        print(
            f"Verification {status}: {len(manifold_failures)} manifold errors, "
            f"{len(collisions)} collisions, {len(port_failures)} blocked ports, "
            f"{len(flatness_failures)} flatness errors, {len(clearance_failures)} clearance errors, "
            f"{len(post_failures)} post-integrity errors, {len(step_parity_failures)} step-parity errors, "
            f"{len(conical_failures)} conical-feature errors, "
            f"{len(d1_failures)} D1-bayonet errors, {len(s2_failures)} S2-collet errors. Details: {out_path}"
        )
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
        half_span = (expected_floor / 2.0) + 4.0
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
    for recess in (-3.00, -1.50, -0.50, head_recess):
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
    p_chk.set_defaults(func=cmd_check)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())

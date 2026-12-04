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
    # 2b. Docked flush dovetail locking pins against docked single dovetail keys
    docked_pins = [n for n in docked_single if "Dovetail_Locking_Pin" in n]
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
        elif name in ("Enclosure_Base", "Enclosure_Base_Node2", "Coupon_Dovetail_Socket_Set"):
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

        passed = (
            not manifold_failures
            and not collisions
            and not port_failures
            and not flatness_failures
            and not clearance_failures
            and not post_failures
            and not step_parity_failures
            and not conical_failures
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
            f"{len(conical_failures)} conical-feature errors. Details: {out_path}"
        )
        return 0 if passed else 1
    finally:
        FreeCAD.closeDocument(doc.Name)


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
    p_chk.set_defaults(func=cmd_check)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())

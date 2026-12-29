#!/usr/bin/env python3
"""Gate 5: Automated headless FreeCAD 1.1 FEM structural analysis gate (Gmsh + CalculiX).

Driven by a declarative `verify_fem.json` spec, meshes real `.step` (or `.FCStd` object)
solids with Gmsh 2nd-order `C3D10` tetrahedra (automatic `C3D4` fallback if curved
Jacobian flips), solves linear static equilibrium in CalculiX (`ccx`), validates
reaction-force equilibrium, and checks anisotropic FDM Safety Factors across PLA, PETG,
ABS, and ASA at `>= 2x` operating load:
  - von Mises stress (tooth root bending / yielding vs `sigma_xy`)
  - Directional normal tensile stress along `print_z_axis` (inter-layer delamination vs `sigma_z`)
  - Max shear stress (shaft bending + torsional shear vs `tau_xy`)
  - Max elastic deflection (gear unmeshing / journal binding risk)

Outputs quantitative metrics to JSON (or merges into `verification_report.json`),
writes `results/fem_summary.md`, and renders stress/displacement heatmaps into `renders/fem/`.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

import numpy as np

# Conservative FDM isotropic + derated print-Z inter-layer limits (mm-N-MPa-tonne units)
FDM_MATERIALS: dict[str, dict[str, float]] = {
    "PLA": {
        "E_mpa": 3200.0,
        "nu": 0.36,
        "rho": 1.24e-9,
        "sigma_xy_mpa": 48.0,
        "sigma_z_mpa": 22.0,
        "tau_xy_mpa": 28.0,
    },
    "PETG": {
        "E_mpa": 2100.0,
        "nu": 0.38,
        "rho": 1.27e-9,
        "sigma_xy_mpa": 38.0,
        "sigma_z_mpa": 20.0,
        "tau_xy_mpa": 22.0,
    },
    "ABS": {
        "E_mpa": 2100.0,
        "nu": 0.37,
        "rho": 1.04e-9,
        "sigma_xy_mpa": 36.0,
        "sigma_z_mpa": 18.0,
        "tau_xy_mpa": 21.0,
    },
    "ASA": {
        "E_mpa": 2150.0,
        "nu": 0.37,
        "rho": 1.07e-9,
        "sigma_xy_mpa": 38.0,
        "sigma_z_mpa": 19.0,
        "tau_xy_mpa": 22.0,
    },
}

_AXIS_MAP = {
    "+X": (1.0, 0.0, 0.0),
    "-X": (-1.0, 0.0, 0.0),
    "+Y": (0.0, 1.0, 0.0),
    "-Y": (0.0, -1.0, 0.0),
    "+Z": (0.0, 0.0, 1.0),
    "-Z": (0.0, 0.0, -1.0),
    "X": (1.0, 0.0, 0.0),
    "Y": (0.0, 1.0, 0.0),
    "Z": (0.0, 0.0, 1.0),
}


def _portable_path(raw_path: str | Path, base_dir: Path | None = None) -> str:
    candidate = Path(raw_path)
    if not candidate.is_absolute():
        return candidate.as_posix()
    if base_dir is not None:
        try:
            return candidate.resolve().relative_to(base_dir.resolve()).as_posix()
        except ValueError:
            pass
    try:
        return candidate.resolve().relative_to(Path.cwd().resolve()).as_posix()
    except ValueError:
        return candidate.name


def _find_bin(name: str, env_override_key: str) -> Path:
    override = os.environ.get(env_override_key, "").strip()
    if override:
        cand = Path(override)
        if cand.is_file():
            return cand.resolve()
        raise FileNotFoundError(f"{env_override_key} points to missing file: {override}")
    exe_name = f"{name}.exe" if os.name == "nt" else name
    fc_dir = Path(sys.executable).resolve().parent
    for cand in (fc_dir / exe_name, fc_dir / name):
        if cand.is_file():
            return cand.resolve()
    found = shutil.which(name) or shutil.which(exe_name)
    if found:
        return Path(found).resolve()
    raise FileNotFoundError(
        f"Unable to locate {exe_name} inside {fc_dir} or PATH (set {env_override_key})."
    )


def _axis_vector(spec: str | list[float] | tuple[float, ...]) -> np.ndarray:
    if isinstance(spec, str):
        key = spec.strip().upper()
        if key not in _AXIS_MAP:
            raise ValueError(f"Unknown axis label {spec!r}; use one of {sorted(_AXIS_MAP)}")
        v = np.asarray(_AXIS_MAP[key], dtype=np.float64)
    else:
        v = np.asarray([float(spec[0]), float(spec[1]), float(spec[2])], dtype=np.float64)
    norm = float(np.linalg.norm(v))
    if norm < 1e-9:
        raise ValueError(f"Zero-length axis vector: {spec!r}")
    return v / norm


def _mesh_step_to_tets(
    gmsh_exe: Path,
    step_path: Path,
    inp_raw: Path,
    mesh_size_mm: float,
    order: int = 2,
) -> tuple[dict[int, tuple[float, float, float]], list[tuple[int, ...]]]:
    """Mesh a STEP solid via Gmsh CLI into C3D10 (order=2) or C3D4 (order=1) tetrahedra."""
    geo_path = inp_raw.with_suffix(".geo")
    last_err = ""
    for alg2d, clmin_frac in ((6, 0.50), (1, 0.35), (5, 0.25)):
        lines = [
            f'Merge "{step_path.as_posix()}";',
            f"Mesh.Algorithm = {alg2d};",
            "Mesh.Algorithm3D = 1;",
            f"Mesh.CharacteristicLengthMin = {max(0.20, mesh_size_mm * clmin_frac):.3f};",
            f"Mesh.CharacteristicLengthMax = {mesh_size_mm:.3f};",
            f"Mesh.ElementOrder = {order};",
        ]
        if order == 2:
            lines.append("Mesh.SecondOrderIncomplete = 1;")
        lines.extend([
            "Mesh.Optimize = 1;",
            "Mesh.OptimizeNetgen = 0;",
            "Mesh.SaveAll = 1;",
            "Mesh 3;",
            f'Save "{inp_raw.as_posix()}";',
            "Exit;",
        ])
        geo_path.write_text("\n".join(lines), encoding="utf-8")
        proc = subprocess.run([str(gmsh_exe), "-", str(geo_path)], capture_output=True, text=True, check=False)
        if proc.returncode == 0 and inp_raw.exists() and "No elements in volume" not in (proc.stdout + proc.stderr):
            break
        last_err = f"alg2d={alg2d} rc={proc.returncode}: {proc.stderr[-300:]}"
    else:
        raise RuntimeError(f"Gmsh failed on {step_path.name}: {last_err}")

    target_type = "TYPE=C3D10" if order == 2 else "TYPE=C3D4"
    target_len = 11 if order == 2 else 5
    nodes: dict[int, tuple[float, float, float]] = {}
    elems: list[tuple[int, ...]] = []
    mode = None
    cur_match = False
    pending: list[int] = []

    def _flush() -> None:
        nonlocal pending
        if cur_match and len(pending) == target_len:
            elems.append(tuple(pending))
        pending = []

    for raw_ln in inp_raw.read_text(encoding="utf-8", errors="ignore").splitlines():
        ln = raw_ln.strip()
        if not ln or ln.startswith("**"):
            continue
        if ln.startswith("*"):
            _flush()
            up = ln.upper()
            if up.startswith("*NODE") and not up.startswith("*NODE "):
                mode = "node"
            elif up.startswith("*ELEMENT"):
                mode = "elem"
                cur_match = target_type in up
            else:
                mode = None
            continue
        if mode == "node":
            parts = [p.strip() for p in ln.split(",") if p.strip()]
            if len(parts) >= 4:
                nodes[int(parts[0])] = (float(parts[1]), float(parts[2]), float(parts[3]))
        elif mode == "elem" and cur_match:
            vals = [int(p.strip()) for p in ln.split(",") if p.strip()]
            if len(vals) == target_len:
                _flush()
                elems.append(tuple(vals))
            else:
                if len(pending) + len(vals) <= target_len:
                    pending.extend(vals)
                    if len(pending) == target_len:
                        _flush()
                else:
                    _flush()
                    pending = vals
    _flush()

    if not elems:
        raise RuntimeError(f"Zero {target_type} elements extracted from {step_path.name}")
    used = {nid for el in elems for nid in el[1:]}
    return {nid: nodes[nid] for nid in used}, elems


def _resolve_coord(val: Any, cmin: float, cmax: float, default: float) -> float:
    if val is None:
        return default
    if isinstance(val, str):
        s = val.strip().lower()
        if s == "min":
            return cmin
        if s == "max":
            return cmax
        return float(s)
    return float(val)


def _select_nodes(nodes: dict[int, tuple[float, float, float]], sel: dict[str, Any]) -> list[int]:
    xs = [c[0] for c in nodes.values()]
    ys = [c[1] for c in nodes.values()]
    zs = [c[2] for c in nodes.values()]
    bmin = (min(xs), min(ys), min(zs))
    bmax = (max(xs), max(ys), max(zs))

    kind = str(sel.get("kind", "box")).lower()
    if kind == "union":
        out: set[int] = set()
        for sub in sel.get("regions", []):
            out.update(_select_nodes(nodes, sub))
        return sorted(out)
    if kind == "intersect":
        sets = [set(_select_nodes(nodes, sub)) for sub in sel.get("regions", [])]
        return sorted(set.intersection(*sets)) if sets else []

    if kind == "box":
        raw_min = sel.get("min", [None, None, None])
        raw_max = sel.get("max", [None, None, None])
        tol = float(sel.get("tol", 0.05))
        x0 = _resolve_coord(raw_min[0], bmin[0], bmax[0], bmin[0]) - tol
        y0 = _resolve_coord(raw_min[1], bmin[1], bmax[1], bmin[1]) - tol
        z0 = _resolve_coord(raw_min[2], bmin[2], bmax[2], bmin[2]) - tol
        x1 = _resolve_coord(raw_max[0], bmin[0], bmax[0], bmax[0]) + tol
        y1 = _resolve_coord(raw_max[1], bmin[1], bmax[1], bmax[1]) + tol
        z1 = _resolve_coord(raw_max[2], bmin[2], bmax[2], bmax[2]) + tol
        return sorted(
            nid for nid, (x, y, z) in nodes.items()
            if x0 <= x <= x1 and y0 <= y <= y1 and z0 <= z <= z1
        )

    if kind == "plane":
        axis_s = str(sel.get("axis", "z")).lower()
        idx = {"x": 0, "y": 1, "z": 2}[axis_s]
        val = _resolve_coord(sel.get("value", "min"), bmin[idx], bmax[idx], bmin[idx])
        tol = float(sel.get("tol", 0.25))
        return sorted(nid for nid, c in nodes.items() if abs(c[idx] - val) <= tol)

    if kind in ("cylinder_inside", "cylinder_shell"):
        axis_v = _axis_vector(sel.get("axis", "+Z"))
        center = np.asarray([float(v) for v in sel["center"]], dtype=np.float64)
        axial_min = sel.get("axial_min")
        axial_max = sel.get("axial_max")
        a_min = float(axial_min) if axial_min is not None else -1e9
        a_max = float(axial_max) if axial_max is not None else 1e9
        angle_range = sel.get("theta_range_deg")  # optional [deg0, deg1] around axis
        radius = float(sel["radius"])
        tol = float(sel.get("tol", 0.35))
        out_nids: list[int] = []
        # Orthogonal basis for optional angular wedge filtering
        u_ref = np.array([1.0, 0.0, 0.0]) if abs(axis_v[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
        bu = np.cross(axis_v, u_ref)
        bu /= np.linalg.norm(bu)
        bv = np.cross(axis_v, bu)
        for nid, coord in nodes.items():
            rel = np.asarray(coord, dtype=np.float64) - center
            axial = float(np.dot(rel, axis_v))
            if not (a_min <= axial <= a_max):
                continue
            rad_vec = rel - axial * axis_v
            r = float(np.linalg.norm(rad_vec))
            if kind == "cylinder_inside" and r > radius + tol:
                continue
            if kind == "cylinder_shell" and abs(r - radius) > tol:
                continue
            if angle_range is not None:
                th = math.degrees(math.atan2(float(np.dot(rad_vec, bv)), float(np.dot(rad_vec, bu))))
                d0, d1 = float(angle_range[0]), float(angle_range[1])
                if not (d0 <= th <= d1):
                    continue
            out_nids.append(nid)
        return sorted(out_nids)

    raise ValueError(f"Unsupported node-selection kind: {kind!r}")


def _write_ccx_inp(
    inp_path: Path,
    nodes: dict[int, tuple[float, float, float]],
    elems: list[tuple[int, ...]],
    fix_nids: list[int],
    loads: list[tuple[int, int, float]],
    mat: dict[str, float],
    elem_type: str = "C3D10",
) -> None:
    lines = ["*HEADING", f"Gate5 CalculiX {elem_type} FEA: {inp_path.stem}", "*NODE"]
    for nid in sorted(nodes):
        x, y, z = nodes[nid]
        lines.append(f"{nid}, {x:.6f}, {y:.6f}, {z:.6f}")
    lines.append(f"*ELEMENT, TYPE={elem_type}, ELSET=EALL")
    for el in elems:
        lines.append(", ".join(str(v) for v in el))
    lines.append("*NSET, NSET=FIX")
    fix_sorted = sorted(set(fix_nids))
    for i in range(0, len(fix_sorted), 12):
        lines.append(", ".join(str(v) for v in fix_sorted[i : i + 12]))
    lines.extend([
        "*MATERIAL, NAME=FDM_MAT",
        "*ELASTIC",
        f"{mat['E_mpa']:.1f}, {mat['nu']:.3f}",
        "*DENSITY",
        f"{mat['rho']:.3e}",
        "*SOLID SECTION, ELSET=EALL, MATERIAL=FDM_MAT",
        "*BOUNDARY",
        "FIX, 1, 3, 0.0",
        "*STEP",
        "*STATIC",
        "*CLOAD",
    ])
    for nid, dof, val in loads:
        if abs(val) > 1e-9:
            lines.append(f"{nid}, {dof}, {val:.6f}")
    lines.extend([
        "*NODE PRINT, NSET=FIX, TOTALS=ONLY",
        "RF",
        "*NODE FILE",
        "U",
        "*EL FILE",
        "S",
        "*END STEP",
        "",
    ])
    inp_path.write_text("\n".join(lines), encoding="utf-8")


def _parse_frd(
    frd_path: Path,
) -> tuple[dict[int, tuple[float, float, float]], dict[int, tuple[float, float, float, float, float, float]]]:
    disp: dict[int, tuple[float, float, float]] = {}
    stress: dict[int, tuple[float, float, float, float, float, float]] = {}
    block = None
    for ln in frd_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        if ln.startswith(" -4  DISP"):
            block = "disp"
            continue
        if ln.startswith(" -4  STRESS"):
            block = "stress"
            continue
        if ln.startswith(" -3"):
            block = None
            continue
        if ln.startswith(" -1") and block is not None:
            try:
                nid = int(ln[3:13])
                if block == "disp":
                    disp[nid] = (float(ln[13:25]), float(ln[25:37]), float(ln[37:49]))
                else:
                    stress[nid] = (
                        float(ln[13:25]), float(ln[25:37]), float(ln[37:49]),
                        float(ln[49:61]), float(ln[61:73]), float(ln[73:85]),
                    )
            except ValueError:
                pass
    return disp, stress


def _parse_rf_totals(dat_path: Path) -> tuple[float, float, float]:
    txt = dat_path.read_text(encoding="utf-8", errors="ignore")
    m = re.search(
        r"total force \(fx,fy,fz\) for set FIX.*?\n\s*"
        r"([+-]?\d\.\d+E[+-]\d+)\s+([+-]?\d\.\d+E[+-]\d+)\s+([+-]?\d\.\d+E[+-]\d+)",
        txt,
        flags=re.IGNORECASE,
    )
    if not m:
        return (0.0, 0.0, 0.0)
    return (float(m.group(1)), float(m.group(2)), float(m.group(3)))


def _build_loads(
    nodes: dict[int, tuple[float, float, float]],
    load_specs: list[dict[str, Any]],
    load_factor: float,
) -> tuple[list[tuple[int, int, float]], np.ndarray]:
    entries: list[tuple[int, int, float]] = []
    net_force = np.zeros(3, dtype=np.float64)

    for ls in load_specs:
        nids = _select_nodes(nodes, ls["region"])
        if not nids:
            raise RuntimeError(f"Load region matched 0 nodes: {ls.get('name', ls['region'])}")
        kind = str(ls.get("kind", "force")).lower()
        if kind == "force":
            f_vec = np.asarray([float(x) for x in ls["force_n"]], dtype=np.float64) * load_factor
            net_force += f_vec
            per_node = f_vec / float(len(nids))
            for nid in nids:
                for dof in range(3):
                    if abs(per_node[dof]) > 1e-9:
                        entries.append((nid, dof + 1, float(per_node[dof])))
        elif kind == "torque":
            axis_v = _axis_vector(ls.get("axis", "+Z"))
            center = np.asarray([float(x) for x in ls["center"]], dtype=np.float64)
            torque_nmm = float(ls["torque_nmm"]) * load_factor
            rels = []
            r2_sum = 0.0
            for nid in nids:
                rel = np.asarray(nodes[nid], dtype=np.float64) - center
                tang = np.cross(axis_v, rel)
                r2 = float(np.dot(tang, tang))
                rels.append((nid, tang))
                r2_sum += r2
            if r2_sum < 1e-6:
                raise RuntimeError(f"Torque region has zero lever arm: {ls.get('name', 'torque')}")
            k_t = torque_nmm / r2_sum
            for nid, tang in rels:
                f_n = k_t * tang
                net_force += f_n
                for dof in range(3):
                    if abs(f_n[dof]) > 1e-9:
                        entries.append((nid, dof + 1, float(f_n[dof])))
        else:
            raise ValueError(f"Unsupported load kind: {kind!r}")

    return entries, net_force


def _stress_metrics(
    stress: dict[int, tuple[float, float, float, float, float, float]],
    fix_set: set[int],
    print_z: np.ndarray,
) -> dict[str, Any]:
    vms_free, sz_free, tau_free = [], [], []
    vms_all, sz_all, tau_all = [], [], []
    nid_vm: dict[int, float] = {}
    nid_sz: dict[int, float] = {}

    for nid, (sx, sy, sz, sxy, syz, szx) in stress.items():
        vm = math.sqrt(
            0.5 * ((sx - sy) ** 2 + (sy - sz) ** 2 + (sz - sx) ** 2 + 6.0 * (sxy ** 2 + syz ** 2 + szx ** 2))
        )
        tensor = np.array(
            [[sx, sxy, szx], [sxy, sy, syz], [szx, syz, sz]],
            dtype=np.float64,
        )
        # Positive normal tensile stress along printer +Z axis (inter-layer delamination risk)
        sig_n = float(print_z @ tensor @ print_z)
        sig_z_tensile = max(0.0, sig_n)
        eigvals = np.linalg.eigvalsh(tensor)
        tau_max = 0.5 * float(eigvals[-1] - eigvals[0])

        nid_vm[nid] = vm
        nid_sz[nid] = sig_z_tensile
        vms_all.append(vm)
        sz_all.append(sig_z_tensile)
        tau_all.append(tau_max)
        if nid not in fix_set:
            vms_free.append(vm)
            sz_free.append(sig_z_tensile)
            tau_free.append(tau_max)

    def _p(vals: list[float], pct: float) -> float:
        if not vals:
            return 0.0
        return float(np.percentile(np.asarray(vals, dtype=np.float64), pct))

    vf = vms_free if vms_free else vms_all
    zf = sz_free if sz_free else sz_all
    tf = tau_free if tau_free else tau_all
    return {
        "vm_p995": _p(vf, 99.5),
        "vm_max_raw": float(max(vms_all)) if vms_all else 0.0,
        "print_z_tensile_p995": _p(zf, 99.5),
        "print_z_tensile_max_raw": float(max(sz_all)) if sz_all else 0.0,
        "tau_max_p995": _p(tf, 99.5),
        "tau_max_raw": float(max(tau_all)) if tau_all else 0.0,
        "nid_vm": nid_vm,
        "nid_sz": nid_sz,
    }


def _render_study_heatmap(
    name: str,
    nodes: dict[int, tuple[float, float, float]],
    disp: dict[int, tuple[float, float, float]],
    metrics: dict[str, Any],
    load_factor: float,
    print_z_label: str,
    out_png: Path,
) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    nids = [nid for nid in sorted(nodes) if nid in metrics["nid_vm"] and nid in disp]
    if not nids:
        return
    pts = np.asarray([nodes[n] for n in nids], dtype=np.float64)
    vms = np.asarray([metrics["nid_vm"][n] for n in nids], dtype=np.float64)
    szs = np.asarray([metrics["nid_sz"][n] for n in nids], dtype=np.float64)
    umag = np.asarray([math.sqrt(sum(c * c for c in disp[n])) for n in nids], dtype=np.float64)

    if len(pts) > 6500:
        order = np.argsort(vms)
        hi = order[-2500:]
        lo = order[:-2500][:: max(1, (len(order) - 2500) // 4000)]
        sel = np.concatenate([lo, hi])
        pts, vms, szs, umag = pts[sel], vms[sel], szs[sel], umag[sel]

    fig = plt.figure(figsize=(16, 5.4), dpi=140, facecolor="#0f141a")
    fig.suptitle(
        f"Gate 5 FEM — {name} ({load_factor:.1f}× Load, print +Z = {print_z_label})",
        color="#e6edf3",
        fontsize=12,
        fontweight="bold",
    )

    span = float((pts.max(axis=0) - pts.min(axis=0)).max())
    mid = 0.5 * (pts.max(axis=0) + pts.min(axis=0))
    panels = [
        (vms, "von Mises Stress (MPa)", "turbo", max(metrics["vm_p995"] * 1.15, 1.0)),
        (szs, f"Print-Z Tensile Stress (MPa)\n(axis {print_z_label})", "inferno", max(metrics["print_z_tensile_p995"] * 1.15, 1.0)),
        (umag, "Elastic Displacement (mm)", "viridis", max(float(umag.max()) * 1.05, 0.005)),
    ]
    for idx, (vals, title, cmap, vmax) in enumerate(panels, start=1):
        ax = fig.add_subplot(1, 3, idx, projection="3d", facecolor="#0f141a")
        sc = ax.scatter(pts[:, 0], pts[:, 1], pts[:, 2], c=vals, cmap=cmap, vmin=0.0, vmax=vmax, s=2.6, alpha=0.88, linewidths=0)
        cb = fig.colorbar(sc, ax=ax, shrink=0.68, pad=0.08)
        cb.ax.tick_params(colors="#c9d1d9", labelsize=7)
        ax.set_title(title, color="#e6edf3", fontsize=9.5, fontweight="bold", pad=6)
        ax.set_xlim(mid[0] - span * 0.52, mid[0] + span * 0.52)
        ax.set_ylim(mid[1] - span * 0.52, mid[1] + span * 0.52)
        ax.set_zlim(mid[2] - span * 0.52, mid[2] + span * 0.52)
        ax.tick_params(colors="#8b949e", labelsize=6.5)
        for pane in (ax.xaxis.pane, ax.yaxis.pane, ax.zaxis.pane):
            pane.fill = False
            pane.set_edgecolor("#30363d")
        ax.grid(True, alpha=0.25)

    out_png.parent.mkdir(parents=True, exist_ok=True)
    fig.tight_layout(rect=[0, 0, 1, 0.92])
    fig.savefig(str(out_png), facecolor="#0f141a", dpi=140)
    plt.close(fig)


def _export_fcstd_obj_to_step(fcstd_path: Path, obj_name: str, out_step: Path) -> None:
    import FreeCAD

    doc = FreeCAD.openDocument(str(fcstd_path))
    try:
        obj = doc.getObject(obj_name)
        if obj is None or not hasattr(obj, "Shape") or obj.Shape.isNull():
            raise RuntimeError(f"Object {obj_name!r} not found or empty in {fcstd_path.name}")
        out_step.parent.mkdir(parents=True, exist_ok=True)
        obj.Shape.exportStep(str(out_step))
    finally:
        FreeCAD.closeDocument(doc.Name)


def _write_summary_md(summary_md: Path, gate_report: dict[str, Any]) -> None:
    lines = [
        "# Gate 5 — Automated FEM Structural Analysis Summary",
        "",
        f"- **Overall Status:** {'PASSED' if gate_report['passed'] else 'FAILED'}",
        f"- **Studies Run:** {len(gate_report['studies'])}",
        f"- **Solver:** Gmsh (2nd-order `C3D10` tets, `C3D4` fallback) + CalculiX (`ccx`)",
        "",
        "| Study | Elem | Eq Err % | Load × | Material | VM p99.5 (MPa) | Print-Z p99.5 (MPa) | Shear p99.5 (MPa) | Defl (mm) | SF XY | SF Z | SF Shear | Status |",
        "| :--- | :--- | ---: | ---: | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :--- |",
    ]
    for st in gate_report["studies"]:
        for mname, mr in st["materials"].items():
            lines.append(
                f"| `{st['name']}` | `{st['elem_type']}` | {st['equilibrium_err_pct']:.2f}% | "
                f"{st['load_factor']:.1f}× | {mname} | {st['vm_p995_mpa']:.2f} | "
                f"{st['print_z_tensile_p995_mpa']:.2f} | {st['tau_max_p995_mpa']:.2f} | "
                f"{mr['u_max_factored_mm']:.4f} | {mr['sf_xy_at_factored']:.2f}× | "
                f"{mr['sf_z_at_factored']:.2f}× | {mr['sf_shear_at_factored']:.2f}× | "
                f"{'PASS' if mr['passed'] else 'FAIL'} |"
            )
    if gate_report["failures"]:
        lines.extend(["", "## Failures", ""])
        for f in gate_report["failures"]:
            lines.append(f"- {f}")
    lines.append("")
    summary_md.parent.mkdir(parents=True, exist_ok=True)
    summary_md.write_text("\n".join(lines), encoding="utf-8")


def run_fem_gate(
    spec_path: Path | str,
    fcstd_override: Path | str | None = None,
    renders_dir: Path | str | None = None,
    summary_md: Path | str | None = None,
    work_dir: Path | str | None = None,
    report_base_dir: Path | None = None,
) -> dict[str, Any]:
    """Run all CalculiX/Gmsh structural studies defined in `verify_fem.json`."""
    spec_p = Path(spec_path).resolve()
    spec_dir = spec_p.parent
    spec = json.loads(spec_p.read_text(encoding="utf-8"))

    gmsh_exe = _find_bin("gmsh", "GMSH_BIN")
    ccx_exe = _find_bin("ccx", "CCX_BIN")

    fcstd_path: Path | None = None
    if fcstd_override:
        fcstd_path = Path(fcstd_override).resolve()
    elif spec.get("fcstd"):
        fcstd_path = (spec_dir / spec["fcstd"]).resolve()

    out_renders = Path(renders_dir).resolve() if renders_dir else (spec_dir / spec.get("renders_dir", "renders/fem")).resolve()
    out_md = Path(summary_md).resolve() if summary_md else (spec_dir / spec.get("summary_md", "results/fem_summary.md")).resolve()
    base_dir = report_base_dir if report_base_dir is not None else spec_dir

    study_reports: list[dict[str, Any]] = []
    all_failures: list[str] = []
    rendered_pngs: list[str] = []

    ctx_temp = tempfile.TemporaryDirectory(prefix="fem_verify_") if work_dir is None else None
    sim_dir = Path(ctx_temp.name) if ctx_temp is not None else Path(work_dir).resolve()
    sim_dir.mkdir(parents=True, exist_ok=True)

    try:
        for st_cfg in spec.get("studies", []):
            name = st_cfg["name"]
            mesh_size = float(st_cfg.get("mesh_size_mm", 2.0))
            load_factor = float(st_cfg.get("load_factor", 2.0))
            if load_factor < 2.0 - 1e-9:
                raise ValueError(
                    f"Study {name!r}: load_factor={load_factor} violates mandatory >= 2.0x rule"
                )
            min_sf_factored = float(st_cfg.get("min_sf_at_factored", 1.0))
            max_defl = st_cfg.get("max_deflection_mm")
            max_defl_f = float(max_defl) if max_defl is not None else None
            eq_tol_pct = float(st_cfg.get("equilibrium_tol_pct", 2.0))
            print_z_label = str(st_cfg.get("print_z_axis", "+Z"))
            print_z_vec = _axis_vector(print_z_label)
            mat_names = [m.upper() for m in st_cfg.get("materials", ["PLA", "ASA"])]
            ref_mat_name = mat_names[0]
            ref_mat = FDM_MATERIALS[ref_mat_name]

            if st_cfg.get("step_file"):
                step_path = (spec_dir / st_cfg["step_file"]).resolve()
            elif st_cfg.get("fcstd_object"):
                if fcstd_path is None or not fcstd_path.is_file():
                    raise FileNotFoundError(f"Study {name!r} requires --fcstd for fcstd_object")
                step_path = sim_dir / f"{name}.step"
                _export_fcstd_obj_to_step(fcstd_path, st_cfg["fcstd_object"], step_path)
            else:
                raise ValueError(f"Study {name!r} needs either 'step_file' or 'fcstd_object'")

            raw_inp = sim_dir / f"raw_{name}.inp"
            job_stem = sim_dir / f"fea_{name}"
            inp_path = job_stem.with_suffix(".inp")
            frd_path = job_stem.with_suffix(".frd")
            dat_path = job_stem.with_suffix(".dat")

            env = dict(os.environ, OMP_NUM_THREADS=str(st_cfg.get("threads", 4)))
            used_etype = "C3D10"
            nodes: dict[int, tuple[float, float, float]] = {}
            elems: list[tuple[int, ...]] = []
            fix_nids: list[int] = []
            net_force = np.zeros(3, dtype=np.float64)

            for order in (2, 1):
                used_etype = "C3D10" if order == 2 else "C3D4"
                nodes, elems = _mesh_step_to_tets(gmsh_exe, step_path, raw_inp, mesh_size, order=order)
                fix_nids = _select_nodes(nodes, st_cfg["fixed_region"])
                if len(fix_nids) < 3:
                    raise RuntimeError(f"Study {name!r}: fixed_region matched only {len(fix_nids)} nodes")
                loads, net_force = _build_loads(nodes, st_cfg["loads"], load_factor)
                for old_p in (frd_path, dat_path):
                    if old_p.exists():
                        old_p.unlink()
                _write_ccx_inp(inp_path, nodes, elems, fix_nids, loads, ref_mat, elem_type=used_etype)
                proc = subprocess.run(
                    [str(ccx_exe), job_stem.name],
                    capture_output=True,
                    text=True,
                    cwd=str(sim_dir),
                    env=env,
                    check=False,
                )
                if proc.returncode == 0 and frd_path.exists():
                    break
                if order == 2 and "nonpositive jacobian" in (proc.stdout + proc.stderr).lower():
                    continue
                raise RuntimeError(
                    f"CalculiX failed on {name!r} (rc={proc.returncode}): "
                    f"{(proc.stderr + proc.stdout)[-600:]}"
                )

            disp, stress = _parse_frd(frd_path)
            if not disp or not stress:
                raise RuntimeError(f"Study {name!r}: empty CalculiX .frd output")
            rfx, rfy, rfz = _parse_rf_totals(dat_path)
            app_mag = float(np.linalg.norm(net_force))
            rf_mag = math.sqrt(rfx * rfx + rfy * rfy + rfz * rfz)
            eq_err_pct = 0.0 if app_mag < 1.0 else abs(rf_mag - app_mag) / app_mag * 100.0

            metrics = _stress_metrics(stress, set(fix_nids), print_z_vec)
            u_max_ref = max(math.sqrt(u[0] ** 2 + u[1] ** 2 + u[2] ** 2) for u in disp.values())

            st_failures: list[str] = []
            if eq_err_pct > eq_tol_pct:
                st_failures.append(
                    f"Equilibrium error {eq_err_pct:.2f}% > {eq_tol_pct:.2f}% (app={app_mag:.1f} N, rf={rf_mag:.1f} N)"
                )

            mat_results: dict[str, dict[str, Any]] = {}
            for mname in mat_names:
                mat = FDM_MATERIALS[mname]
                scale_e = ref_mat["E_mpa"] / mat["E_mpa"]
                u_factored = u_max_ref * scale_e
                sf_xy_factored = mat["sigma_xy_mpa"] / max(metrics["vm_p995"], 1e-6)
                sf_z_factored = mat["sigma_z_mpa"] / max(metrics["print_z_tensile_p995"], 1e-6)
                sf_shear_factored = mat["tau_xy_mpa"] / max(metrics["tau_max_p995"], 1e-6)

                m_fails: list[str] = []
                if sf_xy_factored < min_sf_factored:
                    m_fails.append(f"{mname}: SF_xy={sf_xy_factored:.2f} < {min_sf_factored:.2f} at {load_factor:.1f}× load")
                if sf_z_factored < min_sf_factored:
                    m_fails.append(f"{mname}: SF_print_Z={sf_z_factored:.2f} < {min_sf_factored:.2f} at {load_factor:.1f}× load")
                if sf_shear_factored < min_sf_factored:
                    m_fails.append(f"{mname}: SF_shear={sf_shear_factored:.2f} < {min_sf_factored:.2f} at {load_factor:.1f}× load")
                if max_defl_f is not None and u_factored > max_defl_f:
                    m_fails.append(f"{mname}: deflection={u_factored:.4f} mm > max {max_defl_f:.4f} mm")

                st_failures.extend(m_fails)
                mat_results[mname] = {
                    "passed": not m_fails,
                    "u_max_operating_mm": round(u_factored / load_factor, 4),
                    "u_max_factored_mm": round(u_factored, 4),
                    "sf_xy_at_factored": round(sf_xy_factored, 2),
                    "sf_xy_operating": round(sf_xy_factored * load_factor, 2),
                    "sf_z_at_factored": round(sf_z_factored, 2),
                    "sf_z_operating": round(sf_z_factored * load_factor, 2),
                    "sf_shear_at_factored": round(sf_shear_factored, 2),
                    "sf_shear_operating": round(sf_shear_factored * load_factor, 2),
                    "failures": m_fails,
                }

            png_path = out_renders / f"fem_{name}.png"
            _render_study_heatmap(name, nodes, disp, metrics, load_factor, print_z_label, png_path)
            rel_png = _portable_path(png_path, base_dir)
            rendered_pngs.append(rel_png)

            all_failures.extend(f"{name}: {f}" for f in st_failures)
            study_reports.append({
                "name": name,
                "description": st_cfg.get("description", ""),
                "elem_type": used_etype,
                "nodes": len(nodes),
                "elements": len(elems),
                "load_factor": load_factor,
                "print_z_axis": print_z_label,
                "applied_force_n": [round(float(x), 2) for x in net_force],
                "reaction_force_n": [round(rfx, 2), round(rfy, 2), round(rfz, 2)],
                "equilibrium_err_pct": round(eq_err_pct, 3),
                "vm_p995_mpa": round(metrics["vm_p995"], 2),
                "vm_max_raw_mpa": round(metrics["vm_max_raw"], 2),
                "print_z_tensile_p995_mpa": round(metrics["print_z_tensile_p995"], 2),
                "print_z_tensile_max_raw_mpa": round(metrics["print_z_tensile_max_raw"], 2),
                "tau_max_p995_mpa": round(metrics["tau_max_p995"], 2),
                "max_deflection_limit_mm": max_defl_f,
                "materials": mat_results,
                "heatmap_png": rel_png,
                "passed": not st_failures,
                "failures": st_failures,
            })
    finally:
        if ctx_temp is not None:
            ctx_temp.cleanup()

    gate_report = {
        "gate": "gate5_fem_structural",
        "spec": _portable_path(spec_p, base_dir),
        "summary_md": _portable_path(out_md, base_dir),
        "renders_dir": _portable_path(out_renders, base_dir),
        "rendered_pngs": rendered_pngs,
        "passed": not all_failures and bool(study_reports),
        "failures": all_failures,
        "studies": study_reports,
    }
    _write_summary_md(out_md, gate_report)
    return gate_report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Gate 5: Headless FreeCAD 1.1 Gmsh + CalculiX FEM verification runner."
    )
    parser.add_argument("--spec", required=True, help="Path to verify_fem.json.")
    parser.add_argument("--fcstd", help="Optional .FCStd override for fcstd_object studies.")
    parser.add_argument("--renders-dir", help="Optional override for heatmap PNGs (default renders/fem/).")
    parser.add_argument("--summary-md", help="Optional override for Markdown report (default results/fem_summary.md).")
    parser.add_argument("--work-dir", help="Optional directory to keep raw .inp/.frd/.dat solver files.")
    parser.add_argument("--output", help="Optional JSON output report path.")
    parser.add_argument("--merge-report", help="Optional verification_report.json to merge results into.")
    args = parser.parse_args(argv)

    base_dir = Path(args.output).resolve().parent if args.output else (
        Path(args.merge_report).resolve().parent if args.merge_report else Path(args.spec).resolve().parent
    )
    try:
        report = run_fem_gate(
            args.spec,
            fcstd_override=args.fcstd,
            renders_dir=args.renders_dir,
            summary_md=args.summary_md,
            work_dir=args.work_dir,
            report_base_dir=base_dir,
        )
    except Exception as exc:
        print(f"ERROR (Gate 5): {exc}", file=sys.stderr)
        return 1

    if args.output:
        out_p = Path(args.output)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(report, indent=2), encoding="utf-8")

    if args.merge_report:
        mp = Path(args.merge_report)
        merged = json.loads(mp.read_text(encoding="utf-8")) if mp.is_file() else {"passed": True}
        merged["fem_gate"] = report
        from slice_verify import _recompute_overall_passed
        merged["passed"] = _recompute_overall_passed(merged)
        mp.parent.mkdir(parents=True, exist_ok=True)
        mp.write_text(json.dumps(merged, indent=2), encoding="utf-8")

    status = "PASSED" if report["passed"] else "FAILED"
    print(
        f"Gate 5 FEM Verification {status}: "
        f"{len(report['studies'])} study/studies, {len(report['failures'])} failure(s). "
        f"Summary: {args.summary_md or report['summary_md']}"
    )
    for st in report["studies"]:
        print(
            f"  - {st['name']} ({st['elem_type']}, eq_err={st['equilibrium_err_pct']:.2f}%): "
            f"{'PASS' if st['passed'] else 'FAIL'} | VM={st['vm_p995_mpa']:.2f} MPa | "
            f"Z_tensile={st['print_z_tensile_p995_mpa']:.2f} MPa"
        )
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

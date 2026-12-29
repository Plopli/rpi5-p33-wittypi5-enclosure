#!/usr/bin/env python3
"""Gate 6: Full-cycle coupled kinematic simulation & B-Rep interference gate.

Driven by a declarative `verify_motion.json` spec, steps every coupled degree of freedom
(rotating gears/cranks/cams, translating carriages/leadscrews, latch extremes) through a
full operating cycle inside FreeCAD 1.1. At every step, computes exact OpenCASCADE B-Rep
`common(a, b).Volume` and `distToShape(b)[0]` across all moving-vs-static and
moving-vs-moving solid pairs.

Asserts `0.0000 mm^3` unintended collision throughout the cycle, logs the exact
worst-case step/angle and minimum dynamic clearance for every pair, and exports:
  - `renders/motion/<cycle>_keyframes.png` (4-panel start / mid / extreme / worst-case)
  - `renders/motion/<cycle>_clearance_plot.png` (clearance & collision vs cycle step)
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any

import numpy as np

import FreeCAD
import Part

_LOCAL_DIR = str(Path(__file__).resolve().parent)
if _LOCAL_DIR not in sys.path:
    sys.path.insert(0, _LOCAL_DIR)

try:
    from render_views import _tessellate_clean, shade_polys
except Exception:
    shade_polys = None
    _tessellate_clean = None


_PALETTE = [
    "#e67e22",
    "#2980b9",
    "#16a085",
    "#8e44ad",
    "#c0392b",
    "#f1c40f",
    "#7f8c8d",
    "#2ecc71",
]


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


def _eval_scalar(tf: dict[str, Any], t: float) -> float:
    """Evaluate a parametric transform value as a function of driver variable `t`."""
    if "keyframes" in tf:
        kfs = sorted((float(p[0]), float(p[1])) for p in tf["keyframes"])
        if t <= kfs[0][0]:
            return kfs[0][1]
        if t >= kfs[-1][0]:
            return kfs[-1][1]
        for (t0, v0), (t1, v1) in zip(kfs, kfs[1:]):
            if t0 <= t <= t1:
                u = (t - t0) / max(1e-9, t1 - t0)
                return v0 + u * (v1 - v0)
    mode = str(tf.get("mode", "linear")).lower()
    offset = float(tf.get("offset", 0.0))
    if mode == "sin":
        amp = float(tf.get("amplitude", 1.0))
        freq = float(tf.get("freq", 1.0))
        phase = float(tf.get("phase_deg", 0.0))
        return offset + amp * math.sin(math.radians(freq * t + phase))
    if mode == "triangle":
        amp = float(tf.get("amplitude", 1.0))
        period = float(tf.get("period", 360.0))
        ph = ((t / max(1e-9, period)) % 1.0)
        tri = 4.0 * ph if ph < 0.25 else (2.0 - 4.0 * ph if ph < 0.75 else -4.0 + 4.0 * ph)
        return offset + amp * tri
    ratio = float(tf.get("ratio", 1.0))
    return offset + ratio * t


def _apply_transforms(base_shape: Part.Shape, tf_list: list[dict[str, Any]], t: float) -> Part.Shape:
    shp = base_shape.copy()
    for tf in tf_list:
        kind = str(tf.get("kind", "rotate")).lower()
        val = _eval_scalar(tf, t)
        if abs(val) <= 1e-9:
            continue
        if kind == "rotate":
            center = FreeCAD.Vector(*[float(c) for c in tf.get("center", [0, 0, 0])])
            axis = FreeCAD.Vector(*[float(c) for c in tf.get("axis", [0, 0, 1])])
            shp.rotate(center, axis, val)
        elif kind == "translate":
            axis = FreeCAD.Vector(*[float(c) for c in tf.get("axis", [1, 0, 0])])
            if axis.Length > 1e-9:
                axis.normalize()
                axis.multiply(val)
                shp.translate(axis)
        else:
            raise ValueError(f"Unsupported transform kind: {kind!r}")
    return shp


def _bboxes_overlap(bb_a: FreeCAD.BoundBox, bb_b: FreeCAD.BoundBox, pad: float = 0.01) -> bool:
    return not (
        bb_a.XMax < bb_b.XMin - pad
        or bb_a.XMin > bb_b.XMax + pad
        or bb_a.YMax < bb_b.YMin - pad
        or bb_a.YMin > bb_b.YMax + pad
        or bb_a.ZMax < bb_b.ZMin - pad
        or bb_a.ZMin > bb_b.ZMax + pad
    )


def _render_keyframe_strip(
    cycle_name: str,
    driver_label: str,
    frames: list[tuple[str, float, dict[str, Part.Shape], float, float]],
    colors: dict[str, str],
    out_png: Path,
    static_names: set[str] | None = None,
) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from mpl_toolkits.mplot3d.art3d import Poly3DCollection

    static_set = static_names or set()
    n = max(1, len(frames))
    fig = plt.figure(figsize=(4.6 * n, 4.8), dpi=140, facecolor="#0f141a")
    fig.suptitle(
        f"Gate 6 Motion Keyframes — {cycle_name}",
        color="#e6edf3",
        fontsize=12,
        fontweight="bold",
        y=0.97,
    )

    # Compute consistent global bounding box across all keyframes
    all_pts_global = []
    for _, _, shapes_map, _, _ in frames:
        for shp in shapes_map.values():
            bb = shp.BoundBox
            all_pts_global.append([bb.XMin, bb.YMin, bb.ZMin])
            all_pts_global.append([bb.XMax, bb.YMax, bb.ZMax])
    arr_g = np.asarray(all_pts_global, dtype=np.float64)
    gmin = arr_g.min(axis=0)
    gmax = arr_g.max(axis=0)
    mid = 0.5 * (gmin + gmax)
    half_span = 0.55 * float((gmax - gmin).max())

    for idx, (label, tval, shapes_map, min_clr, max_col) in enumerate(frames, start=1):
        ax = fig.add_subplot(1, n, idx, projection="3d", facecolor="#0f141a")
        ax.view_init(elev=52, azim=-62)
        try:
            ax.computed_zorder = False
        except Exception:
            pass
        for is_moving in (False, True):
            cat_vs, cat_cs = [], []
            for oname, shp in shapes_map.items():
                if (oname not in static_set) != is_moving:
                    continue
                pts = tris = None
                if _tessellate_clean is not None:
                    pts, tris = _tessellate_clean(shp, max_tris=12000)
                else:
                    pr, tr = shp.tessellate(0.35)
                    if tr:
                        pts, tris = np.asarray(pr), np.asarray(tr)
                if tris is None or len(tris) == 0:
                    continue
                verts = pts[tris]
                col = colors.get(oname, "#95a5a6")
                alpha = 0.96 if is_moving else 0.35
                if shade_polys is not None:
                    rgba = shade_polys(verts, col, alpha=alpha)
                else:
                    import matplotlib.colors as mcolors
                    rgb = mcolors.to_rgb(col)
                    rgba = np.tile([*rgb, alpha], (len(verts), 1))
                cat_vs.append(verts)
                cat_cs.append(rgba)
            if cat_vs:
                ax.add_collection3d(
                    Poly3DCollection(
                        np.concatenate(cat_vs, axis=0),
                        facecolors=np.concatenate(cat_cs, axis=0),
                        edgecolors="none",
                        zsort="average",
                        zorder=5 if is_moving else 1,
                    )
                )

        ax.set_xlim(mid[0] - half_span, mid[0] + half_span)
        ax.set_ylim(mid[1] - half_span, mid[1] + half_span)
        ax.set_zlim(mid[2] - half_span, mid[2] + half_span)
        ax.set_title(
            f"{label}\n{driver_label}={tval:.1f} | clr={min_clr:.3f} mm | col={max_col:.4f} mm³",
            color="#e6edf3" if max_col <= 1e-3 else "#ff6b6b",
            fontsize=8.3,
            fontweight="bold",
            pad=4,
        )
        ax.tick_params(colors="#8b949e", labelsize=6)
        for pane in (ax.xaxis.pane, ax.yaxis.pane, ax.zaxis.pane):
            pane.fill = False
            pane.set_edgecolor("#30363d")
        ax.grid(True, alpha=0.2)

    out_png.parent.mkdir(parents=True, exist_ok=True)
    fig.tight_layout(rect=[0, 0, 1, 0.91])
    fig.savefig(str(out_png), facecolor="#0f141a", dpi=140)
    plt.close(fig)


def _render_clearance_plot(
    cycle_name: str,
    driver_label: str,
    t_vals: list[float],
    pair_traces: dict[str, dict[str, list[float]]],
    col_tol: float,
    out_png: Path,
) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12.5, 4.8), dpi=140, facecolor="#0f141a")
    for ax in (ax1, ax2):
        ax.set_facecolor("#141b23")
        ax.tick_params(colors="#8b949e", labelsize=8)
        for sp in ax.spines.values():
            sp.set_color("#30363d")
        ax.grid(True, alpha=0.22, color="#6e7681")

    for pname, tr in pair_traces.items():
        ax1.plot(t_vals, tr["dist_mm"], marker="o", ms=3, lw=1.6, label=pname)
        ax2.plot(t_vals, tr["col_mm3"], marker="s", ms=3, lw=1.6, label=pname)

    ax1.axhline(0.0, color="#ff3b30", ls="--", lw=1.0)
    ax1.set_title("Minimum Dynamic Clearance (mm)", color="#e6edf3", fontsize=10, fontweight="bold")
    ax1.set_xlabel(driver_label, color="#8b949e", fontsize=9)
    ax1.set_ylabel("Distance (mm)", color="#8b949e", fontsize=9)
    ax1.legend(fontsize=7.5, facecolor="#0d1117", edgecolor="#30363d", labelcolor="#e6edf3")

    ax2.axhline(col_tol, color="#ff3b30", ls="--", lw=1.0, label=f"Limit ({col_tol} mm³)")
    ax2.set_title("B-Rep Collision Volume (mm³)", color="#e6edf3", fontsize=10, fontweight="bold")
    ax2.set_xlabel(driver_label, color="#8b949e", fontsize=9)
    ax2.set_ylabel("Intersection Volume (mm³)", color="#8b949e", fontsize=9)
    max_v = max((max(tr["col_mm3"]) for tr in pair_traces.values()), default=0.0)
    ax2.set_ylim(-col_tol * 0.2, max(col_tol * 2.5, max_v * 1.25))
    ax2.legend(fontsize=7.5, facecolor="#0d1117", edgecolor="#30363d", labelcolor="#e6edf3")

    fig.suptitle(
        f"Gate 6 Dynamic Sweep Telemetry — {cycle_name}",
        color="#e6edf3",
        fontsize=12,
        fontweight="bold",
    )
    out_png.parent.mkdir(parents=True, exist_ok=True)
    fig.tight_layout(rect=[0, 0, 1, 0.93])
    fig.savefig(str(out_png), facecolor="#0f141a", dpi=140)
    plt.close(fig)


def run_motion_gate(
    spec_path: Path | str,
    fcstd_override: Path | str | None = None,
    renders_dir: Path | str | None = None,
    report_base_dir: Path | None = None,
) -> dict[str, Any]:
    """Execute all coupled kinematic sweep cycles defined in `verify_motion.json`."""
    spec_p = Path(spec_path).resolve()
    spec_dir = spec_p.parent
    spec = json.loads(spec_p.read_text(encoding="utf-8"))

    if fcstd_override:
        fcstd_path = Path(fcstd_override).resolve()
    elif spec.get("fcstd"):
        fcstd_path = (spec_dir / spec["fcstd"]).resolve()
    else:
        raise ValueError("verify_motion.json requires 'fcstd' or --fcstd override")
    if not fcstd_path.is_file():
        raise FileNotFoundError(f"FreeCAD document not found: {fcstd_path}")

    out_renders = Path(renders_dir).resolve() if renders_dir else (spec_dir / spec.get("renders_dir", "renders/motion")).resolve()
    base_dir = report_base_dir if report_base_dir is not None else spec_dir

    doc = FreeCAD.openDocument(str(fcstd_path))
    cycle_reports: list[dict[str, Any]] = []
    all_failures: list[str] = []
    rendered_pngs: list[str] = []

    try:
        for cyc in spec.get("cycles", []):
            cname = cyc["name"]
            driver_label = cyc.get("driver_label", "angle_deg")
            t_start = float(cyc.get("start", 0.0))
            t_end = float(cyc.get("end", 360.0))
            steps = max(2, int(cyc.get("steps", 37)))
            col_tol = float(cyc.get("collision_tol_mm3", 0.001))

            t_set = {round(t_start + (t_end - t_start) * i / (steps - 1), 6) for i in range(steps)}
            for extra_t in cyc.get("extra_samples", []):
                t_set.add(round(float(extra_t), 6))
            t_vals = sorted(t_set)

            moving_cfg: dict[str, list[dict[str, Any]]] = cyc.get("moving", {})
            static_names: list[str] = list(cyc.get("static", []))
            if not moving_cfg:
                raise ValueError(f"Cycle {cname!r} must define at least one 'moving' object")

            base_shapes: dict[str, Part.Shape] = {}
            colors: dict[str, str] = {}
            for idx, oname in enumerate(list(moving_cfg.keys()) + static_names):
                obj = doc.getObject(oname)
                if obj is None or not hasattr(obj, "Shape") or obj.Shape.isNull():
                    raise RuntimeError(f"Cycle {cname!r}: missing FreeCAD object {oname!r}")
                base_shapes[oname] = obj.Shape.copy()
                colors[oname] = cyc.get("colors", {}).get(oname, _PALETTE[idx % len(_PALETTE)])

            # Resolve test pairs (explicit or auto moving x moving + moving x static)
            explicit_pairs = cyc.get("pairs")
            pair_defs: list[tuple[str, str, float]] = []
            if explicit_pairs:
                for p in explicit_pairs:
                    if isinstance(p, dict):
                        pair_defs.append((p["a"], p["b"], float(p.get("min_clearance_mm", 0.0))))
                    else:
                        min_c = float(p[2]) if len(p) >= 3 else 0.0
                        pair_defs.append((str(p[0]), str(p[1]), min_c))
            else:
                mv_names = list(moving_cfg.keys())
                for i, a in enumerate(mv_names):
                    for b in mv_names[i + 1 :]:
                        pair_defs.append((a, b, 0.0))
                    for s in static_names:
                        pair_defs.append((a, s, 0.0))

            pair_stats: dict[str, dict[str, Any]] = {}
            pair_traces: dict[str, dict[str, list[float]]] = {}
            for a, b, min_req in pair_defs:
                key = f"{a}<->{b}"
                pair_stats[key] = {
                    "object_a": a,
                    "object_b": b,
                    "min_required_clearance_mm": min_req,
                    "max_collision_mm3": 0.0,
                    "worst_collision_step": t_vals[0],
                    "min_clearance_mm": float("inf"),
                    "worst_clearance_step": t_vals[0],
                }
                pair_traces[key] = {"dist_mm": [], "col_mm3": []}

            worst_global_clr = float("inf")
            worst_global_t = t_vals[0]
            worst_global_col = 0.0
            worst_col_t = t_vals[0]
            saved_poses: dict[float, tuple[dict[str, Part.Shape], float, float]] = {}

            key_t_set = {
                t_vals[0],
                t_vals[len(t_vals) // 2],
                t_vals[-1],
            }

            for t in t_vals:
                pose_shapes: dict[str, Part.Shape] = {}
                for oname, tfs in moving_cfg.items():
                    pose_shapes[oname] = _apply_transforms(base_shapes[oname], tfs, t)
                for sname in static_names:
                    pose_shapes[sname] = base_shapes[sname]

                step_min_clr = float("inf")
                step_max_col = 0.0
                for a, b, _ in pair_defs:
                    key = f"{a}<->{b}"
                    sa, sb = pose_shapes[a], pose_shapes[b]
                    vol = float(sa.common(sb).Volume) if _bboxes_overlap(sa.BoundBox, sb.BoundBox) else 0.0
                    dist = float(sa.distToShape(sb)[0])

                    pair_traces[key]["dist_mm"].append(round(dist, 5))
                    pair_traces[key]["col_mm3"].append(round(vol, 5))

                    ps = pair_stats[key]
                    if vol > ps["max_collision_mm3"]:
                        ps["max_collision_mm3"] = vol
                        ps["worst_collision_step"] = t
                    if dist < ps["min_clearance_mm"]:
                        ps["min_clearance_mm"] = dist
                        ps["worst_clearance_step"] = t

                    step_min_clr = min(step_min_clr, dist)
                    step_max_col = max(step_max_col, vol)

                if step_min_clr < worst_global_clr:
                    worst_global_clr = step_min_clr
                    worst_global_t = t
                if step_max_col > worst_global_col:
                    worst_global_col = step_max_col
                    worst_col_t = t
                if t in key_t_set or t == worst_global_t or t == worst_col_t:
                    saved_poses[t] = (pose_shapes, step_min_clr, step_max_col)

            # Evaluate pass/fail per pair
            cyc_failures: list[str] = []
            pair_summary_list: list[dict[str, Any]] = []
            for key, ps in pair_stats.items():
                p_ok = True
                p_msgs: list[str] = []
                if ps["max_collision_mm3"] > col_tol:
                    p_ok = False
                    p_msgs.append(
                        f"{key} collision {ps['max_collision_mm3']:.4f} mm^3 "
                        f"at {driver_label}={ps['worst_collision_step']} (> {col_tol})"
                    )
                if ps["min_clearance_mm"] < ps["min_required_clearance_mm"] - 1e-4:
                    p_ok = False
                    p_msgs.append(
                        f"{key} min clearance {ps['min_clearance_mm']:.4f} mm "
                        f"at {driver_label}={ps['worst_clearance_step']} "
                        f"(< required {ps['min_required_clearance_mm']:.4f} mm)"
                    )
                cyc_failures.extend(p_msgs)
                pair_summary_list.append({
                    "pair": key,
                    "passed": p_ok,
                    "max_collision_mm3": round(ps["max_collision_mm3"], 5),
                    "worst_collision_step": ps["worst_collision_step"],
                    "min_clearance_mm": round(ps["min_clearance_mm"], 4),
                    "worst_clearance_step": ps["worst_clearance_step"],
                    "min_required_clearance_mm": ps["min_required_clearance_mm"],
                    "failures": p_msgs,
                })

            # Pick 4 keyframes: Start, Mid, Extreme, Worst-Case
            worst_t = worst_col_t if worst_global_col > col_tol else worst_global_t
            chosen_frames = [
                ("Start", t_vals[0]),
                ("Mid-Cycle", t_vals[len(t_vals) // 2]),
                ("Extreme", t_vals[-1]),
                ("Worst-Case Min-Clr", worst_t),
            ]
            render_frames = []
            for flbl, ft in chosen_frames:
                if ft not in saved_poses:
                    pmap = {n: _apply_transforms(base_shapes[n], moving_cfg[n], ft) for n in moving_cfg}
                    for sname in static_names:
                        pmap[sname] = base_shapes[sname]
                    saved_poses[ft] = (pmap, worst_global_clr, worst_global_col)
                pmap, s_clr, s_col = saved_poses[ft]
                render_frames.append((flbl, ft, pmap, s_clr, s_col))

            kf_png = out_renders / f"{cname}_keyframes.png"
            pl_png = out_renders / f"{cname}_clearance_plot.png"
            _render_keyframe_strip(
                cname, driver_label, render_frames, colors, kf_png, static_names=set(static_names)
            )
            _render_clearance_plot(cname, driver_label, t_vals, pair_traces, col_tol, pl_png)

            rel_kf = _portable_path(kf_png, base_dir)
            rel_pl = _portable_path(pl_png, base_dir)
            rendered_pngs.extend([rel_kf, rel_pl])
            all_failures.extend(f"{cname}: {f}" for f in cyc_failures)

            cycle_reports.append({
                "name": cname,
                "driver_label": driver_label,
                "steps_tested": len(t_vals),
                "collision_tol_mm3": col_tol,
                "max_collision_mm3": round(worst_global_col, 5),
                "min_clearance_mm": round(worst_global_clr, 4),
                "worst_clearance_step": worst_global_t,
                "passed": not cyc_failures,
                "pairs": pair_summary_list,
                "keyframes_png": rel_kf,
                "clearance_plot_png": rel_pl,
                "failures": cyc_failures,
            })
    finally:
        FreeCAD.closeDocument(doc.Name)

    return {
        "gate": "gate6_motion_simulation",
        "spec": _portable_path(spec_p, base_dir),
        "fcstd": _portable_path(fcstd_path, base_dir),
        "renders_dir": _portable_path(out_renders, base_dir),
        "rendered_pngs": rendered_pngs,
        "passed": not all_failures and bool(cycle_reports),
        "failures": all_failures,
        "cycles": cycle_reports,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Gate 6: Full-cycle coupled B-Rep kinematic interference verifier."
    )
    parser.add_argument("--spec", required=True, help="Path to verify_motion.json.")
    parser.add_argument("--fcstd", help="Optional .FCStd override.")
    parser.add_argument("--renders-dir", help="Optional override for renders/motion/.")
    parser.add_argument("--output", help="Optional JSON output report path.")
    parser.add_argument("--merge-report", help="Optional verification_report.json to merge results into.")
    args = parser.parse_args(argv)

    base_dir = Path(args.output).resolve().parent if args.output else (
        Path(args.merge_report).resolve().parent if args.merge_report else Path(args.spec).resolve().parent
    )

    try:
        report = run_motion_gate(
            args.spec,
            fcstd_override=args.fcstd,
            renders_dir=args.renders_dir,
            report_base_dir=base_dir,
        )
    except Exception as exc:
        print(f"ERROR (Gate 6): {exc}", file=sys.stderr)
        return 1

    if args.output:
        out_p = Path(args.output)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(report, indent=2), encoding="utf-8")

    if args.merge_report:
        mp = Path(args.merge_report)
        merged = json.loads(mp.read_text(encoding="utf-8")) if mp.is_file() else {"passed": True}
        merged["motion_gate"] = report
        from slice_verify import _recompute_overall_passed
        merged["passed"] = _recompute_overall_passed(merged)
        mp.parent.mkdir(parents=True, exist_ok=True)
        mp.write_text(json.dumps(merged, indent=2), encoding="utf-8")

    status = "PASSED" if report["passed"] else "FAILED"
    print(
        f"Gate 6 Motion Verification {status}: "
        f"{len(report['cycles'])} cycle(s), {len(report['failures'])} failure(s)."
    )
    for c in report["cycles"]:
        print(
            f"  - {c['name']}: {'PASS' if c['passed'] else 'FAIL'} | "
            f"{c['steps_tested']} steps | max_col={c['max_collision_mm3']:.4f} mm^3 | "
            f"min_clr={c['min_clearance_mm']:.4f} mm (@ {c['driver_label']}={c['worst_clearance_step']})"
        )
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

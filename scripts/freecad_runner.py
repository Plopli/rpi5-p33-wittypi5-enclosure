#!/usr/bin/env python3
"""Cross-platform FreeCAD headless Python locator and script runner."""

import argparse
import glob
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import List, Optional, Set, Tuple


def _candidate_executables():
    # type: () -> List[str]
    """Return candidate FreeCAD Python or CLI executables ordered by preference."""
    env_override = os.environ.get("FREECAD_PYTHON")
    if env_override:
        return [env_override]

    candidates = []  # type: List[str]
    if sys.platform == "win32":
        patterns = [
            r"C:\Program Files\FreeCAD*\bin\python.exe",
            r"C:\Program Files (x86)\FreeCAD*\bin\python.exe",
            os.path.expandvars(r"%LOCALAPPDATA%\Programs\FreeCAD*\bin\python.exe"),
        ]
        for pattern in patterns:
            matches = sorted(glob.glob(pattern), reverse=True)
            candidates.extend(matches)
        for cmd in ("freecadcmd.exe", "FreeCADCmd.exe"):
            found = shutil.which(cmd)
            if found:
                candidates.append(found)
    elif sys.platform == "darwin":
        candidates.extend([
            "/Applications/FreeCAD.app/Contents/Resources/bin/python",
            "/Applications/FreeCAD.app/Contents/MacOS/FreeCADCmd",
        ])
        for cmd in ("freecadcmd", "FreeCADCmd"):
            found = shutil.which(cmd)
            if found:
                candidates.append(found)
    else:
        for cmd in ("freecad-python", "freecadcmd", "FreeCADCmd"):
            found = shutil.which(cmd)
            if found:
                candidates.append(found)
        candidates.extend([
            "/usr/bin/freecadcmd",
            "/usr/local/bin/freecadcmd",
            "/snap/bin/freecad.cmd",
        ])
        py3 = shutil.which("python3")
        if py3:
            candidates.append(py3)

    seen = set()  # type: Set[str]
    unique = []  # type: List[str]
    for cand in candidates:
        norm = os.path.normpath(cand)
        if norm not in seen:
            seen.add(norm)
            unique.append(norm)
    return unique


def _probe_freecad(exe_path):
    # type: (str) -> Optional[str]
    """Verify executable can import FreeCAD + Part and return FreeCAD version string."""
    if not os.path.isfile(exe_path):
        return None

    exe_dir = str(Path(exe_path).resolve().parent)
    parent_dir = str(Path(exe_dir).parent)
    probe_code = (
        "import sys; "
        "sys.path[:0] = [%r, %r]; "
        "import FreeCAD, Part; "
        "print('.'.join(str(x) for x in FreeCAD.Version()[:3]))"
        % (exe_dir, os.path.join(parent_dir, "lib"))
    )
    try:
        res = subprocess.run(
            [exe_path, "-c", probe_code],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            universal_newlines=True,
            timeout=15,
            check=False,
        )
        if res.returncode == 0:
            lines = [ln.strip() for ln in res.stdout.splitlines() if ln.strip()]
            return lines[-1] if lines else "unknown"
    except (OSError, subprocess.TimeoutExpired):
        return None
    return None


def find_freecad_python():
    # type: () -> Tuple[str, str]
    """Locate a working FreeCAD Python interpreter or raise RuntimeError."""
    candidates = _candidate_executables()
    for candidate in candidates:
        version = _probe_freecad(candidate)
        if version is not None:
            return candidate, version

    checked = ", ".join(candidates) if candidates else "<none>"
    raise RuntimeError(
        "Unable to locate a working FreeCAD Python interpreter.\n"
        "Checked: %s\n"
        "Install FreeCAD 1.0+ (https://www.freecad.org/) or set FREECAD_PYTHON "
        "to your FreeCAD bin/python.exe (Windows) or Resources/bin/python (macOS/Linux)."
        % checked
    )


def cmd_locate(args):
    # type: (argparse.Namespace) -> int
    """Handle `locate` subcommand."""
    exe_path, version = find_freecad_python()
    payload = {
        "executable": exe_path,
        "freecad_version": version,
        "platform": sys.platform,
    }
    if args.output:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with out_path.open("w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=2)
        print("FreeCAD %s located at: %s (written to %s)" % (version, exe_path, out_path))
    else:
        print(json.dumps(payload, indent=2))
    return 0


def cmd_run(args):
    # type: (argparse.Namespace) -> int
    """Handle `run` subcommand."""
    script_path = Path(args.script).resolve()
    if not script_path.is_file():
        print("Error: Script not found: %s" % script_path, file=sys.stderr)
        return 1

    exe_path, _ = find_freecad_python()
    scripts_dir = str(Path(__file__).resolve().parent)
    exe_dir = str(Path(exe_path).resolve().parent)
    exe_lib = str(Path(exe_dir).parent / "lib")

    env = os.environ.copy()
    existing_pp = env.get("PYTHONPATH", "")
    extra_paths = [scripts_dir, exe_dir, exe_lib]
    if existing_pp:
        extra_paths.append(existing_pp)
    env["PYTHONPATH"] = os.path.pathsep.join(extra_paths)

    extra_args = list(args.script_args or [])
    if extra_args and extra_args[0] == "--":
        extra_args = extra_args[1:]

    cmd = [exe_path, str(script_path)] + extra_args
    res = subprocess.run(cmd, env=env, check=False)
    return res.returncode


def main():
    # type: () -> int
    parser = argparse.ArgumentParser(
        description="Locate FreeCAD Python and run headless CAD/verification/render scripts."
    )
    subparsers = parser.add_subparsers(dest="command")
    subparsers.required = True

    p_loc = subparsers.add_parser("locate", help="Locate FreeCAD Python interpreter.")
    p_loc.add_argument(
        "--output",
        help="Optional JSON output file path for interpreter metadata.",
    )
    p_loc.set_defaults(func=cmd_locate)

    p_run = subparsers.add_parser("run", help="Run a Python script inside FreeCAD's interpreter.")
    p_run.add_argument("--script", required=True, help="Path to target Python script.")
    p_run.add_argument(
        "script_args",
        nargs=argparse.REMAINDER,
        help="Arguments forwarded to the target script (prefix with -- if needed).",
    )
    p_run.set_defaults(func=cmd_run)

    args = parser.parse_args()
    try:
        return args.func(args)
    except RuntimeError as exc:
        print("Error: %s" % exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())

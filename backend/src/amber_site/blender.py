"""Open a project's site map in Blender, as a copy of the dashboard's 3D view (blender/build_map.py).

One Blender window per project: opening the same project again while its window is open does nothing. The model is
built from the same Ideal map the 3D view shows; the server only finds Blender and starts it.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

SCRIPT = Path(__file__).resolve().parents[2] / "blender" / "build_map.py"
_OPEN: dict[str, subprocess.Popen] = {}  # project id -> the Blender window this server opened for it


def find_blender() -> str | None:
    """AMBER_BLENDER, then blender on PATH, then the usual Windows install folders (newest first)."""
    if os.environ.get("AMBER_BLENDER"):
        p = Path(os.environ["AMBER_BLENDER"])
        return str(p) if p.is_file() else None
    if shutil.which("blender"):
        return shutil.which("blender")
    roots = [Path(os.environ.get("LOCALAPPDATA", "")) / "Programs",
             Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Blender Foundation"]
    hits = [p for root in roots if root.is_dir() for p in root.glob("[Bb]lender*/blender.exe")]
    return str(sorted(hits)[-1]) if hits else None


def is_open(project: str) -> bool:
    proc = _OPEN.get(project)
    return proc is not None and proc.poll() is None


def _job(var_dir: Path, job: dict[str, Any]) -> tuple[Path, Path]:
    out = Path(var_dir) / "blender"
    out.mkdir(parents=True, exist_ok=True)
    safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in job["project"])
    path = out / f"{safe}.json"
    path.write_text(json.dumps(job), encoding="utf-8")
    return path, out / f"{safe}.blend"


def open_project(var_dir: Path, job: dict[str, Any]) -> dict[str, Any]:
    """job = {project, theme, map (the IdealMap), server, focus_seq}. Starts Blender with the model and its flags."""
    exe = find_blender()
    if not exe:
        return {"ok": False, "error": "Blender not found. Install Blender 4.5 LTS or set AMBER_BLENDER to blender.exe."}
    if is_open(job["project"]):
        return {"ok": True, "already_open": True, "project": job["project"]}
    path, blend = _job(var_dir, job)
    _OPEN[job["project"]] = subprocess.Popen([exe, "--factory-startup", "--python", str(SCRIPT), "--", str(path), str(blend), "--gui"])
    return {"ok": True, "opened": True, "project": job["project"], "blender": exe}


def build(var_dir: Path, job: dict[str, Any], timeout: int = 300) -> dict[str, Any]:
    """The same model without a window (tests, checks): writes <project>.blend."""
    exe = find_blender()
    if not exe:
        return {"ok": False, "error": "Blender not found."}
    path, blend = _job(var_dir, job)
    blend.unlink(missing_ok=True)
    proc = subprocess.run([exe, "--background", "--factory-startup", "--python", str(SCRIPT), "--", str(path), str(blend)],
                          capture_output=True, text=True, timeout=timeout, encoding="utf-8", errors="replace")
    ok = proc.returncode == 0 and blend.is_file()
    tail = "\n".join((proc.stdout + proc.stderr).strip().splitlines()[-8:])
    return {"ok": ok, "blend": str(blend), "log": tail}

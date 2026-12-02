#!/usr/bin/env python3
"""Freeze Ivy's Python agent-runtime into a Tauri target-triple sidecar executable."""

from __future__ import annotations

import argparse
import platform
import shutil
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
RUNTIME_DIR = REPO_ROOT / "services" / "agent-runtime"
BINARIES_DIR = REPO_ROOT / "apps" / "desktop" / "src-tauri" / "binaries"


def detect_target_triple(explicit: str | None = None) -> str:
    if explicit:
        return explicit.strip()
    machine = platform.machine().lower()
    if sys.platform.startswith("win"):
        return "x86_64-pc-windows-msvc"
    if sys.platform == "darwin":
        arch = "aarch64" if machine in ("arm64", "aarch64") else "x86_64"
        return f"{arch}-apple-darwin"
    arch = "aarch64" if machine in ("arm64", "aarch64") else "x86_64"
    return f"{arch}-unknown-linux-gnu"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", default=None, help="Rust/Tauri target triple override.")
    args = parser.parse_args()

    triple = detect_target_triple(args.target)
    ext = ".exe" if "windows" in triple else ""
    out_name = f"agent-runtime-{triple}"
    target_bin = BINARIES_DIR / f"{out_name}{ext}"

    pyinstaller = shutil.which("pyinstaller")
    python_exe = sys.executable
    venv_py = RUNTIME_DIR / ".venv" / ("Scripts" if sys.platform.startswith("win") else "bin") / (
        "python.exe" if sys.platform.startswith("win") else "python"
    )
    if venv_py.is_file():
        python_exe = str(venv_py)

    sep = ";" if sys.platform.startswith("win") else ":"
    migrations_src = RUNTIME_DIR / "migrations"
    entrypoint = RUNTIME_DIR / "ivy" / "__main__.py"
    dist_dir = RUNTIME_DIR / "dist-sidecar"
    work_dir = RUNTIME_DIR / "build-sidecar"

    cmd = [
        *( [pyinstaller] if pyinstaller else [python_exe, "-m", "PyInstaller"] ),
        "--noconfirm",
        "--clean",
        "--onefile",
        "--name",
        out_name,
        "--distpath",
        str(dist_dir),
        "--workpath",
        str(work_dir),
        "--specpath",
        str(work_dir),
        "--add-data",
        f"{migrations_src}{sep}migrations",
        "--hidden-import",
        "uvicorn.logging",
        "--hidden-import",
        "uvicorn.loops.auto",
        "--hidden-import",
        "uvicorn.protocols.http.auto",
        "--hidden-import",
        "uvicorn.protocols.websockets.auto",
        "--hidden-import",
        "aiosqlite",
        str(entrypoint),
    ]
    print(f"Building sidecar for target '{triple}' -> {target_bin}")
    subprocess.run(cmd, cwd=RUNTIME_DIR, check=True)  # noqa: S603

    built = dist_dir / f"{out_name}{ext}"
    if not built.is_file():
        raise FileNotFoundError(f"Expected PyInstaller binary at {built}")

    BINARIES_DIR.mkdir(parents=True, exist_ok=True)
    shutil.copy2(built, target_bin)
    print(f"Staged Tauri sidecar: {target_bin}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

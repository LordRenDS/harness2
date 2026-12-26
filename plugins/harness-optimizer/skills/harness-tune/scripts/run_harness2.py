#!/usr/bin/env python3
"""Portable stdlib launcher for harness2-tune and harness2-inspect across workspaces."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

_CMD_MAP = {
    "tune": ("harness2-tune", "harness2.cli.tune"),
    "inspect": ("harness2-inspect", "harness2.cli.inspect"),
}


def _repo_root() -> Path:
    # plugins/harness-optimizer/skills/harness-tune/scripts/run_harness2.py -> repo root
    return Path(__file__).resolve().parents[5]


def _build_command(subcmd: str, extra_args: list[str]) -> tuple[list[str], dict[str, str]]:
    exe_name, module_name = _CMD_MAP[subcmd]
    repo_root = _repo_root()
    env = os.environ.copy()

    # 1. Explicit HARNESS2_BIN_DIR override
    bin_dir = env.get("HARNESS2_BIN_DIR", "").strip()
    if bin_dir:
        bd = Path(bin_dir)
        for cand in (bd / f"{exe_name}.exe", bd / exe_name):
            if cand.is_file():
                return [str(cand), *extra_args], env

    # 2. Editable uv/venv console script inside the repository
    for cand in (
        repo_root / ".venv" / "Scripts" / f"{exe_name}.exe",
        repo_root / ".venv" / "bin" / exe_name,
    ):
        if cand.is_file():
            return [str(cand), *extra_args], env

    # 3. Globally installed console script on PATH (e.g. `uv tool install --editable .`)
    found = shutil.which(exe_name)
    if found:
        return [found, *extra_args], env

    # 4. Repository .venv Python running module directly
    for py_cand in (
        repo_root / ".venv" / "Scripts" / "python.exe",
        repo_root / ".venv" / "bin" / "python",
    ):
        if py_cand.is_file():
            return [str(py_cand), "-m", module_name, *extra_args], env

    # 5. Current interpreter with PYTHONPATH pointing to repository root
    existing_pp = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{repo_root}{os.pathsep}{existing_pp}" if existing_pp else str(repo_root)
    return [sys.executable, "-m", module_name, *extra_args], env


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] not in _CMD_MAP:
        sys.stderr.write(
            "Usage: python run_harness2.py <tune|inspect> [args...]\n"
        )
        return 2

    cmd, env = _build_command(args[0], args[1:])
    proc = subprocess.run(cmd, env=env)
    return int(proc.returncode)


if __name__ == "__main__":
    raise SystemExit(main())

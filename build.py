"""Builds the Windows .exe.

    pip install -r requirements-build.txt
    python build.py                       one file, with PyInstaller
    python build.py --folder              a folder instead: starts faster, and
                                          antivirus software tends to mind less
    python build.py --tool nuitka         compiles to C first (slow; needs
                                          Visual Studio 2022 or newer)
    python build.py --tool both

The result is in dist/. Run this on Windows: neither tool builds a Windows
program on another system.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import os
import subprocess
import sys
from pathlib import Path

from core import APP_ID, APP_NAME, APP_VERSION

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT / "assets"
ICON = ASSETS / "app.ico"
VERSION_FILE = ASSETS / "version_info.txt"
DIST = ROOT / "dist"
AUTHOR = "AFKTrim contributors"
ABOUT = "Lightweight companion for low-end PCs and Remote Desktop sessions"
COPYRIGHT = "Copyright (c) 2026 AFKTrim contributors. MIT License."
UNUSED = (  # parts of Python the app never loads
    "unittest", "pydoc", "doctest", "pdb", "sqlite3", "lib2to3", "xmlrpc",
    "tkinter.test", "test")


def version_numbers() -> tuple[int, int, int, int]:
    major, minor, patch = (int(part) for part in APP_VERSION.split("."))
    return major, minor, patch, 0


def version_info() -> str:
    """The details Windows shows under Properties, in PyInstaller's format."""
    numbers = version_numbers()
    texts = {
        "CompanyName": AUTHOR,
        "FileDescription": APP_NAME,
        "FileVersion": APP_VERSION,
        "InternalName": APP_ID,
        "LegalCopyright": COPYRIGHT,
        "OriginalFilename": f"{APP_ID}.exe",
        "ProductName": APP_NAME,
        "ProductVersion": APP_VERSION,
        "Comments": ABOUT,
    }
    rows = "\n".join(
        f"        StringStruct({name!r}, {text!r})," for name, text in texts.items())
    return f"""# UTF-8
# Written by build.py from core/__init__.py. Change the version there.
VSVersionInfo(
  ffi=FixedFileInfo(
    filevers={numbers},
    prodvers={numbers},
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0)
  ),
  kids=[
    StringFileInfo([
      StringTable('040904B0', [
{rows}
      ])
    ]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"""


def pyinstaller_command(folder: bool) -> list[str]:
    command = [
        sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
        "--onedir" if folder else "--onefile", "--noconsole",
        "--name", APP_ID, "--icon", str(ICON), "--version-file", str(VERSION_FILE),
        "--distpath", str(DIST), "--workpath", str(ROOT / "build"),
        "--specpath", str(ROOT / "build"),
        "--noupx",  # packed programs are flagged far more often
        "--hidden-import", "psutil",
        "--add-data", f"{ICON}{os.pathsep}assets",
    ]
    for picture in sorted(ASSETS.glob("*.png")):
        command += ["--add-data", f"{picture}{os.pathsep}assets"]
    for module in UNUSED:
        command += ["--exclude-module", module]
    return [*command, str(ROOT / "main.py")]


def nuitka_command(folder: bool) -> list[str]:
    version = ".".join(map(str, version_numbers()))
    command = [
        sys.executable, "-m", "nuitka",
        "--mode=standalone" if folder else "--mode=onefile",
        "--windows-console-mode=disable", "--enable-plugin=tk-inter",
        "--include-package=core", "--include-package=ui",
        "--include-package=psutil",
        f"--windows-icon-from-ico={ICON}", f"--include-data-files={ICON}=assets/",
        f"--company-name={AUTHOR}", f"--product-name={APP_NAME}",
        f"--file-description={APP_NAME}", f"--copyright={COPYRIGHT}",
        f"--file-version={version}", f"--product-version={version}",
        f"--output-dir={DIST}", f"--output-filename={APP_ID}.exe",
        "--assume-yes-for-downloads",
    ]
    if list(ASSETS.glob("*.png")):
        command.append(f"--include-data-files={ASSETS}/*.png=assets/")
    return [*command, str(ROOT / "main.py")]


def has_psutil(program: Path) -> bool:
    """Is psutil, with its Windows part, really inside what PyInstaller made?"""
    beside = program.parent / "_internal" / "psutil"
    if beside.is_dir():
        return any(beside.glob("_psutil_windows*"))
    from PyInstaller.archive.readers import (  # type: ignore[import-untyped]
        CArchiveReader)

    return any("_psutil_windows" in name for name in CArchiveReader(str(program)).toc)


def check(tool: str) -> str:
    """What is missing for this build, or ''."""
    if sys.platform != "win32":
        return "Run this on Windows"
    if sys.version_info < (3, 10):
        return "Python 3.10 or newer is needed"
    module = "PyInstaller" if tool == "pyinstaller" else "nuitka"
    for name in (module, "psutil"):
        if importlib.util.find_spec(name) is None:
            return f"{name} is missing. Run: pip install -r requirements-build.txt"
    if not ICON.is_file():
        return f"{ICON} is missing"
    return ""


def build(tool: str, folder: bool) -> bool:
    problem = check(tool)
    if problem:
        print(f"Cannot build with {tool}: {problem}", file=sys.stderr)
        return False
    make = pyinstaller_command if tool == "pyinstaller" else nuitka_command
    print(f"Building with {tool}...", flush=True)
    if subprocess.run(make(folder), cwd=ROOT).returncode:
        print(f"{tool} stopped with an error (see above)", file=sys.stderr)
        return False
    if not folder:
        inside = DIST
    else:
        inside = DIST / (APP_ID if tool == "pyinstaller" else "main.dist")
    program = inside / f"{APP_ID}.exe"
    if tool == "pyinstaller" and not has_psutil(program):
        print(
            f"psutil did not get into {program.name}. Run: "
            "pip install -r requirements-build.txt, then build again", file=sys.stderr)
        return False
    data = program.read_bytes()
    if tool == "pyinstaller":
        print("psutil is included")
    print(f"\nDone: {program} ({len(data) / 1024 / 1024:.1f} MB)")
    print(f"SHA-256: {hashlib.sha256(data).hexdigest()}")
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description=f"Build {APP_NAME} for Windows")
    parser.add_argument(
        "--tool", choices=("pyinstaller", "nuitka", "both"), default="pyinstaller")
    parser.add_argument(
        "--folder", action="store_true", help="make a folder instead of one file")
    parser.add_argument(
        "--version-file", action="store_true",
        help="only rewrite assets/version_info.txt")
    options = parser.parse_args()
    VERSION_FILE.write_text(version_info(), "utf-8")
    if options.version_file:
        print(f"Wrote {VERSION_FILE}")
        return 0
    tools = ("pyinstaller", "nuitka") if options.tool == "both" else (options.tool,)
    results = []
    for tool in tools:
        results.append(build(tool, options.folder))
        made = DIST / f"{APP_ID}.exe"
        if len(tools) > 1 and tool == "pyinstaller" and made.is_file():
            made.replace(DIST / f"{APP_ID}-pyinstaller.exe")  # Nuitka is next
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())

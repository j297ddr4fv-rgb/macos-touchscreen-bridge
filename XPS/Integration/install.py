#!/usr/bin/python3
# SPDX-FileCopyrightText: 2026 j297ddr4fv-rgb
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Install only into the existing XPS ms setup. Keep the original launcher for rollback."""

import argparse
import fcntl
import hashlib
import os
import shutil
import subprocess as sp
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ORIGINAL = "ffff8840c20fedf942f88665b1d1aceb8f0706ad89328d314f91725891539db7"
PRE_SDK = "132fbf5f168bf9717c7fa7229e28931eb914d6d03f64a981b02c2d79e6880f5f"
SDK_FILES = ("XPSTouch.swift", "mapping.json", "README.md")
SUPPORT = Path.home() / "Library/Application Support/MacExtendedDisplay"
MS = Path.home() / ".local/bin/ms"
APP = SUPPORT / "XPSTouch"
BACKUP = SUPPORT / ("ms.before-native-touch." + ORIGINAL[:12])
LAUNCHER = ROOT / "Integration/ms"
MANIFEST = "XPSTouch-v4"


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def replace_launcher(source):
    with tempfile.NamedTemporaryFile(dir=MS.parent, delete=False) as f:
        f.write(source.read_bytes())
        tmp = Path(f.name)
    try:
        tmp.chmod(MS.stat().st_mode & 0o777)
        tmp.replace(MS)
    finally:
        tmp.unlink(missing_ok=True)


def valid(path):
    return path.is_file() and not path.is_symlink() and path.owner() == MS.owner()


def verify_layout():
    if MS.is_symlink() or not MS.is_file() or MS.stat().st_uid != os.getuid():
        raise RuntimeError("ms does not belong to this user")
    if not SUPPORT.is_dir() or not (SUPPORT / "display-control").is_file():
        raise RuntimeError("Requires the existing MacExtendedDisplay setup")
    if digest(MS) not in {ORIGINAL, PRE_SDK, digest(LAUNCHER)}:
        raise RuntimeError("ms changed independently. Merge the launcher changes manually.")
    if BACKUP.exists() and (not valid(BACKUP) or digest(BACKUP) != ORIGINAL):
        raise RuntimeError("An unrelated file exists at the backup path")
    if APP.exists() and (APP.is_symlink() or not valid(APP / MANIFEST)):
        raise RuntimeError("Refusing to overwrite an unrelated directory")


def copy_sdk(dest):
    dest.mkdir(mode=0o700)
    for name in SDK_FILES:
        shutil.copy2(ROOT / "SDK" / name, dest / name)


def install_sdk():
    # Purely additive update. Never replace a live helper or its run directory.
    if not valid(APP / MANIFEST) or digest(MS) not in {PRE_SDK, digest(LAUNCHER)}:
        raise RuntimeError("Install the matching XPS bridge first")
    if not valid(BACKUP) or digest(BACKUP) != ORIGINAL:
        raise RuntimeError("Original ms backup missing")
    if any(digest(APP / name) != digest(ROOT / name) for name in
           ("session.py", "bridge.py", "Linux/touch.py", "build/XPSTouch.app/Contents/MacOS/XPSTouch")):
        raise RuntimeError("Installed bridge does not match these sources")
    folder = APP / "SDK"
    if folder.is_symlink():
        raise RuntimeError("Refusing to update a symlink")
    if folder.exists():
        if not folder.is_dir() or any(
            not valid(folder / name) or digest(folder / name) != digest(ROOT / "SDK" / name)
            for name in SDK_FILES
        ):
            raise RuntimeError("An SDK with local edits already exists")
    else:
        with tempfile.TemporaryDirectory(dir=APP, prefix=".sdk-") as d:
            staged = Path(d) / "SDK"
            copy_sdk(staged)
            staged.rename(folder)
    if digest(MS) != digest(LAUNCHER):
        replace_launcher(LAUNCHER)
    print("已安装原始触摸坐标解码器。运行 ms touch sdk 查看路径。")


def install():
    binary = ROOT / "build/XPSTouch.app"
    if not binary.is_dir():
        raise RuntimeError("Run Mac/build.sh first")
    sp.run(["/usr/bin/codesign", "--verify", "--strict", binary], check=True)
    if not BACKUP.exists():
        if digest(MS) != ORIGINAL:
            raise RuntimeError("Backup required")
        with BACKUP.open("xb") as f:
            f.write(MS.read_bytes())
        BACKUP.chmod(0o700)
    if APP.exists() and (APP / "run/requested").exists():
        raise RuntimeError("Use ms touch off before updating")
    with tempfile.TemporaryDirectory(dir=SUPPORT, prefix=".xps-touch-build-") as d:
        stage = Path(d) / "new"
        stage.mkdir(mode=0o700)
        for name in ("bridge.py", "session.py", "input_guard.py", "Linux/touch.py"):
            dest = stage / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / name, dest)
        copy_sdk(stage / "SDK")
        shutil.copytree(binary, stage / "build/XPSTouch.app")
        sp.run(
            ["/usr/bin/codesign", "--verify", "--strict", stage / "build/XPSTouch.app"], check=True
        )
        (stage / MANIFEST).write_text("USB touchscreen helper for XPS-HEVC-60\n")
        if APP.exists():
            APP.rename(Path(d) / "prior")
        try:
            stage.rename(APP)
            replace_launcher(LAUNCHER)
        except BaseException:
            if APP.exists():
                APP.rename(Path(d) / "failed")
            if (Path(d) / "prior").exists():
                (Path(d) / "prior").rename(APP)
            raise
    print("已安装。下次 ms on 会随串流启用触摸，当前串流未改动。")


def restore():
    if not BACKUP.exists() or digest(BACKUP) != ORIGINAL:
        raise RuntimeError("Backup missing")
    if APP.exists():
        sp.run(
            ["/usr/bin/python3", "-IB", APP / "session.py", "stop-quiet"], check=True, timeout=12
        )
    if digest(MS) != ORIGINAL:
        replace_launcher(BACKUP)
    if APP.exists():
        archive = SUPPORT / "XPSTouch.disabled"
        if not archive.exists():
            APP.rename(archive)
    print("已恢复 ms。触摸程序已停用，备份保留。")


def main():
    os.umask(0o077)
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=("check", "install", "sdk", "restore"))
    args = p.parse_args()
    if not SUPPORT.is_dir():
        raise SystemExit("Missing MacExtendedDisplay")
    with (SUPPORT / "control.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        verify_layout()
        if args.action == "check":
            print("ms launcher and support directory OK")
        elif args.action == "sdk":
            install_sdk()
        elif args.action == "install":
            install()
        else:
            restore()


if __name__ == "__main__":
    main()

"""Builds dist/ImmiCasa-x.y.z.exe and dist/ImmiCasa.exe (fixed name for shortcuts).

    python build_exe.py            # bumps the patch version
    python build_exe.py --no-bump  # same version again
    python build_exe.py --console  # keep a console window for debugging
"""

import argparse
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).parent
VERSION = ROOT / "version.py"


def make_way(stable: Path) -> None:
    """A running .exe can be renamed, not replaced. While it is starting it can be neither, so it is tried for a while."""
    for wait in (*[1] * 20, None):
        try:
            return stable.unlink(missing_ok=True)
        except OSError:
            try:
                stable.rename(stable.with_name(f"ImmiCasa.old-{int(time.time())}.exe"))
                return
            except OSError:
                if wait is None:
                    raise
                time.sleep(wait)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-bump", action="store_true")
    ap.add_argument("--console", action="store_true")
    args = ap.parse_args()
    version = re.search(r'"([^"]+)"', VERSION.read_text(encoding="utf-8")).group(1)
    if not args.no_bump:
        numbers, _, suffix = version.partition("-")               # "0.58.1-qol" bumps to "0.58.2-qol"
        major, minor, patch = map(int, numbers.split("."))
        version = f"{major}.{minor}.{patch + 1}" + (f"-{suffix}" if suffix else "")
        VERSION.write_text(f'__version__ = "{version}"\n', encoding="utf-8")
    subprocess.check_call([sys.executable, "make_icon.py"], cwd=ROOT)
    subprocess.check_call([sys.executable, "-m", "PyInstaller", "--noconfirm", "--log-level", "WARN", "ImmiCasa.spec"],
                          cwd=ROOT, env=dict(os.environ, IMMICHASA_CONSOLE="1" if args.console else "0"),
                          creationflags=subprocess.BELOW_NORMAL_PRIORITY_CLASS)      # keep the PC responsive
    exe, stable = ROOT / "dist" / f"ImmiCasa-{version}.exe", ROOT / "dist" / "ImmiCasa.exe"
    for old in stable.parent.glob("ImmiCasa.old-*.exe"):
        try:
            old.unlink()
        except OSError:
            pass                        # still running
    make_way(stable)
    shutil.copy2(exe, stable)
    print(f"Built {exe.name} ({exe.stat().st_size / 1e6:.0f} MB) and {stable.name}")


if __name__ == "__main__":
    main()

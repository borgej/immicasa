# PyInstaller build description. Run through build_exe.py.
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, SPECPATH)
from core import credits  # noqa: E402

version = re.search(r'"([^"]+)"', Path("version.py").read_text(encoding="utf-8")).group(1)
a = Analysis(["main.py"], datas=[("ImmiCasa.ico", "."), ("ui/norsk.qm", "ui"), ("ui/shaders/*.qsb", "ui/shaders"), ("licenses/*.txt", "licenses")],
             # Fetched when the user turns on the search for faces (core/parts.py), with what they need of Python
             hiddenimports=["_wmi", "ast", "ctypes", "datetime", "inspect", "numbers", "pickle", "platform", "secrets", "sysconfig", "textwrap", "timeit",
                            "unittest", "uuid", "zipfile"],
             excludes=["numpy", "onnxruntime", "tkinter", "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtWebEngineCore", "PySide6.QtPdf"])
# PyInstaller takes every plugin of Qt. The keyboard on the screen is GPL only, which does not go with the license of the app, and it is
# all that needs Qml and Quick. Nothing here reads PDF files.
UNWANTED = re.compile(r"VirtualKeyboard|Qt6Qml|Qt6Quick|Qt6Pdf|qpdf\.", re.I)
a.binaries = [b for b in a.binaries if not UNWANTED.search(b[0])]
assert not [d for d in a.datas if UNWANTED.search(d[0])]
# The licenses of the libraries that came along. One without stops the build
made = Path(workpath) / credits.PACKAGES
credits.write([m[0] for m in a.pure] + ["PyInstaller"], made)
a.datas.append((f"licenses/{credits.PACKAGES}", str(made), "DATA"))
pyz = PYZ(a.pure)
# The same app without its libraries. It is unpacked beside them when the user opens pictures from Explorer (core/opener.py)
quick = EXE(pyz, a.scripts, exclude_binaries=True, name="quick", icon="ImmiCasa.ico", console=False, upx=False)
exe = EXE(pyz, a.scripts, a.binaries, a.datas + [("quick.exe", quick.name, "DATA")], name=f"ImmiCasa-{version}", icon="ImmiCasa.ico",
          console=os.environ.get("IMMICHASA_CONSOLE") == "1", upx=False)

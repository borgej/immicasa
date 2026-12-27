# PyInstaller build description. Run through build_exe.py.
import os
import re
from pathlib import Path

version = re.search(r'"([^"]+)"', Path("version.py").read_text(encoding="utf-8")).group(1)
a = Analysis(["main.py"], datas=[("ImmiCasa.ico", "."), ("ui/norsk.qm", "ui"), ("ui/shaders/*.qsb", "ui/shaders")],
             # Fetched when the user turns on the search for faces (core/parts.py), with what they need of Python
             hiddenimports=["_wmi", "ast", "ctypes", "datetime", "inspect", "numbers", "pickle", "platform", "secrets", "sysconfig", "textwrap", "timeit",
                            "unittest", "uuid", "zipfile"],
             excludes=["numpy", "onnxruntime", "tkinter", "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtWebEngineCore", "PySide6.QtPdf"])
pyz = PYZ(a.pure)
# The same app without its libraries. It is unpacked beside them when the user opens pictures from Explorer (core/opener.py)
quick = EXE(pyz, a.scripts, exclude_binaries=True, name="quick", icon="ImmiCasa.ico", console=False, upx=False)
exe = EXE(pyz, a.scripts, a.binaries, a.datas + [("quick.exe", quick.name, "DATA")], name=f"ImmiCasa-{version}", icon="ImmiCasa.ico",
          console=os.environ.get("IMMICHASA_CONSOLE") == "1", upx=False)

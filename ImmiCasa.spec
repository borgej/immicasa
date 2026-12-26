# PyInstaller build description. Run through build_exe.py.
import os
import re
from pathlib import Path

version = re.search(r'"([^"]+)"', Path("version.py").read_text(encoding="utf-8")).group(1)
a = Analysis(["main.py"], datas=[("ImmiCasa.ico", "."), ("ui/norsk.qm", "ui"), ("ui/shaders/*.qsb", "ui/shaders")],
             excludes=["tkinter", "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtWebEngineCore", "PySide6.QtPdf"])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, a.binaries, a.datas, name=f"ImmiCasa-{version}", icon="ImmiCasa.ico",
          console=os.environ.get("IMMICHASA_CONSOLE") == "1", upx=False)

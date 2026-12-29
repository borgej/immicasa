"""What others have made that the app uses: names, licenses and the words that are to go with it."""

from __future__ import annotations

import json
import sys
from dataclasses import asdict, dataclass
from importlib import metadata
from pathlib import Path

from core.language import tr

TEXTS = Path(__file__).parents[1] / "licenses"
PACKAGES = "packages.json"                      # made when the app is built (ImmiCasa.spec), of what is really in it
QT = "pyside6", "shiboken6"                     # told about by hand
SHORT = {"pyinstaller": "GPL-2.0, with an exception for the apps it makes", "colorama": "BSD-3-Clause"}      # where the package says it in another way
BAR = "\n\n" + "=" * 40 + "\n\n"
RELINK = """ImmiCasa uses Qt and Qt for Python under the GNU Lesser General Public License, version 3. \
The license, and the GNU General Public License that it builds on, are below. Nothing has been changed in Qt.

The source of Qt: https://download.qt.io/official_releases/qt/
The source of Qt for Python: https://download.qt.io/official_releases/QtForPython/

You may use ImmiCasa with another edition of Qt: get the source of ImmiCasa, install the edition of PySide6 that you want, \
and run "python main.py" or "python build_exe.py"."""


@dataclass(frozen=True)
class Credit:
    name: str
    license: str
    url: str
    text: str = ""                              # empty: it is not in the app, and has its terms where it comes from
    use: str = ""
    version: str = ""


def _license(found: metadata.PackageMetadata, name: str) -> str:
    kinds = [c.split("::")[-1].strip() for c in found.get_all("Classifier") or () if c.startswith("License ::")]
    said = (found.get("License") or "").strip()
    return SHORT.get(name.lower()) or found.get("License-Expression") or (said if said and len(said) < 60 and "\n" not in said else "") or ", ".join(kinds)


def _url(found: metadata.PackageMetadata) -> str:
    links = dict(line.split(", ", 1) for line in found.get_all("Project-URL") or () if ", " in line)
    return next((links[k] for k in ("Homepage", "Source", "Repository", "Source Code") if k in links), None) or found.get("Home-page") or next(iter(links.values()), "")


def packages(modules) -> list[Credit]:
    """Those the modules came with. One without a license, or without its words, is an error: the app is not to be given away like that."""
    owners, got = metadata.packages_distributions(), {}
    for module in {m.split(".")[0] for m in modules}:
        for name in owners.get(module, ()):
            if name.lower().startswith(QT) or name in got:
                continue
            dist = metadata.distribution(name)
            files = [f for f in dist.files or () if ".dist-info" in f.parts[0] and any(w in f.name.upper() for w in ("LICEN", "COPYING", "NOTICE"))]
            words = BAR.join(f.locate().read_text(encoding="utf-8").strip() for f in sorted(files, key=str))
            kind, url = _license(dist.metadata, name), _url(dist.metadata)
            if not (words and kind and url):
                raise LookupError(f"{name} does not say what its license is")
            got[name] = Credit(dist.metadata["Name"], kind, url, words, version=dist.version)
    return sorted(got.values(), key=lambda c: c.name.lower())


def write(modules, to: Path) -> None:
    to.write_text(json.dumps([asdict(c) for c in packages(modules)], ensure_ascii=False), encoding="utf-8")


def _words(*names: str) -> str:
    return BAR.join((TEXTS / f"{name}.txt").read_text(encoding="utf-8").strip() for name in names)


def everyone() -> list[Credit]:
    """In the app first, and then what is fetched when it is wanted."""
    import PySide6
    ready = TEXTS / PACKAGES
    small = [Credit(**c) for c in json.loads(ready.read_text(encoding="utf-8"))] if ready.exists() else packages(["httpx", "httpcore", "h11", "anyio", "idna", "certifi"])
    return [
        Credit("Qt for Python (PySide6)", "LGPL-3.0", "https://doc.qt.io/qtforpython-6/", RELINK + BAR + _words("lgpl-3.0", "gpl-3.0"), tr("Vinduer, knapper, bilder og utskrift."), PySide6.__version__),
        Credit("FFmpeg", "LGPL-2.1-or-later", "https://ffmpeg.org/", _words("ffmpeg", "lgpl-2.1"), tr("Avspilling av video. Følger med Qt.")),
        Credit(tr("Deler fra andre i Qt"), tr("Flere åpne lisenser"), "https://doc.qt.io/qt-6/licenses-used-in-qt.html", _words("qt-parts"), tr("Blant annet bildeformater, skrift og komprimering.")),
        Credit("Python", "PSF-2.0", "https://www.python.org/", _words("python"), tr("Språket appen er skrevet i, og det Python har med seg."), sys.version.split()[0]),
        *small,
        Credit("InsightFace", tr("Bare ikke-kommersiell forskning"), "https://github.com/deepinsight/insightface#license", use=tr("Modellene som finner og kjenner igjen ansikter.")),
        Credit("SigLIP2", "Apache-2.0", "https://huggingface.co/timm/ViT-B-16-SigLIP2", use=tr("Modellene som søker etter det som er i bildene.")),
        Credit("PP-OCRv6", "Apache-2.0", "https://huggingface.co/PaddlePaddle", use=tr("Modellene som leser tekst i bilder.")),
        Credit("ONNX Runtime", "MIT", "https://onnxruntime.ai/", use=tr("Kjører modellene på PC-en.")),
        Credit("NumPy", "BSD-3-Clause", "https://numpy.org/", use=tr("Regner for modellene.")),
        Credit("OpenStreetMap", "ODbL-1.0", "https://www.openstreetmap.org/copyright", use=tr("Kartet og stedssøket."))]

"""What the app keeps on this PC, and how much room it takes. Qt-free."""

from __future__ import annotations

import contextlib
import os
from pathlib import Path

# The folders and files of each kind, from the data folder. What is in none of them is the rest.
KINDS = {"thumbs": "thumbs", "library": "library.db", "content": "content", "faces": "faces", "text": "text", "map": "map", "program": "program"}
REST = "rest"


def _size(folder: str, stopped) -> int:
    total, left = 0, [folder]
    while left and not stopped():
        with contextlib.suppress(OSError), os.scandir(left.pop()) as found:
            for f in found:
                with contextlib.suppress(OSError):          # it went away meanwhile
                    if f.is_dir(follow_symlinks=False):
                        left.append(f.path)
                    else:
                        total += f.stat(follow_symlinks=False).st_size
    return total


def measure(home: Path, stopped=lambda: False) -> dict[str, int]:
    """Bytes of each kind."""
    sizes = dict.fromkeys([*KINDS, REST], 0)
    folders = {name: kind for kind, name in KINDS.items()}
    with contextlib.suppress(FileNotFoundError), os.scandir(home) as found:
        for f in found:
            with contextlib.suppress(OSError):
                # library.db-wal and -shm belong to the library. So does a damaged one that was kept
                kind = folders.get(f.name) or ("library" if f.name.startswith("library.db-") or f.name.endswith(".damaged") else REST)
                # what the folder says about the size of a file that is open may be old
                sizes[kind] += _size(f.path, stopped) if f.is_dir(follow_symlinks=False) else os.stat(f.path).st_size
    return sizes

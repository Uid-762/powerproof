"""Project paths and small runtime helpers."""

from __future__ import annotations

import os
from pathlib import Path


def repo_root() -> Path:
    """Return the repository root.

    The package is installed editable during development.  Keep data next to
    the repository rather than inside site-packages so downloaded datasheets
    and review notes remain inspectable.
    """

    env = os.environ.get("POWERPROOF_ROOT")
    if env:
        return Path(env).expanduser().resolve()
    # src/powerproof/config.py -> parents[2] == repo root
    return Path(__file__).resolve().parents[2]


def data_dir() -> Path:
    return Path(os.environ.get("POWERPROOF_DATA_DIR", repo_root() / "data")).resolve()


def kb_dir() -> Path:
    path = data_dir() / "kb"
    path.mkdir(parents=True, exist_ok=True)
    return path


def datasheet_dir() -> Path:
    path = data_dir() / "datasheets"
    path.mkdir(parents=True, exist_ok=True)
    return path


def cache_dir() -> Path:
    path = Path(os.environ.get("POWERPROOF_CACHE_DIR", repo_root() / ".cache")).resolve()
    path.mkdir(parents=True, exist_ok=True)
    return path


def db_path() -> Path:
    return kb_dir() / "powerproof.sqlite3"


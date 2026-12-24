"""Part registry loaded from data/parts/parts.yaml."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from ..config import data_dir
from ..models import PartSource, Topology


def _registry_path() -> Path:
    return data_dir() / "parts" / "parts.yaml"


def load_registry(path: str | Path | None = None) -> dict[str, PartSource]:
    target = Path(path).expanduser().resolve() if path else _registry_path()
    if not target.exists():
        raise FileNotFoundError(f"part registry not found: {target}")
    payload: dict[str, Any] = yaml.safe_load(target.read_text(encoding="utf-8")) or {}
    full: dict[str, PartSource] = {}
    for name, row in (payload.get("parts") or {}).items():
        full[str(name)] = PartSource(
            name=str(name),
            manufacturer=str(row.get("manufacturer", "unknown")),
            datasheet_url=row.get("datasheet_url"),
            product_url=row.get("product_url"),
            lcsc=row.get("lcsc"),
            aliases=[str(x) for x in row.get("aliases", [])],
        )
    return full


def find_part(name: str, registry: dict[str, PartSource] | None = None) -> PartSource:
    registry = registry or load_registry()
    wanted = name.strip().lower()
    for part in registry.values():
        if part.name.lower() == wanted or wanted in {a.lower() for a in part.aliases}:
            return part
    raise KeyError(f"part not found in registry: {name}")


"""Download and hash datasheets with provenance."""

from __future__ import annotations

import hashlib
import json
import mimetypes
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import httpx

from ..config import datasheet_dir
from ..models import PartSource
from .resolver import USER_AGENT, resolve_datasheet_url


@dataclass(frozen=True)
class DownloadedDatasheet:
    part: str
    url: str
    path: Path
    sha256: str
    bytes: int
    content_type: str | None
    provenance: str
    fetched_at: str


def _safe_name(part: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", part)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


async def download_datasheet(
    part: PartSource,
    *,
    url: str | None = None,
    file: str | Path | None = None,
    force: bool = False,
    allow_web_search: bool = True,
) -> DownloadedDatasheet:
    target_dir = datasheet_dir() / _safe_name(part.name)
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / f"{_safe_name(part.name)}.pdf"
    provenance = "user-provided file"
    source_url = url or part.datasheet_url or ""

    if file:
        source = Path(file).expanduser().resolve()
        if not source.exists():
            raise FileNotFoundError(source)
        if not source.read_bytes().startswith(b"%PDF"):
            raise ValueError(f"not a PDF: {source}")
        target.write_bytes(source.read_bytes())
        source_url = str(source)
    elif target.exists() and not force:
        pass
    else:
        if url:
            source_url = url
            provenance = "explicit --url"
        else:
            source_url, provenance = await resolve_datasheet_url(part, allow_web_search=allow_web_search)
        headers = {
            "User-Agent": USER_AGENT,
            "Accept": "application/pdf,application/octet-stream;q=0.9,*/*;q=0.8",
        }
        async with httpx.AsyncClient(timeout=120.0, follow_redirects=True, headers=headers) as client:
            response = await client.get(source_url)
            response.raise_for_status()
            data = response.content
            content_type = response.headers.get("content-type")
            if not data.startswith(b"%PDF"):
                # Some manufacturer portals return an HTML landing page.
                raise ValueError(
                    f"resolved URL did not return a PDF (content-type={content_type!r}): {source_url}"
                )
            target.write_bytes(data)

    if not target.exists():
        raise RuntimeError(f"download did not produce {target}")
    data = target.read_bytes()
    if not data.startswith(b"%PDF"):
        raise ValueError(f"downloaded file is not a PDF: {target}")
    digest = _sha256(target)
    fetched_at = datetime.now(timezone.utc).isoformat()
    provenance_data = {
        "part": part.name,
        "manufacturer": part.manufacturer,
        "lcsc": part.lcsc,
        "source_url": source_url,
        "provenance": provenance,
        "fetched_at": fetched_at,
        "sha256": digest,
        "bytes": len(data),
        "content_type": None,
    }
    (target_dir / "provenance.json").write_text(
        json.dumps(provenance_data, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return DownloadedDatasheet(
        part=part.name,
        url=source_url,
        path=target,
        sha256=digest,
        bytes=len(data),
        content_type=None,
        provenance=provenance,
        fetched_at=fetched_at,
    )


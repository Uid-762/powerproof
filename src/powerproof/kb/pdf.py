"""Page-aware PDF extraction."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import pymupdf as fitz  # PyMuPDF


@dataclass(frozen=True)
class PageText:
    page: int
    text: str


@dataclass(frozen=True)
class TextChunk:
    page: int
    seq: int
    text: str
    section: str | None


def _normalise(text: str) -> str:
    text = text.replace("\u00a0", " ").replace("\u200b", "")
    text = re.sub(r"-\n(?=[a-z])", "", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def extract_pages(pdf_path: str | Path) -> list[PageText]:
    path = Path(pdf_path)
    pages: list[PageText] = []
    with fitz.open(path) as doc:
        if doc.needs_pass:
            raise ValueError(f"PDF is password protected: {path}")
        for index, page in enumerate(doc, start=1):
            text = _normalise(page.get_text("text", sort=True))
            pages.append(PageText(page=index, text=text))
    return pages


_SECTION_PATTERNS = [
    r"absolute maximum ratings?",
    r"recommended operating conditions?",
    r"electrical characteristics",
    r"thermal information",
    r"pin functions?",
    r"application information",
    r"detailed description",
    r"layout",
    r"typical application",
    r"reference design",
]


def _detect_section(text: str) -> str | None:
    head = "\n".join(text.splitlines()[:12]).lower()
    for pattern in _SECTION_PATTERNS:
        if re.search(pattern, head, re.I):
            return re.search(pattern, head, re.I).group(0)  # type: ignore[union-attr]
    return None


def chunk_pages(
    pages: list[PageText],
    *,
    max_chars: int = 1400,
    overlap: int = 180,
) -> list[TextChunk]:
    chunks: list[TextChunk] = []
    seq = 0
    for page in pages:
        section = _detect_section(page.text)
        text = page.text.strip()
        if not text:
            continue
        if len(text) <= max_chars:
            seq += 1
            chunks.append(TextChunk(page=page.page, seq=seq, text=text, section=section))
            continue
        start = 0
        while start < len(text):
            end = min(len(text), start + max_chars)
            if end < len(text):
                # Prefer a sentence/paragraph boundary.
                boundary = max(text.rfind("\n", start, end), text.rfind(". ", start, end))
                if boundary > start + max_chars // 2:
                    end = boundary + 1
            piece = text[start:end].strip()
            if piece:
                seq += 1
                chunks.append(TextChunk(page=page.page, seq=seq, text=piece, section=section))
            start = max(end - overlap, start + 1)
    return chunks


def page_quote(text: str, needle: str, width: int = 260) -> str:
    index = text.lower().find(needle.lower())
    if index < 0:
        return text[:width].strip()
    start = max(0, index - width // 2)
    end = min(len(text), index + len(needle) + width // 2)
    return " ".join(text[start:end].split())


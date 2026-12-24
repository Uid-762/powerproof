"""Small helper for citation-bearing retrieval."""

from __future__ import annotations

from .store import KnowledgeStore, SearchHit


def search(query: str, *, part: str | None = None, limit: int = 8, store: KnowledgeStore | None = None) -> list[SearchHit]:
    store = store or KnowledgeStore()
    return store.search(query, part=part, limit=limit)


def format_hits(hits: list[SearchHit]) -> str:
    if not hits:
        return "No matching datasheet chunks."
    blocks: list[str] = []
    for index, hit in enumerate(hits, start=1):
        snippet = " ".join(hit.text.split())
        if len(snippet) > 900:
            snippet = snippet[:900] + "..."
        blocks.append(
            f"[{index}] {hit.citation}\n"
            f"Section: {hit.section or 'n/a'}\n"
            f"{snippet}\n"
        )
    return "\n".join(blocks)


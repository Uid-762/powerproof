"""Resolve official datasheet URLs.

The curated registry is the primary source.  The resolver can also inspect a
manufacturer product page for PDF links and, as a last resort, query a
DuckDuckGo HTML result page.  It never invents a datasheet URL.
"""

from __future__ import annotations

import re
from typing import Iterable
from urllib.parse import quote_plus, urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

from ..models import PartSource


USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0 Safari/537.36 PowerProof/0.1"
)


def _looks_like_pdf(url: str) -> bool:
    return ".pdf" in urlparse(url).path.lower() or "datasheet" in url.lower()


def _pdf_links(html: str, base_url: str) -> list[str]:
    soup = BeautifulSoup(html, "html.parser")
    links: list[str] = []
    for anchor in soup.find_all("a", href=True):
        url = urljoin(base_url, anchor["href"])
        if _looks_like_pdf(url):
            links.append(url)
    # TI product pages often put the datasheet in a meta/link tag or a
    # `lit/ds/symlink` URL inside inline JSON.
    for match in re.findall(r"https?://[^\"'<> ]+?lit/ds/symlink/[^\"'<> ]+?\.pdf", html, re.I):
        links.append(match)
    for match in re.findall(r"/lit/ds/symlink/[^\"'<> ]+?\.pdf", html, re.I):
        links.append(urljoin(base_url, match))
    deduped: list[str] = []
    for link in links:
        clean = link.replace("\\/", "/").replace("\\u002F", "/")
        if clean not in deduped:
            deduped.append(clean)
    return deduped


def _rank_pdf_links(links: Iterable[str]) -> list[str]:
    def score(url: str) -> tuple[int, int]:
        low = url.lower()
        # Prefer official datasheet paths over eval-board/user guides.
        return (
            0 if "datasheet" in low or "/lit/ds/" in low or "symlink" in low else 1,
            len(url),
        )

    return sorted(set(links), key=score)


async def resolve_datasheet_url(part: PartSource, *, allow_web_search: bool = True) -> tuple[str, str]:
    """Return ``(url, provenance)`` for a part datasheet.

    The caller receives a provenance string so the KB can record how the URL
    was discovered.  A curated URL is never silently replaced.
    """

    if part.datasheet_url:
        return part.datasheet_url, "curated registry"

    headers = {"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml,application/pdf"}
    async with httpx.AsyncClient(timeout=45.0, follow_redirects=True, headers=headers) as client:
        if part.product_url:
            response = await client.get(part.product_url)
            response.raise_for_status()
            links = _rank_pdf_links(_pdf_links(response.text, str(response.url)))
            if links:
                return links[0], f"product page {response.url}"

        if not allow_web_search:
            raise RuntimeError(
                f"no datasheet URL found for {part.name}; add datasheet_url to the registry"
            )

        # DuckDuckGo's HTML endpoint is a low-cost discovery fallback.  The
        # result is still verified by downloading and hashing the PDF.
        query = f"{part.name} {part.manufacturer} datasheet filetype:pdf"
        search_url = f"https://html.duckduckgo.com/html/?q={quote_plus(query)}"
        response = await client.get(search_url)
        response.raise_for_status()
        links = []
        soup = BeautifulSoup(response.text, "html.parser")
        for anchor in soup.select("a.result__a[href]"):
            href = urljoin(str(response.url), anchor["href"])
            if "duckduckgo.com/l/" in href:
                # DDG redirect links carry the target in uddg=.
                match = re.search(r"[?&]uddg=([^&]+)", href)
                if match:
                    from urllib.parse import unquote

                    href = unquote(match.group(1))
            if href.lower().endswith(".pdf") or "datasheet" in href.lower():
                links.append(href)
        links = _rank_pdf_links(links)
        if links:
            return links[0], "DuckDuckGo HTML result"
    raise RuntimeError(
        f"no datasheet URL found for {part.name}; provide --url or update the registry"
    )


"""SQLite-backed datasheet knowledge base with FTS5 retrieval."""

from __future__ import annotations

import json
import re
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Iterator

from ..config import db_path
from ..models import PartFacts, PartProfile
from .pdf import PageText, TextChunk, chunk_pages


@dataclass(frozen=True)
class DocumentInfo:
    id: int
    part: str
    url: str
    path: str
    sha256: str
    fetched_at: str
    pages: int


@dataclass(frozen=True)
class SearchHit:
    part: str
    page: int
    text: str
    section: str | None
    score: float
    citation: str


class KnowledgeStore:
    def __init__(self, path: str | Path | None = None):
        self.path = Path(path).expanduser().resolve() if path else db_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._fts = True
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path)
        try:
            conn.row_factory = sqlite3.Row
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS documents (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    part TEXT NOT NULL,
                    url TEXT NOT NULL,
                    path TEXT NOT NULL,
                    sha256 TEXT NOT NULL UNIQUE,
                    fetched_at TEXT NOT NULL,
                    pages INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS chunks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    document_id INTEGER NOT NULL,
                    part TEXT NOT NULL,
                    page_no INTEGER NOT NULL,
                    seq INTEGER NOT NULL,
                    section TEXT,
                    text TEXT NOT NULL,
                    FOREIGN KEY(document_id) REFERENCES documents(id)
                );
                CREATE INDEX IF NOT EXISTS idx_chunks_part ON chunks(part);
                CREATE TABLE IF NOT EXISTS facts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    document_id INTEGER NOT NULL,
                    part TEXT NOT NULL,
                    key TEXT NOT NULL,
                    value TEXT NOT NULL,
                    unit TEXT,
                    page_no INTEGER,
                    section TEXT,
                    quote TEXT,
                    confidence TEXT NOT NULL,
                    FOREIGN KEY(document_id) REFERENCES documents(id)
                );
                """
            )
            try:
                conn.execute(
                    "CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(text, part UNINDEXED, page_no UNINDEXED, chunk_id UNINDEXED)"
                )
            except sqlite3.OperationalError:
                self._fts = False

    def upsert_document(
        self,
        *,
        part: str,
        url: str,
        path: str | Path,
        sha256: str,
        pages: list[PageText],
        fetched_at: str | None = None,
    ) -> DocumentInfo:
        fetched_at = fetched_at or datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM documents WHERE sha256 = ?", (sha256,)).fetchone()
            if row:
                return DocumentInfo(
                    id=int(row["id"]),
                    part=str(row["part"]),
                    url=str(row["url"]),
                    path=str(row["path"]),
                    sha256=str(row["sha256"]),
                    fetched_at=str(row["fetched_at"]),
                    pages=int(row["pages"]),
                )
            cur = conn.execute(
                "INSERT INTO documents(part,url,path,sha256,fetched_at,pages) VALUES(?,?,?,?,?,?)",
                (part, url, str(path), sha256, fetched_at, len(pages)),
            )
            document_id = int(cur.lastrowid)
            chunks = chunk_pages(pages)
            for chunk in chunks:
                cur = conn.execute(
                    "INSERT INTO chunks(document_id,part,page_no,seq,section,text) VALUES(?,?,?,?,?,?)",
                    (document_id, part, chunk.page, chunk.seq, chunk.section, chunk.text),
                )
                chunk_id = int(cur.lastrowid)
                if self._fts:
                    conn.execute(
                        "INSERT INTO chunks_fts(text,part,page_no,chunk_id) VALUES(?,?,?,?)",
                        (chunk.text, part, chunk.page, chunk_id),
                    )
            return DocumentInfo(
                id=document_id,
                part=part,
                url=url,
                path=str(path),
                sha256=sha256,
                fetched_at=fetched_at,
                pages=len(pages),
            )

    def list_documents(self) -> list[DocumentInfo]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM documents ORDER BY part, fetched_at DESC").fetchall()
        return [
            DocumentInfo(
                id=int(row["id"]),
                part=str(row["part"]),
                url=str(row["url"]),
                path=str(row["path"]),
                sha256=str(row["sha256"]),
                fetched_at=str(row["fetched_at"]),
                pages=int(row["pages"]),
            )
            for row in rows
        ]

    def _latest_document_id(self, part: str) -> int | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT id FROM documents WHERE part = ? ORDER BY fetched_at DESC, id DESC LIMIT 1",
                (part,),
            ).fetchone()
        return int(row["id"]) if row else None

    def search(self, query: str, *, part: str | None = None, limit: int = 8) -> list[SearchHit]:
        query = query.strip()
        if not query:
            return []
        terms = [re.sub(r"[^\w\u4e00-\u9fff+-]+", " ", term).strip() for term in re.split(r"\s+", query)]
        terms = [term for term in terms if term]
        if not terms:
            return []
        with self._connect() as conn:
            if self._fts:
                fts_query = " OR ".join(f'"{term}"' for term in terms)
                sql = (
                    "SELECT c.part, c.page_no, c.text, c.section, "
                    "bm25(chunks_fts) AS score, d.url, d.sha256, d.path "
                    "FROM chunks_fts f JOIN chunks c ON c.id = f.chunk_id "
                    "JOIN documents d ON d.id = c.document_id "
                    "WHERE chunks_fts MATCH ? "
                    "AND d.id = (SELECT d2.id FROM documents d2 WHERE d2.part = c.part "
                    "ORDER BY d2.fetched_at DESC, d2.id DESC LIMIT 1)"
                )
                params: list[object] = [fts_query]
                if part:
                    sql += " AND c.part = ?"
                    params.append(part)
                sql += " ORDER BY score LIMIT ?"
                params.append(limit)
                try:
                    rows = conn.execute(sql, params).fetchall()
                except sqlite3.OperationalError:
                    rows = []
            else:
                rows = []
            if not rows:
                sql = (
                    "SELECT c.part, c.page_no, c.text, c.section, 0.0 AS score, "
                    "d.url, d.sha256, d.path "
                    "FROM chunks c JOIN documents d ON d.id = c.document_id "
                    "WHERE (" + " OR ".join("lower(c.text) LIKE ?" for _ in terms) + ") "
                    "AND d.id = (SELECT d2.id FROM documents d2 WHERE d2.part = c.part "
                    "ORDER BY d2.fetched_at DESC, d2.id DESC LIMIT 1)"
                )
                params = [f"%{term.lower()}%" for term in terms]
                if part:
                    sql += " AND c.part = ?"
                    params.append(part)
                sql += " ORDER BY c.page_no LIMIT ?"
                params.append(limit)
                rows = conn.execute(sql, params).fetchall()
        return [
            SearchHit(
                part=str(row["part"]),
                page=int(row["page_no"]),
                text=str(row["text"]),
                section=row["section"],
                score=float(row["score"] or 0.0),
                citation=f"{row['part']} datasheet p.{row['page_no']} ({row['url']})",
            )
            for row in rows
        ]

    def add_facts(self, part: str, facts: Iterable[PartFacts]) -> int:
        document_id = self._latest_document_id(part)
        if document_id is None:
            raise KeyError(f"no indexed document for part {part}")
        count = 0
        with self._connect() as conn:
            conn.execute("DELETE FROM facts WHERE part = ?", (part,))
            for fact in facts:
                conn.execute(
                    "INSERT INTO facts(document_id,part,key,value,unit,page_no,section,quote,confidence) "
                    "VALUES(?,?,?,?,?,?,?,?,?)",
                    (
                        document_id,
                        part,
                        fact.key,
                        fact.value,
                        fact.unit,
                        fact.page,
                        fact.section,
                        fact.quote,
                        fact.confidence,
                    ),
                )
                count += 1
        return count

    def facts(self, part: str) -> list[PartFacts]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM facts WHERE part = ? ORDER BY id",
                (part,),
            ).fetchall()
        return [
            PartFacts(
                key=str(row["key"]),
                value=str(row["value"]),
                unit=row["unit"],
                page=row["page_no"],
                section=row["section"],
                quote=row["quote"],
                confidence=row["confidence"],
            )
            for row in rows
        ]

    def stats(self) -> dict[str, int]:
        with self._connect() as conn:
            docs = conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
            chunks = conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
            facts = conn.execute("SELECT COUNT(*) FROM facts").fetchone()[0]
        return {"documents": int(docs), "chunks": int(chunks), "facts": int(facts)}


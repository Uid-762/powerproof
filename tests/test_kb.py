from powerproof.kb.pdf import PageText, chunk_pages
from powerproof.kb.extract import build_profile
from powerproof.kb.registry import find_part
from powerproof.kb.store import KnowledgeStore


def test_chunk_pages_preserves_page_numbers():
    pages = [PageText(page=7, text="A" * 50), PageText(page=8, text="B" * 50)]
    chunks = chunk_pages(pages, max_chars=20, overlap=5)
    assert chunks
    assert {chunk.page for chunk in chunks} == {7, 8}


def test_store_search_is_citation_bearing(tmp_path):
    store = KnowledgeStore(tmp_path / "kb.sqlite3")
    pages = [
        PageText(
            page=4,
            text="Recommended Operating Conditions VIN input voltage range 4.5 17 V. "
            "The reference voltage is 0.768 V.",
        )
    ]
    store.upsert_document(
        part="TESTPART",
        url="https://example.invalid/ds.pdf",
        path=tmp_path / "ds.pdf",
        sha256="a" * 64,
        pages=pages,
    )
    hits = store.search("reference voltage", part="TESTPART")
    assert hits
    assert hits[0].page == 4
    assert "TESTPART datasheet p.4" in hits[0].citation


def test_store_is_idempotent_for_same_hash(tmp_path):
    store = KnowledgeStore(tmp_path / "kb.sqlite3")
    pages = [PageText(page=1, text="test")]
    first = store.upsert_document(
        part="X",
        url="https://example.invalid/x.pdf",
        path=tmp_path / "x.pdf",
        sha256="b" * 64,
        pages=pages,
    )
    second = store.upsert_document(
        part="X",
        url="https://example.invalid/x.pdf",
        path=tmp_path / "x.pdf",
        sha256="b" * 64,
        pages=pages,
    )
    assert first.id == second.id


def test_curated_profile_keeps_page_evidence():
    source = find_part("TPS54331")
    profile = build_profile(source, [])
    assert profile.package == "SOIC-8 PowerPAD (DDA)"
    ref = next(fact for fact in profile.facts if fact.key == "reference_voltage")
    assert ref.value == "0.8 V"
    assert ref.page == 10
    assert ref.quote


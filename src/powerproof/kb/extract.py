"""Deterministic, citation-first datasheet fact extraction.

This is intentionally conservative: a regex hit is stored with its page,
quote and confidence.  A model may later refine a ``PartProfile``, but it must
not replace missing facts with unquoted guesses.
"""

from __future__ import annotations

import re
from typing import Iterable

import yaml

from ..config import data_dir
from ..models import PartFacts, PartProfile, PartSource, Topology
from .pdf import PageText, page_quote


_KEY_PATTERNS: list[tuple[str, str, str | None]] = [
    ("input_voltage", r"(?:input voltage|VIN|V\s*IN)\s*[:\-]?\s*([0-9.]+\s*(?:V|mV))", "V"),
    ("output_voltage", r"(?:output voltage|VOUT|V\s*OUT)\s*[:\-]?\s*([0-9.]+\s*(?:V|mV))", "V"),
    ("output_current", r"(?:output current|IOUT|I\s*OUT)\s*[:\-]?\s*([0-9.]+\s*(?:A|mA))", "A"),
    ("switching_frequency", r"(?:switching frequency|f\s*SW|FSW)\s*[:\-]?\s*([0-9.]+\s*(?:kHz|MHz|Hz))", "Hz"),
    ("reference_voltage", r"(?:reference voltage|V\s*REF|VREF|feedback voltage)\s*[:\-]?\s*([0-9.]+\s*(?:V|mV))", "V"),
    ("junction_temperature", r"(?:junction temperature|T\s*J|TJ)\s*[:\-]?\s*([-+]?[0-9.]+\s*(?:°C|C))", "°C"),
    ("thermal_resistance", r"(?:thermal resistance|R\s*θ?JA|RθJA)\s*[:\-]?\s*([0-9.]+\s*(?:°C/W|C/W))", "°C/W"),
    ("package", r"(?:package|封装)\s*[:\-]?\s*([A-Za-z0-9()\- ]{3,40})", None),
]


def _candidate_page_sections(text: str) -> str | None:
    head = "\n".join(text.splitlines()[:10]).strip()
    return head[:160] if head else None


def extract_facts(pages: Iterable[PageText]) -> list[PartFacts]:
    facts: list[PartFacts] = []
    seen: set[tuple[str, str]] = set()
    for page in pages:
        text = page.text
        low = text.lower()
        for key, pattern, unit in _KEY_PATTERNS:
            for match in re.finditer(pattern, text, re.I):
                value = " ".join(match.group(1).split())
                dedupe = (key, value)
                if dedupe in seen:
                    continue
                seen.add(dedupe)
                # Prefer a section name if one is visible near the hit.
                window = text[max(0, match.start() - 500) : match.end() + 300]
                section = _candidate_page_sections(window)
                facts.append(
                    PartFacts(
                        key=key,
                        value=value,
                        unit=unit,
                        page=page.page,
                        section=section,
                        quote=page_quote(text, match.group(0)),
                        confidence="medium",
                    )
                )
        if "absolute maximum" in low:
            # Capture a few nearby "VIN = ..." style limits, with the source
            # quote, rather than attempting to reconstruct the whole table.
            for match in re.finditer(r"(?i)(V\s*IN|V\s*OUT|I\s*OUT|T\s*J)[^\n]{0,80}", text):
                quote = " ".join(match.group(0).split())
                if 8 <= len(quote) <= 180:
                    facts.append(
                        PartFacts(
                            key="absolute_maximum",
                            value=quote,
                            page=page.page,
                            section="Absolute Maximum Ratings",
                            quote=page_quote(text, match.group(0)),
                            confidence="low",
                        )
                    )
    # Keep the profile compact and reviewable.
    return facts[:80]


def build_profile(part: PartSource, pages: list[PageText], facts: list[PartFacts] | None = None) -> PartProfile:
    facts = facts if facts is not None else extract_facts(pages)
    curated = _load_curated(part.name)
    if curated:
        facts = curated + [fact for fact in facts if (fact.key, fact.value) not in {(f.key, f.value) for f in curated}]
    # Keep the profile reviewable: one primary fact for the fields that drive
    # design decisions, while retaining distinct evidence for limits.
    primary_keys = {
        "package",
        "input_voltage",
        "output_voltage",
        "output_current",
        "reference_voltage",
        "switching_frequency",
        "thermal_resistance",
    }
    seen_primary: set[str] = set()
    filtered: list[PartFacts] = []
    for fact in facts:
        if fact.key in primary_keys:
            if fact.key in seen_primary:
                continue
            seen_primary.add(fact.key)
        filtered.append(fact)
    facts = filtered
    package = next((f.value for f in facts if f.key == "package"), None)
    topology = None
    low_name = part.name.lower()
    if "61088" in low_name:
        topology = Topology.BOOST
    elif "54331" in low_name or "563201" in low_name:
        topology = Topology.BUCK
    return PartProfile(
        part=part.name,
        manufacturer=part.manufacturer,
        lcsc=part.lcsc,
        package=package,
        topology=topology,
        datasheet_url=part.datasheet_url,
        facts=facts,
        review_status="machine_draft",
        notes=[
            "Facts are extracted with regex and must be checked against the cited page.",
            "Curated facts, when present, override matching regex hits and retain their datasheet page citations.",
            "Pin mapping and reference-design values require a model-assisted or human review pass.",
        ],
    )


def _load_curated(part: str) -> list[PartFacts]:
    path = data_dir() / "parts" / "curated_facts.yaml"
    if not path.exists():
        return []
    payload = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    row = (payload.get("parts") or {}).get(part)
    if not row:
        return []
    result: list[PartFacts] = []
    for item in row.get("facts", []):
        result.append(
            PartFacts(
                key=str(item["key"]),
                value=str(item["value"]),
                unit=item.get("unit"),
                page=item.get("page"),
                section=item.get("section"),
                quote=item.get("quote"),
                confidence=item.get("confidence", "medium"),
            )
        )
    return result


def profile_markdown(profile: PartProfile) -> str:
    lines = [
        f"# {profile.part}",
        "",
        f"- Manufacturer: {profile.manufacturer}",
        f"- LCSC: {profile.lcsc or 'not recorded'}",
        f"- Package: {profile.package or 'not extracted'}",
        f"- Datasheet: {profile.datasheet_url or 'not recorded'}",
        f"- Review status: **{profile.review_status}**",
        "",
        "## Extracted facts",
        "",
        "| Key | Value | Page | Confidence | Quote |",
        "|---|---|---:|---|---|",
    ]
    for fact in profile.facts:
        quote = (fact.quote or "").replace("|", "\\|")
        lines.append(
            f"| {fact.key} | {fact.value} | {fact.page or ''} | {fact.confidence} | {quote[:180]} |"
        )
    if not profile.facts:
        lines.append("| _no facts extracted_ | | | | |")
    lines.extend(
        [
            "",
            "## Review checklist",
            "",
            "- [ ] Absolute maximum ratings checked against the cited page",
            "- [ ] Recommended operating conditions checked",
            "- [ ] Pin functions and package verified",
            "- [ ] Reference design / external component values verified",
            "- [ ] Thermal and layout guidance recorded",
            "",
            "> This profile is a machine draft. It is not a substitute for the datasheet or a qualified review.",
        ]
    )
    return "\n".join(lines) + "\n"


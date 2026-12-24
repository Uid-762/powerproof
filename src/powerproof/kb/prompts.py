"""Prompt contract for model-assisted datasheet extraction."""

from __future__ import annotations

import json


EXTRACTION_INSTRUCTION = """You are a power-electronics datasheet librarian.

Extract only facts that are explicitly supported by the supplied page text.
Every fact must include a page number and a short quote.  If a field is not
present, omit it.  Never infer a pin number, component value, absolute maximum,
or package from memory.  Return JSON matching the provided schema.

Required focus:
- pin functions and package
- absolute maximum ratings
- recommended operating conditions
- reference voltage, switching frequency, current limit
- thermal resistance / junction temperature
- external component guidance and layout guidance
- safety-related notes (isolation, creepage, clearance, high-voltage pins)
"""


def extraction_prompt(part: str, pages: list[tuple[int, str]]) -> str:
    payload = {
        "part": part,
        "pages": [{"page": page, "text": text} for page, text in pages],
        "output_schema": {
            "part": "string",
            "package": "string|null",
            "pins": {"pin_number": "function"},
            "absolute_max": {"parameter": "value"},
            "recommended": {"parameter": "value"},
            "facts": [
                {
                    "key": "string",
                    "value": "string",
                    "unit": "string|null",
                    "page": "integer",
                    "section": "string|null",
                    "quote": "string",
                    "confidence": "high|medium|low",
                }
            ],
            "safety_notes": ["string"],
        },
    }
    return EXTRACTION_INSTRUCTION + "\n\nINPUT:\n" + json.dumps(payload, ensure_ascii=False, indent=2)


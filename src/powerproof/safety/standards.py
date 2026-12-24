"""GB/T 16935.1 and GB 4943.1 spacing calculations.

The calculation engine is deliberately table-driven.  A reviewed table pack
can be imported without changing code; the bundled default pack is a design
aid and is marked ``design_aid_unverified``.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from ..config import data_dir
from ..models import (
    InsulationType,
    MaterialGroup,
    PollutionDegree,
    SafetyContext,
    SafetyRequirement,
)


STANDARD_FILES = {
    "GB/T 16935.1-2023": "gb16935_2023.json",
    "GB 4943.1-2022": "gb4943_2022.json",
}


@dataclass(frozen=True)
class TableResult:
    value: float
    interpolated: bool
    below_min: bool
    above_max: bool


def _float(value: Any) -> float | None:
    if value is None or value == "":
        return None
    return float(value)


def _interpolate(table: Iterable[Iterable[Any]], x: float, column: int, clamp_min: float = 0.0) -> TableResult:
    rows: list[tuple[float, float]] = []
    for raw in table:
        row = list(raw)
        if column >= len(row):
            continue
        value = _float(row[column])
        if value is None:
            continue
        rows.append((float(row[0]), value))
    if not rows:
        return TableResult(clamp_min, False, False, False)
    rows.sort(key=lambda item: item[0])
    if x <= rows[0][0]:
        return TableResult(max(rows[0][1], clamp_min), False, x < rows[0][0], False)
    if x >= rows[-1][0]:
        return TableResult(max(rows[-1][1], clamp_min), False, False, x > rows[-1][0])
    for (x0, y0), (x1, y1) in zip(rows, rows[1:]):
        if x == x0:
            return TableResult(max(y0, clamp_min), False, False, False)
        if x0 < x < x1:
            ratio = (x - x0) / (x1 - x0)
            return TableResult(max(y0 + (y1 - y0) * ratio, clamp_min), True, False, False)
    return TableResult(max(rows[-1][1], clamp_min), False, False, True)


def _round_up(value: float, step: float = 0.1) -> float:
    # Avoid binary floating point surprises (e.g. 2.3000000000000003).
    return round((value + step - 1e-12) // step * step, 6)


class StandardPack:
    def __init__(self, payload: dict[str, Any], path: Path | None = None):
        self.payload = payload
        self.path = path
        self.standard_id = str(payload["standard_id"])
        self.title = str(payload.get("title", ""))
        self.adopted_standard = str(payload.get("adopted_standard", ""))
        self.edition = str(payload.get("edition", ""))
        self.table_revision = str(payload.get("table_revision", ""))
        self.review_status = str(payload.get("review_status", "design_aid_unverified"))
        self.source_notes = [str(x) for x in payload.get("source_notes", [])]
        self.citations = [str(x) for x in payload.get("citations", [])]

    @property
    def is_reviewed(self) -> bool:
        return self.review_status in {"human_reviewed", "certified"}


def load_pack(standard: str = "GB/T 16935.1-2023", path: str | Path | None = None) -> StandardPack:
    if path:
        target = Path(path).expanduser().resolve()
    else:
        filename = STANDARD_FILES.get(standard)
        if not filename:
            raise ValueError(
                f"unknown standard {standard!r}; choose one of {sorted(STANDARD_FILES)} "
                "or pass --pack <json>"
            )
        target = data_dir() / "standards" / filename
    if not target.exists():
        raise FileNotFoundError(f"standard pack not found: {target}")
    payload = json.loads(target.read_text(encoding="utf-8"))
    return StandardPack(payload, target)


def _pollution_column(pollution: PollutionDegree) -> int:
    # table columns after the voltage column: PD1, PD2, PD3
    return {1: 1, 2: 2, 3: 3, 4: 3}[int(pollution)]


def _creepage_column(pollution: PollutionDegree, material: MaterialGroup) -> int:
    # columns: V, PD1, PD2-I, PD2-II, PD2-IIIa/b, PD3-I, PD3-II, PD3-IIIa/b
    if int(pollution) == 1:
        return 1
    level = 0 if material == MaterialGroup.I else 1 if material == MaterialGroup.II else 2
    return (2 if int(pollution) == 2 else 5) + level


def _default_impulse(pack: StandardPack, nominal_v: float, ovc: str) -> float:
    table = pack.payload.get("nominal_impulse_table", [])
    column = {"I": 1, "II": 2, "III": 3, "IV": 4}.get(ovc, 2)
    # IEC voltage bands are discrete; use the next higher band rather than
    # interpolating between 150 V and 300 V.
    rows = sorted((float(row[0]), float(row[column])) for row in table if column < len(row))
    for threshold, value in rows:
        if nominal_v <= threshold:
            return max(value, 0.33)
    return max(rows[-1][1], 0.33) if rows else 0.33


def _clearance_for_voltage(
    pack: StandardPack,
    voltage_kv: float,
    insulation: InsulationType,
    pollution: PollutionDegree,
) -> TableResult:
    table_key = (
        "clearance_table_reinforced"
        if insulation == InsulationType.REINFORCED
        else "clearance_table_basic"
    )
    table = pack.payload.get(table_key, [])
    result = _interpolate(table, voltage_kv, _pollution_column(pollution), clamp_min=0.2)
    result = TableResult(
        _round_up(result.value, 0.1),
        result.interpolated,
        result.below_min,
        result.above_max,
    )
    return result


def _creepage_for_voltage(
    pack: StandardPack,
    voltage_v: float,
    peak_v: float,
    frequency_hz: float,
    insulation: InsulationType,
    pollution: PollutionDegree,
    material: MaterialGroup,
) -> tuple[TableResult, str]:
    low_result, low_basis = _creepage_low_frequency(pack, voltage_v, insulation, pollution, material)
    if frequency_hz <= 30_000:
        if insulation == InsulationType.REINFORCED:
            low_result = TableResult(
                low_result.value * 2.0,
                low_result.interpolated,
                low_result.below_min,
                low_result.above_max,
            )
            low_result = TableResult(
                _round_up(low_result.value, 0.1),
                low_result.interpolated,
                low_result.below_min,
                low_result.above_max,
            )
        return low_result, low_basis

    # High-frequency tables can be lower than the low-frequency tracking
    # table.  The standard does not let the high-frequency value overwrite a
    # larger low-frequency requirement.
    if frequency_hz > 400_000:
        # Outside the 30–400 kHz table.  Use the highest tabulated frequency
        # column and require review; do not silently pretend it is valid.
        key = "hf_creepage_table"
        column = 3
        result = _interpolate(pack.payload.get(key, []), peak_v, column, clamp_min=0.2)
        basis = (
            "high-frequency creepage: frequency above 400 kHz, highest tabulated "
            "column used; manual review required"
        )
    elif frequency_hz > 30_000:
        key = "hf_creepage_table"
        column = 1 if frequency_hz <= 100_000 else 2 if frequency_hz <= 200_000 else 3
        result = _interpolate(pack.payload.get(key, []), peak_v, column, clamp_min=0.2)
        if int(pollution) == 2:
            result = TableResult(result.value * 1.2, result.interpolated, result.below_min, result.above_max)
        elif int(pollution) == 3:
            result = TableResult(result.value * 1.4, result.interpolated, result.below_min, result.above_max)
        basis = "IEC 62368-1-style high-frequency creepage table (30–400 kHz)"
    if insulation == InsulationType.REINFORCED:
        result = TableResult(result.value * 2.0, result.interpolated, result.below_min, result.above_max)
        low_result = TableResult(
            low_result.value * 2.0,
            low_result.interpolated,
            low_result.below_min,
            low_result.above_max,
        )
    if low_result.value > result.value:
        result = low_result
        basis = basis + "; low-frequency tracking table governs"
    result = TableResult(
        _round_up(result.value, 0.1),
        result.interpolated,
        result.below_min,
        result.above_max,
    )
    return result, basis


def _creepage_low_frequency(
    pack: StandardPack,
    voltage_v: float,
    insulation: InsulationType,
    pollution: PollutionDegree,
    material: MaterialGroup,
) -> tuple[TableResult, str]:
    column = _creepage_column(pollution, material)
    result = _interpolate(pack.payload.get("creepage_table", []), voltage_v, column, clamp_min=0.2)
    result = TableResult(
        _round_up(result.value, 0.1),
        result.interpolated,
        result.below_min,
        result.above_max,
    )
    return result, "low-frequency/DC creepage table, pollution degree and material group"


def required_safety(context: SafetyContext, pack: StandardPack | None = None) -> SafetyRequirement:
    pack = pack or load_pack(context.standard)
    material = context.effective_material_group
    notes: list[str] = list(pack.source_notes)
    if not pack.is_reviewed:
        notes.append(
            "The selected table pack is NOT human-reviewed. Treat the result as a "
            "preliminary design check and verify against the official standard."
        )
    if context.coating != "uncoated":
        notes.append(
            "Coating/potting is recorded but no automatic distance reduction is "
            "applied; reductions require a qualified insulation system review."
        )
    if int(context.pollution_degree) == 4:
        notes.append("Pollution degree 4 is outside normal PCB assumptions; manual review required.")

    impulse_kv = (
        context.required_withstand_v / 1000.0
        if context.required_withstand_v
        else _default_impulse(pack, context.working_voltage_v, context.overvoltage_category.value)
    )
    clearance_peak = _clearance_for_voltage(
        pack,
        float(context.peak_voltage_v or context.working_voltage_v) / 1000.0,
        context.insulation,
        context.pollution_degree,
    )
    clearance_impulse = _clearance_for_voltage(
        pack, impulse_kv, context.insulation, context.pollution_degree
    )
    clearance = max(clearance_peak.value, clearance_impulse.value, float(pack.payload.get("minimum_clearance_mm", 0.2)))
    altitude = _interpolate(
        pack.payload.get("altitude_table", []),
        context.altitude_m,
        1,
        clamp_min=1.0,
    ).value
    clearance = _round_up(clearance * altitude, 0.1)

    creepage, creepage_basis = _creepage_for_voltage(
        pack,
        context.working_voltage_v,
        float(context.peak_voltage_v or context.working_voltage_v),
        context.frequency_hz,
        context.insulation,
        context.pollution_degree,
        material,
    )
    if creepage.value < clearance:
        notes.append(
            f"Creepage {creepage.value:.2f} mm was below clearance {clearance:.2f} mm; "
            "the clearance value is applied as the minimum creepage."
        )
        creepage = TableResult(clearance, creepage.interpolated, creepage.below_min, creepage.above_max)
    creepage = TableResult(
        _round_up(creepage.value, 0.1),
        creepage.interpolated,
        creepage.below_min,
        creepage.above_max,
    )

    clearance_basis = (
        "clearance = max(working-peak table, impulse/withstand table) × altitude factor"
    )
    if clearance_peak.above_max or clearance_impulse.above_max:
        notes.append("Voltage is above the tabulated range; value is clamped and must be reviewed.")
    if clearance_peak.interpolated or clearance_impulse.interpolated:
        notes.append("Clearance was interpolated from table rows.")
    if creepage.above_max or creepage.below_min:
        notes.append("Creepage input is outside the tabulated range; value is clamped and must be reviewed.")

    citations = list(pack.citations)
    citations.append(
        f"{pack.standard_id} table pack revision {pack.table_revision} "
        f"(review status: {pack.review_status})"
    )
    return SafetyRequirement(
        standard=pack.standard_id,
        standard_edition=pack.edition,
        table_revision=pack.table_revision,
        insulation=context.insulation,
        pollution_degree=context.pollution_degree,
        material_group=material,
        working_voltage_v=context.working_voltage_v,
        required_clearance_mm=clearance,
        required_creepage_mm=creepage.value,
        altitude_factor=altitude,
        insulation_factor=2.0 if context.insulation == InsulationType.REINFORCED else 1.0,
        clearance_basis=clearance_basis,
        creepage_basis=creepage_basis,
        notes=notes,
        citations=citations,
    )


"""Voltage-aware clearance and creepage checks on a PCB snapshot."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations
from typing import Iterable

from ..models import (
    InsulationType,
    MaterialGroup,
    PcbObject,
    PcbSnapshot,
    SafetyContext,
    SafetyReport,
    Violation,
)
from .geometry import distance_mm, ready_objects
from .standards import StandardPack, load_pack, required_safety


@dataclass
class _PairRequirement:
    net_a: str
    net_b: str
    voltage_v: float
    peak_v: float
    frequency_hz: float
    clearance_mm: float
    creepage_mm: float
    material_group: MaterialGroup
    insulation: InsulationType


def _net_voltage(snapshot: PcbSnapshot, net: str) -> float:
    info = snapshot.net(net)
    return float(info.working_voltage_v or 0.0)


def _net_peak(snapshot: PcbSnapshot, net: str) -> float:
    info = snapshot.net(net)
    return float(info.peak_voltage_v if info.peak_voltage_v is not None else info.working_voltage_v or 0.0)


def _pair_context(
    snapshot: PcbSnapshot,
    net_a: str,
    net_b: str,
    *,
    standard: str,
    insulation: InsulationType,
    pollution_degree,
    material_group: MaterialGroup,
    altitude_m: float,
    frequency_override_hz: float | None = None,
) -> SafetyContext:
    va, vb = _net_voltage(snapshot, net_a), _net_voltage(snapshot, net_b)
    pa, pb = _net_peak(snapshot, net_a), _net_peak(snapshot, net_b)
    working = max(abs(va - vb), 1.0)
    peak = max(abs(pa - pb), working)
    freq = max(
        float(snapshot.net(net_a).frequency_hz or 50.0),
        float(snapshot.net(net_b).frequency_hz or 50.0),
    )
    if frequency_override_hz is not None:
        freq = frequency_override_hz
    return SafetyContext(
        standard=standard,
        insulation=insulation,
        pollution_degree=pollution_degree,
        material_group=material_group,
        working_voltage_v=min(max(working, 0.1), 1000.0),
        peak_voltage_v=min(max(peak, 0.1), 2000.0),
        frequency_hz=max(freq, 1.0),
        altitude_m=altitude_m,
    )


def _should_check(snapshot: PcbSnapshot, a: PcbObject, b: PcbObject) -> bool:
    if a.net == b.net:
        return False
    # Earth/functional nets still need spacing checks; only explicitly equal
    # potentials below 1 V are exempt from a voltage-difference check.
    return abs(_net_voltage(snapshot, a.net) - _net_voltage(snapshot, b.net)) > 0.1


def check_snapshot(
    snapshot: PcbSnapshot,
    *,
    standard: str = "GB/T 16935.1-2023",
    insulation: InsulationType = InsulationType.BASIC,
    pollution_degree=2,
    material_group: MaterialGroup = MaterialGroup.IIIA,
    altitude_m: float = 2000.0,
    pack: StandardPack | None = None,
    max_pairs: int = 50_000,
) -> SafetyReport:
    pack = pack or load_pack(standard)
    objects = ready_objects(snapshot)
    violations: list[Violation] = []
    requirements: list[dict] = []
    checked = 0

    # Fast bounding-box prefilter before the exact Shapely distance call.
    for a, b in combinations(objects, 2):
        obj_a, geom_a = a
        obj_b, geom_b = b
        if not _should_check(snapshot, obj_a, obj_b):
            continue
        bbox_a = geom_a.bounds
        bbox_b = geom_b.bounds
        bbox_gap = max(
            bbox_a[0] - bbox_b[2],
            bbox_b[0] - bbox_a[2],
            bbox_a[1] - bbox_b[3],
            bbox_b[1] - bbox_a[3],
            0.0,
        )
        # If the boxes are already far apart, the exact distance cannot be
        # smaller than the gap.  We still need the requirement to know whether
        # to check, so compute the requirement first.
        if checked >= max_pairs:
            break
        ctx = _pair_context(
            snapshot,
            obj_a.net,
            obj_b.net,
            standard=pack.standard_id,
            insulation=insulation,
            pollution_degree=pollution_degree,
            material_group=material_group,
            altitude_m=altitude_m,
        )
        req = required_safety(ctx, pack)
        required_max = max(req.required_clearance_mm, req.required_creepage_mm)
        requirements.append(
            {
                "net_a": obj_a.net,
                "net_b": obj_b.net,
                "working_voltage_v": ctx.working_voltage_v,
                "peak_voltage_v": ctx.peak_voltage_v,
                "required_clearance_mm": req.required_clearance_mm,
                "required_creepage_mm": req.required_creepage_mm,
                "standard": req.standard,
                "table_revision": req.table_revision,
            }
        )
        checked += 1
        if bbox_gap > required_max:
            continue
        measured = distance_mm(geom_a, geom_b)
        if measured < req.required_clearance_mm:
            violations.append(
                Violation(
                    code="SAFE_CLEARANCE",
                    severity="error",
                    message=(
                        f"{obj_a.id} ({obj_a.net}) to {obj_b.id} ({obj_b.net}) "
                        f"is {measured:.2f} mm; required clearance is "
                        f"{req.required_clearance_mm:.2f} mm."
                    ),
                    net_a=obj_a.net,
                    net_b=obj_b.net,
                    object_a=obj_a.id,
                    object_b=obj_b.id,
                    measured_mm=round(measured, 4),
                    required_mm=req.required_clearance_mm,
                    margin_mm=round(measured - req.required_clearance_mm, 4),
                    rule=req.clearance_basis,
                )
            )
        if measured < req.required_creepage_mm:
            violations.append(
                Violation(
                    code="SAFE_CREEPAGE",
                    severity="error",
                    message=(
                        f"{obj_a.id} ({obj_a.net}) to {obj_b.id} ({obj_b.net}) "
                        f"is {measured:.2f} mm; required creepage is "
                        f"{req.required_creepage_mm:.2f} mm."
                    ),
                    net_a=obj_a.net,
                    net_b=obj_b.net,
                    object_a=obj_a.id,
                    object_b=obj_b.id,
                    measured_mm=round(measured, 4),
                    required_mm=req.required_creepage_mm,
                    margin_mm=round(measured - req.required_creepage_mm, 4),
                    rule=req.creepage_basis,
                )
            )

    # Deduplicate per pair/rule, keep the worst instance.
    worst: dict[tuple[str, str, str, str], Violation] = {}
    for violation in violations:
        key = (violation.code, violation.net_a, violation.net_b, violation.rule)
        previous = worst.get(key)
        if previous is None or violation.measured_mm < previous.measured_mm:
            worst[key] = violation
    deduped = sorted(worst.values(), key=lambda v: (v.net_a, v.net_b, v.code))

    limitations = [
        "v1 uses 2-D Euclidean copper-to-copper distance; it does not calculate a 3-D surface path around slots or through holes.",
        "Coating/potting, CTI measurement, humidity, contamination and transient overvoltage are not inferred from geometry.",
        "The bundled table pack is a design aid, not a certification-grade reproduction of the GB standard.",
    ]
    if not pack.is_reviewed:
        limitations.append(
            "The selected table pack review_status is design_aid_unverified; replace it with a reviewed pack before production sign-off."
        )
    if snapshot.slots:
        limitations.append(
            "Slots are present; v1 does not add slot-width credit to the creepage path. Manual review required."
        )
    return SafetyReport(
        snapshot=snapshot.name,
        standard=pack.standard_id,
        requirements=requirements,
        violations=deduped,
        passed=not deduped,
        checked_pairs=checked,
        limitations=limitations,
    )


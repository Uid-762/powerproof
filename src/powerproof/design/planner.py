"""Turn a PowerSpec into a safety-aware DesignPlan."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

from ..config import data_dir
from ..kb.registry import find_part, load_registry
from ..kb.store import KnowledgeStore
from ..models import (
    DesignPlan,
    InsulationType,
    MaterialGroup,
    PartProfile,
    PollutionDegree,
    PowerSpec,
    SafetyContext,
    Topology,
)
from ..safety.standards import load_pack, required_safety
from .equations import boost_sizing, buck_sizing, estimated_losses_w, format_engineering


def _load_defaults() -> dict[str, dict[str, Any]]:
    path = data_dir() / "parts" / "design_defaults.yaml"
    if not path.exists():
        return {}
    payload = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return {str(k): dict(v) for k, v in (payload.get("parts") or {}).items()}


def _first_numeric(value: str | None) -> float | None:
    if not value:
        return None
    match = re.search(r"[-+]?[0-9]*\.?[0-9]+", value.replace(",", "."))
    return float(match.group(0)) if match else None


def _merge_profile(defaults: dict[str, Any], profile: PartProfile | None) -> tuple[dict[str, Any], list[str]]:
    merged = dict(defaults)
    warnings: list[str] = []
    if profile is None:
        warnings.append("No indexed datasheet profile; preliminary design defaults used.")
        return merged, warnings
    if profile.review_status == "machine_draft":
        warnings.append(
            "Datasheet profile is a machine draft; reference voltage, frequency and thermal values must be verified."
        )
    mapping = {
        "vref_v": ("reference_voltage", "V"),
        "fsw_default_hz": ("switching_frequency", "Hz"),
        "theta_ja_c_per_w": ("thermal_resistance", "C/W"),
        "iout_max_a": ("output_current", "A"),
        "vin_max_v": ("input_voltage", "V"),
        "vout_max_v": ("output_voltage", "V"),
    }
    for target, (fact_key, unit) in mapping.items():
        fact = next((f for f in profile.facts if f.key == fact_key), None)
        if not fact:
            continue
        raw = _first_numeric(fact.value)
        if raw is None:
            continue
        value = raw
        low = fact.value.lower()
        if unit == "Hz":
            if "mhz" in low:
                value *= 1e6
            elif "khz" in low:
                value *= 1e3
        elif unit == "V" and "mv" in low:
            value /= 1e3
        elif unit == "A" and "ma" in low:
            value /= 1e3
        merged[target] = value
    if profile.package:
        merged["package"] = profile.package
    return merged, warnings


def _part_score(spec: PowerSpec, name: str, row: dict[str, Any]) -> float | None:
    topology = str(row.get("topology", "")).lower()
    if topology != spec.topology.value:
        return None
    vin_min = float(row.get("vin_min_v", 0))
    vin_max = float(row.get("vin_max_v", 0))
    if spec.vin_min_v < vin_min or spec.vin_max_v > vin_max:
        return None
    if spec.iout_a > float(row.get("iout_max_a", 0)):
        return None
    if spec.topology == Topology.BOOST:
        if spec.vout_v < float(row.get("vout_min_v", 0)) or spec.vout_v > float(row.get("vout_max_v", 1e9)):
            return None
    score = 0.0
    if name in spec.preferred_parts:
        score -= 100.0
    # Prefer more voltage/current headroom, then lower thermal resistance.
    score -= (vin_max - spec.vin_max_v) * 0.1
    score += float(row.get("theta_ja_c_per_w", 100.0)) * 0.1
    return score


def choose_part(spec: PowerSpec, defaults: dict[str, dict[str, Any]]) -> tuple[str, dict[str, Any]]:
    candidates: list[tuple[float, str, dict[str, Any]]] = []
    for name, row in defaults.items():
        score = _part_score(spec, name, row)
        if score is not None:
            candidates.append((score, name, row))
    if not candidates:
        raise ValueError(
            f"no catalog part satisfies {spec.topology.value} {spec.vin_min_v}-{spec.vin_max_v} V "
            f"-> {spec.vout_v} V / {spec.iout_a} A"
        )
    candidates.sort(key=lambda item: (item[0], item[1]))
    _, name, row = candidates[0]
    return name, row


def select_part(spec: PowerSpec) -> str:
    name, _ = choose_part(spec, _load_defaults())
    return name


def _default_safety(spec: PowerSpec) -> SafetyContext:
    return SafetyContext(
        standard="GB/T 16935.1-2023",
        insulation=InsulationType.BASIC,
        pollution_degree=PollutionDegree.PD2,
        material_group=MaterialGroup.IIIA,
        working_voltage_v=max(spec.vin_max_v, spec.vout_v),
        peak_voltage_v=max(spec.vin_max_v, spec.vout_v),
        frequency_hz=50.0,
        altitude_m=2000.0,
    )


def plan_from_spec(
    spec: PowerSpec,
    *,
    profile: PartProfile | None = None,
    store: KnowledgeStore | None = None,
    part_name: str | None = None,
) -> DesignPlan:
    defaults = _load_defaults()
    if part_name is None:
        part_name, baseline = choose_part(spec, defaults)
    else:
        if part_name not in defaults:
            raise KeyError(f"no design defaults for {part_name}")
        baseline = defaults[part_name]
    if profile is None and store is not None:
        # The caller can attach a loaded profile; the store is a convenience
        # path for the CLI.
        facts = store.facts(part_name)
        if facts:
            source = find_part(part_name, load_registry())
            profile = PartProfile(
                part=part_name,
                manufacturer=source.manufacturer,
                lcsc=source.lcsc,
                datasheet_url=source.datasheet_url,
                facts=facts,
                review_status="machine_draft",
            )
    registry_part = find_part(part_name, load_registry())
    baseline.setdefault("lcsc", registry_part.lcsc)
    merged, warnings = _merge_profile(baseline, profile)
    fsw = float(merged.get("fsw_default_hz", 500_000.0))
    vref = float(merged.get("vref_v", 0.8))
    if spec.topology == Topology.BUCK:
        sizing = buck_sizing(
            vin_nom_v=spec.vin_nom_v,
            vout_v=spec.vout_v,
            iout_a=spec.iout_a,
            fsw_hz=fsw,
            vref_v=vref,
            ripple_mv=spec.ripple_mv,
        )
    elif spec.topology == Topology.BOOST:
        sizing = boost_sizing(
            vin_nom_v=spec.vin_nom_v,
            vout_v=spec.vout_v,
            iout_a=spec.iout_a,
            fsw_hz=fsw,
            vref_v=vref,
            ripple_mv=spec.ripple_mv,
        )
    else:
        raise NotImplementedError("buck-boost is not in the first vertical")

    loss = estimated_losses_w(
        topology=spec.topology.value,
        vin_v=spec.vin_nom_v,
        vout_v=spec.vout_v,
        iout_a=spec.iout_a,
        synchronous=bool(merged.get("synchronous", False)),
        diode_drop_v=float(merged.get("diode_drop_v", 0.4)),
    )
    theta = float(merged.get("theta_ja_c_per_w", 80.0))
    tj = spec.ambient_c + loss * theta
    if tj > 125:
        warnings.append(f"Estimated junction temperature {tj:.1f} °C exceeds 125 °C screening limit.")
    if sizing.inductor_peak_a > float(merged.get("current_limit_a", 999)):
        warnings.append(
            f"Peak inductor current {sizing.inductor_peak_a:.2f} A exceeds preliminary current limit."
        )

    safety_context = spec.safety or _default_safety(spec)
    pack = load_pack(safety_context.standard)
    safety = required_safety(safety_context, pack)
    if not pack.is_reviewed:
        warnings.append("Safety table pack is unreviewed; production sign-off requires a reviewed GB data pack.")

    values = {
        "fsw_hz": format_engineering(fsw, "Hz"),
        "duty": f"{sizing.duty:.3f}",
        "inductor": format_engineering(sizing.inductor_h, "H"),
        "inductor_ripple_a": f"{sizing.inductor_ripple_a:.2f} A",
        "inductor_peak_a": f"{sizing.inductor_peak_a:.2f} A",
        "output_cap": format_engineering(sizing.output_cap_f, "F"),
        "feedback_top": format_engineering(sizing.feedback_top_ohm, "Ω"),
        "feedback_bottom": format_engineering(sizing.feedback_bottom_ohm, "Ω"),
        "estimated_loss_w": f"{loss:.2f} W",
        "estimated_tj_c": f"{tj:.1f} °C",
    }
    model = {
        "vin_v": spec.vin_nom_v,
        "vout_v": spec.vout_v,
        "iout_a": spec.iout_a,
        "fsw_hz": fsw,
        "duty": sizing.duty,
        "inductor_h": sizing.inductor_h,
        "output_cap_f": sizing.output_cap_f,
        "inductor_peak_a": sizing.inductor_peak_a,
    }
    bom = [
        {"ref": "U1", "part": part_name, "lcsc": merged.get("lcsc"), "kind": "controller"},
        {"ref": "L1", "value": values["inductor"], "kind": "inductor"},
        {"ref": "CIN", "value": "per datasheet", "kind": "input capacitor"},
        {"ref": "COUT", "value": values["output_cap"], "kind": "output capacitor"},
        {"ref": "R1", "value": values["feedback_top"], "kind": "feedback top"},
        {"ref": "R2", "value": values["feedback_bottom"], "kind": "feedback bottom"},
    ]
    layout_constraints = {
        "required_clearance_mm": safety.required_clearance_mm,
        "required_creepage_mm": safety.required_creepage_mm,
        "voltage_domains": {
            "input": f"0-{spec.vin_max_v:g} V",
            "output": f"{spec.vout_v:g} V",
        },
        "rule": (
            "Keep the switch node and high-dv/dt copper compact; keep input/output "
            "different-potential copper at least the safety requirement apart."
        ),
        "safety_table_revision": safety.table_revision,
    }
    evidence = [
        f"Datasheet profile: {profile.review_status if profile else 'not indexed'}",
        f"Safety table pack: {pack.standard_id} / {pack.table_revision} ({pack.review_status})",
        "Sizing equations are first-order; SPICE and EDA DRC are still required.",
    ]
    return DesignPlan(
        spec=spec,
        part=part_name,
        part_lcsc=merged.get("lcsc"),
        values=values,
        model=model,
        bom=bom,
        safety=safety,
        layout_constraints=layout_constraints,
        simulation={
            "required": True,
            "topology": spec.topology.value,
            "acceptance": {
                "vout_tolerance_pct": 2.0,
                "ripple_mv_max": spec.ripple_mv,
                "efficiency_min": spec.efficiency_min,
                "tj_c_max": 125.0,
            },
        },
        evidence=evidence,
        warnings=warnings,
    )


def load_spec(path: str | Path) -> PowerSpec:
    target = Path(path).expanduser().resolve()
    payload = yaml.safe_load(target.read_text(encoding="utf-8"))
    return PowerSpec.model_validate(payload)


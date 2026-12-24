"""Human-readable safety and design reports."""

from __future__ import annotations

from html import escape

from ..models import DesignPlan, SafetyRequirement, SafetyReport


def safety_markdown(report: SafetyReport) -> str:
    lines = [
        f"# Safety check: {report.snapshot}",
        "",
        f"- Standard: **{report.standard}**",
        f"- Result: **{'PASS' if report.passed else 'FAIL'}**",
        f"- Checked object pairs: {report.checked_pairs}",
        f"- Violations: {len(report.violations)}",
        "",
        "## Violations",
        "",
    ]
    if report.violations:
        lines.extend(
            [
                "| Severity | Code | Nets | Objects | Measured | Required | Margin |",
                "|---|---|---|---|---:|---:|---:|",
            ]
        )
        for violation in report.violations:
            lines.append(
                f"| {violation.severity} | {violation.code} | "
                f"{violation.net_a} ↔ {violation.net_b} | "
                f"{violation.object_a or '?'} ↔ {violation.object_b or '?'} | "
                f"{violation.measured_mm:.2f} mm | {violation.required_mm:.2f} mm | "
                f"{violation.margin_mm:+.2f} mm |"
            )
    else:
        lines.append("No violations found by the selected rule pack.")
    lines.extend(["", "## Requirements sampled", ""])
    if report.requirements:
        lines.extend(
            [
                "| Net A | Net B | Working V | Peak V | Clearance | Creepage |",
                "|---|---|---:|---:|---:|---:|",
            ]
        )
        for row in report.requirements[:40]:
            lines.append(
                f"| {row['net_a']} | {row['net_b']} | {row['working_voltage_v']:.1f} | "
                f"{row['peak_voltage_v']:.1f} | {row['required_clearance_mm']:.2f} mm | "
                f"{row['required_creepage_mm']:.2f} mm |"
            )
        if len(report.requirements) > 40:
            lines.append(f"| ... | ... | ... | ... | ... | ... |")
    lines.extend(["", "## Limitations", ""])
    lines.extend(f"- {item}" for item in report.limitations)
    lines.append("")
    lines.append("> Design aid only. Final safety sign-off requires the official GB standard and a qualified review.")
    return "\n".join(lines) + "\n"


def safety_html(report: SafetyReport) -> str:
    rows = []
    for violation in report.violations:
        rows.append(
            "<tr>"
            f"<td>{escape(violation.severity)}</td>"
            f"<td>{escape(violation.code)}</td>"
            f"<td>{escape(violation.net_a)} ↔ {escape(violation.net_b)}</td>"
            f"<td>{escape(violation.object_a or '?')} ↔ {escape(violation.object_b or '?')}</td>"
            f"<td>{violation.measured_mm:.2f} mm</td>"
            f"<td>{violation.required_mm:.2f} mm</td>"
            f"<td>{violation.margin_mm:+.2f} mm</td>"
            "</tr>"
        )
    if not rows:
        rows.append('<tr><td colspan="7">No violations found.</td></tr>')
    requirements = []
    for row in report.requirements[:100]:
        requirements.append(
            "<tr>"
            f"<td>{escape(str(row['net_a']))}</td><td>{escape(str(row['net_b']))}</td>"
            f"<td>{row['working_voltage_v']:.1f}</td><td>{row['peak_voltage_v']:.1f}</td>"
            f"<td>{row['required_clearance_mm']:.2f}</td><td>{row['required_creepage_mm']:.2f}</td>"
            "</tr>"
        )
    limitations = "".join(f"<li>{escape(item)}</li>" for item in report.limitations)
    status = "PASS" if report.passed else "FAIL"
    color = "#16794b" if report.passed else "#b42318"
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<title>PowerProof Safety Report</title>
<style>
body{{font:15px/1.55 system-ui,Segoe UI,sans-serif;margin:32px;color:#1f2937}}
h1,h2{{line-height:1.2}} .status{{color:{color};font-weight:800;font-size:20px}}
table{{border-collapse:collapse;width:100%;margin:12px 0 24px}} th,td{{border:1px solid #d0d7de;padding:7px 9px;text-align:left}}
th{{background:#f3f6f8}} .warn{{background:#fff7e6;border-left:4px solid #d97706;padding:10px 14px}}
code{{background:#f3f4f6;padding:1px 4px;border-radius:3px}}
</style></head><body>
<h1>PowerProof Safety Report</h1>
<p>Snapshot: <b>{escape(report.snapshot)}</b><br>
Standard: <b>{escape(report.standard)}</b><br>
Result: <span class="status">{status}</span></p>
<p>Checked object pairs: {report.checked_pairs} · violations: {len(report.violations)}</p>
<h2>Violations</h2>
<table><thead><tr><th>Severity</th><th>Code</th><th>Nets</th><th>Objects</th><th>Measured</th><th>Required</th><th>Margin</th></tr></thead>
<tbody>{''.join(rows)}</tbody></table>
<h2>Requirements sampled</h2>
<table><thead><tr><th>Net A</th><th>Net B</th><th>Working V</th><th>Peak V</th><th>Clearance mm</th><th>Creepage mm</th></tr></thead>
<tbody>{''.join(requirements)}</tbody></table>
<div class="warn"><b>Design aid only.</b> This report is not a certificate. Verify the selected table pack,
product category and final dimensions against the official GB standard and a qualified review.</div>
<h2>Limitations</h2><ul>{limitations}</ul>
</body></html>
"""


def design_markdown(plan: DesignPlan) -> str:
    safety = plan.safety
    lines = [
        f"# PowerProof plan: {plan.spec.name}",
        "",
        f"- Topology: **{plan.spec.topology.value}**",
        f"- Selected IC: **{plan.part}** ({plan.part_lcsc or 'no LCSC'})",
        f"- Input: {plan.spec.vin_min_v:g}–{plan.spec.vin_max_v:g} V",
        f"- Output: {plan.spec.vout_v:g} V / {plan.spec.iout_a:g} A",
        f"- Target ripple: {plan.spec.ripple_mv:g} mV",
        f"- Target efficiency: {plan.spec.efficiency_min * 100:g}%",
        "",
        "## Calculated values",
        "",
        "| Item | Value |",
        "|---|---|",
    ]
    for key, value in plan.values.items():
        lines.append(f"| {key} | {value} |")
    if safety:
        lines.extend(
            [
                "",
                "## Safety constraints",
                "",
                f"- Standard: **{safety.standard}** ({safety.standard_edition})",
                f"- Insulation: {safety.insulation.value}",
                f"- Pollution degree: PD{int(safety.pollution_degree)}",
                f"- Material group: {safety.material_group.value}",
                f"- Required clearance: **{safety.required_clearance_mm:.2f} mm**",
                f"- Required creepage: **{safety.required_creepage_mm:.2f} mm**",
                f"- Table revision: {safety.table_revision}",
                "- The layout must respect these constraints on every different-potential net pair; the final check uses a PCB snapshot.",
            ]
        )
    if plan.warnings:
        lines.extend(["", "## Warnings", ""])
        lines.extend(f"- {warning}" for warning in plan.warnings)
    if plan.evidence:
        lines.extend(["", "## Evidence", ""])
        lines.extend(f"- {item}" for item in plan.evidence)
    lines.extend(
        [
            "",
            "> This is a first-order plan. SPICE, client DRC, netlist audit and a reviewed standards data pack are still required.",
        ]
    )
    return "\n".join(lines) + "\n"


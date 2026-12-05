"""PowerProof command line."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import subprocess
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Any

from . import __version__
from .config import data_dir, repo_root
from .design.planner import load_spec, plan_from_spec, select_part
from .design.average import simulate_average
from .kb.downloader import download_datasheet
from .kb.extract import build_profile, extract_facts, profile_markdown
from .kb.pdf import extract_pages
from .kb.prompts import extraction_prompt
from .kb.registry import find_part, load_registry
from .kb.retrieve import format_hits, search
from .kb.store import KnowledgeStore
from .models import (
    InsulationType,
    MaterialGroup,
    PartProfile,
    PcbSnapshot,
    PollutionDegree,
    SafetyContext,
)
from .safety.checker import check_snapshot
from .safety.report import design_markdown, safety_html, safety_markdown
from .safety.standards import STANDARD_FILES, load_pack, required_safety


def _json_default(value: Any) -> Any:
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    if isinstance(value, Path):
        return str(value)
    return str(value)


def _print_json(value: Any) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2, default=_json_default))


def _resolve_cli() -> str | None:
    candidates = [
        os.environ.get("LCEDA_PRO_CLI"),
        os.environ.get("EASYEDA_PRO_CLI"),
        shutil.which("lceda-pro"),
        shutil.which("easyeda-pro"),
        r"C:\Program Files\lceda-pro\lceda-pro.exe",
        r"C:\Program Files\easyeda-pro\easyeda-pro.exe",
    ]
    for candidate in candidates:
        if candidate and Path(candidate).exists():
            return str(candidate)
    return None


def cmd_doctor(args: argparse.Namespace) -> int:
    cli = _resolve_cli()
    result: dict[str, Any] = {
        "powerproof_version": __version__,
        "python": sys.version.split()[0],
        "root": str(repo_root()),
        "data_dir": str(data_dir()),
        "eda_cli": cli,
        "ngspice": shutil.which("ngspice") or shutil.which("ngspice_con"),
        "standards": {key: str(data_dir() / "standards" / value) for key, value in STANDARD_FILES.items()},
    }
    if cli:
        try:
            help_run = subprocess.run(
                [cli, "--help"],
                capture_output=True,
                text=True,
                timeout=20,
                check=False,
            )
            result["eda_version_line"] = (help_run.stdout or help_run.stderr).splitlines()[0] if (help_run.stdout or help_run.stderr) else None
            doctor_run = subprocess.run(
                [cli, "doctor"],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            result["eda_doctor_stdout"] = (doctor_run.stdout or "").strip()[-1500:]
        except Exception as exc:  # noqa: BLE001 - doctor must report, not crash
            result["eda_error"] = str(exc)
    result["data_packs"] = {
        key: (data_dir() / "standards" / filename).exists()
        for key, filename in STANDARD_FILES.items()
    }
    _print_json(result)
    return 0


def _index_pdf(
    source,
    pdf_path: Path,
    *,
    url: str,
    sha256: str,
    fetched_at: str,
) -> tuple[PartProfile, Path, Path]:
    pages = extract_pages(pdf_path)
    store = KnowledgeStore()
    doc = store.upsert_document(
        part=source.name,
        url=url,
        path=pdf_path,
        sha256=sha256,
        pages=pages,
        fetched_at=fetched_at,
    )
    facts = extract_facts(pages)
    store.add_facts(source.name, facts)
    profile = build_profile(source, pages, facts)
    profile.datasheet_sha256 = sha256
    profile_dir = data_dir() / "kb" / "profiles"
    profile_dir.mkdir(parents=True, exist_ok=True)
    json_path = profile_dir / f"{source.name}.json"
    md_path = profile_dir / f"{source.name}.md"
    json_path.write_text(profile.model_dump_json(indent=2), encoding="utf-8")
    md_path.write_text(profile_markdown(profile), encoding="utf-8")
    provenance = {
        "document": doc,
        "profile_json": str(json_path),
        "profile_markdown": str(md_path),
    }
    (profile_dir / f"{source.name}.provenance.json").write_text(
        json.dumps(provenance, ensure_ascii=False, indent=2, default=_json_default),
        encoding="utf-8",
    )
    return profile, json_path, md_path


async def _fetch_and_index(
    part_name: str,
    *,
    url: str | None,
    file: str | None,
    force: bool,
    allow_web_search: bool,
) -> tuple[PartProfile, Path, Path]:
    registry = load_registry()
    source = find_part(part_name, registry)
    downloaded = await download_datasheet(
        source,
        url=url,
        file=file,
        force=force,
        allow_web_search=allow_web_search,
    )
    return _index_pdf(
        source,
        downloaded.path,
        url=downloaded.url,
        sha256=downloaded.sha256,
        fetched_at=downloaded.fetched_at,
    )


def cmd_kb_fetch(args: argparse.Namespace) -> int:
    profile, json_path, md_path = asyncio.run(
        _fetch_and_index(
            args.part,
            url=args.url,
            file=args.file,
            force=args.force,
            allow_web_search=not args.no_web,
        )
    )
    _print_json(
        {
            "part": profile.part,
            "facts": len(profile.facts),
            "profile_json": str(json_path),
            "profile_markdown": str(md_path),
            "datasheet_sha256": profile.datasheet_sha256,
        }
    )
    return 0


def cmd_kb_search(args: argparse.Namespace) -> int:
    hits = search(args.query, part=args.part, limit=args.limit)
    if args.json:
        _print_json([hit.__dict__ for hit in hits])
    else:
        print(format_hits(hits))
    return 0


def cmd_kb_reindex(args: argparse.Namespace) -> int:
    source = find_part(args.part, load_registry())
    pdf_path = data_dir() / "datasheets" / source.name / f"{source.name}.pdf"
    if not pdf_path.exists():
        print(f"datasheet not found: {pdf_path}; run kb fetch first", file=sys.stderr)
        return 2
    import hashlib
    from datetime import datetime, timezone

    digest = hashlib.sha256(pdf_path.read_bytes()).hexdigest()
    profile, json_path, md_path = _index_pdf(
        source,
        pdf_path,
        url=source.datasheet_url or str(pdf_path),
        sha256=digest,
        fetched_at=datetime.now(timezone.utc).isoformat(),
    )
    _print_json(
        {
            "part": profile.part,
            "facts": len(profile.facts),
            "profile_json": str(json_path),
            "profile_markdown": str(md_path),
            "datasheet_sha256": profile.datasheet_sha256,
        }
    )
    return 0


def cmd_kb_list(args: argparse.Namespace) -> int:
    store = KnowledgeStore()
    _print_json(
        [
            {
                "part": doc.part,
                "url": doc.url,
                "path": doc.path,
                "sha256": doc.sha256,
                "pages": doc.pages,
                "fetched_at": doc.fetched_at,
            }
            for doc in store.list_documents()
        ]
    )
    return 0


def cmd_kb_profile(args: argparse.Namespace) -> int:
    profile_path = data_dir() / "kb" / "profiles" / f"{args.part}.json"
    if not profile_path.exists():
        print(f"profile not found: {profile_path}", file=sys.stderr)
        return 2
    profile = PartProfile.model_validate_json(profile_path.read_text(encoding="utf-8"))
    if args.json:
        _print_json(profile)
    else:
        print(profile_markdown(profile))
    return 0


def cmd_kb_prompt(args: argparse.Namespace) -> int:
    registry = load_registry()
    source = find_part(args.part, registry)
    store = KnowledgeStore()
    docs = [doc for doc in store.list_documents() if doc.part == source.name]
    if not docs:
        print("no indexed document; run `powerproof kb fetch` first", file=sys.stderr)
        return 2
    pages = extract_pages(docs[-1].path)
    selected = pages[: args.pages]
    print(extraction_prompt(source.name, [(p.page, p.text) for p in selected]))
    return 0


def cmd_standards_list(args: argparse.Namespace) -> int:
    rows = []
    for standard in STANDARD_FILES:
        pack = load_pack(standard)
        rows.append(
            {
                "standard": pack.standard_id,
                "title": pack.title,
                "adopted": pack.adopted_standard,
                "edition": pack.edition,
                "review_status": pack.review_status,
                "table_revision": pack.table_revision,
                "path": str(pack.path) if pack.path else None,
            }
        )
    _print_json(rows)
    return 0


def cmd_standards_show(args: argparse.Namespace) -> int:
    pack = load_pack(args.standard, path=args.pack)
    _print_json(
        {
            "standard": pack.standard_id,
            "title": pack.title,
            "adopted": pack.adopted_standard,
            "edition": pack.edition,
            "review_status": pack.review_status,
            "table_revision": pack.table_revision,
            "source_notes": pack.source_notes,
            "citations": pack.citations,
        }
    )
    return 0


def _safety_context(args: argparse.Namespace) -> SafetyContext:
    return SafetyContext(
        standard=args.standard,
        insulation=InsulationType(args.insulation),
        pollution_degree=PollutionDegree(args.pollution),
        material_group=MaterialGroup(args.material),
        overvoltage_category=args.ovc,
        working_voltage_v=args.voltage,
        peak_voltage_v=args.peak,
        frequency_hz=args.frequency,
        altitude_m=args.altitude,
        required_withstand_v=args.withstand,
    )


def cmd_safety_calc(args: argparse.Namespace) -> int:
    pack = load_pack(args.standard, path=args.pack)
    requirement = required_safety(_safety_context(args), pack)
    if args.json:
        _print_json(requirement)
    else:
        print(f"Standard: {requirement.standard} ({requirement.standard_edition})")
        print(f"Required clearance: {requirement.required_clearance_mm:.2f} mm")
        print(f"Required creepage:  {requirement.required_creepage_mm:.2f} mm")
        print(f"Altitude factor:    {requirement.altitude_factor:.2f}")
        print(f"Table revision:     {requirement.table_revision}")
        print("\nNotes:")
        for note in requirement.notes:
            print(f"- {note}")
    return 0


def cmd_safety_check(args: argparse.Namespace) -> int:
    snapshot = PcbSnapshot.model_validate_json(Path(args.snapshot).read_text(encoding="utf-8"))
    pack = load_pack(args.standard, path=args.pack)
    report = check_snapshot(
        snapshot,
        standard=args.standard,
        insulation=InsulationType(args.insulation),
        pollution_degree=PollutionDegree(args.pollution),
        material_group=MaterialGroup(args.material),
        altitude_m=args.altitude,
        pack=pack,
    )
    if args.html:
        target = Path(args.html)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(safety_html(report), encoding="utf-8")
        print(f"HTML report: {target}")
    if args.json:
        _print_json(report)
    else:
        print(safety_markdown(report))
    return 0 if report.passed or not args.fail_on_violation else 1


def cmd_design_plan(args: argparse.Namespace) -> int:
    spec = load_spec(args.spec)
    store = KnowledgeStore()
    registry = load_registry()
    part_name = args.part or (spec.preferred_parts[0] if spec.preferred_parts else select_part(spec))
    source = find_part(part_name, registry)
    profile_path = data_dir() / "kb" / "profiles" / f"{source.name}.json"
    profile = PartProfile.model_validate_json(profile_path.read_text(encoding="utf-8")) if profile_path.exists() else None
    plan = plan_from_spec(spec, profile=profile, store=store, part_name=part_name)
    out_dir = Path(args.out).expanduser().resolve() if args.out else repo_root() / "runs" / spec.name
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "spec.yaml").write_text(Path(args.spec).read_text(encoding="utf-8"), encoding="utf-8")
    (out_dir / "plan.json").write_text(plan.model_dump_json(indent=2), encoding="utf-8")
    (out_dir / "plan.md").write_text(design_markdown(plan), encoding="utf-8")
    if args.json:
        _print_json(plan)
    else:
        print(design_markdown(plan))
    print(f"\nArtifacts: {out_dir}")
    return 0


def cmd_design_simulate(args: argparse.Namespace) -> int:
    if args.plan:
        plan_path = Path(args.plan).expanduser().resolve()
        plan = DesignPlan.model_validate_json(plan_path.read_text(encoding="utf-8"))
        out_dir = plan_path.parent
    else:
        if not args.spec:
            raise SystemExit("--spec or --plan is required")
        spec = load_spec(args.spec)
        plan = plan_from_spec(spec, part_name=args.part)
        out_dir = Path(args.out).expanduser().resolve() if args.out else repo_root() / "runs" / spec.name
        out_dir.mkdir(parents=True, exist_ok=True)
    result = simulate_average(plan)
    (out_dir / "average_simulation.json").write_text(
        json.dumps(asdict(result), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    if args.json:
        _print_json(asdict(result))
    else:
        print(f"Topology: {result.topology}")
        print(f"Vout mean: {result.vout_mean_v:.3f} V (target {plan.spec.vout_v:.3f} V)")
        print(f"Vout min/max: {result.vout_min_v:.3f} / {result.vout_max_v:.3f} V")
        print(f"Average-model ripple: {result.vout_ripple_mv:.2f} mV")
        print(f"Inductor peak/mean: {result.inductor_peak_a:.2f} / {result.inductor_mean_a:.2f} A")
        print(f"Settling: {result.settling_ms:.3f} ms" if result.settling_ms is not None else "Settling: not reached")
        print(f"Converged within 3%: {result.converged}")
        print("\nNotes:")
        for note in result.notes:
            print(f"- {note}")
    print(f"\nArtifacts: {out_dir}")
    return 0 if result.converged else 1


def cmd_demo(args: argparse.Namespace) -> int:
    root = repo_root() / "examples"
    print("Built-in examples:")
    for path in sorted(root.glob("*")):
        print(f"- {path}")
    print("\nTry:")
    print(f"  powerproof safety check {root / 'hv_400v_fail_snapshot.json'} --insulation reinforced")
    print(f"  powerproof design plan {root / 'buck_5v2a.yaml'}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="powerproof", description="Safety-aware power design agent")
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command", required=True)

    doctor = sub.add_parser("doctor", help="check local tools and data packs")
    doctor.set_defaults(func=cmd_doctor)

    kb = sub.add_parser("kb", help="datasheet knowledge base")
    kb_sub = kb.add_subparsers(dest="kb_command", required=True)
    fetch = kb_sub.add_parser("fetch", help="download, index and profile a datasheet")
    fetch.add_argument("part")
    fetch.add_argument("--url")
    fetch.add_argument("--file")
    fetch.add_argument("--force", action="store_true")
    fetch.add_argument("--no-web", action="store_true", help="do not fall back to web search")
    fetch.set_defaults(func=cmd_kb_fetch)
    search_cmd = kb_sub.add_parser("search", help="search indexed datasheet chunks")
    search_cmd.add_argument("query")
    search_cmd.add_argument("--part")
    search_cmd.add_argument("--limit", type=int, default=8)
    search_cmd.add_argument("--json", action="store_true")
    search_cmd.set_defaults(func=cmd_kb_search)
    profile = kb_sub.add_parser("profile", help="show the extracted part profile")
    profile.add_argument("part")
    profile.add_argument("--json", action="store_true")
    profile.set_defaults(func=cmd_kb_profile)
    reindex = kb_sub.add_parser("reindex", help="re-extract and re-profile an existing PDF")
    reindex.add_argument("part")
    reindex.set_defaults(func=cmd_kb_reindex)
    list_cmd = kb_sub.add_parser("list", help="list indexed datasheets")
    list_cmd.set_defaults(func=cmd_kb_list)
    prompt = kb_sub.add_parser("prompt", help="print a model extraction prompt for a datasheet")
    prompt.add_argument("part")
    prompt.add_argument("--pages", type=int, default=4)
    prompt.set_defaults(func=cmd_kb_prompt)

    standards = sub.add_parser("standards", help="inspect GB table packs")
    standards_sub = standards.add_subparsers(dest="standards_command", required=True)
    std_list = standards_sub.add_parser("list")
    std_list.set_defaults(func=cmd_standards_list)
    std_show = standards_sub.add_parser("show")
    std_show.add_argument("--standard", default="GB/T 16935.1-2023")
    std_show.add_argument("--pack")
    std_show.set_defaults(func=cmd_standards_show)

    safety = sub.add_parser("safety", help="creepage/clearance calculation and PCB checks")
    safety_sub = safety.add_subparsers(dest="safety_command", required=True)
    calc = safety_sub.add_parser("calc")
    calc.add_argument("--standard", default="GB/T 16935.1-2023")
    calc.add_argument("--pack")
    calc.add_argument("--insulation", default="basic", choices=[x.value for x in InsulationType])
    calc.add_argument("--pollution", type=int, default=2, choices=[1, 2, 3, 4])
    calc.add_argument("--material", default="IIIa", choices=[x.value for x in MaterialGroup])
    calc.add_argument("--ovc", default="II", choices=["I", "II", "III", "IV"])
    calc.add_argument("--voltage", type=float, required=True, help="working voltage RMS/DC")
    calc.add_argument("--peak", type=float)
    calc.add_argument("--frequency", type=float, default=50.0)
    calc.add_argument("--altitude", type=float, default=2000.0)
    calc.add_argument("--withstand", type=float)
    calc.add_argument("--json", action="store_true")
    calc.set_defaults(func=cmd_safety_calc)
    check = safety_sub.add_parser("check")
    check.add_argument("snapshot")
    check.add_argument("--standard", default="GB/T 16935.1-2023")
    check.add_argument("--pack")
    check.add_argument("--insulation", default="basic", choices=[x.value for x in InsulationType])
    check.add_argument("--pollution", type=int, default=2, choices=[1, 2, 3, 4])
    check.add_argument("--material", default="IIIa", choices=[x.value for x in MaterialGroup])
    check.add_argument("--altitude", type=float, default=2000.0)
    check.add_argument("--json", action="store_true")
    check.add_argument("--html")
    check.add_argument("--fail-on-violation", action="store_true")
    check.set_defaults(func=cmd_safety_check)

    design = sub.add_parser("design", help="power design planning")
    design_sub = design.add_subparsers(dest="design_command", required=True)
    plan = design_sub.add_parser("plan")
    plan.add_argument("spec")
    plan.add_argument("--part")
    plan.add_argument("--out")
    plan.add_argument("--json", action="store_true")
    plan.set_defaults(func=cmd_design_plan)
    simulate = design_sub.add_parser("simulate")
    simulate.add_argument("spec", nargs="?")
    simulate.add_argument("--plan")
    simulate.add_argument("--part")
    simulate.add_argument("--out")
    simulate.add_argument("--json", action="store_true")
    simulate.set_defaults(func=cmd_design_simulate)

    demo = sub.add_parser("demo", help="show built-in examples")
    demo.set_defaults(func=cmd_demo)
    return parser


def main(argv: list[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except Exception as exc:  # noqa: BLE001 - CLI should print actionable failures
        print(f"powerproof: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())


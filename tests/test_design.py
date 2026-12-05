from pathlib import Path

from powerproof.design.planner import load_spec, plan_from_spec
from powerproof.design.average import simulate_average


ROOT = Path(__file__).resolve().parents[1]


def test_buck_plan_selects_non_sync_part_and_safety():
    spec = load_spec(ROOT / "examples" / "buck_5v2a.yaml")
    plan = plan_from_spec(spec)
    assert plan.part == "TPS54331"
    assert plan.part_lcsc == "C1355528"
    assert plan.safety is not None
    assert plan.safety.required_creepage_mm > 0
    assert "inductor" in plan.values


def test_boost_plan_selects_boost_part():
    spec = load_spec(ROOT / "examples" / "boost_12v1p5a.yaml")
    plan = plan_from_spec(spec)
    assert plan.part == "TPS61088"
    assert plan.spec.topology.value == "boost"
    assert plan.safety is not None


def test_average_model_converges_for_buck():
    spec = load_spec(ROOT / "examples" / "buck_5v2a.yaml")
    plan = plan_from_spec(spec)
    result = simulate_average(plan, steps=20_000)
    assert result.converged
    assert abs(result.vout_mean_v - 5.0) < 0.15


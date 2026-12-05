from pathlib import Path

from powerproof.models import InsulationType, PcbSnapshot
from powerproof.safety.checker import check_snapshot


ROOT = Path(__file__).resolve().parents[1]


def test_hv_fail_fixture_reports_clearance_and_creepage():
    snapshot = PcbSnapshot.model_validate_json(
        (ROOT / "examples" / "hv_400v_fail_snapshot.json").read_text(encoding="utf-8")
    )
    report = check_snapshot(snapshot, insulation=InsulationType.REINFORCED)
    assert report.passed is False
    assert {violation.code for violation in report.violations} == {
        "SAFE_CLEARANCE",
        "SAFE_CREEPAGE",
    }
    assert report.checked_pairs == 1


def test_hv_pass_fixture_passes():
    snapshot = PcbSnapshot.model_validate_json(
        (ROOT / "examples" / "hv_400v_pass_snapshot.json").read_text(encoding="utf-8")
    )
    report = check_snapshot(snapshot, insulation=InsulationType.REINFORCED)
    assert report.passed is True
    assert report.checked_pairs == 1


def test_same_net_is_not_a_safety_pair():
    snapshot = PcbSnapshot.model_validate_json(
        (ROOT / "examples" / "hv_400v_fail_snapshot.json").read_text(encoding="utf-8")
    )
    snapshot.objects[1].net = "HV"
    report = check_snapshot(snapshot, insulation=InsulationType.REINFORCED)
    assert report.checked_pairs == 0
    assert report.passed is True


def test_mil_units_are_converted_to_mm():
    snapshot = PcbSnapshot.model_validate_json(
        (ROOT / "examples" / "hv_400v_fail_snapshot.json").read_text(encoding="utf-8")
    )
    snapshot.units = "mil"
    # Centre distance becomes 3 mil = 0.0762 mm; still a fail, but the
    # reported measured value must be in mm, not mil.
    report = check_snapshot(snapshot, insulation=InsulationType.REINFORCED)
    assert report.violations
    assert report.violations[0].measured_mm < 0.2


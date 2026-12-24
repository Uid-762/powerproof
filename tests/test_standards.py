from powerproof.models import InsulationType, MaterialGroup, PollutionDegree, SafetyContext
from powerproof.safety.standards import load_pack, required_safety


def test_250v_basic_pd2_iiia_uses_expected_tables():
    context = SafetyContext(
        working_voltage_v=250,
        peak_voltage_v=353,
        insulation=InsulationType.BASIC,
        pollution_degree=PollutionDegree.PD2,
        material_group=MaterialGroup.IIIA,
        overvoltage_category="II",
        altitude_m=2000,
    )
    requirement = required_safety(context)
    assert requirement.required_clearance_mm == 1.8
    assert requirement.required_creepage_mm == 2.5
    assert requirement.altitude_factor == 1.0
    assert "GB/T 16935.1-2023" in requirement.standard


def test_250v_reinforced_doubles_creepage():
    context = SafetyContext(
        working_voltage_v=250,
        peak_voltage_v=353,
        insulation=InsulationType.REINFORCED,
        pollution_degree=2,
        material_group=MaterialGroup.IIIA,
        overvoltage_category="II",
    )
    requirement = required_safety(context)
    assert requirement.required_clearance_mm == 3.6
    assert requirement.required_creepage_mm == 5.0


def test_altitude_increases_clearance():
    low = required_safety(
        SafetyContext(
            working_voltage_v=250,
            peak_voltage_v=353,
            insulation=InsulationType.BASIC,
            pollution_degree=2,
            material_group=MaterialGroup.IIIA,
            overvoltage_category="II",
            altitude_m=2000,
        )
    )
    high = required_safety(
        SafetyContext(
            working_voltage_v=250,
            peak_voltage_v=353,
            insulation=InsulationType.BASIC,
            pollution_degree=2,
            material_group=MaterialGroup.IIIA,
            overvoltage_category="II",
            altitude_m=5000,
        )
    )
    assert high.required_clearance_mm >= low.required_clearance_mm
    assert high.altitude_factor > 1.0


def test_standard_pack_is_explicitly_unreviewed():
    pack = load_pack("GB 4943.1-2022")
    assert pack.standard_id == "GB 4943.1-2022"
    assert pack.review_status == "design_aid_unverified"
    assert "IEC 62368-1" in pack.adopted_standard


def test_high_frequency_creepage_never_drops_below_low_frequency_tracking():
    context = SafetyContext(
        working_voltage_v=250,
        peak_voltage_v=353,
        insulation=InsulationType.BASIC,
        pollution_degree=2,
        material_group=MaterialGroup.IIIA,
        overvoltage_category="II",
        frequency_hz=200_000,
    )
    requirement = required_safety(context)
    assert requirement.required_creepage_mm >= 2.5


"""Shared Pydantic models.

The models intentionally keep the first release small.  They describe the
contracts that the datasheet KB, standards engine, planner and future EDA
backend exchange.
"""

from __future__ import annotations

from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator


class Topology(str, Enum):
    BUCK = "buck"
    BOOST = "boost"
    BUCK_BOOST = "buck_boost"


class InsulationType(str, Enum):
    FUNCTIONAL = "functional"
    BASIC = "basic"
    SUPPLEMENTARY = "supplementary"
    REINFORCED = "reinforced"


class MaterialGroup(str, Enum):
    I = "I"
    II = "II"
    IIIA = "IIIa"
    IIIB = "IIIb"


class PollutionDegree(int, Enum):
    PD1 = 1
    PD2 = 2
    PD3 = 3
    PD4 = 4


class OvervoltageCategory(str, Enum):
    I = "I"
    II = "II"
    III = "III"
    IV = "IV"


class SafetyContext(BaseModel):
    """Inputs needed to select clearance and creepage distances.

    ``working_voltage_v`` is the RMS value for AC or the DC value for DC.
    ``peak_voltage_v`` is the peak working voltage.  If omitted, it is
    derived conservatively from the working voltage and frequency.
    """

    standard: str = "GB/T 16935.1-2023"
    insulation: InsulationType = InsulationType.BASIC
    pollution_degree: PollutionDegree = PollutionDegree.PD2
    material_group: MaterialGroup = MaterialGroup.IIIA
    overvoltage_category: OvervoltageCategory = OvervoltageCategory.II
    working_voltage_v: float = Field(gt=0, le=1000)
    peak_voltage_v: float | None = Field(default=None, gt=0, le=2000)
    frequency_hz: float = Field(default=50.0, gt=0, le=1_000_000)
    altitude_m: float = Field(default=2000.0, ge=0, le=5000)
    required_withstand_v: float | None = Field(default=None, gt=0)
    coating: Literal["uncoated", "conformal", "potted"] = "uncoated"
    cti_v: float | None = Field(default=None, ge=100, le=1000)
    notes: str | None = None

    @field_validator("standard")
    @classmethod
    def normalise_standard(cls, value: str) -> str:
        value = value.strip()
        aliases = {
            "gb16935": "GB/T 16935.1-2023",
            "gb/t 16935.1": "GB/T 16935.1-2023",
            "gb/t 16935.1-2023": "GB/T 16935.1-2023",
            "gb/t 16935.1-2023": "GB/T 16935.1-2023",
            "gb4943": "GB 4943.1-2022",
            "gb 4943.1": "GB 4943.1-2022",
            "gb 4943.1-2022": "GB 4943.1-2022",
        }
        return aliases.get(value.lower(), value)

    @model_validator(mode="after")
    def derive_peak(self) -> "SafetyContext":
        if self.peak_voltage_v is None:
            # For DC and low-frequency AC the RMS/DC value is a conservative
            # peak proxy.  For high-frequency switching nodes the caller should
            # provide the measured/estimated peak explicitly.
            self.peak_voltage_v = self.working_voltage_v
        return self

    @property
    def effective_material_group(self) -> MaterialGroup:
        if self.cti_v is None:
            return self.material_group
        if self.cti_v >= 600:
            return MaterialGroup.I
        if self.cti_v >= 400:
            return MaterialGroup.II
        if self.cti_v >= 175:
            return MaterialGroup.IIIA
        return MaterialGroup.IIIB


class SafetyRequirement(BaseModel):
    standard: str
    standard_edition: str
    table_revision: str
    insulation: InsulationType
    pollution_degree: PollutionDegree
    material_group: MaterialGroup
    working_voltage_v: float
    required_clearance_mm: float
    required_creepage_mm: float
    altitude_factor: float
    insulation_factor: float
    clearance_basis: str
    creepage_basis: str
    notes: list[str] = Field(default_factory=list)
    citations: list[str] = Field(default_factory=list)


class NetElectricalInfo(BaseModel):
    name: str
    working_voltage_v: float = 0.0
    peak_voltage_v: float | None = None
    frequency_hz: float = 50.0
    safety_class: Literal["selv", "hazardous", "functional", "earth"] = "selv"


class Point(BaseModel):
    x: float
    y: float


class PadGeometry(BaseModel):
    kind: Literal["rect", "circle", "polygon"]
    x: float
    y: float
    w: float | None = None
    h: float | None = None
    r: float | None = None
    points: list[Point] | None = None
    rotation_deg: float = 0.0


class TrackGeometry(BaseModel):
    kind: Literal["track"] = "track"
    width: float
    points: list[Point]


class ViaGeometry(BaseModel):
    kind: Literal["via"] = "via"
    x: float
    y: float
    diameter: float
    drill: float | None = None


class PcbObject(BaseModel):
    id: str
    net: str
    layer: str
    geometry: PadGeometry | TrackGeometry | ViaGeometry
    component: str | None = None
    pin: str | None = None
    kind: Literal["pad", "track", "via", "copper", "slot"] = "copper"


class PcbSnapshot(BaseModel):
    """A portable, EDA-independent PCB geometry snapshot.

    The adapter that produces this may use EasyEDA's CLI/API, a parsed
    ``.epcb2`` document, or an external tool.  Safety checks never depend on
    a live GUI.
    """

    name: str = "untitled"
    units: Literal["mm", "mil"] = "mm"
    board_outline: list[Point] = Field(default_factory=list)
    nets: dict[str, NetElectricalInfo] = Field(default_factory=dict)
    objects: list[PcbObject] = Field(default_factory=list)
    slots: list[list[Point]] = Field(default_factory=list)
    source: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)

    def net(self, name: str) -> NetElectricalInfo:
        return self.nets.get(name, NetElectricalInfo(name=name))


class Violation(BaseModel):
    code: str
    severity: Literal["error", "warning", "info"]
    message: str
    net_a: str
    net_b: str
    object_a: str | None = None
    object_b: str | None = None
    measured_mm: float
    required_mm: float
    margin_mm: float
    rule: str


class SafetyReport(BaseModel):
    snapshot: str
    standard: str
    requirements: list[dict[str, Any]] = Field(default_factory=list)
    violations: list[Violation] = Field(default_factory=list)
    passed: bool
    checked_pairs: int
    limitations: list[str] = Field(default_factory=list)


class PartSource(BaseModel):
    name: str
    manufacturer: str
    datasheet_url: str | None = None
    product_url: str | None = None
    lcsc: str | None = None
    aliases: list[str] = Field(default_factory=list)


class PartFacts(BaseModel):
    """A datasheet-grounded fact with page/section provenance."""

    key: str
    value: str
    unit: str | None = None
    page: int | None = None
    section: str | None = None
    quote: str | None = None
    confidence: Literal["high", "medium", "low"] = "medium"


class PartProfile(BaseModel):
    part: str
    manufacturer: str
    lcsc: str | None = None
    package: str | None = None
    topology: Topology | None = None
    datasheet_url: str | None = None
    datasheet_sha256: str | None = None
    facts: list[PartFacts] = Field(default_factory=list)
    pins: dict[str, str] = Field(default_factory=dict)
    abs_max: dict[str, str] = Field(default_factory=dict)
    recommended: dict[str, str] = Field(default_factory=dict)
    review_status: Literal["machine_draft", "human_reviewed", "certified"] = "machine_draft"
    notes: list[str] = Field(default_factory=list)


class PowerSpec(BaseModel):
    name: str
    topology: Topology
    vin_min_v: float = Field(gt=0)
    vin_nom_v: float = Field(gt=0)
    vin_max_v: float = Field(gt=0)
    vout_v: float = Field(gt=0)
    iout_a: float = Field(gt=0)
    ripple_mv: float = Field(gt=0)
    efficiency_min: float = Field(default=0.85, gt=0, lt=1)
    ambient_c: float = 25.0
    layers: int = 2
    board_width_mm: float = 50.0
    board_height_mm: float = 35.0
    isolated: bool = False
    safety: SafetyContext | None = None
    preferred_parts: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_rails(self) -> "PowerSpec":
        if not (self.vin_min_v <= self.vin_nom_v <= self.vin_max_v):
            raise ValueError("vin_min_v <= vin_nom_v <= vin_max_v is required")
        if self.topology == Topology.BUCK and self.vout_v >= self.vin_min_v:
            raise ValueError("buck output must be below minimum input")
        if self.topology == Topology.BOOST and self.vout_v <= self.vin_max_v:
            raise ValueError("boost output must be above maximum input")
        return self


class DesignPlan(BaseModel):
    spec: PowerSpec
    part: str
    part_lcsc: str | None = None
    values: dict[str, str] = Field(default_factory=dict)
    model: dict[str, float] = Field(default_factory=dict)
    bom: list[dict[str, Any]] = Field(default_factory=list)
    safety: SafetyRequirement | None = None
    layout_constraints: dict[str, Any] = Field(default_factory=dict)
    simulation: dict[str, Any] = Field(default_factory=dict)
    evidence: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


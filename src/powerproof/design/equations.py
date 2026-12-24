"""First-order power-stage sizing equations.

These equations are deliberately transparent.  They are a starting point for
SPICE and layout, not a replacement for datasheet reference designs.
"""

from __future__ import annotations

from dataclasses import dataclass
from math import sqrt


E96 = [
    1.00, 1.02, 1.05, 1.07, 1.10, 1.13, 1.15, 1.18, 1.21, 1.24,
    1.27, 1.30, 1.33, 1.37, 1.40, 1.43, 1.47, 1.50, 1.54, 1.58,
    1.62, 1.65, 1.69, 1.74, 1.78, 1.82, 1.87, 1.91, 1.96, 2.00,
    2.05, 2.10, 2.15, 2.21, 2.26, 2.32, 2.37, 2.43, 2.49, 2.55,
    2.61, 2.67, 2.74, 2.80, 2.87, 2.94, 3.01, 3.09, 3.16, 3.24,
    3.32, 3.40, 3.48, 3.57, 3.65, 3.74, 3.83, 3.92, 4.02, 4.12,
    4.22, 4.32, 4.42, 4.53, 4.64, 4.75, 4.87, 4.99, 5.11, 5.23,
    5.36, 5.49, 5.62, 5.76, 5.90, 6.04, 6.19, 6.34, 6.49, 6.65,
    6.81, 6.98, 7.15, 7.32, 7.50, 7.68, 7.87, 8.06, 8.25, 8.45,
    8.66, 8.87, 9.09, 9.31, 9.53, 9.76,
]


def e96_above(value: float) -> float:
    if value <= 0:
        raise ValueError("resistance must be positive")
    decade = 10 ** int(f"{value:e}".split("e")[1])
    for candidate in E96:
        resistance = candidate * decade
        if resistance >= value:
            return resistance
    return 10.0 * decade


def format_engineering(value: float, unit: str) -> str:
    if value >= 1e3:
        return f"{value / 1e3:.3g}k{unit}"
    if value >= 1:
        return f"{value:.3g}{unit}"
    if value >= 1e-3:
        return f"{value * 1e3:.3g}m{unit}"
    if value >= 1e-6:
        return f"{value * 1e6:.3g}u{unit}"
    return f"{value * 1e9:.3g}n{unit}"


@dataclass
class BuckSizing:
    duty: float
    inductor_h: float
    inductor_ripple_a: float
    inductor_peak_a: float
    inductor_rms_a: float
    output_cap_f: float
    input_cap_rms_a: float
    feedback_top_ohm: float
    feedback_bottom_ohm: float


@dataclass
class BoostSizing:
    duty: float
    inductor_h: float
    inductor_ripple_a: float
    inductor_peak_a: float
    inductor_rms_a: float
    output_cap_f: float
    input_cap_rms_a: float
    feedback_top_ohm: float
    feedback_bottom_ohm: float


def buck_sizing(
    *,
    vin_nom_v: float,
    vout_v: float,
    iout_a: float,
    fsw_hz: float,
    vref_v: float,
    ripple_mv: float,
    ripple_ratio: float = 0.30,
    feedback_bottom_ohm: float = 10_000.0,
) -> BuckSizing:
    if not (0 < vout_v < vin_nom_v):
        raise ValueError("buck requires 0 < vout < vin")
    if ripple_mv <= 0:
        raise ValueError("ripple must be positive")
    duty = vout_v / vin_nom_v
    delta_i = ripple_ratio * iout_a
    inductor = (vin_nom_v - vout_v) * duty / (fsw_hz * delta_i)
    peak = iout_a + delta_i / 2.0
    rms = sqrt(iout_a**2 + (delta_i**2) / 12.0)
    output_cap = delta_i / (8.0 * fsw_hz * (ripple_mv / 1000.0))
    input_rms = iout_a * sqrt(duty * (1.0 - duty))
    bottom = feedback_bottom_ohm
    top = e96_above(bottom * (vout_v / vref_v - 1.0))
    return BuckSizing(
        duty=duty,
        inductor_h=inductor,
        inductor_ripple_a=delta_i,
        inductor_peak_a=peak,
        inductor_rms_a=rms,
        output_cap_f=output_cap,
        input_cap_rms_a=input_rms,
        feedback_top_ohm=top,
        feedback_bottom_ohm=bottom,
    )


def boost_sizing(
    *,
    vin_nom_v: float,
    vout_v: float,
    iout_a: float,
    fsw_hz: float,
    vref_v: float,
    ripple_mv: float,
    ripple_ratio: float = 0.30,
    feedback_bottom_ohm: float = 10_000.0,
) -> BoostSizing:
    if not (0 < vin_nom_v < vout_v):
        raise ValueError("boost requires 0 < vin < vout")
    if ripple_mv <= 0:
        raise ValueError("ripple must be positive")
    duty = 1.0 - vin_nom_v / vout_v
    input_current = iout_a / (1.0 - duty)
    delta_i = ripple_ratio * input_current
    inductor = vin_nom_v * duty / (fsw_hz * delta_i)
    peak = input_current + delta_i / 2.0
    rms = sqrt(input_current**2 + (delta_i**2) / 12.0)
    output_cap = iout_a * duty / (fsw_hz * (ripple_mv / 1000.0))
    input_rms = input_current
    bottom = feedback_bottom_ohm
    top = e96_above(bottom * (vout_v / vref_v - 1.0))
    return BoostSizing(
        duty=duty,
        inductor_h=inductor,
        inductor_ripple_a=delta_i,
        inductor_peak_a=peak,
        inductor_rms_a=rms,
        output_cap_f=output_cap,
        input_cap_rms_a=input_rms,
        feedback_top_ohm=top,
        feedback_bottom_ohm=bottom,
    )


def estimated_losses_w(
    *,
    topology: str,
    vin_v: float,
    vout_v: float,
    iout_a: float,
    synchronous: bool,
    diode_drop_v: float,
) -> float:
    """Very rough loss estimate for early thermal screening.

    The value is intentionally pessimistic and must be replaced by the SPICE /
    datasheet efficiency model before a design claim is made.
    """

    if topology == "buck":
        switch_loss = 0.06 * vout_v * iout_a
        conduction = 0.03 * iout_a**2
        diode = (not synchronous) * diode_drop_v * iout_a * max(1.0 - vout_v / vin_v, 0.0)
        return switch_loss + conduction + diode + 0.25
    if topology == "boost":
        input_current = iout_a * vout_v / vin_v
        switch_loss = 0.08 * input_current * vin_v
        conduction = 0.03 * input_current**2
        return switch_loss + conduction + 0.35
    return 0.5


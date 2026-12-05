"""Fast averaged-state simulation for early design screening.

This is not a switching SPICE model.  It is a deterministic, dependency-light
pre-check that catches gross L/C/feedback mistakes before ngspice and EDA.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..models import DesignPlan, Topology


@dataclass(frozen=True)
class AverageResult:
    topology: str
    vout_mean_v: float
    vout_min_v: float
    vout_max_v: float
    vout_ripple_mv: float
    inductor_peak_a: float
    inductor_mean_a: float
    settling_ms: float | None
    converged: bool
    steps: int
    notes: list[str]


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def simulate_average(plan: DesignPlan, *, steps: int = 40_000, dt: float = 5e-7) -> AverageResult:
    model = plan.model
    topology = plan.spec.topology
    vin = float(model["vin_v"])
    vref = float(model["vout_v"])
    iout = float(model["iout_a"])
    inductance = float(model["inductor_h"])
    capacitance = float(model["output_cap_f"])
    if inductance <= 0 or capacitance <= 0:
        raise ValueError("positive L and C are required")
    rl = 0.02
    load_r = vref / iout
    # A deliberately slow PI loop; the feed-forward term does most of the work.
    kp = 0.015
    ki = 30.0
    integral = 0.0
    i_l = 0.0
    v_out = 0.0
    samples: list[tuple[float, float, float]] = []
    settle_at: float | None = None
    for step in range(steps):
        t = step * dt
        # Soft-start target over the first 1 ms.
        target = vref * min(1.0, t / 0.001)
        error = target - v_out
        integral = _clamp(integral + error * dt, -2.0, 2.0)
        if topology == Topology.BUCK:
            duty_ff = target / vin if target > 0 else 0.0
            duty = duty_ff + kp * error + ki * integral
        elif topology == Topology.BOOST:
            duty_ff = 1.0 - vin / max(target, vin * 0.5)
            duty = duty_ff + kp * error + ki * integral
        else:
            raise NotImplementedError("average model supports buck and boost only")
        duty = _clamp(duty, 0.02, 0.95)
        if topology == Topology.BUCK:
            di = (duty * vin - v_out - i_l * rl) / inductance
            dv = (i_l - v_out / load_r) / capacitance
        else:
            di = (vin - (1.0 - duty) * v_out - i_l * rl) / inductance
            dv = ((1.0 - duty) * i_l - v_out / load_r) / capacitance
        i_l = max(0.0, i_l + di * dt)
        v_out = max(0.0, v_out + dv * dt)
        samples.append((t, v_out, i_l))
        if settle_at is None and t > 0.002 and abs(v_out - vref) <= 0.02 * vref:
            settle_at = t
    tail = samples[-max(1, steps // 10) :]
    vout_values = [sample[1] for sample in tail]
    il_values = [sample[2] for sample in tail]
    vout_mean = sum(vout_values) / len(vout_values)
    ripple = (max(vout_values) - min(vout_values)) * 1000.0
    notes = [
        "Averaged model: no switching ripple, ESR/ESL, diode reverse recovery or vendor loop compensation.",
        "Use ngspice switching-level simulation and client DRC before claiming a design pass.",
    ]
    return AverageResult(
        topology=topology.value,
        vout_mean_v=vout_mean,
        vout_min_v=min(vout_values),
        vout_max_v=max(vout_values),
        vout_ripple_mv=ripple,
        inductor_peak_a=max(il_values),
        inductor_mean_a=sum(il_values) / len(il_values),
        settling_ms=settle_at * 1000.0 if settle_at is not None else None,
        converged=abs(vout_mean - vref) <= 0.03 * vref,
        steps=steps,
        notes=notes,
    )


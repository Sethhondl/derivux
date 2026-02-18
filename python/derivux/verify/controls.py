"""
Control Systems Verification - Stability and performance checks.

This module provides verification functions for control system designs.
It encodes expert knowledge about what makes a "good" controller so
non-experts get automatic safety checks.

Key checks:
- Stability margins (gain margin > 6dB, phase margin > 45°)
- Pole locations (all in left half plane for stability)
- Step response characteristics (settling time, overshoot)
- Nonlinear performance (sim vs specs, integrator windup risk)
- Observer design (pole placement relative to plant uncertainty)

These are the checks a control systems engineer would perform before
deploying a controller. By automating them, we ensure engineers don't
skip critical safety validation.
"""

import logging
import math
from dataclasses import dataclass
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)


class VerificationStatus(Enum):
    """Status of a verification check."""
    PASS = "pass"
    WARN = "warn"
    FAIL = "fail"
    UNKNOWN = "unknown"


@dataclass
class ControlsVerificationResult:
    """Result of a control system verification check.

    Attributes:
        name: Name of the check performed
        status: Pass/warn/fail status
        value: Measured value
        threshold: Threshold for comparison
        unit: Unit of measurement
        message: Human-readable explanation
        details: Additional details/recommendations
    """
    name: str
    status: VerificationStatus
    value: Optional[float] = None
    threshold: Optional[float] = None
    unit: str = ""
    message: str = ""
    details: str = ""

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary."""
        return {
            "name": self.name,
            "status": self.status.value,
            "value": self.value,
            "threshold": self.threshold,
            "unit": self.unit,
            "message": self.message,
            "details": self.details,
        }

    @property
    def passed(self) -> bool:
        """Check if verification passed."""
        return self.status == VerificationStatus.PASS


def check_stability_margins(
    gain_margin_db: float,
    phase_margin_deg: float,
    min_gain_margin_db: float = 6.0,
    min_phase_margin_deg: float = 45.0,
) -> List[ControlsVerificationResult]:
    """Check stability margins against recommended minimums.

    Stability margins indicate how much the loop gain or phase can change
    before the system becomes unstable. Typical design requirements:
    - Gain margin ≥ 6 dB (factor of 2)
    - Phase margin ≥ 45° (reasonable for most systems)

    Why these values?
    - 6 dB gain margin provides factor-of-2 safety against gain uncertainty
    - 45° phase margin gives good transient response (not too oscillatory)
    - Lower margins may work but are more sensitive to modeling errors

    Args:
        gain_margin_db: Measured gain margin in dB
        phase_margin_deg: Measured phase margin in degrees
        min_gain_margin_db: Minimum acceptable gain margin (default 6 dB)
        min_phase_margin_deg: Minimum acceptable phase margin (default 45°)

    Returns:
        List of ControlsVerificationResult for each check
    """
    results = []

    # Check gain margin
    if gain_margin_db >= min_gain_margin_db:
        gm_status = VerificationStatus.PASS
        gm_message = f"Gain margin {gain_margin_db:.1f} dB meets requirement"
        gm_details = ""
    elif gain_margin_db >= min_gain_margin_db * 0.5:
        gm_status = VerificationStatus.WARN
        gm_message = f"Gain margin {gain_margin_db:.1f} dB is marginal"
        gm_details = (
            "Consider reducing controller gain for more robustness. "
            "Low gain margin means small parameter changes could cause instability."
        )
    else:
        gm_status = VerificationStatus.FAIL
        gm_message = f"Gain margin {gain_margin_db:.1f} dB is insufficient"
        gm_details = (
            "CRITICAL: System may be unstable with realistic parameter variations. "
            "Reduce controller gain or redesign the compensator."
        )

    results.append(ControlsVerificationResult(
        name="gain_margin",
        status=gm_status,
        value=gain_margin_db,
        threshold=min_gain_margin_db,
        unit="dB",
        message=gm_message,
        details=gm_details,
    ))

    # Check phase margin
    if phase_margin_deg >= min_phase_margin_deg:
        pm_status = VerificationStatus.PASS
        pm_message = f"Phase margin {phase_margin_deg:.1f}° meets requirement"
        pm_details = ""
    elif phase_margin_deg >= min_phase_margin_deg * 0.5:
        pm_status = VerificationStatus.WARN
        pm_message = f"Phase margin {phase_margin_deg:.1f}° is marginal"
        pm_details = (
            "Step response may be oscillatory. Consider adding phase lead "
            "or reducing bandwidth. Low phase margin often means large overshoot."
        )
    else:
        pm_status = VerificationStatus.FAIL
        pm_message = f"Phase margin {phase_margin_deg:.1f}° is insufficient"
        pm_details = (
            "CRITICAL: System will likely have excessive overshoot or oscillation. "
            "Add phase lead compensation or reduce controller bandwidth."
        )

    results.append(ControlsVerificationResult(
        name="phase_margin",
        status=pm_status,
        value=phase_margin_deg,
        threshold=min_phase_margin_deg,
        unit="deg",
        message=pm_message,
        details=pm_details,
    ))

    return results


def check_pole_locations(
    poles: List[complex],
    min_damping: float = 0.1,
    warn_damping: float = 0.3,
) -> List[ControlsVerificationResult]:
    """Check closed-loop pole locations for stability and performance.

    Poles in the right half plane (positive real part) indicate instability.
    Poles close to the imaginary axis indicate poor damping (oscillation).

    Damping ratio approximation for complex poles:
    ζ ≈ -Re(p) / |p|

    Args:
        poles: List of closed-loop poles (complex numbers)
        min_damping: Minimum acceptable damping ratio (0.1 = very underdamped)
        warn_damping: Warning threshold for damping ratio (0.3 = underdamped)

    Returns:
        List of ControlsVerificationResult
    """
    results = []
    unstable_poles = []
    underdamped_poles = []
    min_observed_damping = float('inf')

    for i, pole in enumerate(poles):
        real_part = pole.real
        imag_part = pole.imag

        # Check for instability (RHP poles)
        if real_part > 1e-10:  # Small tolerance for numerical issues
            unstable_poles.append(pole)

        # Check damping for complex poles
        if abs(imag_part) > 1e-10:  # Complex pole
            magnitude = abs(pole)
            if magnitude > 1e-10:
                damping = -real_part / magnitude
                min_observed_damping = min(min_observed_damping, damping)
                if damping < min_damping:
                    underdamped_poles.append((pole, damping))

    # Stability check
    if unstable_poles:
        results.append(ControlsVerificationResult(
            name="stability",
            status=VerificationStatus.FAIL,
            message=f"System is UNSTABLE with {len(unstable_poles)} RHP pole(s)",
            details=(
                f"Poles in right half plane: {unstable_poles}. "
                "Redesign the controller to move all poles to the left half plane."
            ),
        ))
    else:
        results.append(ControlsVerificationResult(
            name="stability",
            status=VerificationStatus.PASS,
            message="All poles in left half plane - system is stable",
        ))

    # Damping check
    if underdamped_poles:
        worst_damping = min(d for _, d in underdamped_poles)
        if worst_damping < min_damping:
            status = VerificationStatus.FAIL
            message = f"Critically underdamped poles (ζ = {worst_damping:.3f})"
        else:
            status = VerificationStatus.WARN
            message = f"Underdamped poles detected (ζ = {worst_damping:.3f})"

        results.append(ControlsVerificationResult(
            name="damping",
            status=status,
            value=worst_damping,
            threshold=warn_damping,
            message=message,
            details=(
                "Low damping causes oscillatory response with large overshoot. "
                "Consider adding damping via derivative action or lead compensation."
            ),
        ))
    elif min_observed_damping != float('inf'):
        results.append(ControlsVerificationResult(
            name="damping",
            status=VerificationStatus.PASS,
            value=min_observed_damping,
            threshold=warn_damping,
            message=f"Adequate damping (ζ = {min_observed_damping:.3f})",
        ))

    return results


def check_step_response(
    rise_time: Optional[float] = None,
    settling_time: Optional[float] = None,
    overshoot_percent: Optional[float] = None,
    steady_state_error: Optional[float] = None,
    max_overshoot_percent: float = 20.0,
    max_settling_time_factor: float = 10.0,  # Multiple of rise time
    max_steady_state_error: float = 0.02,  # 2%
) -> List[ControlsVerificationResult]:
    """Check step response characteristics against typical requirements.

    Step response metrics tell us about transient and steady-state performance:
    - Rise time: How fast the system responds
    - Settling time: How long until oscillations die out
    - Overshoot: How much the response exceeds final value
    - Steady-state error: Final tracking error

    Args:
        rise_time: Time to go from 10% to 90% of final value
        settling_time: Time until response stays within 2% of final value
        overshoot_percent: Peak overshoot as percentage
        steady_state_error: Final error (as fraction, not percent)
        max_overshoot_percent: Maximum acceptable overshoot (default 20%)
        max_settling_time_factor: Max settling time as multiple of rise time
        max_steady_state_error: Maximum acceptable steady-state error

    Returns:
        List of ControlsVerificationResult
    """
    results = []

    # Check overshoot
    if overshoot_percent is not None:
        if overshoot_percent <= max_overshoot_percent:
            results.append(ControlsVerificationResult(
                name="overshoot",
                status=VerificationStatus.PASS,
                value=overshoot_percent,
                threshold=max_overshoot_percent,
                unit="%",
                message=f"Overshoot {overshoot_percent:.1f}% is acceptable",
            ))
        elif overshoot_percent <= max_overshoot_percent * 2:
            results.append(ControlsVerificationResult(
                name="overshoot",
                status=VerificationStatus.WARN,
                value=overshoot_percent,
                threshold=max_overshoot_percent,
                unit="%",
                message=f"Overshoot {overshoot_percent:.1f}% exceeds recommended maximum",
                details="Consider reducing controller gains or adding derivative action.",
            ))
        else:
            results.append(ControlsVerificationResult(
                name="overshoot",
                status=VerificationStatus.FAIL,
                value=overshoot_percent,
                threshold=max_overshoot_percent,
                unit="%",
                message=f"Overshoot {overshoot_percent:.1f}% is excessive",
                details=(
                    "Large overshoot may cause actuator saturation or damage. "
                    "Significantly reduce proportional gain or redesign controller."
                ),
            ))

    # Check settling time vs rise time ratio
    if settling_time is not None and rise_time is not None and rise_time > 0:
        ratio = settling_time / rise_time
        if ratio <= max_settling_time_factor:
            results.append(ControlsVerificationResult(
                name="settling_ratio",
                status=VerificationStatus.PASS,
                value=ratio,
                threshold=max_settling_time_factor,
                message=f"Settling time / rise time ratio ({ratio:.1f}) is acceptable",
            ))
        else:
            results.append(ControlsVerificationResult(
                name="settling_ratio",
                status=VerificationStatus.WARN,
                value=ratio,
                threshold=max_settling_time_factor,
                message=f"Settling takes {ratio:.1f}x longer than rise time",
                details=(
                    "This indicates oscillatory behavior or poor damping. "
                    "Consider increasing damping or reducing integral action."
                ),
            ))

    # Check steady-state error
    if steady_state_error is not None:
        error_percent = abs(steady_state_error) * 100
        if abs(steady_state_error) <= max_steady_state_error:
            results.append(ControlsVerificationResult(
                name="steady_state_error",
                status=VerificationStatus.PASS,
                value=error_percent,
                threshold=max_steady_state_error * 100,
                unit="%",
                message=f"Steady-state error {error_percent:.2f}% is acceptable",
            ))
        else:
            results.append(ControlsVerificationResult(
                name="steady_state_error",
                status=VerificationStatus.WARN,
                value=error_percent,
                threshold=max_steady_state_error * 100,
                unit="%",
                message=f"Steady-state error {error_percent:.2f}% exceeds requirement",
                details=(
                    "Consider adding integral action to eliminate steady-state error. "
                    "A PI or PID controller will drive error to zero for step inputs."
                ),
            ))

    return results


def check_nonlinear_performance(
    settling_time: Optional[float] = None,
    overshoot_percent: Optional[float] = None,
    steady_state_error: Optional[float] = None,
    peak_value: Optional[float] = None,
    setpoint: Optional[float] = None,
    max_settling_time: Optional[float] = None,
    max_overshoot_percent: float = 5.0,
    max_steady_state_error: float = 0.02,
) -> List[ControlsVerificationResult]:
    """Check nonlinear simulation results against performance specs.

    Unlike check_step_response (which analyzes linear model step responses),
    this function validates the actual nonlinear simulation output. This is
    critical because linear analysis can be misleading for systems with:
    - Initial conditions far from equilibrium
    - Significant nonlinearities (saturation, dead zones, bilinear terms)
    - Large-signal operation

    The chemostat bioreactor exam showed that a controller meeting all linear
    specs can fail catastrophically on the nonlinear plant (361% overshoot,
    6x settling time) due to integrator windup and observer error amplification.

    Args:
        settling_time: Measured settling time from nonlinear sim
        overshoot_percent: Measured overshoot from nonlinear sim (%)
        steady_state_error: Final tracking error (fraction, not %)
        peak_value: Peak output value from simulation
        setpoint: Desired setpoint value
        max_settling_time: Maximum acceptable settling time (absolute, in same units)
        max_overshoot_percent: Maximum acceptable overshoot (default 5%)
        max_steady_state_error: Maximum acceptable SSE (default 2%)

    Returns:
        List of ControlsVerificationResult
    """
    results = []

    # Check settling time against absolute spec
    if settling_time is not None and max_settling_time is not None:
        if settling_time <= max_settling_time:
            results.append(ControlsVerificationResult(
                name="nonlinear_settling_time",
                status=VerificationStatus.PASS,
                value=settling_time,
                threshold=max_settling_time,
                message=f"Nonlinear settling time {settling_time:.2f} meets spec ({max_settling_time})",
            ))
        elif settling_time <= max_settling_time * 1.5:
            results.append(ControlsVerificationResult(
                name="nonlinear_settling_time",
                status=VerificationStatus.WARN,
                value=settling_time,
                threshold=max_settling_time,
                message=f"Nonlinear settling time {settling_time:.2f} marginally exceeds spec ({max_settling_time})",
                details=(
                    "The nonlinear plant is slower than the linear model predicts. "
                    "Consider more aggressive pole placement or reducing integrator gain "
                    "to prevent windup during the initial transient."
                ),
            ))
        else:
            ratio = settling_time / max_settling_time
            results.append(ControlsVerificationResult(
                name="nonlinear_settling_time",
                status=VerificationStatus.FAIL,
                value=settling_time,
                threshold=max_settling_time,
                message=f"Nonlinear settling time {settling_time:.2f} is {ratio:.1f}x the spec ({max_settling_time})",
                details=(
                    "Significant linear-nonlinear mismatch. Common causes: "
                    "integrator windup from ICs far from equilibrium, "
                    "actuator saturation, or observer estimation errors. "
                    "Try scaling Ki by 0.001-0.01 or using anti-windup."
                ),
            ))

    # Check overshoot from nonlinear sim
    if overshoot_percent is not None:
        if overshoot_percent <= max_overshoot_percent:
            results.append(ControlsVerificationResult(
                name="nonlinear_overshoot",
                status=VerificationStatus.PASS,
                value=overshoot_percent,
                threshold=max_overshoot_percent,
                unit="%",
                message=f"Nonlinear overshoot {overshoot_percent:.1f}% meets spec",
            ))
        elif overshoot_percent <= max_overshoot_percent * 5:
            results.append(ControlsVerificationResult(
                name="nonlinear_overshoot",
                status=VerificationStatus.WARN,
                value=overshoot_percent,
                threshold=max_overshoot_percent,
                unit="%",
                message=f"Nonlinear overshoot {overshoot_percent:.1f}% exceeds spec ({max_overshoot_percent}%)",
                details=(
                    "Overshoot on the nonlinear plant exceeds the linear prediction. "
                    "If using integral action, consider scaling Ki down (e.g., Ki * 0.001) "
                    "to reduce windup during initial transient from far-from-equilibrium ICs."
                ),
            ))
        else:
            results.append(ControlsVerificationResult(
                name="nonlinear_overshoot",
                status=VerificationStatus.FAIL,
                value=overshoot_percent,
                threshold=max_overshoot_percent,
                unit="%",
                message=f"DANGEROUS: Nonlinear overshoot {overshoot_percent:.1f}% is catastrophic",
                details=(
                    "Overshoot this large indicates a fundamental design issue on the "
                    "nonlinear plant. In physical systems (bioreactors, mechanical systems), "
                    "this could cause damage or instability. Check: (1) integrator windup, "
                    "(2) observer poles too fast for nonlinear plant, "
                    "(3) initial conditions far from linearization point."
                ),
            ))

    # Compute overshoot from peak if not directly provided
    if overshoot_percent is None and peak_value is not None and setpoint is not None:
        if setpoint != 0:
            computed_os = ((peak_value - setpoint) / setpoint) * 100
            if computed_os > 0:
                # Recurse with computed value
                os_results = check_nonlinear_performance(
                    overshoot_percent=computed_os,
                    max_overshoot_percent=max_overshoot_percent,
                )
                results.extend(os_results)

    # Check SSE
    if steady_state_error is not None:
        error_percent = abs(steady_state_error) * 100
        if abs(steady_state_error) <= max_steady_state_error:
            results.append(ControlsVerificationResult(
                name="nonlinear_sse",
                status=VerificationStatus.PASS,
                value=error_percent,
                threshold=max_steady_state_error * 100,
                unit="%",
                message=f"Nonlinear SSE {error_percent:.2f}% meets spec",
            ))
        else:
            results.append(ControlsVerificationResult(
                name="nonlinear_sse",
                status=VerificationStatus.FAIL,
                value=error_percent,
                threshold=max_steady_state_error * 100,
                unit="%",
                message=f"Nonlinear SSE {error_percent:.2f}% exceeds spec",
                details=(
                    "Non-zero steady-state error on nonlinear plant despite integral action "
                    "may indicate the simulation hasn't reached steady state, or the "
                    "integrator is saturated. Extend simulation time or check for windup."
                ),
            ))

    return results


def check_integrator_windup_risk(
    ki_magnitude: float,
    ic_distance: float,
    equilibrium_magnitude: float = 1.0,
    ki_threshold: float = 100.0,
    distance_threshold: float = 0.5,
) -> ControlsVerificationResult:
    """Check for integrator windup risk from large Ki and far-from-equilibrium ICs.

    When initial conditions are far from the linearization equilibrium point,
    a large integrator gain (Ki) will cause the integrator state to wind up
    aggressively during the initial transient. This is because the large initial
    error is integrated before the state feedback can stabilize the system.

    The practical fix is to scale Ki down (e.g., by 0.001) to get the benefits
    of integral action (zero SSE at steady state) without the transient cost.

    This insight comes from the chemostat bioreactor exam where:
    - Raw Ki from pole placement: 1459
    - ICs: [0, 1, 1] vs equilibrium [2.18, 1.40, 1.0]
    - Without scaling: 30% overshoot, 5.9 hr settling
    - With Ki * 0.001: 0% overshoot, 2.8 hr settling

    Args:
        ki_magnitude: Absolute value of the integrator gain
        ic_distance: Euclidean distance from ICs to equilibrium point
        equilibrium_magnitude: Magnitude of the equilibrium state (for normalization)
        ki_threshold: Ki magnitude above which windup risk is checked (default 100)
        distance_threshold: Normalized IC distance above which risk is elevated

    Returns:
        ControlsVerificationResult
    """
    # Normalize IC distance by equilibrium magnitude
    if equilibrium_magnitude > 0:
        normalized_distance = ic_distance / equilibrium_magnitude
    else:
        normalized_distance = ic_distance

    # Compute risk metric: product of Ki and distance captures windup severity
    risk_metric = abs(ki_magnitude) * normalized_distance

    if abs(ki_magnitude) < ki_threshold or normalized_distance < distance_threshold:
        return ControlsVerificationResult(
            name="integrator_windup_risk",
            status=VerificationStatus.PASS,
            value=risk_metric,
            message="Integrator windup risk is low",
            details=(
                f"|Ki| = {ki_magnitude:.1f}, IC distance = {ic_distance:.2f} "
                f"(normalized: {normalized_distance:.2f})"
            ),
        )

    if risk_metric > 1000:
        return ControlsVerificationResult(
            name="integrator_windup_risk",
            status=VerificationStatus.FAIL,
            value=risk_metric,
            message=(
                f"HIGH windup risk: |Ki|={ki_magnitude:.1f} with ICs "
                f"{normalized_distance:.1f}x from equilibrium"
            ),
            details=(
                "Large Ki combined with initial conditions far from equilibrium "
                "will cause severe integrator windup during startup. "
                "RECOMMENDATION: Scale Ki by 0.001-0.01 (e.g., Ki_effective = Ki * 0.001). "
                "This preserves zero steady-state error while preventing transient overshoot. "
                "Alternatively, implement anti-windup with saturation limits."
            ),
        )

    return ControlsVerificationResult(
        name="integrator_windup_risk",
        status=VerificationStatus.WARN,
        value=risk_metric,
        message=(
            f"Moderate windup risk: |Ki|={ki_magnitude:.1f} with ICs "
            f"{normalized_distance:.1f}x from equilibrium"
        ),
        details=(
            "Consider scaling Ki down or adding anti-windup to prevent "
            "overshoot during the initial transient. Run nonlinear simulation "
            "to verify before finalizing the design."
        ),
    )


def check_observer_pole_placement(
    observer_poles: List[complex],
    controller_poles: List[complex],
    is_nonlinear_plant: bool = False,
    ic_distance: Optional[float] = None,
) -> List[ControlsVerificationResult]:
    """Check observer pole placement relative to controller poles and plant type.

    Textbooks recommend observer poles 3-5x faster than controller poles
    (separation principle). However, on nonlinear plants with ICs far from
    the linearization point, fast observers AMPLIFY estimation errors because:

    1. The linearized model is inaccurate far from equilibrium
    2. Fast observer gains magnify the model mismatch
    3. Large estimation errors feed into the state feedback, causing oscillations

    The counterintuitive fix: use SLOWER observer poles (even slower than
    controller poles). This makes the observer more forgiving of model uncertainty.

    This insight comes from the chemostat bioreactor exam:
    - Textbook approach (poles 5x faster): 361% overshoot, 15.5 hr settling
    - Conservative poles (slower than controller): 0% overshoot, 2.8 hr settling

    Args:
        observer_poles: Observer pole locations (complex numbers)
        controller_poles: Controller (closed-loop) pole locations
        is_nonlinear_plant: Whether the plant has significant nonlinearities
        ic_distance: Optional distance from ICs to equilibrium

    Returns:
        List of ControlsVerificationResult
    """
    results = []

    if not observer_poles or not controller_poles:
        return results

    # Compute speed metrics (magnitude of real parts)
    obs_speeds = [abs(p.real) for p in observer_poles if abs(p.real) > 1e-10]
    ctrl_speeds = [abs(p.real) for p in controller_poles if abs(p.real) > 1e-10]

    if not obs_speeds or not ctrl_speeds:
        return results

    avg_obs_speed = sum(obs_speeds) / len(obs_speeds)
    avg_ctrl_speed = sum(ctrl_speeds) / len(ctrl_speeds)
    max_obs_speed = max(obs_speeds)
    max_ctrl_speed = max(ctrl_speeds)

    speed_ratio = avg_obs_speed / avg_ctrl_speed if avg_ctrl_speed > 0 else float('inf')

    if is_nonlinear_plant:
        # For nonlinear plants: warn about fast observers
        if speed_ratio > 5:
            results.append(ControlsVerificationResult(
                name="observer_speed_ratio",
                status=VerificationStatus.FAIL,
                value=speed_ratio,
                threshold=3.0,
                message=(
                    f"Observer poles are {speed_ratio:.1f}x faster than controller — "
                    f"RISKY for nonlinear plant"
                ),
                details=(
                    "Fast observers amplify linearization errors on nonlinear plants. "
                    "When ICs are far from equilibrium, the linear model is inaccurate "
                    "and fast observer gains magnify the estimation error. "
                    "RECOMMENDATION: Place observer poles at or SLOWER than controller poles "
                    "(e.g., [-0.9, -0.95, -1.0] when controller poles are around -1). "
                    "Start conservative and increase speed only if performance requires it."
                ),
            ))
        elif speed_ratio > 3:
            results.append(ControlsVerificationResult(
                name="observer_speed_ratio",
                status=VerificationStatus.WARN,
                value=speed_ratio,
                threshold=3.0,
                message=(
                    f"Observer poles are {speed_ratio:.1f}x faster than controller — "
                    f"verify on nonlinear plant"
                ),
                details=(
                    "For nonlinear plants, the textbook '3-5x faster' observer rule "
                    "can cause problems. Run a nonlinear simulation to verify the "
                    "observer doesn't amplify estimation errors. Consider slower poles "
                    "if overshoot or oscillation appears."
                ),
            ))
        else:
            results.append(ControlsVerificationResult(
                name="observer_speed_ratio",
                status=VerificationStatus.PASS,
                value=speed_ratio,
                threshold=3.0,
                message=f"Observer speed ratio {speed_ratio:.1f}x is conservative for nonlinear plant",
                details=(
                    "Conservative observer poles reduce sensitivity to linearization "
                    "errors. Good choice for nonlinear systems."
                ),
            ))
    else:
        # For linear plants: standard textbook recommendation
        if speed_ratio < 2:
            results.append(ControlsVerificationResult(
                name="observer_speed_ratio",
                status=VerificationStatus.WARN,
                value=speed_ratio,
                threshold=3.0,
                message=f"Observer poles only {speed_ratio:.1f}x faster than controller",
                details=(
                    "For linear plants, observer poles are typically placed 3-5x faster "
                    "than controller poles to ensure state estimates converge quickly. "
                    "Consider faster observer poles for better estimation performance."
                ),
            ))
        elif speed_ratio <= 10:
            results.append(ControlsVerificationResult(
                name="observer_speed_ratio",
                status=VerificationStatus.PASS,
                value=speed_ratio,
                threshold=3.0,
                message=f"Observer speed ratio {speed_ratio:.1f}x follows separation principle",
            ))
        else:
            results.append(ControlsVerificationResult(
                name="observer_speed_ratio",
                status=VerificationStatus.WARN,
                value=speed_ratio,
                threshold=10.0,
                message=f"Observer poles {speed_ratio:.1f}x faster than controller — may amplify noise",
                details=(
                    "Very fast observer poles increase sensitivity to measurement noise. "
                    "Consider moderating to 3-5x unless noise is negligible."
                ),
            ))

    # Check that all observer poles are stable
    unstable_obs = [p for p in observer_poles if p.real > 1e-10]
    if unstable_obs:
        results.append(ControlsVerificationResult(
            name="observer_stability",
            status=VerificationStatus.FAIL,
            message=f"Observer has {len(unstable_obs)} unstable pole(s)!",
            details=f"Unstable observer poles: {unstable_obs}. Observer will diverge.",
        ))

    return results


def summarize_controls_verification(
    results: List[ControlsVerificationResult]
) -> Dict[str, Any]:
    """Summarize multiple verification results.

    Args:
        results: List of verification results

    Returns:
        Summary dict with overall status and details
    """
    if not results:
        return {
            "overall_status": "unknown",
            "passed": 0,
            "warnings": 0,
            "failures": 0,
            "checks": [],
        }

    passed = sum(1 for r in results if r.status == VerificationStatus.PASS)
    warnings = sum(1 for r in results if r.status == VerificationStatus.WARN)
    failures = sum(1 for r in results if r.status == VerificationStatus.FAIL)

    if failures > 0:
        overall = "fail"
    elif warnings > 0:
        overall = "warn"
    else:
        overall = "pass"

    return {
        "overall_status": overall,
        "passed": passed,
        "warnings": warnings,
        "failures": failures,
        "checks": [r.to_dict() for r in results],
    }

"""
Controls Validate Tool - Programmatic post-simulation validation.

This tool bridges the gap between the verification module (verify/controls.py)
and the agent workflow. Instead of the agent reading simulation output and
making subjective judgments, it calls this tool with measured metrics and
gets structured PASS/WARN/FAIL results with remediation suggestions.

The agent MUST call this after every nonlinear simulation. The workflow
engine enforces this by blocking step advancement on checkpoint failure.
"""

import logging
from typing import Any, Dict, List, Optional

from ..verify.controls import (
    ControlsVerificationResult,
    VerificationStatus,
    check_nonlinear_performance,
    check_integrator_windup_risk,
    check_observer_pole_placement,
    summarize_controls_verification,
)

logger = logging.getLogger(__name__)


def execute_controls_validate(args: Dict[str, Any]) -> Dict[str, Any]:
    """Execute controls validation on measured simulation metrics.

    This is a pure-Python tool — no MATLAB engine needed. It runs the
    verification checks from verify/controls.py and returns a structured
    result the agent can act on.

    Args:
        args: Dictionary with measured metrics and spec overrides:
            - settling_time (float): Measured settling time
            - overshoot_percent (float): Measured overshoot %
            - steady_state_error (float): Measured SSE as fraction
            - peak_value (float): Peak output value
            - setpoint (float): Desired setpoint
            - max_settling_time (float): Spec max settling time
            - max_overshoot_percent (float): Spec max overshoot (default 1.0)
            - max_sse (float): Spec max SSE fraction (default 0.02)
            - ki_magnitude (float): |Ki| for windup check
            - ic_distance (float): IC-to-equilibrium distance
            - observer_poles (list): Observer pole locations
            - controller_poles (list): Controller pole locations
            - is_nonlinear (bool): Nonlinear plant flag (default True)

    Returns:
        Dict with structured validation results
    """
    all_results: List[ControlsVerificationResult] = []

    # --- Nonlinear performance checks ---
    settling_time = args.get("settling_time")
    overshoot_percent = args.get("overshoot_percent")
    steady_state_error = args.get("steady_state_error")
    peak_value = args.get("peak_value")
    setpoint = args.get("setpoint")
    max_settling_time = args.get("max_settling_time")
    max_overshoot_percent = args.get("max_overshoot_percent", 1.0)
    max_sse = args.get("max_sse", 0.02)

    perf_results = check_nonlinear_performance(
        settling_time=settling_time,
        overshoot_percent=overshoot_percent,
        steady_state_error=steady_state_error,
        peak_value=peak_value,
        setpoint=setpoint,
        max_settling_time=max_settling_time,
        max_overshoot_percent=max_overshoot_percent,
        max_steady_state_error=max_sse,
    )
    all_results.extend(perf_results)

    # --- Integrator windup risk ---
    ki_magnitude = args.get("ki_magnitude")
    ic_distance = args.get("ic_distance")

    if ki_magnitude is not None and ic_distance is not None:
        windup_result = check_integrator_windup_risk(
            ki_magnitude=ki_magnitude,
            ic_distance=ic_distance,
        )
        all_results.append(windup_result)

    # --- Observer pole placement ---
    observer_poles_raw = args.get("observer_poles")
    controller_poles_raw = args.get("controller_poles")
    is_nonlinear = args.get("is_nonlinear", True)

    if observer_poles_raw and controller_poles_raw:
        observer_poles = _parse_poles(observer_poles_raw)
        controller_poles = _parse_poles(controller_poles_raw)

        obs_results = check_observer_pole_placement(
            observer_poles=observer_poles,
            controller_poles=controller_poles,
            is_nonlinear_plant=is_nonlinear,
            ic_distance=ic_distance,
        )
        all_results.extend(obs_results)

    # --- Summarize ---
    summary = summarize_controls_verification(all_results)

    # Determine if iteration is needed
    has_failures = summary["failures"] > 0
    has_warnings = summary["warnings"] > 0

    # Build remediation suggestions from failed/warned checks
    remediations = []
    for result in all_results:
        if result.status == VerificationStatus.FAIL and result.details:
            remediations.append(f"[FAIL] {result.name}: {result.details}")
        elif result.status == VerificationStatus.WARN and result.details:
            remediations.append(f"[WARN] {result.name}: {result.details}")

    # Format human-readable output
    status_line = f"Overall: {summary['overall_status'].upper()}"
    stats_line = (
        f"Checks: {summary['passed']} passed, "
        f"{summary['warnings']} warnings, "
        f"{summary['failures']} failures"
    )

    detail_lines = []
    for check in summary["checks"]:
        icon = {"pass": "PASS", "warn": "WARN", "fail": "FAIL"}.get(
            check["status"], "????"
        )
        value_str = f" ({check['value']}{check['unit']})" if check.get("value") is not None else ""
        threshold_str = (
            f" vs {check['threshold']}{check['unit']}"
            if check.get("threshold") is not None
            else ""
        )
        detail_lines.append(f"  [{icon}] {check['name']}{value_str}{threshold_str}: {check['message']}")

    text_output = "\n".join([
        "=" * 50,
        f"CONTROLS VALIDATION: {status_line}",
        stats_line,
        "-" * 50,
        *detail_lines,
    ])

    if remediations:
        text_output += "\n" + "-" * 50 + "\nRemediation suggestions:\n"
        text_output += "\n".join(f"  {r}" for r in remediations)

    if has_failures:
        text_output += (
            "\n" + "=" * 50 +
            "\nACTION REQUIRED: Fix FAIL items and re-simulate before proceeding."
        )

    text_output += "\n" + "=" * 50

    logger.info(
        f"Controls validation: {summary['overall_status']} "
        f"({summary['passed']}P/{summary['warnings']}W/{summary['failures']}F)"
    )

    return {
        "content": [{"type": "text", "text": text_output}],
        "validation": {
            "overall_status": summary["overall_status"],
            "passed": summary["passed"],
            "warnings": summary["warnings"],
            "failures": summary["failures"],
            "iteration_needed": has_failures,
            "checks": summary["checks"],
            "remediations": remediations,
        },
    }


def _parse_poles(poles_raw: Any) -> List[complex]:
    """Parse pole values from agent input into complex numbers.

    Poles can arrive as:
    - List of real numbers: [-1.0, -2.0, -3.0]
    - List of complex pairs: [{"real": -1.0, "imag": 0.5}, ...]
    - List of strings: ["-1+0.5j", "-2", ...]

    Args:
        poles_raw: Raw pole data from agent

    Returns:
        List of complex numbers
    """
    poles = []
    if not isinstance(poles_raw, (list, tuple)):
        return poles

    for p in poles_raw:
        if isinstance(p, (int, float)):
            poles.append(complex(p, 0))
        elif isinstance(p, complex):
            poles.append(p)
        elif isinstance(p, dict):
            real = p.get("real", p.get("re", 0))
            imag = p.get("imag", p.get("im", 0))
            poles.append(complex(real, imag))
        elif isinstance(p, str):
            try:
                poles.append(complex(p.replace(" ", "")))
            except ValueError:
                logger.warning(f"Could not parse pole value: {p}")
        else:
            logger.warning(f"Unknown pole format: {type(p)} = {p}")

    return poles


# Tool registration metadata — used by builtin.py
TOOL_NAME = "controls_validate"
TOOL_DESCRIPTION = (
    "Validate control system design against performance specs. "
    "Call after EVERY nonlinear simulation with measured metrics. "
    "Returns PASS/WARN/FAIL for each check with remediation suggestions."
)
TOOL_PARAMETERS = {
    "type": "object",
    "properties": {
        "settling_time": {
            "type": "number",
            "description": "Measured settling time from simulation",
        },
        "overshoot_percent": {
            "type": "number",
            "description": "Measured overshoot as percentage (e.g., 1.5 for 1.5%)",
        },
        "steady_state_error": {
            "type": "number",
            "description": "Measured steady-state error as fraction (e.g., 0.01 for 1%)",
        },
        "peak_value": {
            "type": "number",
            "description": "Peak output value from simulation",
        },
        "setpoint": {
            "type": "number",
            "description": "Desired setpoint/reference value",
        },
        "max_settling_time": {
            "type": "number",
            "description": "Spec: maximum acceptable settling time",
        },
        "max_overshoot_percent": {
            "type": "number",
            "description": "Spec: maximum acceptable overshoot % (default: 1.0)",
        },
        "max_sse": {
            "type": "number",
            "description": "Spec: maximum acceptable SSE as fraction (default: 0.02)",
        },
        "ki_magnitude": {
            "type": "number",
            "description": "Absolute value of integrator gain |Ki| for windup risk check",
        },
        "ic_distance": {
            "type": "number",
            "description": "Euclidean distance from initial conditions to equilibrium",
        },
        "observer_poles": {
            "type": "array",
            "items": {"type": "number"},
            "description": "Observer pole locations (real parts or complex as objects)",
        },
        "controller_poles": {
            "type": "array",
            "items": {"type": "number"},
            "description": "Controller closed-loop pole locations",
        },
        "is_nonlinear": {
            "type": "boolean",
            "description": "Whether the plant is nonlinear (default: true)",
        },
    },
    "required": [],
}

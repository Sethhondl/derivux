"""
Verification Module - Engineering-specific sanity checks.

This module provides domain-specific verification functions that
help ensure engineering results meet safety and quality standards.

Domains covered:
- Controls: Stability margins, pole locations, response characteristics
- Signals: Nyquist criterion, aliasing, filter stability

These checks are used by:
1. Workflow checkpoints to validate step results
2. Agents to provide automatic warnings
3. Quality gates before finalizing designs

Design Philosophy:
Power users know to check stability margins before accepting a controller
design. This module encodes that expertise so non-experts get the same
safety checks automatically.
"""

from .controls import (
    check_stability_margins,
    check_pole_locations,
    check_step_response,
    check_nonlinear_performance,
    check_integrator_windup_risk,
    check_observer_pole_placement,
    ControlsVerificationResult,
)

from .signals import (
    check_nyquist_criterion,
    check_filter_stability,
    check_aliasing_risk,
    SignalsVerificationResult,
)

__all__ = [
    # Controls
    "check_stability_margins",
    "check_pole_locations",
    "check_step_response",
    "check_nonlinear_performance",
    "check_integrator_windup_risk",
    "check_observer_pole_placement",
    "ControlsVerificationResult",
    # Signals
    "check_nyquist_criterion",
    "check_filter_stability",
    "check_aliasing_risk",
    "SignalsVerificationResult",
]

"""
Signal Processing Verification - Filter and sampling checks.

This module provides verification functions for signal processing operations.
It encodes expert knowledge about digital signal processing pitfalls that
often catch non-experts.

Key checks:
- Nyquist criterion (sampling rate vs signal bandwidth)
- Filter stability (IIR pole locations)
- Aliasing risk (downsampling without proper filtering)

These checks help mechanical engineers avoid common DSP mistakes like:
- Designing filters with cutoff above Nyquist
- Using unstable IIR filters
- Downsampling without anti-aliasing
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
class SignalsVerificationResult:
    """Result of a signal processing verification check.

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


def check_nyquist_criterion(
    sampling_rate_hz: float,
    signal_bandwidth_hz: float,
    safety_factor: float = 1.1,
) -> SignalsVerificationResult:
    """Check if sampling rate satisfies Nyquist criterion.

    The Nyquist-Shannon theorem states that to perfectly reconstruct
    a bandlimited signal, you must sample at more than twice the
    highest frequency component (the Nyquist rate).

    In practice, you need some margin above 2x for practical filters.

    Args:
        sampling_rate_hz: Actual sampling rate in Hz
        signal_bandwidth_hz: Maximum frequency in signal (Hz)
        safety_factor: Factor above minimum Nyquist (default 1.1 = 10% margin)

    Returns:
        SignalsVerificationResult
    """
    nyquist_limit = sampling_rate_hz / 2
    min_required_fs = 2 * signal_bandwidth_hz * safety_factor
    margin = nyquist_limit / signal_bandwidth_hz if signal_bandwidth_hz > 0 else float('inf')

    if signal_bandwidth_hz <= 0:
        return SignalsVerificationResult(
            name="nyquist_criterion",
            status=VerificationStatus.UNKNOWN,
            message="Signal bandwidth not specified",
        )

    if sampling_rate_hz >= min_required_fs:
        return SignalsVerificationResult(
            name="nyquist_criterion",
            status=VerificationStatus.PASS,
            value=margin,
            threshold=2.0 * safety_factor,
            message=f"Sampling rate adequate: {margin:.1f}x bandwidth (need >{2*safety_factor:.1f}x)",
            details=f"fs={sampling_rate_hz} Hz, bandwidth={signal_bandwidth_hz} Hz, Nyquist limit={nyquist_limit} Hz",
        )
    elif sampling_rate_hz >= 2 * signal_bandwidth_hz:
        return SignalsVerificationResult(
            name="nyquist_criterion",
            status=VerificationStatus.WARN,
            value=margin,
            threshold=2.0 * safety_factor,
            message=f"Sampling rate marginal: only {margin:.1f}x bandwidth",
            details=(
                f"Technically satisfies Nyquist ({margin:.1f}x > 2x) but practical anti-aliasing "
                f"filters need more margin. Consider increasing sampling rate to {min_required_fs:.1f} Hz."
            ),
        )
    else:
        return SignalsVerificationResult(
            name="nyquist_criterion",
            status=VerificationStatus.FAIL,
            value=margin,
            threshold=2.0,
            message=f"ALIASING: Sampling rate too low ({margin:.1f}x < 2x bandwidth)",
            details=(
                f"fs={sampling_rate_hz} Hz is below Nyquist rate of {2*signal_bandwidth_hz} Hz. "
                "High-frequency content will alias into lower frequencies, corrupting the signal. "
                f"Increase sampling rate to at least {min_required_fs:.1f} Hz."
            ),
        )


def check_filter_stability(
    poles: List[complex],
    is_digital: bool = True,
) -> SignalsVerificationResult:
    """Check filter stability based on pole locations.

    For digital filters (z-domain):
    - All poles must be inside the unit circle (|z| < 1)
    - Poles on the unit circle make the filter marginally stable

    For analog filters (s-domain):
    - All poles must be in the left half plane (Re(s) < 0)

    Args:
        poles: List of filter poles (complex numbers)
        is_digital: True for digital (z-domain), False for analog (s-domain)

    Returns:
        SignalsVerificationResult
    """
    if not poles:
        return SignalsVerificationResult(
            name="filter_stability",
            status=VerificationStatus.UNKNOWN,
            message="No poles provided for stability check",
        )

    unstable_poles = []
    marginal_poles = []

    for pole in poles:
        if is_digital:
            # Digital filter: check |z| relative to unit circle
            magnitude = abs(pole)
            if magnitude > 1.0 + 1e-10:  # Outside unit circle
                unstable_poles.append(pole)
            elif magnitude > 1.0 - 1e-6:  # On unit circle (marginal)
                marginal_poles.append(pole)
        else:
            # Analog filter: check real part
            if pole.real > 1e-10:  # Right half plane
                unstable_poles.append(pole)
            elif pole.real > -1e-6:  # On imaginary axis (marginal)
                marginal_poles.append(pole)

    if unstable_poles:
        domain = "unit circle" if is_digital else "left half plane"
        return SignalsVerificationResult(
            name="filter_stability",
            status=VerificationStatus.FAIL,
            message=f"UNSTABLE FILTER: {len(unstable_poles)} pole(s) outside {domain}",
            details=(
                f"Unstable poles: {unstable_poles}. "
                "This filter will have unbounded output and cannot be used. "
                "Check filter order and coefficients, or use a different filter type."
            ),
        )

    if marginal_poles:
        boundary = "unit circle" if is_digital else "imaginary axis"
        return SignalsVerificationResult(
            name="filter_stability",
            status=VerificationStatus.WARN,
            message=f"Marginally stable: {len(marginal_poles)} pole(s) on {boundary}",
            details=(
                f"Marginal poles: {marginal_poles}. "
                "Filter is technically stable but may exhibit sustained oscillations. "
                "Numerical precision issues may push poles to instability."
            ),
        )

    # Find the pole closest to instability boundary
    if is_digital:
        max_magnitude = max(abs(p) for p in poles)
        margin = 1.0 - max_magnitude
        return SignalsVerificationResult(
            name="filter_stability",
            status=VerificationStatus.PASS,
            value=margin,
            message=f"Filter is stable (margin {margin:.4f} from unit circle)",
            details=f"Largest pole magnitude: {max_magnitude:.6f}",
        )
    else:
        max_real = max(p.real for p in poles)
        margin = -max_real
        return SignalsVerificationResult(
            name="filter_stability",
            status=VerificationStatus.PASS,
            value=margin,
            message=f"Filter is stable (margin {margin:.4f} from imaginary axis)",
            details=f"Rightmost pole real part: {max_real:.6f}",
        )


def check_aliasing_risk(
    input_fs_hz: float,
    output_fs_hz: float,
    signal_bandwidth_hz: Optional[float] = None,
    has_anti_aliasing_filter: bool = False,
    filter_cutoff_hz: Optional[float] = None,
) -> SignalsVerificationResult:
    """Check for aliasing risk when changing sample rate.

    Downsampling (reducing sample rate) without proper anti-aliasing
    filtering will cause high-frequency content to fold back into
    the signal, corrupting it irreversibly.

    Args:
        input_fs_hz: Original sampling rate
        output_fs_hz: Target sampling rate
        signal_bandwidth_hz: Known bandwidth of signal (optional)
        has_anti_aliasing_filter: Whether anti-aliasing filter is applied
        filter_cutoff_hz: Cutoff frequency of anti-aliasing filter (if any)

    Returns:
        SignalsVerificationResult
    """
    if output_fs_hz >= input_fs_hz:
        # Upsampling - no aliasing risk
        return SignalsVerificationResult(
            name="aliasing_risk",
            status=VerificationStatus.PASS,
            message="Upsampling detected - no aliasing risk",
            details=f"Increasing sample rate from {input_fs_hz} Hz to {output_fs_hz} Hz",
        )

    decimation_factor = input_fs_hz / output_fs_hz
    new_nyquist = output_fs_hz / 2

    # Check if we know the signal bandwidth
    if signal_bandwidth_hz is not None:
        if signal_bandwidth_hz < new_nyquist:
            return SignalsVerificationResult(
                name="aliasing_risk",
                status=VerificationStatus.PASS,
                value=decimation_factor,
                message=f"Signal bandwidth ({signal_bandwidth_hz} Hz) is below new Nyquist ({new_nyquist} Hz)",
                details="Downsampling is safe for this signal.",
            )

    # Check anti-aliasing filter
    if has_anti_aliasing_filter:
        if filter_cutoff_hz is not None and filter_cutoff_hz <= new_nyquist:
            return SignalsVerificationResult(
                name="aliasing_risk",
                status=VerificationStatus.PASS,
                value=decimation_factor,
                message=f"Anti-aliasing filter ({filter_cutoff_hz} Hz) protects against aliasing",
                details=f"Filter cutoff is at or below new Nyquist limit ({new_nyquist} Hz).",
            )
        elif filter_cutoff_hz is not None:
            return SignalsVerificationResult(
                name="aliasing_risk",
                status=VerificationStatus.WARN,
                value=decimation_factor,
                message=f"Anti-aliasing filter cutoff ({filter_cutoff_hz} Hz) is above new Nyquist ({new_nyquist} Hz)",
                details=(
                    "The filter may not fully prevent aliasing. "
                    f"Consider lowering cutoff to {new_nyquist * 0.8:.1f} Hz."
                ),
            )
        else:
            return SignalsVerificationResult(
                name="aliasing_risk",
                status=VerificationStatus.PASS,
                value=decimation_factor,
                message="Anti-aliasing filter applied before downsampling",
            )

    # No filter, unknown bandwidth - warn
    return SignalsVerificationResult(
        name="aliasing_risk",
        status=VerificationStatus.WARN,
        value=decimation_factor,
        message=f"Downsampling {decimation_factor:.1f}x without confirmed anti-aliasing",
        details=(
            f"Reducing sample rate from {input_fs_hz} Hz to {output_fs_hz} Hz may cause aliasing. "
            f"Apply a lowpass filter with cutoff < {new_nyquist} Hz before downsampling, "
            "or use MATLAB's 'decimate' function which includes anti-aliasing."
        ),
    )


def check_filter_specifications(
    passband_ripple_db: Optional[float] = None,
    stopband_attenuation_db: Optional[float] = None,
    transition_width_hz: Optional[float] = None,
    filter_order: Optional[int] = None,
    max_passband_ripple_db: float = 1.0,
    min_stopband_attenuation_db: float = 40.0,
) -> List[SignalsVerificationResult]:
    """Check filter specifications against typical requirements.

    Args:
        passband_ripple_db: Passband ripple in dB
        stopband_attenuation_db: Stopband attenuation in dB
        transition_width_hz: Transition band width
        filter_order: Filter order
        max_passband_ripple_db: Maximum acceptable passband ripple
        min_stopband_attenuation_db: Minimum acceptable stopband attenuation

    Returns:
        List of SignalsVerificationResult
    """
    results = []

    # Check passband ripple
    if passband_ripple_db is not None:
        if passband_ripple_db <= max_passband_ripple_db:
            results.append(SignalsVerificationResult(
                name="passband_ripple",
                status=VerificationStatus.PASS,
                value=passband_ripple_db,
                threshold=max_passband_ripple_db,
                unit="dB",
                message=f"Passband ripple {passband_ripple_db:.2f} dB is acceptable",
            ))
        else:
            results.append(SignalsVerificationResult(
                name="passband_ripple",
                status=VerificationStatus.WARN,
                value=passband_ripple_db,
                threshold=max_passband_ripple_db,
                unit="dB",
                message=f"Passband ripple {passband_ripple_db:.2f} dB exceeds spec",
                details=(
                    "High passband ripple may distort the signal. "
                    "Consider using Butterworth (maximally flat) or increasing filter order."
                ),
            ))

    # Check stopband attenuation
    if stopband_attenuation_db is not None:
        if stopband_attenuation_db >= min_stopband_attenuation_db:
            results.append(SignalsVerificationResult(
                name="stopband_attenuation",
                status=VerificationStatus.PASS,
                value=stopband_attenuation_db,
                threshold=min_stopband_attenuation_db,
                unit="dB",
                message=f"Stopband attenuation {stopband_attenuation_db:.1f} dB is adequate",
            ))
        elif stopband_attenuation_db >= 20:
            results.append(SignalsVerificationResult(
                name="stopband_attenuation",
                status=VerificationStatus.WARN,
                value=stopband_attenuation_db,
                threshold=min_stopband_attenuation_db,
                unit="dB",
                message=f"Stopband attenuation {stopband_attenuation_db:.1f} dB is marginal",
                details=(
                    "Noise rejection may be insufficient. "
                    "Consider using elliptic filter or increasing order."
                ),
            ))
        else:
            results.append(SignalsVerificationResult(
                name="stopband_attenuation",
                status=VerificationStatus.FAIL,
                value=stopband_attenuation_db,
                threshold=min_stopband_attenuation_db,
                unit="dB",
                message=f"Stopband attenuation {stopband_attenuation_db:.1f} dB is insufficient",
                details=(
                    "Filter will not adequately reject unwanted frequencies. "
                    "Increase filter order or use a sharper filter type (elliptic)."
                ),
            ))

    # Check filter order (warn if very high)
    if filter_order is not None:
        if filter_order <= 8:
            results.append(SignalsVerificationResult(
                name="filter_order",
                status=VerificationStatus.PASS,
                value=float(filter_order),
                message=f"Filter order {filter_order} is reasonable",
            ))
        elif filter_order <= 16:
            results.append(SignalsVerificationResult(
                name="filter_order",
                status=VerificationStatus.WARN,
                value=float(filter_order),
                message=f"Filter order {filter_order} is moderately high",
                details=(
                    "High-order IIR filters may have numerical stability issues. "
                    "Consider using second-order sections (SOS) form for implementation."
                ),
            ))
        else:
            results.append(SignalsVerificationResult(
                name="filter_order",
                status=VerificationStatus.WARN,
                value=float(filter_order),
                message=f"Filter order {filter_order} is very high",
                details=(
                    "Very high order filters are prone to numerical issues. "
                    "Use SOS form, or consider FIR filter (always stable). "
                    "Also check if specifications can be relaxed."
                ),
            ))

    return results


def summarize_signals_verification(
    results: List[SignalsVerificationResult]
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

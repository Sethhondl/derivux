"""
Engineering keyword dictionaries for intent-based routing.

This module provides domain-specific keyword matching for automatically
routing user queries to specialized engineering agents without ML overhead.

The approach is deterministic and debuggable:
- Each domain has a set of trigger keywords
- Keywords are weighted by specificity (unique vs shared)
- Matching uses confidence tiers for routing decisions

Confidence tiers:
- HIGH (3+ unique matches): Route silently to specialist
- MEDIUM (1-2 matches): Suggest specialist via Question Group
- LOW (0 matches): Use default agent

Why not ML? Simple keyword matching is:
1. Deterministic - same input always produces same routing
2. Debuggable - can inspect exactly which keywords matched
3. Zero latency - no model inference overhead
4. Easy to extend - add new terms to dictionaries
5. Sufficient for engineering domains with distinct vocabulary
"""

import re
from dataclasses import dataclass
from typing import Dict, FrozenSet, List, Optional, Set, Tuple


# Domain keyword definitions
# Each set contains terms that strongly indicate the domain
# Terms are lowercase for case-insensitive matching

CONTROLS_KEYWORDS: FrozenSet[str] = frozenset({
    # Core control theory
    "transfer function", "tf", "state space", "state-space", "ss",
    "bode", "bode plot", "nyquist", "root locus", "rlocus",
    "pole", "poles", "zero", "zeros", "pole-zero", "pzmap",

    # Controllers
    "pid", "pi controller", "pd controller", "proportional",
    "integral", "derivative", "controller", "compensator",
    "lead compensator", "lag compensator", "lead-lag",

    # Stability
    "stability", "stable", "unstable", "marginally stable",
    "gain margin", "phase margin", "margin", "stability margin",
    "routh", "routh-hurwitz", "hurwitz",

    # Response characteristics
    "overshoot", "settling time", "rise time", "steady state",
    "steady-state error", "bandwidth", "crossover frequency",
    "resonant peak", "damping", "damping ratio", "zeta",
    "natural frequency", "omega_n", "wn",

    # Modern control
    "lqr", "lqg", "kalman", "observer", "state observer",
    "pole placement", "acker", "place", "controllability",
    "observability", "gramian",

    # Frequency domain
    "frequency response", "freqresp", "magnitude", "phase",
    "db", "decibel", "decade", "octave",

    # MATLAB functions
    "pidtune", "pidtuner", "sisotool", "controlsystemdesigner",
    "margin", "stepinfo", "dcgain",
})

SIGNALS_KEYWORDS: FrozenSet[str] = frozenset({
    # Spectral analysis
    "fft", "ifft", "dft", "fourier", "spectrum", "spectral",
    "psd", "power spectral density", "pwelch", "periodogram",
    "spectrogram", "stft", "short-time fourier",

    # Filtering
    "filter", "lowpass", "highpass", "bandpass", "bandstop",
    "notch", "butterworth", "chebyshev", "elliptic", "bessel",
    "fir", "iir", "digital filter", "analog filter",
    "cutoff", "cutoff frequency", "passband", "stopband",
    "ripple", "rolloff", "attenuation",

    # Signal properties
    "sampling", "sample rate", "sampling rate", "fs",
    "nyquist", "aliasing", "anti-aliasing",
    "frequency", "frequencies", "hz", "hertz",

    # Signal processing operations
    "convolution", "correlation", "autocorrelation",
    "cross-correlation", "detrend", "resample",
    "interpolate", "decimate", "downsample", "upsample",

    # Time-frequency
    "wavelet", "cwt", "dwt", "hilbert", "envelope",
    "instantaneous frequency", "analytic signal",

    # Noise and SNR
    "noise", "snr", "signal-to-noise", "white noise",
    "pink noise", "awgn",

    # Windowing
    "window", "hanning", "hamming", "blackman", "kaiser",
    "windowing", "spectral leakage",

    # MATLAB functions
    "filtfilt", "sosfilt", "freqz", "grpdelay",
    "butter", "cheby1", "cheby2", "ellip", "fir1",
})

MECHANICS_KEYWORDS: FrozenSet[str] = frozenset({
    # Dynamics
    "dynamics", "kinematics", "kinetics",
    "mass", "inertia", "moment of inertia", "stiffness",
    "damping coefficient", "spring constant",

    # Vibration
    "vibration", "vibrations", "modal", "mode shape",
    "natural frequency", "resonance", "resonant",
    "harmonic", "free vibration", "forced vibration",
    "transmissibility", "isolation",

    # Motion
    "displacement", "velocity", "acceleration",
    "angular velocity", "angular acceleration",
    "degrees of freedom", "dof", "sdof", "mdof",

    # FEA
    "fea", "finite element", "fem", "mesh",
    "stress", "strain", "deformation",
    "von mises", "principal stress",

    # Mechanical systems
    "mass-spring-damper", "pendulum", "rotor",
    "shaft", "bearing", "gear", "linkage",
    "mechanism", "robot", "manipulator",

    # Analysis
    "eigenvalue", "eigenvector", "eigenfrequency",
    "frequency response function", "frf",
    "transfer function", "mechanical impedance",
})

LAYOUT_KEYWORDS: FrozenSet[str] = frozenset({
    # Layout actions
    "layout", "arrange", "rearrange", "diagram layout",
    "block positions", "wire routing", "wire crossing",
    "overlapping blocks", "messy diagram", "clean up diagram",
    "organize blocks", "block spacing", "auto layout",
    "diagram cleanup", "rearrange blocks",
})

DATA_KEYWORDS: FrozenSet[str] = frozenset({
    # Statistics
    "mean", "median", "standard deviation", "std",
    "variance", "statistics", "statistical",
    "histogram", "distribution", "normal distribution",
    "gaussian", "outlier", "outliers",

    # Regression
    "regression", "linear regression", "polynomial fit",
    "curve fit", "fitting", "least squares", "lsqcurvefit",
    "polyfit", "polyval", "fit", "residual", "residuals",

    # Correlation
    "correlation", "correlation coefficient", "r-squared",
    "r2", "covariance", "corrcoef",

    # Uncertainty
    "uncertainty", "confidence interval", "error bars",
    "propagation of uncertainty", "monte carlo",

    # Data operations
    "interpolation", "extrapolation", "smoothing",
    "moving average", "spline", "interp1",

    # Comparison
    "compare", "comparison", "difference", "error",
    "rmse", "rms error", "mae", "mse",

    # Import/export
    "import data", "load data", "read csv", "readtable",
    "export", "save data", "writetable",
})


@dataclass(frozen=True)
class KeywordMatch:
    """Result of keyword matching for a single domain."""
    domain: str
    matches: Tuple[str, ...]  # Matched keywords (frozen for hashability)
    score: int  # Number of matches

    @property
    def confidence(self) -> str:
        """Return confidence tier based on match count."""
        if self.score >= 3:
            return "high"
        elif self.score >= 1:
            return "medium"
        return "low"


@dataclass(frozen=True)
class KeywordRoutingResult:
    """Result of keyword-based routing analysis."""
    best_match: Optional[KeywordMatch]
    all_matches: Tuple[KeywordMatch, ...]  # All non-zero matches
    should_route: bool  # True if confidence is high enough to route silently
    should_suggest: bool  # True if should suggest via Question Group

    @property
    def suggested_agent(self) -> Optional[str]:
        """Return agent name to route to, or None."""
        if self.best_match:
            return DOMAIN_TO_AGENT.get(self.best_match.domain)
        return None


# Map domain names to agent names
DOMAIN_TO_AGENT: Dict[str, str] = {
    "controls": "controls",
    "signals": "signals",
    "mechanics": "mechanics",
    "data": "data",
    "layout": "layout",
}

# Map agent names back to domains (for reverse lookup)
AGENT_TO_DOMAIN: Dict[str, str] = {v: k for k, v in DOMAIN_TO_AGENT.items()}

# All keyword sets by domain
DOMAIN_KEYWORDS: Dict[str, FrozenSet[str]] = {
    "controls": CONTROLS_KEYWORDS,
    "signals": SIGNALS_KEYWORDS,
    "mechanics": MECHANICS_KEYWORDS,
    "data": DATA_KEYWORDS,
    "layout": LAYOUT_KEYWORDS,
}


def _normalize_text(text: str) -> str:
    """Normalize text for matching.

    Converts to lowercase and normalizes whitespace.
    """
    return " ".join(text.lower().split())


def _find_keywords(text: str, keywords: FrozenSet[str]) -> List[str]:
    """Find all matching keywords in text.

    Args:
        text: Normalized input text
        keywords: Set of keywords to search for

    Returns:
        List of matched keywords (may contain duplicates if keyword appears multiple times)
    """
    matches = []
    for keyword in keywords:
        # Use word boundaries for single words, substring for phrases
        if " " in keyword:
            # Multi-word phrase - check for substring
            if keyword in text:
                matches.append(keyword)
        else:
            # Single word - use word boundary regex
            pattern = r'\b' + re.escape(keyword) + r'\b'
            if re.search(pattern, text):
                matches.append(keyword)
    return matches


def analyze_keywords(message: str) -> KeywordRoutingResult:
    """Analyze a message for engineering domain keywords.

    This is the main entry point for keyword-based routing.

    Args:
        message: User's message text

    Returns:
        KeywordRoutingResult with best match and routing recommendation

    Example:
        >>> result = analyze_keywords("design a PID controller for my transfer function")
        >>> result.best_match.domain
        'controls'
        >>> result.should_route
        True
    """
    normalized = _normalize_text(message)

    matches: List[KeywordMatch] = []

    for domain, keywords in DOMAIN_KEYWORDS.items():
        found = _find_keywords(normalized, keywords)
        if found:
            match = KeywordMatch(
                domain=domain,
                matches=tuple(found),
                score=len(found),
            )
            matches.append(match)

    # Sort by score descending
    matches.sort(key=lambda m: m.score, reverse=True)

    # Determine best match and routing decision
    best_match = matches[0] if matches else None

    # Check for ties at the top score
    if best_match and len(matches) > 1:
        top_score = best_match.score
        ties = [m for m in matches if m.score == top_score]
        if len(ties) > 1:
            # Multiple domains tied - don't route silently, suggest instead
            return KeywordRoutingResult(
                best_match=best_match,
                all_matches=tuple(matches),
                should_route=False,
                should_suggest=True,
            )

    # Determine routing based on confidence
    if best_match:
        if best_match.confidence == "high":
            return KeywordRoutingResult(
                best_match=best_match,
                all_matches=tuple(matches),
                should_route=True,
                should_suggest=False,
            )
        elif best_match.confidence == "medium":
            return KeywordRoutingResult(
                best_match=best_match,
                all_matches=tuple(matches),
                should_route=False,
                should_suggest=True,
            )

    # No significant matches
    return KeywordRoutingResult(
        best_match=None,
        all_matches=tuple(matches),
        should_route=False,
        should_suggest=False,
    )


def get_domain_keywords(domain: str) -> FrozenSet[str]:
    """Get keywords for a specific domain.

    Args:
        domain: Domain name (controls, signals, mechanics, data)

    Returns:
        Set of keywords for the domain

    Raises:
        KeyError: If domain not found
    """
    return DOMAIN_KEYWORDS[domain]


def get_all_domains() -> List[str]:
    """Get list of all domain names.

    Returns:
        List of domain names
    """
    return list(DOMAIN_KEYWORDS.keys())


def keyword_stats() -> Dict[str, int]:
    """Get statistics about keyword coverage.

    Returns:
        Dict mapping domain name to keyword count
    """
    return {domain: len(keywords) for domain, keywords in DOMAIN_KEYWORDS.items()}

"""
Workspace Context Analyzer - Detect and classify MATLAB variables.

This module provides intelligent classification of MATLAB workspace
variables to automatically provide engineering context to agents.

The analyzer can detect:
- Control systems objects (tf, ss, zpk, pid)
- Time series data (vectors with time bases)
- Simulink models
- Signal data with sampling information
- Data tables and structures

This enables auto-context injection so agents know what the user
is working with without requiring explicit description.
"""

import logging
import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)


class VariableType(Enum):
    """Classification of MATLAB variable types."""
    UNKNOWN = "unknown"

    # Control systems
    TRANSFER_FUNCTION = "transfer_function"
    STATE_SPACE = "state_space"
    ZERO_POLE_GAIN = "zero_pole_gain"
    PID_CONTROLLER = "pid_controller"
    FREQUENCY_RESPONSE = "frequency_response"

    # Signals and data
    TIME_SERIES = "time_series"
    SIGNAL_DATA = "signal_data"
    SPECTRUM = "spectrum"

    # Structures
    STRUCT = "struct"
    TABLE = "table"
    CELL_ARRAY = "cell_array"

    # Matrices
    VECTOR = "vector"
    MATRIX = "matrix"

    # Simulink
    SIMULINK_MODEL = "simulink_model"
    SIMSCAPE_MODEL = "simscape_model"


class EngineeringDomain(Enum):
    """Engineering domain classification."""
    UNKNOWN = "unknown"
    CONTROLS = "controls"
    SIGNALS = "signals"
    MECHANICS = "mechanics"
    DATA = "data"
    SIMULINK = "simulink"


@dataclass
class VariableClassification:
    """Classification result for a single variable.

    Attributes:
        name: Variable name in MATLAB workspace
        var_type: Detected variable type
        domain: Engineering domain this variable belongs to
        class_name: MATLAB class name (e.g., 'tf', 'ss', 'double')
        size: Variable dimensions
        summary: Human-readable summary
        properties: Additional properties detected
        suggested_agent: Agent that should handle this variable
    """
    name: str
    var_type: VariableType
    domain: EngineeringDomain
    class_name: str = ""
    size: Tuple[int, ...] = ()
    summary: str = ""
    properties: Dict[str, Any] = field(default_factory=dict)
    suggested_agent: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary."""
        return {
            "name": self.name,
            "type": self.var_type.value,
            "domain": self.domain.value,
            "className": self.class_name,
            "size": self.size,
            "summary": self.summary,
            "properties": self.properties,
            "suggestedAgent": self.suggested_agent,
        }


@dataclass
class EngineeringContext:
    """Aggregated engineering context from workspace analysis.

    This provides a high-level view of what engineering objects
    are present in the workspace, helping agents understand
    the user's current work context.

    Attributes:
        variables: All classified variables
        domains_present: Engineering domains detected
        suggested_workflows: Workflows that might apply
        primary_domain: Most likely primary domain
        context_summary: Human-readable summary
    """
    variables: List[VariableClassification]
    domains_present: List[EngineeringDomain]
    suggested_workflows: List[str]
    primary_domain: Optional[EngineeringDomain] = None
    context_summary: str = ""

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for serialization."""
        return {
            "variables": [v.to_dict() for v in self.variables],
            "domainsPresent": [d.value for d in self.domains_present],
            "suggestedWorkflows": self.suggested_workflows,
            "primaryDomain": self.primary_domain.value if self.primary_domain else None,
            "contextSummary": self.context_summary,
        }

    @property
    def has_control_system(self) -> bool:
        """Check if any control system objects are present."""
        return any(
            v.var_type in (
                VariableType.TRANSFER_FUNCTION,
                VariableType.STATE_SPACE,
                VariableType.ZERO_POLE_GAIN,
                VariableType.PID_CONTROLLER,
            )
            for v in self.variables
        )

    @property
    def has_signal_data(self) -> bool:
        """Check if signal/time series data is present."""
        return any(
            v.var_type in (
                VariableType.TIME_SERIES,
                VariableType.SIGNAL_DATA,
                VariableType.SPECTRUM,
            )
            for v in self.variables
        )

    @property
    def has_simulink(self) -> bool:
        """Check if Simulink models are present."""
        return any(
            v.var_type in (
                VariableType.SIMULINK_MODEL,
                VariableType.SIMSCAPE_MODEL,
            )
            for v in self.variables
        )


# Pattern recognition for variable names
TIME_VARIABLE_PATTERNS = [
    r'^t$', r'^time$', r'^t_', r'_t$', r'time_',
]

SIGNAL_VARIABLE_PATTERNS = [
    r'^x$', r'^y$', r'^u$', r'^signal',
    r'_data$', r'^data_', r'_signal$',
]

SAMPLING_PATTERNS = [
    r'^fs$', r'^Fs$', r'^f_s$', r'sample_rate', r'sampling_rate',
    r'^dt$', r'^Ts$', r'sample_time',
]


def analyze_variable(
    name: str,
    class_name: str,
    size: Tuple[int, ...],
    attributes: Optional[Dict[str, Any]] = None,
) -> VariableClassification:
    """Analyze a single MATLAB variable and classify it.

    Args:
        name: Variable name
        class_name: MATLAB class (e.g., 'tf', 'double', 'struct')
        size: Variable dimensions as tuple
        attributes: Additional attributes (fields, properties)

    Returns:
        VariableClassification with type and domain
    """
    attributes = attributes or {}

    # Control Systems Toolbox objects
    if class_name in ('tf', 'TransferFunction'):
        return VariableClassification(
            name=name,
            var_type=VariableType.TRANSFER_FUNCTION,
            domain=EngineeringDomain.CONTROLS,
            class_name=class_name,
            size=size,
            summary=f"Transfer function ({size[0]}x{size[1]} system)" if len(size) >= 2 else "Transfer function",
            suggested_agent="controls",
            properties={"num_inputs": size[1] if len(size) >= 2 else 1,
                       "num_outputs": size[0] if len(size) >= 2 else 1},
        )

    if class_name in ('ss', 'StateSpace'):
        return VariableClassification(
            name=name,
            var_type=VariableType.STATE_SPACE,
            domain=EngineeringDomain.CONTROLS,
            class_name=class_name,
            size=size,
            summary="State-space model",
            suggested_agent="controls",
        )

    if class_name in ('zpk', 'ZeroPoleGain'):
        return VariableClassification(
            name=name,
            var_type=VariableType.ZERO_POLE_GAIN,
            domain=EngineeringDomain.CONTROLS,
            class_name=class_name,
            size=size,
            summary="Zero-pole-gain model",
            suggested_agent="controls",
        )

    if class_name in ('pid', 'pidstd', 'pid2', 'pidstd2'):
        return VariableClassification(
            name=name,
            var_type=VariableType.PID_CONTROLLER,
            domain=EngineeringDomain.CONTROLS,
            class_name=class_name,
            size=size,
            summary="PID controller",
            suggested_agent="controls",
        )

    if class_name in ('frd', 'FrequencyResponseData'):
        return VariableClassification(
            name=name,
            var_type=VariableType.FREQUENCY_RESPONSE,
            domain=EngineeringDomain.CONTROLS,
            class_name=class_name,
            size=size,
            summary="Frequency response data",
            suggested_agent="controls",
        )

    # Tables and structures
    if class_name == 'table':
        return VariableClassification(
            name=name,
            var_type=VariableType.TABLE,
            domain=EngineeringDomain.DATA,
            class_name=class_name,
            size=size,
            summary=f"Table with {size[0]} rows, {size[1]} columns" if len(size) >= 2 else "Table",
            suggested_agent="data",
        )

    if class_name == 'struct':
        return VariableClassification(
            name=name,
            var_type=VariableType.STRUCT,
            domain=EngineeringDomain.DATA,
            class_name=class_name,
            size=size,
            summary="Structure",
            properties={"fields": attributes.get("fields", [])},
        )

    if class_name == 'cell':
        return VariableClassification(
            name=name,
            var_type=VariableType.CELL_ARRAY,
            domain=EngineeringDomain.DATA,
            class_name=class_name,
            size=size,
            summary=f"Cell array {size}",
        )

    # Timeseries object
    if class_name == 'timeseries':
        return VariableClassification(
            name=name,
            var_type=VariableType.TIME_SERIES,
            domain=EngineeringDomain.SIGNALS,
            class_name=class_name,
            size=size,
            summary="Timeseries object",
            suggested_agent="signals",
        )

    # Numeric arrays - classify by name patterns and size
    if class_name in ('double', 'single', 'int8', 'int16', 'int32', 'int64',
                      'uint8', 'uint16', 'uint32', 'uint64'):
        # Check if it's a vector
        is_vector = len(size) == 2 and (size[0] == 1 or size[1] == 1)
        is_time = any(re.match(p, name, re.IGNORECASE) for p in TIME_VARIABLE_PATTERNS)
        is_signal = any(re.match(p, name, re.IGNORECASE) for p in SIGNAL_VARIABLE_PATTERNS)
        is_sampling = any(re.match(p, name, re.IGNORECASE) for p in SAMPLING_PATTERNS)

        if is_sampling:
            return VariableClassification(
                name=name,
                var_type=VariableType.SIGNAL_DATA,
                domain=EngineeringDomain.SIGNALS,
                class_name=class_name,
                size=size,
                summary="Sampling parameter",
                suggested_agent="signals",
            )

        if is_vector and is_time:
            length = max(size)
            return VariableClassification(
                name=name,
                var_type=VariableType.TIME_SERIES,
                domain=EngineeringDomain.SIGNALS,
                class_name=class_name,
                size=size,
                summary=f"Time vector ({length} samples)",
                suggested_agent="signals",
            )

        if is_vector and is_signal:
            length = max(size)
            return VariableClassification(
                name=name,
                var_type=VariableType.SIGNAL_DATA,
                domain=EngineeringDomain.SIGNALS,
                class_name=class_name,
                size=size,
                summary=f"Signal data ({length} samples)",
                suggested_agent="signals",
            )

        if is_vector:
            length = max(size)
            return VariableClassification(
                name=name,
                var_type=VariableType.VECTOR,
                domain=EngineeringDomain.DATA,
                class_name=class_name,
                size=size,
                summary=f"Vector ({length} elements)",
            )

        return VariableClassification(
            name=name,
            var_type=VariableType.MATRIX,
            domain=EngineeringDomain.DATA,
            class_name=class_name,
            size=size,
            summary=f"Matrix {size}",
        )

    # Unknown type
    return VariableClassification(
        name=name,
        var_type=VariableType.UNKNOWN,
        domain=EngineeringDomain.UNKNOWN,
        class_name=class_name,
        size=size,
        summary=f"{class_name} object",
    )


def classify_workspace(
    variables: List[Dict[str, Any]]
) -> List[VariableClassification]:
    """Classify all variables in a workspace.

    Args:
        variables: List of variable info dicts with keys:
            - name: Variable name
            - class: MATLAB class name
            - size: Dimensions as list
            - attributes: Optional additional info

    Returns:
        List of VariableClassification
    """
    classifications = []
    for var_info in variables:
        name = var_info.get("name", "")
        class_name = var_info.get("class", "unknown")
        size = tuple(var_info.get("size", []))
        attributes = var_info.get("attributes", {})

        classification = analyze_variable(name, class_name, size, attributes)
        classifications.append(classification)

    return classifications


def get_engineering_context(
    classifications: List[VariableClassification]
) -> EngineeringContext:
    """Build engineering context from classified variables.

    Args:
        classifications: List of variable classifications

    Returns:
        EngineeringContext with aggregated analysis
    """
    # Count domains
    domain_counts: Dict[EngineeringDomain, int] = {}
    for var in classifications:
        if var.domain != EngineeringDomain.UNKNOWN:
            domain_counts[var.domain] = domain_counts.get(var.domain, 0) + 1

    domains_present = list(domain_counts.keys())

    # Determine primary domain
    primary_domain = None
    if domain_counts:
        primary_domain = max(domain_counts, key=lambda d: domain_counts[d])

    # Suggest workflows based on detected objects
    suggested_workflows = []

    # Check for model validation scenario
    has_simulink = any(v.var_type == VariableType.SIMULINK_MODEL for v in classifications)
    has_data = any(v.var_type in (VariableType.TIME_SERIES, VariableType.SIGNAL_DATA)
                   for v in classifications)
    if has_simulink and has_data:
        suggested_workflows.append("Model Validation")

    # Check for control design scenario
    has_plant = any(v.var_type in (VariableType.TRANSFER_FUNCTION, VariableType.STATE_SPACE)
                    for v in classifications)
    if has_plant:
        suggested_workflows.append("PID Controller Design")

    # Check for filter design scenario
    has_signal = any(v.var_type == VariableType.SIGNAL_DATA for v in classifications)
    has_sampling_info = any('fs' in v.name.lower() or 'sample' in v.name.lower()
                           for v in classifications)
    if has_signal:
        suggested_workflows.append("Digital Filter Design")

    # Build summary
    summary_parts = []
    if EngineeringDomain.CONTROLS in domains_present:
        control_vars = [v for v in classifications if v.domain == EngineeringDomain.CONTROLS]
        summary_parts.append(f"{len(control_vars)} control system object(s)")

    if EngineeringDomain.SIGNALS in domains_present:
        signal_vars = [v for v in classifications if v.domain == EngineeringDomain.SIGNALS]
        summary_parts.append(f"{len(signal_vars)} signal/time series")

    if has_simulink:
        summary_parts.append("Simulink model(s) present")

    context_summary = ", ".join(summary_parts) if summary_parts else "General data in workspace"

    return EngineeringContext(
        variables=classifications,
        domains_present=domains_present,
        suggested_workflows=suggested_workflows,
        primary_domain=primary_domain,
        context_summary=context_summary,
    )


class WorkspaceAnalyzer:
    """Analyzer for MATLAB workspace context.

    This class provides a stateful interface for workspace analysis,
    caching results and providing quick lookups.
    """

    def __init__(self):
        """Initialize the analyzer."""
        self._last_analysis: Optional[EngineeringContext] = None
        self._variable_cache: Dict[str, VariableClassification] = {}

    def analyze(self, variables: List[Dict[str, Any]]) -> EngineeringContext:
        """Analyze workspace variables.

        Args:
            variables: List of variable info from MATLAB

        Returns:
            EngineeringContext
        """
        classifications = classify_workspace(variables)

        # Update cache
        self._variable_cache.clear()
        for classification in classifications:
            self._variable_cache[classification.name] = classification

        # Build context
        context = get_engineering_context(classifications)
        self._last_analysis = context

        return context

    def get_variable(self, name: str) -> Optional[VariableClassification]:
        """Get classification for a specific variable.

        Args:
            name: Variable name

        Returns:
            VariableClassification or None
        """
        return self._variable_cache.get(name)

    def get_suggested_agent(self, name: str) -> Optional[str]:
        """Get suggested agent for a variable.

        Args:
            name: Variable name

        Returns:
            Agent name or None
        """
        var = self._variable_cache.get(name)
        return var.suggested_agent if var else None

    @property
    def last_context(self) -> Optional[EngineeringContext]:
        """Get the most recent analysis context."""
        return self._last_analysis

    def clear_cache(self) -> None:
        """Clear the analysis cache."""
        self._variable_cache.clear()
        self._last_analysis = None

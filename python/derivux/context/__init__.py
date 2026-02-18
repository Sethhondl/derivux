"""
Context Module - Automatic context extraction and injection.

This module provides automatic detection and classification of
MATLAB workspace variables for context injection into agents.

It detects engineering objects like:
- Transfer functions and state-space models
- Time series data
- Simulink models
- PID controllers
- Signal data with sampling information

By automatically detecting these objects, we can provide rich context
to agents without requiring users to manually specify what they're
working with.
"""

from .analyzer import (
    WorkspaceAnalyzer,
    VariableClassification,
    EngineeringContext,
    analyze_variable,
    classify_workspace,
    get_engineering_context,
)

__all__ = [
    "WorkspaceAnalyzer",
    "VariableClassification",
    "EngineeringContext",
    "analyze_variable",
    "classify_workspace",
    "get_engineering_context",
]

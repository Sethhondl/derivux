"""
Tool system - Global tool registry and built-in tool definitions.

This module provides:
- Tool: Global tool registry (namespace singleton pattern)
- ToolDefinition: Schema for tool definitions
- ToolBase: Base class for new-style tools with context
- ToolContext: Execution context with cancellation, progress, engine access
- Built-in tools for MATLAB, Simulink, and file operations
- Pydantic-based parameter validation
"""

from .registry import Tool, ToolDefinition

# New-style tool base class and context
from .base import (
    Tool as ToolBase,  # Renamed to avoid conflict with registry Tool
    ToolCategory,
    ParameterDef,
    ToolResult,
    CompositeTool,
)
from .context import (
    ToolContext,
    ToolContextBuilder,
    ProgressInfo,
)

from .validation import (
    ToolParameters,
    validate_tool_params,
    get_validation_errors,
    register_param_class,
    get_tool_schema,
    # MATLAB parameter classes
    MatlabExecuteParams,
    MatlabWorkspaceParams,
    MatlabPlotParams,
    # Simulink parameter classes
    SimulinkQueryParams,
    SimulinkModifyParams,
    # File parameter classes
    FileReadParams,
    FileWriteParams,
)

__all__ = [
    # Registry (existing)
    "Tool",
    "ToolDefinition",
    # New-style base class
    "ToolBase",
    "ToolCategory",
    "ParameterDef",
    "ToolResult",
    "CompositeTool",
    # Context
    "ToolContext",
    "ToolContextBuilder",
    "ProgressInfo",
    # Validation
    "ToolParameters",
    "validate_tool_params",
    "get_validation_errors",
    "register_param_class",
    "get_tool_schema",
    # Parameter classes
    "MatlabExecuteParams",
    "MatlabWorkspaceParams",
    "MatlabPlotParams",
    "SimulinkQueryParams",
    "SimulinkModifyParams",
    "FileReadParams",
    "FileWriteParams",
]

"""
Tool Validation - Pydantic-based parameter validation for tools.

Provides structured validation for tool parameters with:
- Type coercion (e.g., string "1" -> int 1)
- Custom validators for domain-specific checks
- Clear error messages
- Schema generation for documentation

Example:
    class MatlabExecuteParams(ToolParameters):
        code: str = Field(..., min_length=1)

        @validator('code')
        def validate_code(cls, v):
            if not v.strip():
                raise ValueError("Code cannot be empty")
            return v

    # Usage
    params = MatlabExecuteParams(code="x = 1")  # Valid
    params = MatlabExecuteParams(code="")  # Raises ValidationError
"""

from typing import Any, Dict, List, Optional, Type, Union
from pydantic import BaseModel, Field, validator, ValidationError
import re


class ToolParameters(BaseModel):
    """Base class for tool parameter validation.

    All tool parameter classes should inherit from this. It provides
    common configuration and helper methods.
    """

    class Config:
        # Allow extra fields (for forward compatibility)
        extra = "allow"
        # Validate on assignment (not just construction)
        validate_assignment = True

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ToolParameters":
        """Create instance from dict with validation.

        Args:
            data: Parameter dict from tool call

        Returns:
            Validated parameter instance

        Raises:
            ValidationError: If validation fails
        """
        return cls(**data)

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dict for tool execution.

        Returns:
            Parameter dict
        """
        return self.dict(exclude_none=True)


# ==============================================================================
# MATLAB Tool Parameters
# ==============================================================================

class MatlabExecuteParams(ToolParameters):
    """Parameters for matlab_execute tool."""

    code: str = Field(
        ...,
        description="MATLAB code to execute",
        min_length=1,
    )
    capture_output: bool = Field(
        default=True,
        description="Whether to capture and return output",
    )
    capture_figures: bool = Field(
        default=True,
        description="Whether to capture any figures created",
    )
    format_output: bool = Field(
        default=True,
        description="Whether to format matrix output nicely",
    )

    @validator("code")
    def validate_code(cls, v: str) -> str:
        """Validate MATLAB code is not empty."""
        if not v.strip():
            raise ValueError("Code cannot be empty or whitespace only")
        return v


class MatlabWorkspaceParams(ToolParameters):
    """Parameters for matlab_workspace tool."""

    action: str = Field(
        default="list",
        description="Action to perform: list, read, or write",
    )
    variable: Optional[str] = Field(
        default=None,
        description="Variable name (required for read/write)",
    )
    value: Optional[str] = Field(
        default=None,
        description="Value to set (required for write)",
    )

    @validator("action")
    def validate_action(cls, v: str) -> str:
        """Validate action is one of the allowed values."""
        allowed = {"list", "read", "write"}
        if v.lower() not in allowed:
            raise ValueError(f"Action must be one of: {', '.join(allowed)}")
        return v.lower()

    @validator("variable")
    def validate_variable(cls, v: Optional[str], values: Dict) -> Optional[str]:
        """Validate variable is provided for read/write actions."""
        action = values.get("action", "list")
        if action in ("read", "write") and not v:
            raise ValueError(f"Variable name is required for {action} action")
        if v and not re.match(r"^[a-zA-Z][a-zA-Z0-9_]*$", v):
            raise ValueError("Invalid MATLAB variable name")
        return v

    @validator("value")
    def validate_value(cls, v: Optional[str], values: Dict) -> Optional[str]:
        """Validate value is provided for write action."""
        action = values.get("action", "list")
        if action == "write" and v is None:
            raise ValueError("Value is required for write action")
        return v


class MatlabPlotParams(ToolParameters):
    """Parameters for matlab_plot tool."""

    code: str = Field(
        ...,
        description="MATLAB plotting code to execute",
        min_length=1,
    )
    format: str = Field(
        default="png",
        description="Output format: png or svg",
    )

    @validator("code")
    def validate_code(cls, v: str) -> str:
        """Validate plotting code is not empty."""
        if not v.strip():
            raise ValueError("Plotting code cannot be empty")
        return v

    @validator("format")
    def validate_format(cls, v: str) -> str:
        """Validate format is supported."""
        allowed = {"png", "svg"}
        if v.lower() not in allowed:
            raise ValueError(f"Format must be one of: {', '.join(allowed)}")
        return v.lower()


# ==============================================================================
# Simulink Tool Parameters
# ==============================================================================

class SimulinkQueryParams(ToolParameters):
    """Parameters for simulink_query tool."""

    model: str = Field(
        ...,
        description="Name of the Simulink model",
        min_length=1,
    )
    query_type: str = Field(
        default="structure",
        description="Type of query: structure, blocks, connections, parameters",
    )
    block_path: Optional[str] = Field(
        default=None,
        description="Path to a specific block (optional)",
    )

    @validator("query_type")
    def validate_query_type(cls, v: str) -> str:
        """Validate query type."""
        allowed = {"structure", "blocks", "connections", "parameters", "ports"}
        if v.lower() not in allowed:
            raise ValueError(f"Query type must be one of: {', '.join(allowed)}")
        return v.lower()


class SimulinkModifyParams(ToolParameters):
    """Parameters for simulink_modify tool."""

    model: str = Field(
        ...,
        description="Name of the Simulink model",
        min_length=1,
    )
    operation: str = Field(
        ...,
        description="Operation: add_block, delete_block, connect, set_param",
    )
    params: Dict[str, Any] = Field(
        default_factory=dict,
        description="Operation-specific parameters",
    )

    @validator("operation")
    def validate_operation(cls, v: str) -> str:
        """Validate operation is supported."""
        allowed = {"add_block", "delete_block", "connect", "disconnect", "set_param"}
        if v.lower() not in allowed:
            raise ValueError(f"Operation must be one of: {', '.join(allowed)}")
        return v.lower()


# ==============================================================================
# File Tool Parameters
# ==============================================================================

class FileReadParams(ToolParameters):
    """Parameters for file_read tool."""

    path: str = Field(
        ...,
        description="Path to the file to read",
        min_length=1,
    )
    encoding: str = Field(
        default="utf-8",
        description="File encoding",
    )

    @validator("path")
    def validate_path(cls, v: str) -> str:
        """Validate path is not empty."""
        if not v.strip():
            raise ValueError("File path cannot be empty")
        return v.strip()


class FileWriteParams(ToolParameters):
    """Parameters for file_write tool."""

    path: str = Field(
        ...,
        description="Path to the file to write",
        min_length=1,
    )
    content: str = Field(
        ...,
        description="Content to write to the file",
    )
    encoding: str = Field(
        default="utf-8",
        description="File encoding",
    )

    @validator("path")
    def validate_path(cls, v: str) -> str:
        """Validate path is not empty."""
        if not v.strip():
            raise ValueError("File path cannot be empty")
        return v.strip()


# ==============================================================================
# Parameter Registry
# ==============================================================================

# Map tool names to their parameter classes
TOOL_PARAMETER_CLASSES: Dict[str, Type[ToolParameters]] = {
    "matlab_execute": MatlabExecuteParams,
    "matlab_workspace": MatlabWorkspaceParams,
    "matlab_plot": MatlabPlotParams,
    "simulink_query": SimulinkQueryParams,
    "simulink_modify": SimulinkModifyParams,
    "file_read": FileReadParams,
    "file_write": FileWriteParams,
}


def validate_tool_params(
    tool_name: str,
    params: Dict[str, Any]
) -> Dict[str, Any]:
    """Validate and normalize tool parameters.

    If a parameter class is registered for the tool, validates against it.
    Otherwise, returns params unchanged.

    Args:
        tool_name: Name of the tool
        params: Raw parameter dict

    Returns:
        Validated and normalized parameter dict

    Raises:
        ValidationError: If validation fails (includes detailed error info)
    """
    param_class = TOOL_PARAMETER_CLASSES.get(tool_name)
    if param_class is None:
        # No validation class registered, return as-is
        return params

    # Validate and convert
    validated = param_class.from_dict(params)
    return validated.to_dict()


def get_validation_errors(
    tool_name: str,
    params: Dict[str, Any]
) -> Optional[List[Dict[str, Any]]]:
    """Get validation errors without raising exception.

    Args:
        tool_name: Name of the tool
        params: Parameter dict to validate

    Returns:
        List of error dicts if validation fails, None if valid
    """
    param_class = TOOL_PARAMETER_CLASSES.get(tool_name)
    if param_class is None:
        return None

    try:
        param_class.from_dict(params)
        return None
    except ValidationError as e:
        return e.errors()


def register_param_class(
    tool_name: str,
    param_class: Type[ToolParameters]
) -> None:
    """Register a parameter validation class for a tool.

    Args:
        tool_name: Tool to register for
        param_class: Pydantic model class for parameters
    """
    TOOL_PARAMETER_CLASSES[tool_name] = param_class


def get_tool_schema(tool_name: str) -> Optional[Dict[str, Any]]:
    """Get JSON schema for a tool's parameters.

    Args:
        tool_name: Tool to get schema for

    Returns:
        JSON Schema dict or None if no validation class registered
    """
    param_class = TOOL_PARAMETER_CLASSES.get(tool_name)
    if param_class is None:
        return None
    return param_class.schema()

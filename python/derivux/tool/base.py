"""Base class for all Derivux tools.

Tools are the primary way Claude interacts with MATLAB and Simulink.
Each tool:
- Has a unique ID and description
- Defines its parameters schema
- Implements async execute() method
- Receives ToolContext for cancellation, progress, and resources

This follows the OpenCode pattern of context-aware tool execution.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Type, ClassVar
import logging
import asyncio
from enum import Enum, auto

from .context import ToolContext
from ..core.errors import ToolExecutionError, ToolValidationError, ToolCancelledError

logger = logging.getLogger(__name__)


class ToolCategory(Enum):
    """Categories for organizing tools."""
    MATLAB = auto()      # MATLAB code execution
    SIMULINK = auto()    # Simulink model operations
    WORKSPACE = auto()   # Workspace management
    FILE = auto()        # File operations
    ANALYSIS = auto()    # Code analysis
    SYSTEM = auto()      # System utilities


@dataclass
class ParameterDef:
    """Definition of a tool parameter."""
    name: str
    description: str
    type: str = "string"  # string, number, boolean, array, object
    required: bool = True
    default: Any = None
    enum: Optional[List[str]] = None  # Allowed values
    pattern: Optional[str] = None  # Regex pattern for validation


@dataclass
class ToolResult:
    """Result from tool execution.

    Tools return content blocks that Claude can interpret:
    - text: Plain text output
    - image: Base64-encoded images
    - error: Error information
    """
    content: List[Dict[str, Any]]
    is_error: bool = False
    metadata: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def text(cls, text: str, **metadata) -> 'ToolResult':
        """Create a text result."""
        return cls(
            content=[{"type": "text", "text": text}],
            metadata=metadata
        )

    @classmethod
    def error(cls, message: str, code: str = "TOOL_ERROR") -> 'ToolResult':
        """Create an error result."""
        return cls(
            content=[{"type": "text", "text": f"Error: {message}"}],
            is_error=True,
            metadata={"error_code": code}
        )

    @classmethod
    def image(
        cls,
        data: str,
        media_type: str = "image/png",
        caption: str = ""
    ) -> 'ToolResult':
        """Create an image result."""
        content = [
            {
                "type": "image",
                "source": {
                    "type": "base64",
                    "media_type": media_type,
                    "data": data
                }
            }
        ]
        if caption:
            content.append({"type": "text", "text": caption})
        return cls(content=content)

    @classmethod
    def mixed(cls, *items) -> 'ToolResult':
        """Create a result with multiple content blocks."""
        content = []
        for item in items:
            if isinstance(item, str):
                content.append({"type": "text", "text": item})
            elif isinstance(item, dict):
                content.append(item)
            elif isinstance(item, ToolResult):
                content.extend(item.content)
        return cls(content=content)


class Tool(ABC):
    """Base class for all tools.

    Subclasses must implement:
    - id: Unique tool identifier
    - description: Human-readable description
    - parameters: Dict of parameter definitions
    - execute(): Async method that performs the tool's action

    Example:
        class MatlabExecuteTool(Tool):
            id = "matlab_execute"
            description = "Execute MATLAB code"
            category = ToolCategory.MATLAB
            parameters = {
                "code": ParameterDef(
                    name="code",
                    description="MATLAB code to execute",
                    type="string",
                    required=True
                )
            }

            async def execute(self, args: Dict, ctx: ToolContext) -> ToolResult:
                code = args.get("code", "")
                ctx.report_progress(0, 100, "Executing...")
                result = await ctx.engine.eval(code)
                return ToolResult.text(result)
    """

    # Class attributes to be defined by subclasses
    id: ClassVar[str]
    description: ClassVar[str]
    category: ClassVar[ToolCategory] = ToolCategory.SYSTEM
    parameters: ClassVar[Dict[str, ParameterDef]] = {}

    # Optional attributes
    read_only: ClassVar[bool] = False  # If True, tool doesn't modify state
    requires_engine: ClassVar[bool] = False  # If True, requires MATLAB engine
    timeout: ClassVar[float] = 30.0  # Default timeout in seconds

    @abstractmethod
    async def execute(self, args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
        """Execute the tool with given arguments and context.

        Args:
            args: Validated arguments from Claude
            ctx: Execution context with engine, cancellation, etc.

        Returns:
            ToolResult with content blocks

        Raises:
            ToolExecutionError: If execution fails
            ToolCancelledError: If cancelled via context
        """
        pass

    def validate_args(self, args: Dict[str, Any]) -> Dict[str, Any]:
        """Validate and normalize arguments.

        Args:
            args: Raw arguments from Claude

        Returns:
            Validated and normalized arguments

        Raises:
            ToolValidationError: If validation fails
        """
        validated = {}

        for name, param_def in self.parameters.items():
            value = args.get(name)

            # Check required
            if param_def.required and value is None:
                raise ToolValidationError(
                    self.id, name, f"Required parameter '{name}' is missing"
                )

            # Use default if not provided
            if value is None:
                value = param_def.default

            # Type coercion
            if value is not None:
                value = self._coerce_type(name, value, param_def.type)

                # Enum validation
                if param_def.enum and value not in param_def.enum:
                    raise ToolValidationError(
                        self.id, name,
                        f"Value must be one of: {param_def.enum}"
                    )

            validated[name] = value

        return validated

    def _coerce_type(self, name: str, value: Any, type_name: str) -> Any:
        """Coerce value to expected type."""
        try:
            if type_name == "string":
                return str(value)
            elif type_name == "number":
                return float(value)
            elif type_name == "integer":
                return int(value)
            elif type_name == "boolean":
                if isinstance(value, bool):
                    return value
                if isinstance(value, str):
                    return value.lower() in ('true', '1', 'yes')
                return bool(value)
            elif type_name == "array":
                if isinstance(value, list):
                    return value
                raise ValueError("Expected array")
            elif type_name == "object":
                if isinstance(value, dict):
                    return value
                raise ValueError("Expected object")
            else:
                return value
        except (ValueError, TypeError) as e:
            raise ToolValidationError(
                self.id, name, f"Cannot convert to {type_name}: {e}"
            )

    def to_schema(self) -> Dict[str, Any]:
        """Convert to JSON Schema for Claude SDK.

        Returns:
            Dict compatible with Claude's tool schema format
        """
        properties = {}
        required = []

        for name, param_def in self.parameters.items():
            prop = {
                "type": param_def.type,
                "description": param_def.description
            }

            if param_def.enum:
                prop["enum"] = param_def.enum
            if param_def.pattern:
                prop["pattern"] = param_def.pattern
            if param_def.default is not None:
                prop["default"] = param_def.default

            properties[name] = prop

            if param_def.required:
                required.append(name)

        return {
            "name": self.id,
            "description": self.description,
            "input_schema": {
                "type": "object",
                "properties": properties,
                "required": required
            }
        }

    async def __call__(self, args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
        """Execute tool with validation and error handling.

        This is the main entry point for tool execution.
        """
        try:
            # Validate arguments
            validated_args = self.validate_args(args)

            # Check engine requirement (subprocess_client provides MATLAB execution)
            if self.requires_engine and not ctx.subprocess_client:
                return ToolResult.error(
                    "MATLAB engine not connected",
                    code="ENGINE_NOT_CONNECTED"
                )

            # Execute with timeout
            try:
                result = await asyncio.wait_for(
                    self.execute(validated_args, ctx),
                    timeout=self.timeout
                )
                return result

            except asyncio.TimeoutError:
                return ToolResult.error(
                    f"Tool timed out after {self.timeout}s",
                    code="TOOL_TIMEOUT"
                )

            except asyncio.CancelledError:
                return ToolResult.error(
                    "Tool was cancelled",
                    code="TOOL_CANCELLED"
                )

        except ToolValidationError as e:
            return ToolResult.error(str(e), code="VALIDATION_ERROR")

        except ToolExecutionError as e:
            return ToolResult.error(str(e), code=e.code)

        except Exception as e:
            logger.exception(f"Unexpected error in tool {self.id}")
            return ToolResult.error(
                f"Unexpected error: {e}",
                code="UNEXPECTED_ERROR"
            )

    def __repr__(self) -> str:
        return f"<Tool {self.id}>"


class CompositeTool(Tool):
    """A tool that orchestrates multiple sub-tools.

    Useful for complex operations that need to coordinate
    multiple tool executions.
    """

    sub_tools: ClassVar[List[Type[Tool]]] = []

    async def run_subtool(
        self,
        tool_class: Type[Tool],
        args: Dict[str, Any],
        ctx: ToolContext
    ) -> ToolResult:
        """Run a sub-tool with the same context."""
        ctx.raise_if_cancelled()
        tool = tool_class()
        return await tool(args, ctx)

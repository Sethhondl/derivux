"""Named error types for Derivux.

This module provides a hierarchy of named errors that give clear,
actionable information about what went wrong. Following the OpenCode
pattern of using specific error types rather than generic exceptions.
"""

from typing import Optional, Dict, Any


class DerivuxError(Exception):
    """Base class for all Derivux errors.

    All errors include:
    - A human-readable message
    - An error code for programmatic handling
    - Optional context dict for debugging
    """

    code: str = "DERIVUX_ERROR"

    def __init__(
        self,
        message: str,
        context: Optional[Dict[str, Any]] = None
    ):
        super().__init__(message)
        self.message = message
        self.context = context or {}

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for serialization."""
        return {
            "code": self.code,
            "message": self.message,
            "context": self.context
        }

    def __str__(self) -> str:
        if self.context:
            ctx_str = ", ".join(f"{k}={v!r}" for k, v in self.context.items())
            return f"[{self.code}] {self.message} ({ctx_str})"
        return f"[{self.code}] {self.message}"


# ============================================================================
# Session Errors
# ============================================================================

class SessionError(DerivuxError):
    """Base class for session-related errors."""
    code = "SESSION_ERROR"


class SessionNotStartedError(SessionError):
    """Attempted operation on a session that hasn't been started."""
    code = "SESSION_NOT_STARTED"


class SessionAlreadyRunningError(SessionError):
    """Attempted to start a session that's already running."""
    code = "SESSION_ALREADY_RUNNING"


class SessionInterruptedError(SessionError):
    """Session was interrupted by user or system."""
    code = "SESSION_INTERRUPTED"


class ContextOverflowError(SessionError):
    """Context window exceeded even after compaction."""
    code = "CONTEXT_OVERFLOW"


# ============================================================================
# Agent Errors
# ============================================================================

class AgentError(DerivuxError):
    """Base class for agent-related errors."""
    code = "AGENT_ERROR"


class AgentNotFoundError(AgentError):
    """Requested agent does not exist."""
    code = "AGENT_NOT_FOUND"

    def __init__(self, agent_name: str):
        super().__init__(
            f"Agent '{agent_name}' not found",
            context={"agent_name": agent_name}
        )


class AgentRoutingError(AgentError):
    """Failed to route message to appropriate agent."""
    code = "AGENT_ROUTING_ERROR"


# ============================================================================
# Tool Errors
# ============================================================================

class ToolError(DerivuxError):
    """Base class for tool-related errors."""
    code = "TOOL_ERROR"


class ToolNotFoundError(ToolError):
    """Requested tool does not exist."""
    code = "TOOL_NOT_FOUND"

    def __init__(self, tool_name: str):
        super().__init__(
            f"Tool '{tool_name}' not found",
            context={"tool_name": tool_name}
        )


class ToolExecutionError(ToolError):
    """Error during tool execution."""
    code = "TOOL_EXECUTION_ERROR"

    def __init__(self, tool_name: str, message: str, **kwargs):
        super().__init__(
            f"Tool '{tool_name}' failed: {message}",
            context={"tool_name": tool_name, **kwargs}
        )


class ToolValidationError(ToolError):
    """Tool parameter validation failed."""
    code = "TOOL_VALIDATION_ERROR"

    def __init__(self, tool_name: str, param: str, message: str):
        super().__init__(
            f"Invalid parameter '{param}' for tool '{tool_name}': {message}",
            context={"tool_name": tool_name, "parameter": param}
        )


class ToolCancelledError(ToolError):
    """Tool execution was cancelled."""
    code = "TOOL_CANCELLED"


class ToolPermissionError(ToolError):
    """Tool execution denied by permission system."""
    code = "TOOL_PERMISSION_DENIED"

    def __init__(self, tool_name: str):
        super().__init__(
            f"Permission denied for tool '{tool_name}'",
            context={"tool_name": tool_name}
        )


# ============================================================================
# Permission Errors
# ============================================================================

class PermissionError(DerivuxError):
    """Base class for permission-related errors."""
    code = "PERMISSION_ERROR"


class PermissionDeniedError(PermissionError):
    """Action denied by permission system."""
    code = "PERMISSION_DENIED"


class PermissionTimeoutError(PermissionError):
    """User did not respond to permission prompt in time."""
    code = "PERMISSION_TIMEOUT"


# ============================================================================
# Configuration Errors
# ============================================================================

class ConfigError(DerivuxError):
    """Base class for configuration errors."""
    code = "CONFIG_ERROR"


class ConfigNotFoundError(ConfigError):
    """Configuration file not found."""
    code = "CONFIG_NOT_FOUND"


class ConfigParseError(ConfigError):
    """Failed to parse configuration file."""
    code = "CONFIG_PARSE_ERROR"

    def __init__(self, path: str, message: str):
        super().__init__(
            f"Failed to parse config '{path}': {message}",
            context={"path": path}
        )


# ============================================================================
# Event Bus Errors
# ============================================================================

class EventError(DerivuxError):
    """Base class for event bus errors."""
    code = "EVENT_ERROR"


class EventHandlerError(EventError):
    """Error in event handler execution."""
    code = "EVENT_HANDLER_ERROR"

    def __init__(self, event_type: str, handler_name: str, message: str):
        super().__init__(
            f"Handler '{handler_name}' failed for event '{event_type}': {message}",
            context={"event_type": event_type, "handler_name": handler_name}
        )

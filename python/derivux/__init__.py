"""
Derivux MATLAB Integration - Python Core

This package provides the core functionality for Derivux integration,
designed to be called from MATLAB via py.derivux.* syntax.

Architecture:
- core/: Event bus, state management, named errors
- engine/: Subprocess-based MATLAB execution (avoids deadlock in MATLAB bridge)
- tool/: Tool base class, context, registry
- matlab/: MATLAB-specific tools (execute, workspace)
- simulink/: Simulink tools (model, layout, capture, hierarchy, simulation)
- session/: Claude SDK session management
- agent/: Agent registry and routing
- permission/: Permission system

The subprocess architecture is necessary because Python runs inside MATLAB
(via the bridge), and calling back into MATLAB via matlab.engine causes deadlock.
A separate worker process handles MATLAB engine connections.

Requires the Claude Agent SDK for native tool support.
"""

# ============================================================================
# Core Exports
# ============================================================================
from .bridge import MatlabBridge

# Check SDK availability
try:
    from claude_agent_sdk import ClaudeAgentOptions
    AGENT_SDK_AVAILABLE = True
except ImportError:
    AGENT_SDK_AVAILABLE = False

# ============================================================================
# New Architecture Exports
# ============================================================================

# Core infrastructure
from .core import (
    # Event bus
    EventBus,
    Events,
    get_system_bus,
    get_ui_bus,
    # State management
    AppState,
    SessionState,
    EngineState,
    SessionStatus,
    EngineStatus,
    get_store,
    update_session,
    update_engine,
    # Errors
    DerivuxError,
    SessionError,
    ToolError,
    AgentError,
)

# Engine (subprocess-based MATLAB integration)
from .engine import (
    # Subprocess client
    SubprocessEngineClient,
    ExecutionResult,
    get_subprocess_client,
    initialize_subprocess_engine,
    shutdown_subprocess_engine,
    restart_subprocess_engine,
    # Errors
    MatlabError,
    MatlabExecutionError,
    MatlabTimeoutError,
    MatlabConnectionError,
    SimulinkError,
)

# Tool system
from .tool import (
    # Registry (existing)
    Tool,
    ToolDefinition,
    # New base class
    ToolBase,
    ToolCategory,
    ToolResult,
    ToolContext,
    ToolContextBuilder,
)

# Streaming
from .streaming import (
    StreamManager,
    StreamEvent,
    StreamEventType,
    get_stream_manager,
)

# ============================================================================
# Version
# ============================================================================
__version__ = "0.2.0"

# ============================================================================
# All exports
# ============================================================================
__all__ = [
    # Core exports
    "MatlabBridge",
    "AGENT_SDK_AVAILABLE",
    # Core
    "EventBus",
    "Events",
    "get_system_bus",
    "get_ui_bus",
    "AppState",
    "SessionState",
    "EngineState",
    "SessionStatus",
    "EngineStatus",
    "get_store",
    "update_session",
    "update_engine",
    "DerivuxError",
    "SessionError",
    "ToolError",
    "AgentError",
    # Engine (subprocess)
    "SubprocessEngineClient",
    "ExecutionResult",
    "get_subprocess_client",
    "initialize_subprocess_engine",
    "shutdown_subprocess_engine",
    "restart_subprocess_engine",
    "MatlabError",
    "MatlabExecutionError",
    "MatlabTimeoutError",
    "MatlabConnectionError",
    "SimulinkError",
    # Tool
    "Tool",
    "ToolDefinition",
    "ToolBase",
    "ToolCategory",
    "ToolResult",
    "ToolContext",
    "ToolContextBuilder",
    # Streaming
    "StreamManager",
    "StreamEvent",
    "StreamEventType",
    "get_stream_manager",
]

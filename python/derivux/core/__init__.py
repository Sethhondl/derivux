"""Core infrastructure for Derivux.

This module provides the foundational components:
- Event bus for loose coupling between components
- Centralized state management
- Named error types for clear error handling
"""

from .bus import (
    EventBus,
    EventSubscription,
    Events,
    get_system_bus,
    get_ui_bus,
    reset_buses,
)

from .state import (
    # State types
    AppState,
    SessionState,
    EngineState,
    AgentState,
    UIState,
    # Enums
    SessionStatus,
    EngineStatus,
    # Store
    StateStore,
    get_store,
    reset_store,
    # Update helpers
    update_session,
    update_engine,
    update_ui,
)

from .errors import (
    # Base
    DerivuxError,
    # Session
    SessionError,
    SessionNotStartedError,
    SessionAlreadyRunningError,
    SessionInterruptedError,
    ContextOverflowError,
    # Agent
    AgentError,
    AgentNotFoundError,
    AgentRoutingError,
    # Tool
    ToolError,
    ToolNotFoundError,
    ToolExecutionError,
    ToolValidationError,
    ToolCancelledError,
    ToolPermissionError,
    # Permission
    PermissionError,
    PermissionDeniedError,
    PermissionTimeoutError,
    # Config
    ConfigError,
    ConfigNotFoundError,
    ConfigParseError,
    # Event
    EventError,
    EventHandlerError,
)

__all__ = [
    # Bus
    "EventBus",
    "EventSubscription",
    "Events",
    "get_system_bus",
    "get_ui_bus",
    "reset_buses",
    # State types
    "AppState",
    "SessionState",
    "EngineState",
    "AgentState",
    "UIState",
    # State enums
    "SessionStatus",
    "EngineStatus",
    # Store
    "StateStore",
    "get_store",
    "reset_store",
    # State helpers
    "update_session",
    "update_engine",
    "update_ui",
    # Errors
    "DerivuxError",
    "SessionError",
    "SessionNotStartedError",
    "SessionAlreadyRunningError",
    "SessionInterruptedError",
    "ContextOverflowError",
    "AgentError",
    "AgentNotFoundError",
    "AgentRoutingError",
    "ToolError",
    "ToolNotFoundError",
    "ToolExecutionError",
    "ToolValidationError",
    "ToolCancelledError",
    "ToolPermissionError",
    "PermissionError",
    "PermissionDeniedError",
    "PermissionTimeoutError",
    "ConfigError",
    "ConfigNotFoundError",
    "ConfigParseError",
    "EventError",
    "EventHandlerError",
]

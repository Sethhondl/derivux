"""Centralized state management for Derivux.

Provides a single source of truth for application state, inspired by
OpenCode's state management patterns. State changes emit events on the
bus for reactive updates.

Key concepts:
- Immutable state updates (replace, don't mutate)
- Event emission on state changes
- Selector functions for derived state
- Thread-safe access
"""

import threading
from dataclasses import dataclass, field, replace
from typing import (
    Any,
    Callable,
    Dict,
    Generic,
    List,
    Optional,
    Set,
    TypeVar,
    Union,
)
from enum import Enum, auto
import logging
from datetime import datetime

from .bus import get_system_bus, Events

logger = logging.getLogger(__name__)

T = TypeVar('T')


class SessionStatus(Enum):
    """Session lifecycle states."""
    IDLE = auto()        # No active session
    STARTING = auto()    # Session being initialized
    RUNNING = auto()     # Session actively processing
    STREAMING = auto()   # Streaming response in progress
    WAITING = auto()     # Waiting for user input/permission
    COMPACTING = auto()  # Context compaction in progress
    STOPPING = auto()    # Session being stopped
    ERROR = auto()       # Session in error state


class EngineStatus(Enum):
    """MATLAB engine connection states."""
    DISCONNECTED = auto()
    CONNECTING = auto()
    CONNECTED = auto()
    BUSY = auto()
    ERROR = auto()


@dataclass(frozen=True)
class EngineState:
    """MATLAB engine state (immutable)."""
    status: EngineStatus = EngineStatus.DISCONNECTED
    session_name: Optional[str] = None
    pool_size: int = 1
    available_engines: int = 0
    current_operation: Optional[str] = None
    last_error: Optional[str] = None
    connected_at: Optional[datetime] = None


@dataclass(frozen=True)
class SessionState:
    """Session state (immutable)."""
    status: SessionStatus = SessionStatus.IDLE
    session_id: Optional[str] = None
    agent_name: Optional[str] = None
    message_count: int = 0
    token_count: int = 0
    tool_calls_pending: int = 0
    current_tool: Optional[str] = None
    last_error: Optional[str] = None
    started_at: Optional[datetime] = None
    is_interrupted: bool = False


@dataclass(frozen=True)
class AgentState:
    """Agent state (immutable)."""
    current_primary: str = "build"
    current_subagent: Optional[str] = None
    available_agents: tuple = ()  # Immutable tuple instead of list
    available_subagents: tuple = ()


@dataclass(frozen=True)
class UIState:
    """UI-related state (immutable)."""
    active_tab: str = "default"
    tabs: tuple = ("default",)
    is_streaming: bool = False
    stream_progress: float = 0.0
    pending_permission: Optional[str] = None
    auto_execute: bool = False
    bypass_mode: bool = False


@dataclass(frozen=True)
class AppState:
    """Complete application state (immutable).

    All state updates create new instances rather than mutating.
    This enables easy change detection and undo/redo functionality.
    """
    engine: EngineState = field(default_factory=EngineState)
    session: SessionState = field(default_factory=SessionState)
    agent: AgentState = field(default_factory=AgentState)
    ui: UIState = field(default_factory=UIState)


class StateStore(Generic[T]):
    """Thread-safe state store with change notification.

    Example:
        store = StateStore(AppState())

        # Subscribe to changes
        store.subscribe(lambda old, new: print(f"State changed"))

        # Update state
        store.update(lambda s: replace(s, session=replace(s.session, status=SessionStatus.RUNNING)))

        # Select derived state
        is_busy = store.select(lambda s: s.session.status == SessionStatus.RUNNING)
    """

    def __init__(self, initial_state: T):
        self._state = initial_state
        self._lock = threading.RLock()
        self._listeners: List[Callable[[T, T], None]] = []
        self._selectors: Dict[str, Callable[[T], Any]] = {}

    @property
    def state(self) -> T:
        """Get current state (read-only)."""
        with self._lock:
            return self._state

    def update(self, updater: Callable[[T], T], silent: bool = False) -> T:
        """Update state using an updater function.

        Args:
            updater: Function that takes current state and returns new state
            silent: If True, don't notify listeners

        Returns:
            The new state
        """
        with self._lock:
            old_state = self._state
            new_state = updater(old_state)

            if new_state is old_state:
                return old_state  # No change

            self._state = new_state

            if not silent:
                for listener in self._listeners:
                    try:
                        listener(old_state, new_state)
                    except Exception as e:
                        logger.error(f"State listener error: {e}")

            return new_state

    def set(self, new_state: T, silent: bool = False) -> None:
        """Replace state entirely."""
        self.update(lambda _: new_state, silent=silent)

    def subscribe(self, listener: Callable[[T, T], None]) -> Callable[[], None]:
        """Subscribe to state changes.

        Args:
            listener: Called with (old_state, new_state) on changes

        Returns:
            Unsubscribe function
        """
        with self._lock:
            self._listeners.append(listener)

        def unsubscribe():
            with self._lock:
                self._listeners.remove(listener)

        return unsubscribe

    def select(self, selector: Callable[[T], Any]) -> Any:
        """Select derived state.

        Args:
            selector: Function that extracts data from state

        Returns:
            Result of selector function
        """
        with self._lock:
            return selector(self._state)


# ============================================================================
# Global State Store
# ============================================================================

_store: Optional[StateStore[AppState]] = None


def get_store() -> StateStore[AppState]:
    """Get the global state store."""
    global _store
    if _store is None:
        _store = StateStore(AppState())
        _setup_event_emission(_store)
    return _store


def _setup_event_emission(store: StateStore[AppState]) -> None:
    """Connect state changes to event bus."""
    bus = get_system_bus()

    def on_state_change(old: AppState, new: AppState):
        # Emit events for significant state changes
        if old.session.status != new.session.status:
            if new.session.status == SessionStatus.RUNNING:
                bus.emit(Events.SESSION_START, {
                    'session_id': new.session.session_id,
                    'agent': new.session.agent_name
                })
            elif new.session.status == SessionStatus.IDLE:
                bus.emit(Events.SESSION_END, {
                    'session_id': old.session.session_id
                })
            elif new.session.status == SessionStatus.ERROR:
                bus.emit(Events.SESSION_ERROR, {
                    'error': new.session.last_error
                })

        if old.agent.current_primary != new.agent.current_primary:
            bus.emit(Events.AGENT_SWITCH, {
                'from': old.agent.current_primary,
                'to': new.agent.current_primary
            })

        if old.engine.status != new.engine.status:
            if new.engine.status == EngineStatus.CONNECTED:
                bus.emit(Events.MATLAB_CONNECT, {
                    'session': new.engine.session_name
                })
            elif new.engine.status == EngineStatus.DISCONNECTED:
                bus.emit(Events.MATLAB_DISCONNECT, {})

    store.subscribe(on_state_change)


def reset_store() -> None:
    """Reset global store (for testing)."""
    global _store
    _store = None


# ============================================================================
# State Update Helpers
# ============================================================================

def update_session(
    status: Optional[SessionStatus] = None,
    agent_name: Optional[str] = None,
    message_count: Optional[int] = None,
    token_count: Optional[int] = None,
    tool_calls_pending: Optional[int] = None,
    current_tool: Optional[str] = None,
    last_error: Optional[str] = None,
    is_interrupted: Optional[bool] = None,
    **kwargs
) -> AppState:
    """Helper to update session state."""
    store = get_store()

    def updater(state: AppState) -> AppState:
        updates = {}
        if status is not None:
            updates['status'] = status
        if agent_name is not None:
            updates['agent_name'] = agent_name
        if message_count is not None:
            updates['message_count'] = message_count
        if token_count is not None:
            updates['token_count'] = token_count
        if tool_calls_pending is not None:
            updates['tool_calls_pending'] = tool_calls_pending
        if current_tool is not None:
            updates['current_tool'] = current_tool
        if last_error is not None:
            updates['last_error'] = last_error
        if is_interrupted is not None:
            updates['is_interrupted'] = is_interrupted

        if updates:
            new_session = replace(state.session, **updates)
            return replace(state, session=new_session)
        return state

    return store.update(updater)


def update_engine(
    status: Optional[EngineStatus] = None,
    session_name: Optional[str] = None,
    pool_size: Optional[int] = None,
    available_engines: Optional[int] = None,
    current_operation: Optional[str] = None,
    last_error: Optional[str] = None,
    **kwargs
) -> AppState:
    """Helper to update engine state."""
    store = get_store()

    def updater(state: AppState) -> AppState:
        updates = {}
        if status is not None:
            updates['status'] = status
        if session_name is not None:
            updates['session_name'] = session_name
        if pool_size is not None:
            updates['pool_size'] = pool_size
        if available_engines is not None:
            updates['available_engines'] = available_engines
        if current_operation is not None:
            updates['current_operation'] = current_operation
        if last_error is not None:
            updates['last_error'] = last_error

        if updates:
            new_engine = replace(state.engine, **updates)
            return replace(state, engine=new_engine)
        return state

    return store.update(updater)


def update_ui(
    active_tab: Optional[str] = None,
    tabs: Optional[tuple] = None,
    is_streaming: Optional[bool] = None,
    stream_progress: Optional[float] = None,
    pending_permission: Optional[str] = None,
    auto_execute: Optional[bool] = None,
    bypass_mode: Optional[bool] = None,
    **kwargs
) -> AppState:
    """Helper to update UI state."""
    store = get_store()

    def updater(state: AppState) -> AppState:
        updates = {}
        if active_tab is not None:
            updates['active_tab'] = active_tab
        if tabs is not None:
            updates['tabs'] = tabs
        if is_streaming is not None:
            updates['is_streaming'] = is_streaming
        if stream_progress is not None:
            updates['stream_progress'] = stream_progress
        if pending_permission is not None:
            updates['pending_permission'] = pending_permission
        if auto_execute is not None:
            updates['auto_execute'] = auto_execute
        if bypass_mode is not None:
            updates['bypass_mode'] = bypass_mode

        if updates:
            new_ui = replace(state.ui, **updates)
            return replace(state, ui=new_ui)
        return state

    return store.update(updater)

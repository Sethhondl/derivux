"""Event bus for Derivux.

Implements a dual-bus pattern inspired by OpenCode:
- Sync bus: For immediate, local event handling within a component
- Async bus: For cross-component communication with async handlers

This enables loose coupling between components (session, tools, UI)
while maintaining thread safety and supporting both sync and async code.
"""

import asyncio
import logging
from collections import defaultdict
from dataclasses import dataclass, field
from typing import (
    Any,
    Callable,
    Dict,
    List,
    Optional,
    Set,
    TypeVar,
    Union,
    Coroutine,
)
from weakref import WeakSet
import threading
from contextlib import contextmanager

from .errors import EventHandlerError

logger = logging.getLogger(__name__)

# Type aliases
EventHandler = Callable[[Dict[str, Any]], None]
AsyncEventHandler = Callable[[Dict[str, Any]], Coroutine[Any, Any, None]]
AnyHandler = Union[EventHandler, AsyncEventHandler]


@dataclass
class EventSubscription:
    """Represents a subscription to an event type."""
    event_type: str
    handler: AnyHandler
    is_async: bool
    priority: int = 0  # Higher priority handlers run first
    once: bool = False  # If True, auto-unsubscribe after first call

    def __hash__(self):
        return hash((self.event_type, id(self.handler)))


class EventBus:
    """Thread-safe event bus supporting both sync and async handlers.

    Features:
    - Priority-based handler ordering
    - One-time subscriptions (auto-unsubscribe)
    - Wildcard event patterns (e.g., 'tool:*')
    - Error isolation (one handler failure doesn't stop others)
    - Async handler support with automatic loop detection

    Example:
        bus = EventBus()

        # Subscribe to events
        bus.on('tool:start', lambda e: print(f"Tool {e['tool_id']} started"))
        bus.on('tool:*', lambda e: logger.debug(f"Tool event: {e}"))

        # Emit events
        bus.emit('tool:start', {'tool_id': 'matlab_execute'})
    """

    def __init__(self, name: str = "default"):
        self.name = name
        self._handlers: Dict[str, List[EventSubscription]] = defaultdict(list)
        self._lock = threading.RLock()
        self._paused_events: Set[str] = set()
        self._event_queue: List[tuple] = []  # Queue for paused events

    def on(
        self,
        event_type: str,
        handler: AnyHandler,
        priority: int = 0,
        once: bool = False
    ) -> EventSubscription:
        """Subscribe to an event type.

        Args:
            event_type: Event type to subscribe to (supports wildcards like 'tool:*')
            handler: Callback function (sync or async)
            priority: Higher priority handlers run first
            once: If True, auto-unsubscribe after first call

        Returns:
            EventSubscription for later unsubscription
        """
        is_async = asyncio.iscoroutinefunction(handler)
        subscription = EventSubscription(
            event_type=event_type,
            handler=handler,
            is_async=is_async,
            priority=priority,
            once=once
        )

        with self._lock:
            self._handlers[event_type].append(subscription)
            # Sort by priority (descending)
            self._handlers[event_type].sort(key=lambda s: -s.priority)

        logger.debug(f"[{self.name}] Subscribed to '{event_type}' (async={is_async})")
        return subscription

    def once(self, event_type: str, handler: AnyHandler, priority: int = 0) -> EventSubscription:
        """Subscribe to an event type for a single emission."""
        return self.on(event_type, handler, priority=priority, once=True)

    def off(self, subscription: EventSubscription) -> bool:
        """Unsubscribe from an event.

        Args:
            subscription: The subscription to remove

        Returns:
            True if subscription was found and removed
        """
        with self._lock:
            handlers = self._handlers.get(subscription.event_type, [])
            try:
                handlers.remove(subscription)
                logger.debug(f"[{self.name}] Unsubscribed from '{subscription.event_type}'")
                return True
            except ValueError:
                return False

    def off_all(self, event_type: str) -> int:
        """Remove all handlers for an event type.

        Returns:
            Number of handlers removed
        """
        with self._lock:
            count = len(self._handlers.get(event_type, []))
            self._handlers[event_type] = []
            return count

    def emit(self, event_type: str, data: Optional[Dict[str, Any]] = None) -> int:
        """Emit an event synchronously.

        Async handlers are scheduled but not awaited.

        Args:
            event_type: Event type to emit
            data: Event data payload

        Returns:
            Number of handlers invoked
        """
        if event_type in self._paused_events:
            self._event_queue.append((event_type, data))
            return 0

        data = data or {}
        data['_event_type'] = event_type

        handlers_called = 0
        to_remove: List[EventSubscription] = []

        with self._lock:
            # Get direct handlers + wildcard handlers
            handlers = list(self._handlers.get(event_type, []))

            # Check for wildcard matches (e.g., 'tool:*' matches 'tool:start')
            for pattern, pattern_handlers in self._handlers.items():
                if pattern.endswith(':*'):
                    prefix = pattern[:-1]  # Remove '*'
                    if event_type.startswith(prefix) and pattern != event_type:
                        handlers.extend(pattern_handlers)

            # Sort combined handlers by priority
            handlers.sort(key=lambda s: -s.priority)

        for subscription in handlers:
            try:
                if subscription.is_async:
                    # Schedule async handler
                    self._schedule_async(subscription.handler, data)
                else:
                    # Call sync handler directly
                    subscription.handler(data)

                handlers_called += 1

                if subscription.once:
                    to_remove.append(subscription)

            except Exception as e:
                logger.error(
                    f"[{self.name}] Handler error for '{event_type}': {e}",
                    exc_info=True
                )
                # Continue to other handlers

        # Remove one-time handlers
        for sub in to_remove:
            self.off(sub)

        return handlers_called

    async def emit_async(self, event_type: str, data: Optional[Dict[str, Any]] = None) -> int:
        """Emit an event and await all async handlers.

        Args:
            event_type: Event type to emit
            data: Event data payload

        Returns:
            Number of handlers invoked
        """
        if event_type in self._paused_events:
            self._event_queue.append((event_type, data))
            return 0

        data = data or {}
        data['_event_type'] = event_type

        handlers_called = 0
        to_remove: List[EventSubscription] = []
        async_tasks: List[Coroutine] = []

        with self._lock:
            handlers = list(self._handlers.get(event_type, []))

            # Check wildcards
            for pattern, pattern_handlers in self._handlers.items():
                if pattern.endswith(':*'):
                    prefix = pattern[:-1]
                    if event_type.startswith(prefix) and pattern != event_type:
                        handlers.extend(pattern_handlers)

            handlers.sort(key=lambda s: -s.priority)

        for subscription in handlers:
            try:
                if subscription.is_async:
                    async_tasks.append(subscription.handler(data))
                else:
                    subscription.handler(data)

                handlers_called += 1

                if subscription.once:
                    to_remove.append(subscription)

            except Exception as e:
                logger.error(
                    f"[{self.name}] Handler error for '{event_type}': {e}",
                    exc_info=True
                )

        # Await all async handlers
        if async_tasks:
            results = await asyncio.gather(*async_tasks, return_exceptions=True)
            for result in results:
                if isinstance(result, Exception):
                    logger.error(f"[{self.name}] Async handler error: {result}")

        for sub in to_remove:
            self.off(sub)

        return handlers_called

    def _schedule_async(self, handler: AsyncEventHandler, data: Dict[str, Any]) -> None:
        """Schedule an async handler to run."""
        try:
            loop = asyncio.get_running_loop()
            loop.create_task(handler(data))
        except RuntimeError:
            # No running loop - create a new task in the default loop
            try:
                loop = asyncio.get_event_loop()
                if loop.is_running():
                    loop.create_task(handler(data))
                else:
                    asyncio.run(handler(data))
            except RuntimeError:
                logger.warning(
                    f"[{self.name}] Cannot schedule async handler - no event loop"
                )

    @contextmanager
    def pause(self, event_type: str):
        """Temporarily pause emissions of an event type.

        Events emitted while paused are queued and replayed on resume.

        Example:
            with bus.pause('tool:progress'):
                # Rapid progress updates are queued
                for i in range(100):
                    bus.emit('tool:progress', {'percent': i})
            # All queued events are now emitted
        """
        self._paused_events.add(event_type)
        try:
            yield
        finally:
            self._paused_events.discard(event_type)
            # Replay queued events
            queued = [(et, d) for et, d in self._event_queue if et == event_type]
            self._event_queue = [(et, d) for et, d in self._event_queue if et != event_type]
            for et, d in queued:
                self.emit(et, d)

    def handler_count(self, event_type: str) -> int:
        """Get number of handlers for an event type."""
        with self._lock:
            return len(self._handlers.get(event_type, []))

    def clear(self) -> None:
        """Remove all handlers."""
        with self._lock:
            self._handlers.clear()
            self._event_queue.clear()
            self._paused_events.clear()


# ============================================================================
# Global Event Buses
# ============================================================================

# System bus: For internal system events (errors, state changes)
_system_bus: Optional[EventBus] = None

# UI bus: For events that need to reach the UI (streaming, progress)
_ui_bus: Optional[EventBus] = None


def get_system_bus() -> EventBus:
    """Get the global system event bus."""
    global _system_bus
    if _system_bus is None:
        _system_bus = EventBus("system")
    return _system_bus


def get_ui_bus() -> EventBus:
    """Get the global UI event bus."""
    global _ui_bus
    if _ui_bus is None:
        _ui_bus = EventBus("ui")
    return _ui_bus


def reset_buses() -> None:
    """Reset global buses (for testing)."""
    global _system_bus, _ui_bus
    if _system_bus:
        _system_bus.clear()
    if _ui_bus:
        _ui_bus.clear()
    _system_bus = None
    _ui_bus = None


# ============================================================================
# Common Event Types
# ============================================================================

class Events:
    """Standard event type constants."""

    # Session events
    SESSION_START = "session:start"
    SESSION_END = "session:end"
    SESSION_ERROR = "session:error"

    # Agent events
    AGENT_SWITCH = "agent:switch"
    AGENT_MESSAGE = "agent:message"

    # Tool events
    TOOL_START = "tool:start"
    TOOL_END = "tool:end"
    TOOL_PROGRESS = "tool:progress"
    TOOL_ERROR = "tool:error"
    TOOL_CANCELLED = "tool:cancelled"

    # Stream events
    STREAM_CHUNK = "stream:chunk"
    STREAM_END = "stream:end"

    # Permission events
    PERMISSION_REQUEST = "permission:request"
    PERMISSION_RESPONSE = "permission:response"

    # MATLAB/Simulink events
    MATLAB_CONNECT = "matlab:connect"
    MATLAB_DISCONNECT = "matlab:disconnect"
    MATLAB_EXECUTE = "matlab:execute"
    SIMULINK_LOAD = "simulink:load"
    SIMULINK_CAPTURE = "simulink:capture"

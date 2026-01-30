"""Event streaming for Derivux.

Provides a unified streaming interface that bridges the new event bus
architecture with the existing MatlabBridge. This enables:
- Real-time progress updates from tools
- Streaming text responses
- Status notifications
- Image delivery

The streaming interface can be used by both the existing polling-based
MATLAB bridge and future WebSocket-based implementations.
"""

import asyncio
import logging
import threading
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Callable, Deque, Dict, List, Optional
from datetime import datetime
from enum import Enum, auto

from .core.bus import EventBus, Events, get_ui_bus

logger = logging.getLogger(__name__)


class StreamEventType(Enum):
    """Types of streaming events."""
    TEXT = auto()           # Text chunk
    CONTENT = auto()        # Rich content (image, code, etc.)
    PROGRESS = auto()       # Progress update
    STATUS = auto()         # Status change
    TOOL_START = auto()     # Tool execution started
    TOOL_END = auto()       # Tool execution completed
    ERROR = auto()          # Error occurred
    COMPLETE = auto()       # Stream completed


@dataclass
class StreamEvent:
    """A single streaming event."""
    type: StreamEventType
    data: Dict[str, Any]
    timestamp: datetime = field(default_factory=datetime.now)

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for serialization."""
        return {
            "type": self.type.name,
            "data": self.data,
            "timestamp": self.timestamp.isoformat()
        }


class StreamBuffer:
    """Thread-safe buffer for streaming events.

    Provides a queue-like interface for publishing and consuming events
    with support for:
    - Non-blocking polling
    - Blocking wait with timeout
    - Event filtering
    - Buffer limits
    """

    def __init__(self, max_size: int = 1000):
        self._buffer: Deque[StreamEvent] = deque(maxlen=max_size)
        self._lock = threading.Lock()
        self._event = threading.Event()  # For blocking wait
        self._closed = False

    def push(self, event: StreamEvent) -> None:
        """Add an event to the buffer."""
        if self._closed:
            return

        with self._lock:
            self._buffer.append(event)
            self._event.set()

    def poll(self, max_events: int = 100) -> List[StreamEvent]:
        """Get events without blocking.

        Args:
            max_events: Maximum number of events to return

        Returns:
            List of events (may be empty)
        """
        with self._lock:
            events = []
            for _ in range(min(max_events, len(self._buffer))):
                events.append(self._buffer.popleft())
            self._event.clear()
            return events

    def wait(self, timeout: float = 1.0) -> List[StreamEvent]:
        """Wait for events with timeout.

        Args:
            timeout: Maximum time to wait in seconds

        Returns:
            List of events
        """
        # Wait for events to be available
        has_events = self._event.wait(timeout=timeout)
        if has_events:
            return self.poll()
        return []

    def is_empty(self) -> bool:
        """Check if buffer is empty."""
        with self._lock:
            return len(self._buffer) == 0

    def clear(self) -> int:
        """Clear the buffer and return count of cleared events."""
        with self._lock:
            count = len(self._buffer)
            self._buffer.clear()
            return count

    def close(self) -> None:
        """Close the buffer (no more events accepted)."""
        self._closed = True
        self._event.set()  # Wake up any waiters


class StreamManager:
    """Manages streaming sessions.

    Connects to the event bus and routes events to the appropriate
    stream buffers. Each active session gets its own buffer.

    Example:
        manager = StreamManager()

        # Start a streaming session
        session_id = manager.create_session()

        # Poll for events
        events = manager.poll(session_id)
        for event in events:
            handle_event(event)

        # Close session
        manager.close_session(session_id)
    """

    def __init__(self, bus: Optional[EventBus] = None):
        """Initialize with an event bus.

        Args:
            bus: Event bus to listen on (uses UI bus by default)
        """
        self._bus = bus or get_ui_bus()
        self._sessions: Dict[str, StreamBuffer] = {}
        self._lock = threading.Lock()
        self._subscriptions = []
        self._setup_subscriptions()

    def _setup_subscriptions(self) -> None:
        """Subscribe to relevant events."""
        # Stream events
        self._subscriptions.append(
            self._bus.on(Events.STREAM_CHUNK, self._on_stream_chunk)
        )
        self._subscriptions.append(
            self._bus.on(Events.STREAM_END, self._on_stream_end)
        )

        # Tool events
        self._subscriptions.append(
            self._bus.on(Events.TOOL_START, self._on_tool_start)
        )
        self._subscriptions.append(
            self._bus.on(Events.TOOL_END, self._on_tool_end)
        )
        self._subscriptions.append(
            self._bus.on(Events.TOOL_PROGRESS, self._on_tool_progress)
        )
        self._subscriptions.append(
            self._bus.on(Events.TOOL_ERROR, self._on_tool_error)
        )

        # Session events
        self._subscriptions.append(
            self._bus.on(Events.SESSION_ERROR, self._on_session_error)
        )

    def create_session(self, session_id: Optional[str] = None) -> str:
        """Create a new streaming session.

        Args:
            session_id: Optional specific ID (auto-generated if not provided)

        Returns:
            Session ID
        """
        import uuid
        session_id = session_id or str(uuid.uuid4())[:8]

        with self._lock:
            if session_id not in self._sessions:
                self._sessions[session_id] = StreamBuffer()

        logger.debug(f"Created streaming session: {session_id}")
        return session_id

    def close_session(self, session_id: str) -> None:
        """Close a streaming session."""
        with self._lock:
            if session_id in self._sessions:
                self._sessions[session_id].close()
                del self._sessions[session_id]

        logger.debug(f"Closed streaming session: {session_id}")

    def poll(
        self,
        session_id: str,
        max_events: int = 100
    ) -> List[Dict[str, Any]]:
        """Poll for events from a session.

        Args:
            session_id: Session to poll
            max_events: Maximum events to return

        Returns:
            List of event dictionaries
        """
        with self._lock:
            buffer = self._sessions.get(session_id)

        if buffer is None:
            return []

        events = buffer.poll(max_events)
        return [e.to_dict() for e in events]

    def wait(
        self,
        session_id: str,
        timeout: float = 1.0
    ) -> List[Dict[str, Any]]:
        """Wait for events from a session.

        Args:
            session_id: Session to wait on
            timeout: Maximum wait time

        Returns:
            List of event dictionaries
        """
        with self._lock:
            buffer = self._sessions.get(session_id)

        if buffer is None:
            return []

        events = buffer.wait(timeout)
        return [e.to_dict() for e in events]

    def _broadcast(self, event: StreamEvent, session_id: Optional[str] = None) -> None:
        """Broadcast an event to sessions."""
        with self._lock:
            if session_id:
                # Send to specific session
                if session_id in self._sessions:
                    self._sessions[session_id].push(event)
            else:
                # Broadcast to all sessions
                for buffer in self._sessions.values():
                    buffer.push(event)

    def _on_stream_chunk(self, data: Dict[str, Any]) -> None:
        """Handle stream chunk event."""
        self._broadcast(StreamEvent(
            type=StreamEventType.TEXT,
            data={"text": data.get("text", "")}
        ), data.get("session_id"))

    def _on_stream_end(self, data: Dict[str, Any]) -> None:
        """Handle stream end event."""
        self._broadcast(StreamEvent(
            type=StreamEventType.COMPLETE,
            data=data
        ), data.get("session_id"))

    def _on_tool_start(self, data: Dict[str, Any]) -> None:
        """Handle tool start event."""
        self._broadcast(StreamEvent(
            type=StreamEventType.TOOL_START,
            data=data
        ), data.get("session_id"))

    def _on_tool_end(self, data: Dict[str, Any]) -> None:
        """Handle tool end event."""
        self._broadcast(StreamEvent(
            type=StreamEventType.TOOL_END,
            data=data
        ), data.get("session_id"))

    def _on_tool_progress(self, data: Dict[str, Any]) -> None:
        """Handle tool progress event."""
        self._broadcast(StreamEvent(
            type=StreamEventType.PROGRESS,
            data=data
        ), data.get("session_id"))

    def _on_tool_error(self, data: Dict[str, Any]) -> None:
        """Handle tool error event."""
        self._broadcast(StreamEvent(
            type=StreamEventType.ERROR,
            data=data
        ), data.get("session_id"))

    def _on_session_error(self, data: Dict[str, Any]) -> None:
        """Handle session error event."""
        self._broadcast(StreamEvent(
            type=StreamEventType.ERROR,
            data=data
        ))

    def shutdown(self) -> None:
        """Shutdown the stream manager."""
        # Unsubscribe from events
        for sub in self._subscriptions:
            self._bus.off(sub)

        # Close all sessions
        with self._lock:
            for session_id in list(self._sessions.keys()):
                self._sessions[session_id].close()
            self._sessions.clear()


# Global stream manager
_stream_manager: Optional[StreamManager] = None


def get_stream_manager() -> StreamManager:
    """Get the global stream manager."""
    global _stream_manager
    if _stream_manager is None:
        _stream_manager = StreamManager()
    return _stream_manager


def reset_stream_manager() -> None:
    """Reset the global stream manager (for testing)."""
    global _stream_manager
    if _stream_manager is not None:
        _stream_manager.shutdown()
        _stream_manager = None

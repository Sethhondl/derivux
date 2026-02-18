"""Tool execution context for Derivux.

The ToolContext is passed to every tool execution and provides:
- Session information
- MATLAB engine access
- Event bus for publishing events
- Cancellation support
- Progress reporting
- Permission requests

This pattern (inspired by OpenCode) enables tools to:
1. Be cancelled gracefully mid-execution
2. Report progress to the UI
3. Request user permissions
4. Access shared resources (engine, bus) without globals
"""

import asyncio
import logging
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, TYPE_CHECKING
from datetime import datetime

from ..core.bus import EventBus, Events, get_ui_bus

if TYPE_CHECKING:
    from ..engine.subprocess_client import SubprocessEngineClient

logger = logging.getLogger(__name__)


@dataclass
class ProgressInfo:
    """Progress information for a tool execution."""
    current: int
    total: int
    message: str = ""
    percent: float = 0.0
    started_at: datetime = field(default_factory=datetime.now)
    estimated_remaining: Optional[float] = None  # seconds


@dataclass
class ToolContext:
    """Context passed to every tool execution.

    Provides access to shared resources and coordination primitives.

    Example:
        async def execute(self, args: Dict, ctx: ToolContext):
            ctx.report_progress(0, 100, "Starting...")

            for i in range(100):
                ctx.raise_if_cancelled()  # Check for cancellation
                await do_work(i)
                ctx.report_progress(i + 1, 100, f"Processing {i+1}/100")

            return {"content": [{"type": "text", "text": "Done"}]}
    """

    # Identity
    session_id: str
    tool_id: str
    invocation_id: str = ""  # Unique ID for this specific invocation

    # Resources - MATLAB execution via subprocess (avoids deadlock in MATLAB bridge)
    subprocess_client: Optional['SubprocessEngineClient'] = None
    bus: EventBus = field(default_factory=get_ui_bus)

    # Cancellation
    cancelled: asyncio.Event = field(default_factory=asyncio.Event)
    cancel_reason: Optional[str] = None

    # Progress tracking
    _progress: Optional[ProgressInfo] = field(default=None, repr=False)
    _progress_callback: Optional[Callable[[ProgressInfo], None]] = field(default=None, repr=False)

    # Permission callback
    _permission_callback: Optional[Callable[[str, List[str]], bool]] = field(default=None, repr=False)

    def raise_if_cancelled(self) -> None:
        """Raise CancelledError if cancellation requested.

        Call this periodically in long-running operations to enable
        graceful cancellation.

        Raises:
            asyncio.CancelledError: If cancelled flag is set
        """
        if self.cancelled.is_set():
            reason = self.cancel_reason or "Tool cancelled"
            logger.info(f"Tool {self.tool_id} cancelled: {reason}")
            raise asyncio.CancelledError(reason)

    def is_cancelled(self) -> bool:
        """Check if cancellation was requested without raising."""
        return self.cancelled.is_set()

    def request_cancel(self, reason: str = "User requested cancellation") -> None:
        """Request cancellation of this tool execution."""
        self.cancel_reason = reason
        self.cancelled.set()
        logger.info(f"Cancellation requested for {self.tool_id}: {reason}")

    def report_progress(
        self,
        current: int,
        total: int,
        message: str = ""
    ) -> None:
        """Report progress to UI.

        Args:
            current: Current progress value
            total: Total expected value
            message: Optional status message

        Example:
            ctx.report_progress(50, 100, "Halfway done")
        """
        percent = (current / total * 100) if total > 0 else 0

        # Calculate estimated time remaining
        estimated_remaining = None
        if self._progress and self._progress.current < current:
            elapsed = (datetime.now() - self._progress.started_at).total_seconds()
            if current > 0:
                rate = elapsed / current
                remaining = total - current
                estimated_remaining = rate * remaining

        self._progress = ProgressInfo(
            current=current,
            total=total,
            message=message,
            percent=percent,
            started_at=self._progress.started_at if self._progress else datetime.now(),
            estimated_remaining=estimated_remaining
        )

        # Notify via callback
        if self._progress_callback:
            try:
                self._progress_callback(self._progress)
            except Exception as e:
                logger.error(f"Progress callback error: {e}")

        # Emit event
        self.bus.emit(Events.TOOL_PROGRESS, {
            'tool_id': self.tool_id,
            'invocation_id': self.invocation_id,
            'current': current,
            'total': total,
            'percent': percent,
            'message': message,
            'estimated_remaining': estimated_remaining
        })

    async def ask_permission(
        self,
        permission: str,
        patterns: Optional[List[str]] = None
    ) -> bool:
        """Request user permission for an action.

        Args:
            permission: Permission type (e.g., "file:write", "network:access")
            patterns: Optional patterns describing what's being accessed

        Returns:
            True if permission granted, False otherwise
        """
        patterns = patterns or []

        # Emit permission request event
        self.bus.emit(Events.PERMISSION_REQUEST, {
            'tool_id': self.tool_id,
            'permission': permission,
            'patterns': patterns
        })

        # If callback provided, use it
        if self._permission_callback:
            return self._permission_callback(permission, patterns)

        # Default: require explicit approval (return False)
        logger.warning(
            f"Permission '{permission}' requested but no callback - denying"
        )
        return False

    def set_progress_callback(
        self,
        callback: Callable[[ProgressInfo], None]
    ) -> None:
        """Set callback for progress updates."""
        self._progress_callback = callback

    def set_permission_callback(
        self,
        callback: Callable[[str, List[str]], bool]
    ) -> None:
        """Set callback for permission requests."""
        self._permission_callback = callback

    @property
    def progress(self) -> Optional[ProgressInfo]:
        """Get current progress info."""
        return self._progress

    @property
    def engine(self) -> Optional['SubprocessEngineClient']:
        """Get MATLAB engine client (alias for subprocess_client).

        This property provides a convenient alias for backward compatibility
        and cleaner code in tools that interact with MATLAB.
        """
        return self.subprocess_client


class ToolContextBuilder:
    """Builder for creating ToolContext instances.

    Example:
        ctx = (ToolContextBuilder()
            .with_session("session-123")
            .with_tool("matlab_execute")
            .with_engine(engine)
            .with_progress_callback(update_ui)
            .build())
    """

    def __init__(self):
        self._session_id: str = ""
        self._tool_id: str = ""
        self._invocation_id: str = ""
        self._subprocess_client: Optional['SubprocessEngineClient'] = None
        self._bus: Optional[EventBus] = None
        self._progress_callback: Optional[Callable] = None
        self._permission_callback: Optional[Callable] = None

    def with_session(self, session_id: str) -> 'ToolContextBuilder':
        self._session_id = session_id
        return self

    def with_tool(self, tool_id: str) -> 'ToolContextBuilder':
        self._tool_id = tool_id
        return self

    def with_invocation(self, invocation_id: str) -> 'ToolContextBuilder':
        self._invocation_id = invocation_id
        return self

    def with_subprocess_client(self, client: 'SubprocessEngineClient') -> 'ToolContextBuilder':
        """Set subprocess client for MATLAB execution (recommended)."""
        self._subprocess_client = client
        return self

    def with_bus(self, bus: EventBus) -> 'ToolContextBuilder':
        self._bus = bus
        return self

    def with_progress_callback(
        self,
        callback: Callable[[ProgressInfo], None]
    ) -> 'ToolContextBuilder':
        self._progress_callback = callback
        return self

    def with_permission_callback(
        self,
        callback: Callable[[str, List[str]], bool]
    ) -> 'ToolContextBuilder':
        self._permission_callback = callback
        return self

    def build(self) -> ToolContext:
        """Build the ToolContext instance."""
        import uuid

        ctx = ToolContext(
            session_id=self._session_id,
            tool_id=self._tool_id,
            invocation_id=self._invocation_id or str(uuid.uuid4())[:8],
            subprocess_client=self._subprocess_client,
            bus=self._bus or get_ui_bus(),
        )

        if self._progress_callback:
            ctx.set_progress_callback(self._progress_callback)
        if self._permission_callback:
            ctx.set_permission_callback(self._permission_callback)

        return ctx

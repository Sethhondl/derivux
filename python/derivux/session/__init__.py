"""
Session System - Session state management and Claude SDK interaction.

Provides:
- SessionState: Unified session state management (single source of truth)
- SessionProcessor: Manages agent sessions and tool execution
- Models: Message, Session, Tab, ContentBlock, etc. (all from session.py)
"""

from .conversation_log import ConversationLogger
from .processor import SessionProcessor
from .session import (
    # Main class
    SessionState,
    SessionError,
    # Enums
    Role,
    ContentType,
    TabStatus,
    # Data classes
    ContentBlock,
    Message,
    Session,
    Tab,
    # Legacy helpers
    content_from_legacy,
    message_from_legacy,
)

__all__ = [
    # Main API
    "SessionState",
    "SessionProcessor",
    "SessionError",
    "ConversationLogger",
    # Enums
    "Role",
    "ContentType",
    "TabStatus",
    # Data classes
    "ContentBlock",
    "Message",
    "Session",
    "Tab",
    # Legacy helpers
    "content_from_legacy",
    "message_from_legacy",
]

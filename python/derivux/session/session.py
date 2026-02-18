"""
Unified Session Module - Single source of truth for session state.

This module provides the SessionState class which manages all session
and tab state. It combines models.py and store.py into a unified API
with a single to_js() export method that guarantees JavaScript-compatible output.

Key design principles:
- Python is the single source of truth
- Single to_js() method for all exports (camelCase keys, arrays not objects)
- Fail fast: Raise SessionError on invalid operations
- Comprehensive logging for traceability
"""

import atexit
import base64
import json
import os
import re
import shutil
import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

from ..logger import get_logger


# =============================================================================
# Exceptions
# =============================================================================

class SessionError(Exception):
    """Exception raised for session-related errors.

    This is used for fail-fast error handling. All session operations
    that fail raise this exception rather than returning None or
    falling back silently.
    """
    pass


# Safety cap to prevent unbounded image accumulation during long streaming sessions.
# When exceeded, oldest image refs are dropped (images remain on disk for later retrieval).
MAX_PENDING_IMAGES = 50


# =============================================================================
# Enums
# =============================================================================

class Role(Enum):
    """Message role types."""
    USER = "user"
    ASSISTANT = "assistant"
    SYSTEM = "system"


class ContentType(Enum):
    """Types of content blocks within a message."""
    TEXT = "text"
    IMAGE = "image"
    CODE_BLOCK = "code"
    INTERACTIVE = "interactive"
    TOOL_USE = "tool_use"
    TOOL_RESULT = "tool_result"
    FORM = "form"
    WIDGET = "widget"
    QUESTION_GROUP = "question_group"


class TabStatus(Enum):
    """Tab status indicators for the UI."""
    READY = "ready"
    WORKING = "working"
    ATTENTION = "attention"
    UNREAD = "unread"


# =============================================================================
# Content Block
# =============================================================================

@dataclass
class ContentBlock:
    """A single block of content within a message.

    Messages contain a list of ContentBlocks to support rich, mixed content.
    Each block has a type and type-specific data.
    """
    type: ContentType
    data: Dict[str, Any]

    def to_js(self) -> Dict[str, Any]:
        """Convert to JavaScript-compatible dict."""
        return {
            "type": self.type.value,
            "data": self.data
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ContentBlock":
        """Create ContentBlock from dictionary."""
        return cls(
            type=ContentType(data["type"]),
            data=data["data"]
        )

    @classmethod
    def text(cls, text: str) -> "ContentBlock":
        """Create a text content block."""
        return cls(type=ContentType.TEXT, data={"text": text})

    @classmethod
    def image(
        cls,
        file_path: str = "",
        media_type: str = "image/png",
        thumbnail_b64: Optional[str] = None,
        data: Optional[str] = None,
        caption: Optional[str] = None,
        alt_text: Optional[str] = None,
        source_tool: Optional[str] = None
    ) -> "ContentBlock":
        """Create an image content block.

        Args:
            file_path: Path to the image file
            media_type: MIME type (e.g., 'image/png')
            thumbnail_b64: Base64-encoded thumbnail for preview
            data: Base64-encoded image data (alternative to file_path)
            caption: Figure caption for display below the image
            alt_text: Accessibility text for screen readers
            source_tool: Origin tool ('matlab_execute' or 'simulink_capture')
        """
        img_data = {"file_path": file_path, "media_type": media_type}
        if thumbnail_b64:
            img_data["thumbnail_b64"] = thumbnail_b64
        if data:
            img_data["data"] = data
        if caption:
            img_data["caption"] = caption
        if alt_text:
            img_data["alt_text"] = alt_text
        if source_tool:
            img_data["source_tool"] = source_tool
        return cls(type=ContentType.IMAGE, data=img_data)

    @classmethod
    def code(cls, language: str, code: str, output: str = "", error: str = "") -> "ContentBlock":
        """Create a code block."""
        return cls(type=ContentType.CODE_BLOCK, data={
            "language": language,
            "code": code,
            "output": output,
            "error": error
        })

    @classmethod
    def tool_use(cls, tool_name: str, tool_id: str, input_data: Dict[str, Any]) -> "ContentBlock":
        """Create a tool use block."""
        return cls(type=ContentType.TOOL_USE, data={
            "tool_name": tool_name,
            "tool_id": tool_id,
            "input": input_data
        })

    @classmethod
    def tool_result(cls, tool_id: str, output: str, is_error: bool = False) -> "ContentBlock":
        """Create a tool result block."""
        return cls(type=ContentType.TOOL_RESULT, data={
            "tool_id": tool_id,
            "output": output,
            "is_error": is_error
        })

    @classmethod
    def question_group(
        cls,
        question_id: str,
        question: str,
        header: str,
        options: List[Dict[str, Any]],
        selected_id: Optional[str] = None,
        custom_text: Optional[str] = None
    ) -> "ContentBlock":
        """Create a question group content block for user selection."""
        data = {
            "questionId": question_id,
            "question": question,
            "header": header,
            "options": options,  # Already a list
        }
        if selected_id is not None:
            data["selectedId"] = selected_id
        if custom_text is not None:
            data["customText"] = custom_text
        return cls(type=ContentType.QUESTION_GROUP, data=data)


# =============================================================================
# Message
# =============================================================================

@dataclass
class Message:
    """A single message in a conversation.

    Messages have a role (user/assistant/system) and contain a list
    of ContentBlocks for rich content support.
    """
    id: str
    role: Role
    content: List[ContentBlock]
    timestamp: float = field(default_factory=time.time)
    metadata: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def create(
        cls,
        role: Union[Role, str],
        content: Union[str, List[ContentBlock]],
        metadata: Optional[Dict[str, Any]] = None
    ) -> "Message":
        """Create a new message."""
        if isinstance(role, str):
            role = Role(role)

        if isinstance(content, str):
            content = [ContentBlock.text(content)]

        return cls(
            id=f"msg_{uuid.uuid4().hex[:12]}",
            role=role,
            content=content,
            timestamp=time.time(),
            metadata=metadata or {}
        )

    def get_text(self) -> str:
        """Get concatenated text content from all text blocks."""
        parts = []
        for block in self.content:
            if block.type == ContentType.TEXT:
                parts.append(block.data.get("text", ""))
        return "".join(parts)

    def get_question_groups(self) -> List[Dict[str, Any]]:
        """Get all question group content blocks."""
        return [
            block.data for block in self.content
            if block.type == ContentType.QUESTION_GROUP
        ]

    def has_unanswered_questions(self) -> bool:
        """Check if this message has any unanswered question groups."""
        for block in self.content:
            if block.type == ContentType.QUESTION_GROUP:
                if not block.data.get("selectedId"):
                    return True
        return False

    def all_questions_answered(self) -> bool:
        """Check if all question groups have been answered."""
        question_groups = [
            block for block in self.content
            if block.type == ContentType.QUESTION_GROUP
        ]
        if not question_groups:
            return True
        return all(block.data.get("selectedId") for block in question_groups)

    def update_question_selection(
        self,
        question_id: str,
        selected_id: str,
        custom_text: Optional[str] = None
    ) -> bool:
        """Update the selection for a specific question group."""
        for block in self.content:
            if block.type == ContentType.QUESTION_GROUP:
                if block.data.get("questionId") == question_id:
                    block.data["selectedId"] = selected_id
                    if custom_text is not None:
                        block.data["customText"] = custom_text
                    return True
        return False

    def add_question_group(
        self,
        question_id: str,
        question: str,
        header: str,
        options: List[Dict[str, Any]]
    ) -> None:
        """Add a question group to this message."""
        block = ContentBlock.question_group(
            question_id=question_id,
            question=question,
            header=header,
            options=options
        )
        self.content.append(block)

    def to_js(self) -> Dict[str, Any]:
        """Convert to JavaScript-compatible format.

        This is the ONLY export method - it guarantees:
        - camelCase keys
        - Arrays (lists) not objects
        - No Python-specific types
        """
        # Get text content
        text_content = self.get_text()

        # Get images as list
        images = []
        for block in self.content:
            if block.type == ContentType.IMAGE:
                images.append(block.data)

        # Get question groups as list (CRITICAL: must be list, not dict)
        question_groups = []
        for block in self.content:
            if block.type == ContentType.QUESTION_GROUP:
                # Ensure options is a list
                qg_data = block.data.copy()
                if "options" in qg_data and not isinstance(qg_data["options"], list):
                    qg_data["options"] = list(qg_data["options"])
                question_groups.append(qg_data)

        result = {
            "id": self.id,
            "role": self.role.value,
            "content": text_content,
            "timestamp": self.timestamp,
        }

        # Only include non-empty arrays
        if images:
            result["images"] = images
        if question_groups:
            result["questionGroups"] = question_groups

        return result

    def to_dict(self) -> Dict[str, Any]:
        """Convert to full dictionary for persistence."""
        return {
            "id": self.id,
            "role": self.role.value,
            "content": [block.to_js() for block in self.content],
            "timestamp": self.timestamp,
            "metadata": self.metadata
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Message":
        """Create Message from dictionary."""
        return cls(
            id=data["id"],
            role=Role(data["role"]),
            content=[ContentBlock.from_dict(b) for b in data["content"]],
            timestamp=data.get("timestamp", time.time()),
            metadata=data.get("metadata", {})
        )


# =============================================================================
# Session (conversation data)
# =============================================================================

@dataclass
class Session:
    """A conversation session containing messages.

    Sessions hold the actual conversation data (messages). Each session
    has a 1:1 relationship with a Tab.
    """
    session_id: str
    messages: List[Message] = field(default_factory=list)
    created_at: float = field(default_factory=time.time)
    last_active_at: float = field(default_factory=time.time)
    metadata: Dict[str, Any] = field(default_factory=dict)

    # Streaming state
    is_streaming: bool = False
    current_stream_text: str = ""
    stream_chunk_count: int = 0
    pending_question_groups: List[Dict[str, Any]] = field(default_factory=list)
    pending_images: List[Dict[str, Any]] = field(default_factory=list)

    @classmethod
    def create(cls, metadata: Optional[Dict[str, Any]] = None) -> "Session":
        """Create a new session."""
        return cls(
            session_id=f"session_{uuid.uuid4().hex[:12]}",
            messages=[],
            created_at=time.time(),
            last_active_at=time.time(),
            metadata=metadata or {}
        )

    def add_message(self, message: Message) -> None:
        """Add a message to the session."""
        self.messages.append(message)
        self.last_active_at = time.time()

    def start_streaming(self) -> None:
        """Start a streaming response."""
        self.is_streaming = True
        self.current_stream_text = ""
        self.stream_chunk_count = 0
        self.pending_question_groups = []
        self.pending_images = []

    def append_stream_chunk(self, text: str) -> None:
        """Append a chunk to the current stream."""
        self.current_stream_text += text
        self.stream_chunk_count += 1

    def add_pending_question_group(
        self,
        question_id: str,
        question: str,
        header: str,
        options: List[Dict[str, Any]]
    ) -> None:
        """Add a question group to be included when streaming finalizes."""
        self.pending_question_groups.append({
            "questionId": question_id,
            "question": question,
            "header": header,
            "options": options  # Must be a list
        })

    def add_pending_image(
        self,
        image_id: str,
        file_path: str,
        media_type: str = "image/png",
        caption: str = "",
        alt_text: str = "",
        source_tool: str = ""
    ) -> None:
        """Add a lightweight image reference to be included when streaming finalizes.

        Images are saved to disk and stored in ImageStore by the caller
        (SessionState). Only the reference metadata is kept here to avoid
        accumulating tens of MB of base64 data in memory.

        Args:
            image_id: Unique image ID (from ImageStore)
            file_path: Path to saved PNG on disk
            media_type: MIME type (e.g., 'image/png')
            caption: Figure caption for display below the image
            alt_text: Accessibility text for screen readers
            source_tool: Origin tool ('matlab_execute' or 'simulink_capture')
        """
        # Enforce safety cap — drop oldest ref when at limit
        if len(self.pending_images) >= MAX_PENDING_IMAGES:
            self.pending_images.pop(0)
            # Image stays on disk; log happens at the SessionState level

        self.pending_images.append({
            "id": image_id,
            "file_path": file_path,
            "media_type": media_type,
            "caption": caption,
            "alt_text": alt_text,
            "source_tool": source_tool
        })

    def finalize_stream(self) -> Message:
        """Finalize the stream and create an assistant message."""
        # Strip [OPTIONS]...[/OPTIONS] block from content
        cleaned_content = re.sub(
            r'\[OPTIONS\].*?\[/OPTIONS\]',
            '',
            self.current_stream_text,
            flags=re.DOTALL
        ).strip()

        message = Message.create(
            role=Role.ASSISTANT,
            content=cleaned_content,
            metadata={"streamed": True, "chunk_count": self.stream_chunk_count}
        )

        # Add any pending question groups from streaming
        for qg in self.pending_question_groups:
            block = ContentBlock.question_group(
                question_id=qg.get("questionId", ""),
                question=qg.get("question", ""),
                header=qg.get("header", ""),
                options=qg.get("options", []),
                selected_id=qg.get("selectedId"),
                custom_text=qg.get("customText")
            )
            message.content.append(block)

        # Add any pending images from streaming (lightweight refs, no base64)
        for img in self.pending_images:
            block = ContentBlock.image(
                file_path=img.get("file_path", ""),
                media_type=img.get("media_type", "image/png"),
                caption=img.get("caption"),
                alt_text=img.get("alt_text"),
                source_tool=img.get("source_tool")
            )
            # Attach the image ID so JS can lazy-load via getImageById
            block.data["id"] = img.get("id", "")
            message.content.append(block)

        self.messages.append(message)
        self.is_streaming = False
        self.current_stream_text = ""
        self.stream_chunk_count = 0
        self.pending_question_groups = []
        self.pending_images = []
        self.last_active_at = time.time()
        return message

    def cancel_stream(self) -> None:
        """Cancel the current stream without saving."""
        self.is_streaming = False
        self.current_stream_text = ""
        self.stream_chunk_count = 0
        self.pending_question_groups = []
        self.pending_images = []

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for persistence."""
        return {
            "sessionId": self.session_id,
            "messages": [msg.to_dict() for msg in self.messages],
            "createdAt": self.created_at,
            "lastActiveAt": self.last_active_at,
            "metadata": self.metadata,
            "isStreaming": self.is_streaming,
            "currentStreamText": self.current_stream_text,
            "streamChunkCount": self.stream_chunk_count
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Session":
        """Create Session from dictionary."""
        return cls(
            session_id=data["sessionId"],
            messages=[Message.from_dict(m) for m in data.get("messages", [])],
            created_at=data.get("createdAt", time.time()),
            last_active_at=data.get("lastActiveAt", time.time()),
            metadata=data.get("metadata", {}),
            is_streaming=data.get("isStreaming", False),
            current_stream_text=data.get("currentStreamText", ""),
            stream_chunk_count=data.get("streamChunkCount", 0)
        )


# =============================================================================
# Tab (UI state)
# =============================================================================

@dataclass
class Tab:
    """A UI tab that binds to exactly one Session.

    Tabs represent the UI state (label, status, scroll position) while
    Sessions hold the conversation data.
    """
    tab_id: str
    session_id: str
    label: str = "Chat"
    status: TabStatus = TabStatus.READY
    scroll_position: int = 0
    unread_count: int = 0
    created_at: float = field(default_factory=time.time)

    @classmethod
    def create(cls, session_id: str, label: str = "Chat") -> "Tab":
        """Create a new tab bound to a session."""
        return cls(
            tab_id=f"tab_{int(time.time())}_{uuid.uuid4().hex[:5]}",
            session_id=session_id,
            label=label,
            status=TabStatus.READY,
            scroll_position=0,
            unread_count=0,
            created_at=time.time()
        )

    def to_js(self) -> Dict[str, Any]:
        """Convert to JavaScript-compatible dict."""
        return {
            "tabId": self.tab_id,
            "id": self.tab_id,  # Alias for compatibility
            "sessionId": self.session_id,
            "label": self.label,
            "status": self.status.value,
            "scrollPosition": self.scroll_position,
            "unreadCount": self.unread_count,
            "createdAt": self.created_at
        }

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for persistence."""
        return self.to_js()

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Tab":
        """Create Tab from dictionary."""
        return cls(
            tab_id=data.get("tabId", data.get("id", "")),
            session_id=data["sessionId"],
            label=data.get("label", "Chat"),
            status=TabStatus(data.get("status", "ready")),
            scroll_position=data.get("scrollPosition", 0),
            unread_count=data.get("unreadCount", 0),
            created_at=data.get("createdAt", time.time())
        )


# =============================================================================
# SessionState - Unified State Manager
# =============================================================================

class SessionState:
    """Single source of truth for all session data.

    This class is the unified API for session management. It replaces
    the old SessionStore class with a cleaner interface and guaranteed
    JavaScript-compatible exports.

    Key features:
    - Single to_js() method for all exports
    - Guaranteed array output (no object serialization issues)
    - Fail-fast error handling with SessionError
    """

    # Stale file threshold (1 hour)
    STALE_THRESHOLD_SEC = 3600

    # Persist every N chunks during streaming
    STREAM_PERSIST_INTERVAL = 10

    def __init__(
        self,
        persist_dir: Optional[str] = None,
        conversation_logger: Optional[Any] = None,
    ):
        """Initialize the session state manager.

        Args:
            persist_dir: Directory for session persistence files.
            conversation_logger: Optional ConversationLogger for Markdown transcripts.
        """
        self._logger = get_logger()
        self._sessions: Dict[str, Session] = {}
        self._tabs: Dict[str, Tab] = {}
        self._active_tab_id: Optional[str] = None
        self._next_tab_number: int = 1
        self._conversation_logger = conversation_logger

        # Set up persistence directory
        if persist_dir:
            self._persist_dir = Path(persist_dir)
        else:
            import tempfile
            self._persist_dir = Path(tempfile.gettempdir()) / "derivux_sessions"
        self._persist_dir.mkdir(parents=True, exist_ok=True)

        # Session assets directory (for images)
        self._assets_dir = Path.home() / ".derivux" / "session_assets"
        self._assets_dir.mkdir(parents=True, exist_ok=True)

        # Persistence file for this process
        self._persist_file = self._persist_dir / f"sessions_{os.getpid()}.json"

        # Clean up stale files from crashed processes
        self._cleanup_stale_files()

        # Register cleanup on exit
        atexit.register(self.cleanup)

        self._logger.info("SessionState", "initialized", {
            "persist_dir": str(self._persist_dir),
            "assets_dir": str(self._assets_dir),
        })

    # =========================================================================
    # Tab Operations
    # =========================================================================

    def create_tab(self, tab_id: str = "", label: str = "") -> dict:
        """Create a new tab with its bound session.

        Args:
            tab_id: Optional specific tab ID (for JS sync)
            label: Optional label for the tab

        Returns:
            JavaScript-compatible tab+session data dict
        """
        # Create session first
        session = Session.create()
        self._sessions[session.session_id] = session

        # Create tab bound to session
        if not label:
            label = f"Chat {self._next_tab_number}"
            self._next_tab_number += 1

        tab = Tab.create(session_id=session.session_id, label=label)

        # Override tab_id if provided (for JS sync)
        if tab_id:
            tab.tab_id = tab_id

        self._tabs[tab.tab_id] = tab

        # Set new tab as active
        self._active_tab_id = tab.tab_id

        self._persist()

        # Eagerly create conversation directory for this tab
        if self._conversation_logger:
            self._conversation_logger.ensure_conversation_dir(session.session_id, label)

        self._logger.info("SessionState", "tab_created", {
            "tab_id": tab.tab_id,
            "session_id": session.session_id,
            "label": label,
        })

        return self.to_js(tab.tab_id)

    def close_tab(self, tab_id: str) -> bool:
        """Close a tab and its session.

        Args:
            tab_id: Tab ID to close

        Returns:
            True if closed successfully

        Raises:
            SessionError: If tab not found
        """
        if tab_id not in self._tabs:
            raise SessionError(f"Tab not found: {tab_id}")

        tab = self._tabs[tab_id]
        session_id = tab.session_id

        # Remove tab
        del self._tabs[tab_id]

        # Remove session (1:1 binding)
        if session_id in self._sessions:
            del self._sessions[session_id]
            self._cleanup_session_assets(session_id)

        # Update active tab if needed
        if self._active_tab_id == tab_id:
            remaining = list(self._tabs.keys())
            self._active_tab_id = remaining[0] if remaining else None

        self._persist()

        self._logger.info("SessionState", "tab_closed", {
            "tab_id": tab_id,
            "session_id": session_id,
        })

        return True

    def switch_tab(self, to_tab_id: str, scroll_pos: int = 0) -> dict:
        """Switch to a different tab.

        Args:
            to_tab_id: Tab ID to switch to
            scroll_pos: Current scroll position to save

        Returns:
            JavaScript-compatible session data for the new tab

        Raises:
            SessionError: If tab not found
        """
        if to_tab_id not in self._tabs:
            raise SessionError(f"Tab not found: {to_tab_id}")

        # Save scroll position of current tab
        if self._active_tab_id and self._active_tab_id in self._tabs:
            current_tab = self._tabs[self._active_tab_id]
            current_tab.scroll_position = scroll_pos

        # Switch active tab
        old_tab_id = self._active_tab_id
        self._active_tab_id = to_tab_id

        # Update new tab state
        new_tab = self._tabs[to_tab_id]
        new_tab.unread_count = 0
        if new_tab.status == TabStatus.UNREAD:
            new_tab.status = TabStatus.READY

        self._persist()

        session = self._get_session(to_tab_id)

        # Redirect structured logger to the switched-to conversation directory
        if self._conversation_logger:
            conv_dir = self._conversation_logger.get_conversation_dir(session.session_id)
            if conv_dir:
                from ..logger import get_logger as _get_logger
                _get_logger().set_conversation_dir(conv_dir)

        self._logger.info("SessionState", "tab_switched", {
            "from_tab_id": old_tab_id,
            "to_tab_id": to_tab_id,
            "message_count": len(session.messages),
        })

        return self.to_js(to_tab_id)

    # =========================================================================
    # Message Operations
    # =========================================================================

    def add_message(
        self,
        tab_id: str,
        role: str,
        content: str,
        images: Optional[List[Dict[str, Any]]] = None,
        question_groups: Optional[List[Dict[str, Any]]] = None
    ) -> dict:
        """Add a message to a tab's session.

        Args:
            tab_id: Tab ID
            role: Message role ('user' or 'assistant')
            content: Message content
            images: Optional list of image data
            question_groups: Optional list of question groups

        Returns:
            The created message as JavaScript-compatible dict

        Raises:
            SessionError: If tab or session not found
        """
        session = self._get_session(tab_id)

        # Build content blocks
        content_blocks = [ContentBlock.text(content)]

        if images:
            for img in images:
                content_blocks.append(ContentBlock(
                    type=ContentType.IMAGE,
                    data=img
                ))

        if question_groups:
            for qg in question_groups:
                content_blocks.append(ContentBlock.question_group(
                    question_id=qg.get("questionId", ""),
                    question=qg.get("question", ""),
                    header=qg.get("header", ""),
                    options=qg.get("options", []),
                    selected_id=qg.get("selectedId"),
                    custom_text=qg.get("customText")
                ))

        message = Message(
            id=f"msg_{int(time.time())}_{os.urandom(4).hex()}",
            role=Role(role),
            content=content_blocks,
            timestamp=time.time()
        )

        session.add_message(message)
        self._persist()

        if self._conversation_logger:
            tab = self._tabs.get(tab_id)
            self._conversation_logger.log_message(
                session_id=session.session_id,
                tab_label=tab.label if tab else "Unknown",
                message=message,
            )

        self._logger.info("SessionState", "message_added", {
            "tab_id": tab_id,
            "message_id": message.id,
            "role": role,
            "content": content,
        })

        return message.to_js()

    def clear_messages(self, tab_id: str) -> None:
        """Clear all messages from a tab's session."""
        session = self._get_session(tab_id)

        if self._conversation_logger:
            self._conversation_logger.log_cleared(session.session_id)

        session.messages = []
        session.is_streaming = False
        session.current_stream_text = ""
        session.stream_chunk_count = 0

        tab = self._tabs[tab_id]
        tab.status = TabStatus.READY
        tab.unread_count = 0
        tab.scroll_position = 0

        self._persist()

        self._logger.info("SessionState", "messages_cleared", {"tab_id": tab_id})

    # =========================================================================
    # Streaming Operations
    # =========================================================================

    def start_stream(self, tab_id: str) -> None:
        """Start streaming mode for a tab's session."""
        session = self._get_session(tab_id)
        session.start_streaming()

        tab = self._tabs[tab_id]
        tab.status = TabStatus.WORKING

        self._persist()

        self._logger.debug("SessionState", "streaming_started", {
            "tab_id": tab_id,
        })

    def append_stream(self, tab_id: str, text: str) -> None:
        """Append a chunk to the streaming response."""
        session = self._get_session(tab_id)
        session.append_stream_chunk(text)

        # Persist periodically during streaming
        if session.stream_chunk_count % self.STREAM_PERSIST_INTERVAL == 0:
            self._persist()

    def finalize_stream(self, tab_id: str) -> dict:
        """Finalize streaming and create the assistant message.

        Returns:
            The created message as JavaScript-compatible dict
        """
        session = self._get_session(tab_id)
        message = session.finalize_stream()

        tab = self._tabs[tab_id]
        if tab.status == TabStatus.WORKING:
            tab.status = TabStatus.READY

        self._persist()

        if self._conversation_logger:
            self._conversation_logger.log_message(
                session_id=session.session_id,
                tab_label=tab.label if tab else "Unknown",
                message=message,
            )

        self._logger.info("SessionState", "streaming_finalized", {
            "tab_id": tab_id,
            "message_id": message.id,
            "content": message.get_text(),
            "content_length": len(message.get_text()),
            "question_groups_count": len(message.get_question_groups()),
        })

        return message.to_js()

    def cancel_stream(self, tab_id: str) -> None:
        """Cancel streaming without saving."""
        session = self._get_session(tab_id)
        session.cancel_stream()

        tab = self._tabs[tab_id]
        if tab.status == TabStatus.WORKING:
            tab.status = TabStatus.READY

        self._persist()

    def update_streaming_state(
        self,
        tab_id: str,
        is_streaming: bool,
        current_text: str = ""
    ) -> Optional[dict]:
        """Update streaming state for a tab.

        When streaming ends (is_streaming=False), this finalizes the stream.

        Returns:
            The finalized message if streaming ended, None otherwise
        """
        session = self._get_session(tab_id)
        tab = self._tabs[tab_id]
        was_streaming = session.is_streaming

        if is_streaming:
            session.is_streaming = True
            session.current_stream_text = current_text
            tab.status = TabStatus.WORKING
            return None
        elif was_streaming:
            # Streaming is ending - finalize
            session.current_stream_text = current_text
            return self.finalize_stream(tab_id)
        else:
            session.is_streaming = False
            session.current_stream_text = current_text
            if tab.status == TabStatus.WORKING:
                tab.status = TabStatus.READY
            return None

    # =========================================================================
    # Pending Images (for streaming persistence)
    # =========================================================================

    def add_pending_image(
        self,
        tab_id: str,
        data: str,
        media_type: str = "image/png",
        caption: str = "",
        alt_text: str = "",
        source_tool: str = ""
    ) -> bool:
        """Add an image to the current streaming message for persistence.

        Decodes the base64 data, stores it in ImageStore for fast in-memory
        access, saves raw bytes to disk for durability, and queues only a
        lightweight reference (~200 bytes) on the Session — instead of the
        full ~1.5MB base64 string.

        Args:
            tab_id: Tab ID for the streaming session
            data: Base64-encoded image data
            media_type: MIME type (e.g., 'image/png')
            caption: Figure caption for display below the image
            alt_text: Accessibility text for screen readers
            source_tool: Origin tool ('matlab_execute' or 'simulink_capture')

        Returns:
            True if image was queued, False if not streaming
        """
        session = self._get_session(tab_id)

        if not session.is_streaming:
            self._logger.warn("SessionState", "image_not_streaming", {
                "tab_id": tab_id,
            })
            return False

        # Decode base64 → raw bytes (frees the 33%-larger base64 string)
        try:
            img_bytes = base64.b64decode(data)
        except Exception as e:
            self._logger.warn("SessionState", "image_decode_error", {
                "tab_id": tab_id,
                "error": str(e),
            })
            return False

        # Store in ImageStore for fast in-memory retrieval
        from ..media import get_image_store
        store = get_image_store()
        ref = store.store(
            data=img_bytes,
            media_type=media_type,
            caption=caption,
            alt_text=alt_text,
            source_tool=source_tool,
        )

        # Save to disk for durability (survives ImageStore TTL/pruning)
        file_path = self._save_image_to_disk(
            session_id=session.session_id,
            image_id=ref.id,
            img_bytes=img_bytes,
            media_type=media_type,
        )

        # Queue only the lightweight ref on the Session (~200 bytes)
        was_capped = len(session.pending_images) >= MAX_PENDING_IMAGES
        session.add_pending_image(
            image_id=ref.id,
            file_path=file_path,
            media_type=media_type,
            caption=caption,
            alt_text=alt_text,
            source_tool=source_tool
        )

        self._logger.info("SessionState", "image_queued", {
            "tab_id": tab_id,
            "image_id": ref.id,
            "media_type": media_type,
            "size_bytes": len(img_bytes),
            "file_path": file_path,
            "has_caption": bool(caption),
            "source_tool": source_tool,
            "pending_count": len(session.pending_images),
            "was_capped": was_capped,
        })

        return True

    def _save_image_to_disk(
        self,
        session_id: str,
        image_id: str,
        img_bytes: bytes,
        media_type: str,
    ) -> str:
        """Save raw image bytes to disk under session_assets/{session_id}/.

        Args:
            session_id: Session ID for directory isolation
            image_id: Unique image ID for filename
            img_bytes: Raw PNG/JPEG bytes
            media_type: MIME type to determine file extension

        Returns:
            Absolute path to the saved file
        """
        ext = ".png" if "png" in media_type else ".jpg"
        session_dir = self._assets_dir / session_id
        session_dir.mkdir(parents=True, exist_ok=True)

        file_path = session_dir / f"{image_id}{ext}"
        file_path.write_bytes(img_bytes)

        return str(file_path)

    # =========================================================================
    # Question Groups
    # =========================================================================

    def add_question_group(
        self,
        tab_id: str,
        question_id: str,
        question: str,
        header: str,
        options: List[Dict[str, Any]]
    ) -> bool:
        """Add a question group to the current or last assistant message.

        If streaming, queues for attachment on finalize. Otherwise adds
        to the last assistant message.
        """
        session = self._get_session(tab_id)

        # Ensure options is a list
        if not isinstance(options, list):
            options = list(options)

        # If streaming, queue the question group
        if session.is_streaming:
            session.add_pending_question_group(
                question_id=question_id,
                question=question,
                header=header,
                options=options
            )
            self._logger.info("SessionState", "question_group_queued", {
                "tab_id": tab_id,
                "question_id": question_id,
                "option_count": len(options),
            })
            return True

        # Not streaming - add to last assistant message
        last_assistant_msg = None
        for msg in reversed(session.messages):
            if msg.role == Role.ASSISTANT:
                last_assistant_msg = msg
                break

        if not last_assistant_msg:
            self._logger.warn("SessionState", "no_assistant_message", {
                "tab_id": tab_id,
            })
            return False

        last_assistant_msg.add_question_group(
            question_id=question_id,
            question=question,
            header=header,
            options=options
        )

        self._persist()

        self._logger.info("SessionState", "question_group_added", {
            "tab_id": tab_id,
            "question_id": question_id,
            "message_id": last_assistant_msg.id,
        })

        return True

    def select_option(
        self,
        tab_id: str,
        question_id: str,
        option_id: str,
        custom_text: str = ""
    ) -> dict:
        """Handle user selection of an option.

        Returns:
            Dict with success, all_answered, auto_prompt, message_id
        """
        result = {
            "success": False,
            "allAnswered": False,
            "autoPrompt": "",
            "messageId": ""
        }

        session = self._get_session(tab_id)

        # Find the message with this question
        target_msg = None
        for msg in reversed(session.messages):
            if msg.role == Role.ASSISTANT:
                for block in msg.content:
                    if block.type == ContentType.QUESTION_GROUP:
                        if block.data.get("questionId") == question_id:
                            target_msg = msg
                            break
                if target_msg:
                    break

        if not target_msg:
            return result

        # Update the selection
        custom = custom_text if option_id == "custom" else None
        updated = target_msg.update_question_selection(
            question_id=question_id,
            selected_id=option_id,
            custom_text=custom
        )

        if not updated:
            return result

        result["success"] = True
        result["messageId"] = target_msg.id

        # Check if all questions answered
        if target_msg.all_questions_answered():
            result["allAnswered"] = True

            # Build auto-prompt from all answered questions
            prompts = []
            for block in target_msg.content:
                if block.type == ContentType.QUESTION_GROUP:
                    data = block.data
                    selected_id = data.get("selectedId")
                    custom_text_val = data.get("customText")

                    if selected_id == "custom" and custom_text_val:
                        prompts.append(f"{data.get('header', 'Answer')}: {custom_text_val}")
                    else:
                        for opt in data.get("options", []):
                            if opt.get("id") == selected_id:
                                prompts.append(f"{data.get('header', 'Answer')}: {opt.get('label', selected_id)}")
                                break

            result["autoPrompt"] = "; ".join(prompts)

        self._persist()

        self._logger.info("SessionState", "option_selected", {
            "tab_id": tab_id,
            "question_id": question_id,
            "option_id": option_id,
            "all_answered": result["allAnswered"],
        })

        return result

    # =========================================================================
    # Export - Single to_js() method
    # =========================================================================

    def to_js(self, tab_id: Optional[str] = None) -> dict:
        """Export session data as JavaScript-compatible dict.

        This is the ONLY export method. It guarantees:
        - camelCase keys
        - Arrays (lists) for all collections
        - No Python-specific types

        Args:
            tab_id: Optional tab ID. If provided, returns data for that tab.
                   If None, returns full state for all tabs.

        Returns:
            JavaScript-compatible dict
        """
        if tab_id:
            return self._to_js_single_tab(tab_id)
        else:
            return self._to_js_all_tabs()

    def _to_js_single_tab(self, tab_id: str) -> dict:
        """Export single tab as JavaScript-compatible dict."""
        if tab_id not in self._tabs:
            raise SessionError(f"Tab not found: {tab_id}")

        tab = self._tabs[tab_id]
        session = self._sessions.get(tab.session_id)

        # Build messages array (MUST be array, not object)
        messages = []
        if session:
            for msg in session.messages:
                messages.append(msg.to_js())

        return {
            "tabId": tab.tab_id,
            "sessionId": tab.session_id,
            "label": tab.label,
            "status": tab.status.value,
            "scrollPosition": tab.scroll_position,
            "isStreaming": session.is_streaming if session else False,
            "currentStreamMessage": session.current_stream_text if session else "",
            "messages": messages,  # Guaranteed to be a list
        }

    def _to_js_all_tabs(self) -> dict:
        """Export all tabs as JavaScript-compatible dict."""
        # Build tabs array (MUST be array, not object)
        tabs_list = []
        for tab_id, tab in self._tabs.items():
            session = self._sessions.get(tab.session_id)

            # Build messages array
            messages = []
            if session:
                for msg in session.messages:
                    messages.append(msg.to_js())

            tabs_list.append({
                "id": tab.tab_id,
                "tabId": tab.tab_id,
                "sessionId": tab.session_id,
                "label": tab.label,
                "status": tab.status.value,
                "scrollPosition": tab.scroll_position,
                "unreadCount": tab.unread_count,
                "isStreaming": session.is_streaming if session else False,
                "currentStreamMessage": session.current_stream_text if session else "",
                "messages": messages,  # Guaranteed to be a list
            })

        return {
            "tabs": tabs_list,  # Guaranteed to be a list
            "activeTabId": self._active_tab_id or "",
            "nextTabNumber": self._next_tab_number,
        }

    # =========================================================================
    # Internal helpers
    # =========================================================================

    def _get_session(self, tab_id: str) -> Session:
        """Get the session for a tab."""
        if tab_id not in self._tabs:
            raise SessionError(f"Tab not found: {tab_id}")

        tab = self._tabs[tab_id]
        if tab.session_id not in self._sessions:
            raise SessionError(f"Session not found: {tab.session_id}")

        return self._sessions[tab.session_id]

    def _get_tab(self, tab_id: str) -> Tab:
        """Get a tab by ID."""
        if tab_id not in self._tabs:
            raise SessionError(f"Tab not found: {tab_id}")
        return self._tabs[tab_id]

    def _cleanup_session_assets(self, session_id: str) -> None:
        """Clean up assets for a deleted session."""
        session_assets = self._assets_dir / session_id
        if session_assets.exists():
            try:
                shutil.rmtree(session_assets)
            except Exception as e:
                self._logger.warn("SessionState", "assets_cleanup_error", {
                    "session_id": session_id,
                    "error": str(e),
                })

    def _cleanup_stale_files(self) -> None:
        """Remove stale session files from crashed processes."""
        try:
            current_time = time.time()
            for session_file in self._persist_dir.glob("sessions_*.json"):
                try:
                    file_age = current_time - session_file.stat().st_mtime
                    if file_age > self.STALE_THRESHOLD_SEC:
                        session_file.unlink()
                except (OSError, IOError):
                    pass
        except Exception:
            pass

    # =========================================================================
    # Persistence
    # =========================================================================

    def _persist(self) -> None:
        """Persist current state to temp file."""
        try:
            data = {
                "pid": os.getpid(),
                "saved_at": time.time(),
                "active_tab_id": self._active_tab_id,
                "next_tab_number": self._next_tab_number,
                "sessions": {
                    sid: session.to_dict()
                    for sid, session in self._sessions.items()
                },
                "tabs": {
                    tid: tab.to_dict()
                    for tid, tab in self._tabs.items()
                },
            }

            # Write atomically
            temp_file = self._persist_file.with_suffix(".tmp")
            with open(temp_file, "w") as f:
                json.dump(data, f)
            temp_file.rename(self._persist_file)

        except Exception as e:
            self._logger.warn("SessionState", "persist_error", {
                "error": str(e),
            })

    def load_persisted(self) -> bool:
        """Load state from persisted file."""
        if not self._persist_file.exists():
            return False

        try:
            with open(self._persist_file) as f:
                data = json.load(f)

            # Restore sessions
            for sid, session_data in data.get("sessions", {}).items():
                self._sessions[sid] = Session.from_dict(session_data)

            # Restore tabs
            for tid, tab_data in data.get("tabs", {}).items():
                self._tabs[tid] = Tab.from_dict(tab_data)

            self._active_tab_id = data.get("active_tab_id")
            self._next_tab_number = data.get("next_tab_number", 1)

            self._logger.info("SessionState", "state_loaded", {
                "sessions": len(self._sessions),
                "tabs": len(self._tabs),
            })

            return True

        except Exception as e:
            self._logger.warn("SessionState", "load_error", {
                "error": str(e),
            })
            return False

    def cleanup(self) -> None:
        """Clean up on shutdown."""
        try:
            if self._persist_file.exists():
                self._persist_file.unlink()
        except Exception:
            pass

    # =========================================================================
    # Properties
    # =========================================================================

    @property
    def active_tab_id(self) -> Optional[str]:
        """Get the active tab ID."""
        return self._active_tab_id

    @active_tab_id.setter
    def active_tab_id(self, value: Optional[str]) -> None:
        """Set the active tab ID."""
        self._active_tab_id = value

    @property
    def next_tab_number(self) -> int:
        """Get the next tab number."""
        return self._next_tab_number

    @next_tab_number.setter
    def next_tab_number(self, value: int) -> None:
        """Set the next tab number."""
        self._next_tab_number = value

    def get_all_tabs(self) -> List[Tab]:
        """Get all tabs."""
        return list(self._tabs.values())

    def update_tab_status(self, tab_id: str, status: TabStatus) -> None:
        """Update a tab's status."""
        tab = self._get_tab(tab_id)
        tab.status = status
        self._persist()

    def update_tab_label(self, tab_id: str, label: str) -> None:
        """Update a tab's label."""
        tab = self._get_tab(tab_id)
        tab.label = label
        self._persist()

    # =========================================================================
    # Public accessors (for backward compatibility)
    # =========================================================================

    def get_session(self, tab_id: str) -> Session:
        """Get the session for a tab (public wrapper).

        Args:
            tab_id: Tab ID

        Returns:
            The Session object for this tab

        Raises:
            SessionError: If tab or session not found
        """
        return self._get_session(tab_id)

    def get_tab(self, tab_id: str) -> Tab:
        """Get a tab by ID (public wrapper).

        Args:
            tab_id: Tab ID

        Returns:
            The Tab object

        Raises:
            SessionError: If tab not found
        """
        return self._get_tab(tab_id)

    def recover_session(self, session_id: str) -> Optional[Dict[str, Any]]:
        """Recover a session by its ID.

        This is used to recover a session from persistence after app restart.

        Args:
            session_id: The session ID to recover

        Returns:
            Session data dict if found, None otherwise
        """
        # Look for a tab with this session_id
        for tab_id, tab in self._tabs.items():
            if tab.session_id == session_id:
                self._logger.info("SessionState", "session_recovered", {
                    "session_id": session_id,
                    "tab_id": tab_id,
                })
                return self.to_js(tab_id)

        self._logger.warn("SessionState", "session_not_found", {
            "session_id": session_id,
        })
        return None

    def get_conversation_dir(self, tab_id: str) -> Optional[str]:
        """Return conversation log directory for a tab."""
        try:
            session = self._get_session(tab_id)
        except SessionError:
            return None
        if self._conversation_logger:
            return self._conversation_logger.get_conversation_dir(session.session_id)
        return None


# =============================================================================
# Legacy helper functions
# =============================================================================

def content_from_legacy(content: Union[str, Dict[str, Any], List[Any]]) -> List[ContentBlock]:
    """Convert legacy content format to ContentBlock list."""
    if isinstance(content, str):
        return [ContentBlock.text(content)]

    if isinstance(content, dict):
        if "type" in content and "data" in content:
            return [ContentBlock.from_dict(content)]
        return [ContentBlock.text(str(content))]

    if isinstance(content, list):
        blocks = []
        for item in content:
            if isinstance(item, str):
                blocks.append(ContentBlock.text(item))
            elif isinstance(item, dict):
                if "type" in item and "data" in item:
                    blocks.append(ContentBlock.from_dict(item))
                elif "text" in item:
                    blocks.append(ContentBlock.text(item["text"]))
                else:
                    blocks.append(ContentBlock.text(str(item)))
        return blocks

    return [ContentBlock.text(str(content))]


def message_from_legacy(legacy_msg: Dict[str, Any]) -> Message:
    """Convert a legacy message dict to Message object."""
    role = Role(legacy_msg.get("role", "user"))
    content_blocks = content_from_legacy(legacy_msg.get("content", ""))

    # Add images as separate content blocks
    if "images" in legacy_msg:
        for img in legacy_msg["images"]:
            if isinstance(img, dict):
                content_blocks.append(ContentBlock(
                    type=ContentType.IMAGE,
                    data=img
                ))

    return Message(
        id=legacy_msg.get("id", f"msg_{uuid.uuid4().hex[:12]}"),
        role=role,
        content=content_blocks,
        timestamp=legacy_msg.get("timestamp", time.time()),
        metadata=legacy_msg.get("metadata", {})
    )

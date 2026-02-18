"""
Conversation Logger - Write human-readable Markdown transcripts.

Each tab/session gets its own per-conversation directory under
logs/<date>/<short_id>/ containing:
  - conversation.md   (Markdown transcript)
  - derivux.log       (structured log, via StructuredLogger redirect)
  - images/           (images from this conversation)

Messages are appended incrementally as they pass through SessionState,
which is the single source of truth for all messages.

Thread safety: A threading.Lock guards all file writes because user
messages arrive on the main thread while assistant messages finalize
on the async event loop thread.
"""

import base64
import re
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional

from ..logger import get_logger


class ConversationLogger:
    """Append Markdown-formatted messages to per-session log files.

    Usage:
        logger = ConversationLogger(log_dir="logs")
        logger.log_message(session_id, tab_label, message)
        logger.log_cleared(session_id)
    """

    def __init__(self, log_dir: str, enabled: bool = True):
        self._enabled = enabled
        self._base_dir = Path(log_dir)
        self._lock = threading.Lock()
        self._logger = get_logger()

        # session_id -> Path to the .md file
        self._file_paths: Dict[str, Path] = {}
        # session_id -> running image counter
        self._image_counters: Dict[str, int] = {}
        # session_id -> Path to conversation directory
        self._conv_dirs: Dict[str, Path] = {}

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def log_message(
        self,
        session_id: str,
        tab_label: str,
        message: Any,
    ) -> None:
        """Append a rendered message to the session's Markdown file.

        Creates the file (with header) on the first call for a given session.
        """
        if not self._enabled:
            return

        try:
            rendered = self._render_message(session_id, message)
            if not rendered:
                return

            with self._lock:
                path = self._get_or_create_file(session_id, tab_label)
                with open(path, "a", encoding="utf-8") as f:
                    f.write(rendered)

        except Exception as e:
            self._logger.warn("ConversationLogger", "log_message_error", {
                "session_id": session_id,
                "error": str(e),
            })

    def log_cleared(self, session_id: str) -> None:
        """Append a 'session cleared' separator."""
        if not self._enabled:
            return

        if session_id not in self._file_paths:
            return

        try:
            with self._lock:
                path = self._file_paths[session_id]
                with open(path, "a", encoding="utf-8") as f:
                    ts = datetime.now().strftime("%H:%M:%S")
                    f.write(f"\n---\n\n> *Session cleared at {ts}*\n\n---\n\n")
        except Exception as e:
            self._logger.warn("ConversationLogger", "log_cleared_error", {
                "session_id": session_id,
                "error": str(e),
            })

    def ensure_conversation_dir(self, session_id: str, tab_label: str) -> str:
        """Eagerly create conversation directory. Returns absolute path."""
        with self._lock:
            if session_id not in self._conv_dirs:
                self._get_or_create_file(session_id, tab_label)
            return str(self._conv_dirs[session_id])

    def get_conversation_dir(self, session_id: str) -> Optional[str]:
        """Return conversation directory path, or None."""
        d = self._conv_dirs.get(session_id)
        return str(d) if d else None

    # ------------------------------------------------------------------
    # File management
    # ------------------------------------------------------------------

    def _get_or_create_file(self, session_id: str, tab_label: str) -> Path:
        """Return the .md path for a session, creating it on first access.

        Creates a per-conversation directory: logs/<date>/<short_id>/
        containing conversation.md (and later, images/ and derivux.log).
        """
        if session_id in self._file_paths:
            return self._file_paths[session_id]

        now = datetime.now()
        short_id = session_id.replace("session_", "")[:8]
        conv_dir = self._base_dir / now.strftime("%Y-%m-%d") / short_id
        conv_dir.mkdir(parents=True, exist_ok=True)

        self._conv_dirs[session_id] = conv_dir

        path = conv_dir / "conversation.md"
        self._file_paths[session_id] = path
        self._image_counters[session_id] = 0

        # Redirect the structured logger to this conversation directory
        self._logger.set_conversation_dir(str(conv_dir))

        # Write the header
        with open(path, "w", encoding="utf-8") as f:
            f.write(f"# Derivux Conversation\n")
            f.write(f"- **Date:** {now.strftime('%Y-%m-%d %H:%M:%S')}\n")
            f.write(f"- **Session:** {session_id}\n")
            f.write(f"- **Tab:** {tab_label}\n")
            f.write(f"\n---\n\n")

        self._logger.info("ConversationLogger", "file_created", {
            "session_id": session_id,
            "path": str(path),
            "conv_dir": str(conv_dir),
        })

        return path

    # ------------------------------------------------------------------
    # Message rendering
    # ------------------------------------------------------------------

    def _render_message(self, session_id: str, message: Any) -> str:
        """Render a Message object to Markdown."""
        from .session import Message, Role, ContentType

        if not isinstance(message, Message):
            return ""

        ts = datetime.fromtimestamp(message.timestamp).strftime("%H:%M:%S")
        role_label = "User" if message.role == Role.USER else "Assistant"
        parts = [f"## {role_label} ({ts})\n\n"]

        for block in message.content:
            rendered = self._render_block(session_id, block, message)
            if rendered:
                parts.append(rendered)

        parts.append("\n---\n\n")
        return "".join(parts)

    def _render_block(self, session_id: str, block: Any, message: Any) -> str:
        """Render a single ContentBlock to Markdown."""
        from .session import ContentType

        ct = block.type
        data = block.data

        if ct == ContentType.TEXT:
            text = data.get("text", "")
            if text:
                return text + "\n\n"
            return ""

        if ct == ContentType.IMAGE:
            return self._render_image(session_id, data)

        if ct == ContentType.CODE_BLOCK:
            return self._render_code_block(data)

        if ct == ContentType.TOOL_USE:
            return self._render_tool_use(data)

        if ct == ContentType.TOOL_RESULT:
            return self._render_tool_result(data)

        if ct == ContentType.QUESTION_GROUP:
            return self._render_question_group(data)

        # Other types: skip silently
        return ""

    def _render_image(self, session_id: str, data: Dict[str, Any]) -> str:
        """Render an image block — save base64 data to disk if present."""
        caption = data.get("caption", "") or "Image"

        b64_data = data.get("data")
        if b64_data:
            rel_path = self._save_image(session_id, b64_data)
            if rel_path:
                return f"![{caption}]({rel_path})\n\n"

        file_path = data.get("file_path", "")
        if file_path:
            return f"![{caption}]({file_path})\n\n"

        return f"*[Image: {caption}]*\n\n"

    def _render_code_block(self, data: Dict[str, Any]) -> str:
        """Render a code block with optional output/error."""
        lang = data.get("language", "")
        code = data.get("code", "")
        output = data.get("output", "")
        error = data.get("error", "")

        parts = [f"```{lang}\n{code}\n```\n\n"]

        if output:
            parts.append(f"**Output:**\n```\n{output}\n```\n\n")
        if error:
            parts.append(f"**Error:**\n```\n{error}\n```\n\n")

        return "".join(parts)

    def _render_tool_use(self, data: Dict[str, Any]) -> str:
        """Render a tool_use block."""
        tool_name = data.get("tool_name", "unknown")
        input_data = data.get("input", {})

        parts = [f"### Tool: {tool_name}\n\n"]

        # Special-case MATLAB code for nicer rendering
        if tool_name == "matlab_execute" and "code" in input_data:
            parts.append(f"```matlab\n{input_data['code']}\n```\n\n")
        elif input_data:
            # Show input as JSON for other tools
            import json
            try:
                formatted = json.dumps(input_data, indent=2)
            except (TypeError, ValueError):
                formatted = str(input_data)
            parts.append(f"```json\n{formatted}\n```\n\n")

        return "".join(parts)

    def _render_tool_result(self, data: Dict[str, Any]) -> str:
        """Render a tool_result block."""
        output = data.get("output", "")
        is_error = data.get("is_error", False)

        if not output:
            return ""

        label = "**Error:**" if is_error else "**Output:**"
        return f"{label}\n```\n{output}\n```\n\n"

    def _render_question_group(self, data: Dict[str, Any]) -> str:
        """Render a question group as a checkbox list."""
        question = data.get("question", "")
        options = data.get("options", [])
        selected_id = data.get("selectedId")
        custom_text = data.get("customText")

        parts = [f"**{question}**\n\n"]

        for opt in options:
            opt_id = opt.get("id", "")
            label = opt.get("label", opt_id)
            checked = "x" if opt_id == selected_id else " "
            parts.append(f"- [{checked}] {label}\n")

        if selected_id == "custom" and custom_text:
            parts.append(f"- [x] Custom: {custom_text}\n")

        parts.append("\n")
        return "".join(parts)

    # ------------------------------------------------------------------
    # Image saving
    # ------------------------------------------------------------------

    def _save_image(self, session_id: str, b64_data: str) -> Optional[str]:
        """Decode base64 image data and save to the conversation's images/ subdirectory.

        Returns:
            Relative path from the .md file to the image, or None on failure.
        """
        try:
            if session_id not in self._conv_dirs:
                return None

            images_dir = self._conv_dirs[session_id] / "images"
            images_dir.mkdir(exist_ok=True)

            self._image_counters[session_id] = self._image_counters.get(session_id, 0) + 1
            counter = self._image_counters[session_id]

            filename = f"img_{counter:03d}.png"

            image_path = images_dir / filename
            image_bytes = base64.b64decode(b64_data)
            image_path.write_bytes(image_bytes)

            # Return path relative to the .md file's directory
            return f"images/{filename}"

        except Exception as e:
            self._logger.warn("ConversationLogger", "save_image_error", {
                "session_id": session_id,
                "error": str(e),
            })
            return None

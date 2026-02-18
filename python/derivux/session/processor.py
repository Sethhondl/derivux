"""
Session Processor - Thin wrapper on Claude Agent SDK.

This replaces the complex tool building logic in MatlabAgent with a
simpler design where:
1. Tools are registered globally
2. Permissions control access (not per-agent tool lists)
3. The processor just orchestrates SDK calls and tool execution

Enhanced Features (inspired by OpenCode):
- Doom loop detection: Detects when Claude is stuck repeating the same tool call
- Intelligent compaction: Summarizes long conversations to preserve context
"""

import asyncio
import hashlib
import json
import os
import re
import shutil
import time
from typing import Any, AsyncIterator, Callable, Dict, List, Optional, Tuple, Union

from ..agent import Agent, AgentConfig
from ..config.models import DEFAULT_MODEL_ID, EXTENDED_CONTEXT_BETA, get_model
from ..permission import Permission
from ..tool import Tool
from ..tool.builtin import register_builtin_tools, ToolNames
from ..logger import get_logger


# ==============================================================================
# Context Preservation Constants (inspired by OpenCode's two-tier approach)
# ==============================================================================

# Token budget to protect recent tool outputs from pruning
# Tool outputs within this budget are kept intact; older ones get pruned
PRUNE_PROTECT_TOKENS = 40_000

# Placeholder text for pruned tool outputs
# This preserves conversation structure (Claude knows a tool was called)
# while dramatically reducing token count
PRUNE_PLACEHOLDER = "[Old tool result content cleared]"

# Approximate characters per token for estimation
CHARS_PER_TOKEN = 4

# Maximum tokens allowed for context injection into system prompt
# This leaves room for the agent's system prompt and user's message
# Claude's context window is 200k, but we want to be conservative
CONTEXT_INJECTION_LIMIT = 60_000

# Truncation notice appended when context is trimmed
TRUNCATION_NOTICE = (
    "\n\n[Note: Earlier messages were truncated to fit context window. "
    "The most recent messages are preserved.]"
)

# ==============================================================================
# Compaction Constants (inspired by OpenCode's context management)
# ==============================================================================

# Token threshold at which to trigger compaction
# Claude's context window is ~200k, but we trigger early to leave room
COMPACTION_TOKEN_THRESHOLD = 150_000

# Target token count after compaction
# We preserve recent messages up to this limit
COMPACTION_TARGET_TOKENS = 80_000

# Minimum message count before considering compaction
# Don't compact very short conversations
COMPACTION_MIN_MESSAGES = 10


# ==============================================================================
# Doom Loop Detection Constants (inspired by OpenCode)
# ==============================================================================

# Number of tool calls between progress checkpoint messages
CHECKPOINT_INTERVAL = 15

# Number of identical tool calls that triggers doom loop detection
DOOM_LOOP_THRESHOLD = 3

# Maximum number of recent tool calls to track
DOOM_LOOP_HISTORY_SIZE = 10


class DoomLoopAction:
    """Actions the user can take when a doom loop is detected."""
    RETRY = "retry"       # Try the tool call again
    SKIP = "skip"         # Skip this tool call and continue
    STOP = "stop"         # Stop the conversation
    MODIFY = "modify"     # Let user modify the arguments


class DoomLoopState:
    """Tracks tool call history for doom loop detection.

    This class maintains a rolling history of recent tool calls, hashing
    each call (name + serialized args) to detect repetition.

    Example:
        state = DoomLoopState()
        is_loop = state.record_tool_call("matlab_execute", {"code": "x=1"})
        if is_loop:
            # Handle doom loop
    """

    def __init__(self, threshold: int = DOOM_LOOP_THRESHOLD):
        """Initialize doom loop state.

        Args:
            threshold: Number of identical calls before triggering detection
        """
        self._history: List[str] = []  # List of tool call hashes
        self._threshold = threshold
        self._last_tool_name: str = ""
        self._last_tool_args: Dict = {}

    def record_tool_call(self, tool_name: str, tool_args: Dict) -> bool:
        """Record a tool call and check for doom loop.

        Args:
            tool_name: Name of the tool being called
            tool_args: Arguments passed to the tool

        Returns:
            True if a doom loop is detected (last N calls are identical)
        """
        # Create hash of tool call
        call_hash = self._hash_tool_call(tool_name, tool_args)

        # Store for potential user inspection
        self._last_tool_name = tool_name
        self._last_tool_args = tool_args

        # Add to history
        self._history.append(call_hash)

        # Trim history to max size
        if len(self._history) > DOOM_LOOP_HISTORY_SIZE:
            self._history = self._history[-DOOM_LOOP_HISTORY_SIZE:]

        # Check for doom loop
        if len(self._history) >= self._threshold:
            recent = self._history[-self._threshold:]
            if len(set(recent)) == 1:  # All identical
                return True

        return False

    def _hash_tool_call(self, tool_name: str, tool_args: Dict) -> str:
        """Create a hash of a tool call for comparison.

        Args:
            tool_name: Name of the tool
            tool_args: Arguments passed to the tool

        Returns:
            SHA256 hash of the tool call
        """
        # Serialize args in a deterministic way
        try:
            args_str = json.dumps(tool_args, sort_keys=True, default=str)
        except (TypeError, ValueError):
            args_str = str(tool_args)

        content = f"{tool_name}:{args_str}"
        return hashlib.sha256(content.encode()).hexdigest()[:16]

    def get_last_tool_info(self) -> Tuple[str, Dict]:
        """Get information about the last tool call.

        Returns:
            Tuple of (tool_name, tool_args)
        """
        return self._last_tool_name, self._last_tool_args

    def clear(self) -> None:
        """Clear the tool call history."""
        self._history.clear()
        self._last_tool_name = ""
        self._last_tool_args = {}

    def get_repetition_count(self) -> int:
        """Get the current count of identical consecutive calls.

        Returns:
            Number of identical calls at the end of history
        """
        if not self._history:
            return 0

        last_hash = self._history[-1]
        count = 0
        for h in reversed(self._history):
            if h == last_hash:
                count += 1
            else:
                break
        return count


def _estimate_tokens(text: str) -> int:
    """Estimate token count from text length.

    Uses a simple character-based heuristic. For production use,
    consider using tiktoken or the Anthropic tokenizer.

    Args:
        text: Text to estimate tokens for

    Returns:
        Estimated token count
    """
    if not text:
        return 0
    return len(text) // CHARS_PER_TOKEN


def _estimate_message_tokens(message: Dict[str, Any]) -> int:
    """Estimate tokens for a single message.

    Args:
        message: Message dict with 'role' and 'content'

    Returns:
        Estimated token count
    """
    content = message.get('content', '')
    if isinstance(content, str):
        return _estimate_tokens(content)
    elif isinstance(content, list):
        # Content blocks (text, tool_use, tool_result, etc.)
        total = 0
        for block in content:
            if isinstance(block, dict):
                if 'text' in block:
                    total += _estimate_tokens(block['text'])
                elif 'content' in block:
                    total += _estimate_tokens(str(block['content']))
            elif isinstance(block, str):
                total += _estimate_tokens(block)
        return total
    return 0


def _prune_tool_output(content: str) -> str:
    """Replace tool output content with placeholder.

    Handles tool output markers like [Using tool: ...] and their results.

    Args:
        content: Original message content

    Returns:
        Content with tool outputs replaced by placeholder
    """
    # If content contains tool result patterns, replace them
    # This handles the format used in _run_sdk_async where tool use
    # is marked as [Using tool: name]
    import re

    # Pattern for tool outputs that follow [Using tool: ...] markers
    # Keep the tool name marker but clear any following output until next marker
    pattern = r'(\[Using tool: [^\]]+\])([^\[]*)'

    def replacer(match):
        tool_marker = match.group(1)
        output = match.group(2)
        if output.strip():
            return f"{tool_marker}\n{PRUNE_PLACEHOLDER}\n"
        return tool_marker

    return re.sub(pattern, replacer, content)


def format_messages_for_model(
    messages: List[Dict[str, Any]],
    prune_old_tools: bool = True
) -> List[Dict[str, Any]]:
    """Convert TabState messages to model format with optional tool output pruning.

    This implements OpenCode's "Tier 1" context preservation strategy:
    - Preserve message structure and conversation flow
    - Replace old tool outputs with placeholder text
    - Protect recent tool outputs (within PRUNE_PROTECT_TOKENS budget)

    The key insight is that Claude benefits from knowing a tool was called,
    even if the actual output is no longer available. This preserves semantic
    meaning while dramatically reducing context size.

    Args:
        messages: Raw messages from TabState (list of dicts with 'role', 'content')
        prune_old_tools: If True, replace old tool outputs with placeholder

    Returns:
        Messages formatted for Claude API / system prompt injection
    """
    if not messages:
        return []

    result = []
    protected_tokens = 0
    prune_threshold_reached = False

    # Process messages in reverse to protect recent ones
    # We'll reverse back at the end
    messages_with_prune_flag = []

    for msg in reversed(messages):
        tokens = _estimate_message_tokens(msg)
        should_prune = False

        if prune_old_tools and msg.get('role') == 'assistant':
            content = msg.get('content', '')
            # Check if this message likely contains tool outputs
            has_tool_output = '[Using tool:' in content if isinstance(content, str) else False

            if has_tool_output:
                if prune_threshold_reached:
                    should_prune = True
                else:
                    protected_tokens += tokens
                    if protected_tokens > PRUNE_PROTECT_TOKENS:
                        prune_threshold_reached = True

        messages_with_prune_flag.append((msg, should_prune))

    # Reverse back to original order and build result
    for msg, should_prune in reversed(messages_with_prune_flag):
        role = msg.get('role', 'user')
        content = msg.get('content', '')

        if should_prune and isinstance(content, str):
            content = _prune_tool_output(content)

        result.append({
            "role": role,
            "content": content
        })

    return result


def format_messages_as_context(messages: List[Dict[str, Any]]) -> str:
    """Format messages as readable context text for system prompt injection.

    This is used when injecting conversation history into a new agent's
    system prompt. The format is designed to be clear and scannable.

    Args:
        messages: Formatted messages from format_messages_for_model()

    Returns:
        Human-readable context string
    """
    if not messages:
        return ""

    lines = []
    for msg in messages:
        role = msg.get('role', 'unknown')
        content = msg.get('content', '')

        if role == 'user':
            lines.append(f"**User:** {content}")
        elif role == 'assistant':
            # Truncate very long assistant messages for readability
            if len(content) > 2000:
                content = content[:2000] + "... [truncated]"
            lines.append(f"**Assistant:** {content}")

    return "\n\n".join(lines)


def truncate_context_if_needed(
    messages: List[Dict[str, Any]],
    max_tokens: int = CONTEXT_INJECTION_LIMIT,
    logger=None
) -> Tuple[List[Dict[str, Any]], bool]:
    """Truncate messages if they exceed the token limit.

    This implements "Tier 2" of OpenCode's context management:
    when messages are too large even after pruning, we drop older
    messages while preserving the most recent ones.

    A full implementation would use Claude to summarize dropped messages,
    but for now we simply truncate with a notice.

    Args:
        messages: Messages to potentially truncate
        max_tokens: Maximum token budget
        logger: Optional logger for diagnostics

    Returns:
        Tuple of (truncated_messages, was_truncated)
    """
    if not messages:
        return [], False

    # Estimate total tokens
    total_tokens = sum(_estimate_message_tokens(m) for m in messages)

    if total_tokens <= max_tokens:
        return messages, False

    # Need to truncate - keep most recent messages
    # Start from the end and work backwards
    kept_messages = []
    kept_tokens = 0

    for msg in reversed(messages):
        msg_tokens = _estimate_message_tokens(msg)
        if kept_tokens + msg_tokens > max_tokens * 0.9:  # Leave 10% buffer
            break
        kept_messages.insert(0, msg)
        kept_tokens += msg_tokens

    if logger:
        logger.info("SessionProcessor", "context_truncated", {
            "original_messages": len(messages),
            "kept_messages": len(kept_messages),
            "original_tokens": total_tokens,
            "kept_tokens": kept_tokens,
        })

    return kept_messages, True


# Try to import the Claude SDK
try:
    from claude_agent_sdk import (
        ClaudeSDKClient,
        ClaudeAgentOptions,
        create_sdk_mcp_server,
    )
    SDK_AVAILABLE = True
except ImportError:
    SDK_AVAILABLE = False
    ClaudeSDKClient = None
    ClaudeAgentOptions = None
    create_sdk_mcp_server = None


class _McpToolAdapter:
    """Adapter bridging Tool classes to SDK-compatible MCP tools.

    The Claude SDK's MCP server requires tools with BOTH:
    1. Schema attributes (name, description, input_schema)
    2. An async execute(args) method

    The old _ToolDefWrapper only provided schema attributes. When Claude
    called a tool, the SDK had no executor → timeout → "MCP not active".

    This adapter provides both, using the existing Tool infrastructure
    (context, validation, engine pool) while exposing the SDK interface.

    Example:
        adapter = _McpToolAdapter(MatlabExecuteTool, processor)
        print(adapter.name)  # "matlab_execute"
        result = await adapter.execute({"code": "disp('hello')"})
    """

    def __init__(self, tool_class: type, processor: 'SessionProcessor'):
        """Initialize the adapter.

        Args:
            tool_class: The Tool subclass to adapt
            processor: Reference to SessionProcessor for session context
        """
        self._tool_class = tool_class
        self._processor = processor
        self._logger = get_logger()

        # Extract schema from tool - create instance once for schema
        tool_instance = tool_class()
        schema = tool_instance.to_schema()

        # Expose schema as attributes (SDK requirement)
        self.name = schema['name']
        self.description = schema['description']
        self.input_schema = schema['input_schema']

        # SDK calls tool_def.handler(args) - point to our execute method
        self.handler = self.execute

    async def execute(self, args: Dict[str, Any]) -> Dict[str, Any]:
        """Execute the tool - called by SDK when Claude invokes it.

        Args:
            args: Arguments from Claude

        Returns:
            SDK-compatible result with 'content' and 'is_error' keys
        """
        from ..engine.subprocess_client import get_subprocess_client, initialize_subprocess_engine
        from ..tool.context import ToolContextBuilder
        import uuid

        tool_id = self._tool_class.id if hasattr(self._tool_class, 'id') else self.name
        invocation_id = str(uuid.uuid4())[:8]

        self._logger.debug("_McpToolAdapter", "execute_start", {
            "tool": tool_id,
            "invocation_id": invocation_id,
            "args_keys": list(args.keys()),
        })

        try:
            # Check if tool requires MATLAB engine
            requires_engine = getattr(self._tool_class, 'requires_engine', False)
            subprocess_client = None

            if requires_engine:
                # Use subprocess client for MATLAB execution (avoids deadlock)
                client = get_subprocess_client()

                self._logger.debug("_McpToolAdapter", "checking_subprocess", {
                    "tool": tool_id,
                    "is_running": client.is_running,
                    "is_connected": client.is_connected,
                })

                if not client.is_connected:
                    self._logger.info("_McpToolAdapter", "initializing_subprocess", {
                        "tool": tool_id,
                    })
                    connected = await initialize_subprocess_engine()
                    if not connected:
                        self._logger.warn("_McpToolAdapter", "engine_not_connected", {
                            "tool": tool_id,
                        })
                        return {
                            "content": [{"type": "text", "text": "Error: MATLAB engine not connected. Please ensure MATLAB is running with a shared engine."}],
                            "is_error": True
                        }

                self._logger.debug("_McpToolAdapter", "subprocess_ready", {
                    "tool": tool_id,
                    "session": client.session_name,
                })
                subprocess_client = client

            # Build execution context
            builder = (ToolContextBuilder()
                .with_session(self._processor.session_id or "")
                .with_tool(tool_id)
                .with_invocation(invocation_id))

            if subprocess_client:
                builder = builder.with_subprocess_client(subprocess_client)

            ctx = builder.build()

            # Execute the tool
            tool = self._tool_class()
            result = await tool(args, ctx)

            # Push images to the queue for streaming (SDK doesn't yield tool results)
            # This ensures images appear in the UI during streaming
            from ..image_queue import push_image
            image_count = 0
            for block in result.content:
                if isinstance(block, dict) and block.get('type') == 'image':
                    # Build image payload with source structure expected by ChatUIController
                    # Also include image ID and metadata for future retrieval via ImageStore
                    image_payload = {
                        "type": "image",
                        "source": block.get('source', {})
                    }
                    # Include image ID for retrieval (from updated MatlabExecuteTool)
                    if 'id' in block:
                        image_payload['id'] = block['id']
                    if 'caption' in block:
                        image_payload['caption'] = block['caption']
                    if 'alt_text' in block:
                        image_payload['alt_text'] = block['alt_text']

                    push_image(image_payload)
                    image_count += 1

            self._logger.debug("_McpToolAdapter", "execute_complete", {
                "tool": tool_id,
                "invocation_id": invocation_id,
                "is_error": result.is_error,
                "content_blocks": len(result.content),
                "images_queued": image_count,
            })

            # Return in SDK format
            return {
                "content": result.content,
                "is_error": result.is_error
            }

        except Exception as e:
            self._logger.error("_McpToolAdapter", "execute_error", {
                "tool": tool_id,
                "invocation_id": invocation_id,
                "error": str(e),
            })
            return {
                "content": [{"type": "text", "text": f"Error executing {tool_id}: {e}"}],
                "is_error": True
            }


def find_claude_cli() -> Optional[str]:
    """Find the Claude CLI executable.

    Returns a wrapper script that properly sets up the PATH for Node.js.
    """
    # First, check wrapper script
    wrapper_path = os.path.join(os.path.dirname(__file__), '..', 'derivux_wrapper.sh')
    if os.path.isfile(wrapper_path) and os.access(wrapper_path, os.X_OK):
        return wrapper_path

    # Check PATH
    claude_path = shutil.which('claude')
    if claude_path:
        return claude_path

    # Check common installation locations
    paths_to_check = [
        os.path.expanduser('~/.claude/local/bin/claude'),
        os.path.expanduser('~/.nvm/versions/node/v22.9.0/bin/claude'),
        '/usr/local/bin/claude',
    ]

    # Check NVM versions dynamically
    nvm_dir = os.path.expanduser('~/.nvm/versions/node')
    if os.path.isdir(nvm_dir):
        for version in sorted(os.listdir(nvm_dir), reverse=True):
            paths_to_check.append(os.path.join(nvm_dir, version, 'bin', 'claude'))

    for path in paths_to_check:
        if path and os.path.isfile(path) and os.access(path, os.X_OK):
            cli_dir = os.path.dirname(path)
            current_path = os.environ.get('PATH', '')
            if cli_dir not in current_path:
                os.environ['PATH'] = cli_dir + os.pathsep + current_path
            return path

    return None


class SessionProcessor:
    """Thin wrapper on Claude Agent SDK for session management.

    Unlike the old MatlabAgent which rebuilt tools per execution mode,
    this processor:
    1. Uses global tool registry
    2. Lets permission system control access
    3. Maintains conversation state through SDK client

    Example:
        processor = SessionProcessor()
        await processor.start(agent_def)

        async for content in processor.query("Create a plot"):
            print(content)

        await processor.stop()
    """

    def __init__(self, model: Optional[str] = None, extended_context: bool = False):
        """Initialize the session processor.

        Args:
            model: Claude model ID (uses default if None)
            extended_context: Enable 1M token context beta for supported models
        """
        self._logger = get_logger()
        self._model = model or DEFAULT_MODEL_ID
        self._extended_context = extended_context
        self._client: Optional[ClaudeSDKClient] = None
        # Store agent NAME (string reference), not object
        # This prevents serialization issues across MATLAB/Python boundary
        self._current_agent_name: Optional[str] = None
        self._mcp_server = None
        self._session_id: Optional[str] = None
        self._turn_count = 0
        self._client_entry_task_id: Optional[int] = None  # Track task that entered SDK context

        # Doom loop detection state
        self._doom_loop_state = DoomLoopState()
        self._doom_loop_callback: Optional[Callable[[str, Dict], str]] = None

        # Progress checkpoint counter
        self._session_tool_count = 0

        # Ensure tools are registered
        register_builtin_tools()

    async def start(
        self,
        agent_name: str,
        conversation_messages: Optional[List[Dict[str, Any]]] = None
    ) -> None:
        """Start a session with a specific agent.

        This method supports context preservation across agent switches by
        accepting an optional conversation history. When provided, the history
        is formatted and injected into the system prompt, allowing the new
        agent to continue the conversation with full context.

        The context injection uses OpenCode's two-tier strategy:
        1. Recent tool outputs are preserved intact
        2. Older tool outputs are replaced with placeholders
        3. Conversation structure is always maintained

        Args:
            agent_name: Name of the agent to use (string reference).
                The actual AgentConfig is looked up from the registry.
            conversation_messages: Optional message history from TabState.
                When provided, this history is formatted and included in
                the system prompt to preserve context across agent switches.

        Raises:
            RuntimeError: If SDK not available, CLI not found, or agent not found
        """
        if not SDK_AVAILABLE:
            raise RuntimeError("Claude Agent SDK not available")

        cli_path = find_claude_cli()
        if not cli_path:
            raise RuntimeError(
                "Claude CLI not found. Install with: npm install -g @anthropic-ai/claude-code"
            )

        # Look up agent from registry
        agent = Agent.get(agent_name)
        if not agent:
            raise RuntimeError(f"Agent not found: {agent_name}")

        # Store agent NAME (string), not the object
        self._current_agent_name = agent_name
        Permission.set_current_agent(agent_name)

        # Build MCP server with MATLAB/Simulink tools
        self._mcp_server = self._create_mcp_server()

        # Get allowed tools based on permissions
        allowed_tools = self._get_allowed_tools()

        # Build system prompt with optional conversation context
        system_prompt = agent.system_prompt

        if conversation_messages:
            # Step 1: Format messages with tool output pruning (Tier 1)
            formatted = format_messages_for_model(
                conversation_messages,
                prune_old_tools=True
            )

            # Step 2: Truncate if still too large (Tier 2)
            formatted, was_truncated = truncate_context_if_needed(
                formatted,
                max_tokens=CONTEXT_INJECTION_LIMIT,
                logger=self._logger
            )

            context_text = format_messages_as_context(formatted)

            if context_text:
                # Add truncation notice if messages were dropped
                truncation_suffix = TRUNCATION_NOTICE if was_truncated else ""

                system_prompt = (
                    f"{agent.system_prompt}\n\n"
                    f"## Previous Conversation\n"
                    f"You are continuing a conversation that was started with a different agent. "
                    f"Here's what was discussed:\n\n"
                    f"{context_text}{truncation_suffix}\n\n"
                    f"Continue from where the conversation left off. The user's next message "
                    f"will be their current request."
                )

                self._logger.info("SessionProcessor", "context_injected", {
                    "agent": agent_name,
                    "message_count": len(conversation_messages),
                    "formatted_count": len(formatted),
                    "context_chars": len(context_text),
                    "was_truncated": was_truncated,
                })

        # Build options
        options = ClaudeAgentOptions(
            system_prompt=system_prompt,
            mcp_servers={"matlab": self._mcp_server},
            allowed_tools=allowed_tools,
            permission_mode='acceptEdits',
            cli_path=cli_path,
        )

        if self._model:
            options.model = self._model

        thinking_budget = agent.thinking_budget
        if thinking_budget:
            options.thinking_budget = thinking_budget

        # Enable extended context beta if requested and model supports it
        if self._extended_context:
            model_info = get_model(self._model)
            if model_info and model_info.supports_extended_context:
                options.betas = [EXTENDED_CONTEXT_BETA]

        self._logger.info("SessionProcessor", "starting", {
            "agent": agent_name,
            "model": self._model,
            "tools_count": len(allowed_tools),
            "has_context": conversation_messages is not None and len(conversation_messages) > 0,
            "extended_context": self._extended_context,
        })

        # Start client
        self._client = ClaudeSDKClient(options=options)
        await self._client.__aenter__()
        self._client_entry_task_id = id(asyncio.current_task())

    async def stop(self) -> None:
        """Stop the current session.

        Handles the async cancel scope mismatch error that occurs when
        stop() is called from a different task than start(). This is common
        during agent switching where the new agent's task calls stop() on
        the previous session.
        """
        if self._client:
            self._logger.info("SessionProcessor", "stopping", {
                "agent": self._current_agent_name or "unknown",
                "turns": self._turn_count,
            })
            try:
                current_task_id = id(asyncio.current_task())

                # If called from different task, skip __aexit__ to avoid cancel scope error
                # The SDK will clean up when the original task completes
                if self._client_entry_task_id and current_task_id != self._client_entry_task_id:
                    self._logger.debug("SessionProcessor", "stop_cross_task", {
                        "agent": self._current_agent_name or "unknown",
                        "reason": "Skipping __aexit__ - called from different task",
                    })
                else:
                    # Same task - safe to call __aexit__
                    await asyncio.wait_for(
                        self._client.__aexit__(None, None, None),
                        timeout=5.0
                    )
            except RuntimeError as e:
                # Handle cancel scope mismatch from different async tasks
                # This occurs when stop() is called from a different task than start()
                if "cancel scope" in str(e).lower():
                    self._logger.warn("SessionProcessor", "stop_cancel_scope_mismatch", {
                        "error": str(e),
                        "agent": self._current_agent_name or "unknown",
                    })
                else:
                    self._logger.warn("SessionProcessor", "stop_runtime_error", {
                        "error": str(e),
                    })
            except asyncio.TimeoutError:
                self._logger.warn("SessionProcessor", "stop_timeout", {
                    "agent": self._current_agent_name or "unknown",
                })
            except Exception as e:
                self._logger.warn("SessionProcessor", "stop_error", {
                    "error": str(e),
                })
            finally:
                # Always clean up state, even if __aexit__ fails
                self._client = None
                self._current_agent_name = None
                self._turn_count = 0
                self._client_entry_task_id = None
                self._session_tool_count = 0

    async def query(self, prompt: str) -> AsyncIterator[Dict[str, Any]]:
        """Send a query and stream response content.

        Args:
            prompt: User's message

        Yields:
            Content dicts:
            - {"type": "text", "text": "..."}
            - {"type": "image", "source": {...}}
            - {"type": "tool_use", "name": "...", "args": {...}}
            - {"type": "options", "options": [...], "style": "buttons"}
            - {"type": "doom_loop", "tool_name": "...", "args": {...}, "count": N}
        """
        if not self._client:
            raise RuntimeError("Session not started. Call start() first.")

        self._logger.info("SessionProcessor", "query_start", {
            "prompt_length": len(prompt),
            "agent": self._current_agent_name,
            "turn": self._turn_count,
        })

        await self._client.query(prompt)

        # Accumulate text to check for inline options at the end
        accumulated_text = ""

        # Track if we should skip the rest due to doom loop stop action
        doom_loop_stopped = False

        async for message in self._client.receive_response():
            if doom_loop_stopped:
                continue

            msg_type = type(message).__name__

            if msg_type == 'AssistantMessage':
                if hasattr(message, 'content'):
                    for block in message.content:
                        if hasattr(block, 'text'):
                            accumulated_text += block.text
                            yield {"type": "text", "text": block.text}
                        elif hasattr(block, 'type') and block.type == 'image':
                            yield {
                                "type": "image",
                                "source": block.source if hasattr(block, 'source') else {}
                            }
                        elif hasattr(block, 'name'):
                            # Check for doom loop on tool_use blocks
                            tool_name = block.name
                            tool_args = block.input if hasattr(block, 'input') else {}

                            # Log tool call at DEBUG level with full arguments
                            self._logger.debug("SessionProcessor", "tool_call_start", {
                                "tool_name": tool_name,
                                "tool_args": tool_args,
                            })

                            is_doom_loop = self._doom_loop_state.record_tool_call(
                                tool_name, tool_args
                            )

                            if is_doom_loop:
                                # Yield doom loop notification
                                count = self._doom_loop_state.get_repetition_count()
                                yield {
                                    "type": "doom_loop",
                                    "tool_name": tool_name,
                                    "args": tool_args,
                                    "count": count,
                                    "message": f"Claude has called '{tool_name}' {count} times with identical arguments. This may indicate it's stuck.",
                                }

                                # Log the doom loop
                                self._logger.warn("SessionProcessor", "doom_loop_detected", {
                                    "tool_name": tool_name,
                                    "repetition_count": count,
                                    "agent": self._current_agent_name or "unknown",
                                })

                                # If callback is set, get user action
                                if self._doom_loop_callback:
                                    action = self._doom_loop_callback(tool_name, tool_args)
                                    if action == DoomLoopAction.STOP:
                                        doom_loop_stopped = True
                                        yield {
                                            "type": "text",
                                            "text": "\n\n_[Conversation stopped due to detected loop]_"
                                        }
                                        continue
                                    elif action == DoomLoopAction.SKIP:
                                        # Clear loop state and skip this tool
                                        self._doom_loop_state.clear()
                                        continue
                                    elif action == DoomLoopAction.RETRY:
                                        # Clear loop state but continue with tool
                                        self._doom_loop_state.clear()

                            # Progress checkpoint: emit periodic markers
                            self._session_tool_count += 1
                            if self._session_tool_count % CHECKPOINT_INTERVAL == 0:
                                yield {
                                    "type": "text",
                                    "text": f"\n\n_Progress: {self._session_tool_count} tool calls completed_\n\n"
                                }

                            yield {"type": "tool_use", "name": tool_name, "args": tool_args}

            elif msg_type in ('ToolResult', 'McpToolResult', 'McpToolResultMessage'):
                # Log tool result for debugging MCP tool failures
                is_error = getattr(message, 'is_error', False)
                error_text = None
                content_types = []

                if hasattr(message, 'content'):
                    for block in message.content:
                        if isinstance(block, dict):
                            block_type = block.get('type', 'unknown')
                            content_types.append(block_type)
                            if block_type == 'text' and not error_text:
                                # Capture first text for error context (truncated)
                                text = block.get('text', '')
                                if 'error' in text.lower() or 'failed' in text.lower():
                                    is_error = True
                                    error_text = text[:200] if len(text) > 200 else text
                        elif hasattr(block, 'type'):
                            content_types.append(block.type)

                log_data = {
                    "msg_type": msg_type,
                    "is_error": is_error,
                    "content_types": content_types,
                    "block_count": len(message.content) if hasattr(message, 'content') else 0,
                }
                if error_text:
                    log_data["error_preview"] = error_text

                if is_error:
                    self._logger.warn("SessionProcessor", "tool_result_error", log_data)
                else:
                    self._logger.debug("SessionProcessor", "tool_result_received", log_data)

                # Extract images and text from tool results
                result_text_parts = []
                if hasattr(message, 'content'):
                    for block in message.content:
                        if isinstance(block, dict):
                            if block.get('type') == 'image':
                                yield {
                                    "type": "image",
                                    "source": block.get('source', {})
                                }
                            elif block.get('type') == 'text':
                                text = block.get('text', '')
                                if text:
                                    result_text_parts.append(text)
                        elif hasattr(block, 'type') and block.type == 'image':
                            yield {
                                "type": "image",
                                "source": block.source if hasattr(block, 'source') else {}
                            }
                        elif hasattr(block, 'text'):
                            text = block.text
                            if text:
                                result_text_parts.append(text)

                # Yield tool result text for downstream consumers (e.g. evals)
                if result_text_parts:
                    yield {
                        "type": "tool_result",
                        "text": "\n".join(result_text_parts),
                        "is_error": is_error,
                    }

            elif msg_type == 'ResultMessage':
                if hasattr(message, 'session_id'):
                    self._session_id = message.session_id

        # After all content is received, check for inline options
        if accumulated_text:
            _, options_data = self._extract_options(accumulated_text)
            if options_data and options_data.get('options'):
                yield {
                    "type": "options",
                    "options": options_data['options'],
                    "style": options_data.get('style', 'buttons')
                }

        self._turn_count += 1

    async def query_full(self, prompt: str) -> Dict[str, Any]:
        """Send a query and return complete response.

        Args:
            prompt: User's message

        Returns:
            Dict with 'text', 'images', 'tool_uses', 'session_id'
        """
        result = {
            'text': '',
            'images': [],
            'tool_uses': [],
            'tool_results': [],
            'session_id': self._session_id,
        }

        async for content in self.query(prompt):
            if content.get('type') == 'text':
                result['text'] += content.get('text', '')
            elif content.get('type') == 'image':
                result['images'].append(content.get('source', {}))
            elif content.get('type') == 'tool_use':
                result['tool_uses'].append(content.get('name', ''))
            elif content.get('type') == 'tool_result':
                result['tool_results'].append({
                    'text': content.get('text', ''),
                    'is_error': content.get('is_error', False),
                })

        result['session_id'] = self._session_id
        return result

    def _extract_options(self, text: str) -> Tuple[str, Optional[Dict[str, Any]]]:
        """Extract [OPTIONS] block from AI text.

        Parses multiple markdown syntaxes:
        - **Label** - Description (bullet + bold)
        - Label - Description (bullet only)
        Label - Description (no bullet, just lines)

        Args:
            text: Raw AI response text

        Returns:
            Tuple of (cleaned_text, options_dict or None)
            options_dict has keys: 'options' (list), 'style' (str)
        """
        pattern = r'\[OPTIONS\](.*?)\[/OPTIONS\]'
        match = re.search(pattern, text, re.DOTALL)
        if not match:
            return text, None

        # Parse options from various formats
        options = []
        for line in match.group(1).strip().split('\n'):
            line = line.strip()
            if not line:
                continue

            # Remove leading bullet markers
            content = line
            if content.startswith('- '):
                content = content[2:]
            elif content.startswith('* '):
                content = content[2:]
            elif content.startswith('• '):
                content = content[2:]

            # Try to parse: **Label** - Description (bold format)
            label_match = re.match(r'\*\*([^*]+)\*\*(?:\s*[-–—]\s*(.*))?', content)
            if label_match:
                label = label_match.group(1).strip()
                desc = label_match.group(2).strip() if label_match.group(2) else ''
            else:
                # Fallback: Label - Description (plain format)
                # Use the first " - " as separator
                parts = content.split(' - ', 1)
                label = parts[0].strip('*').strip()
                desc = parts[1].strip() if len(parts) > 1 else ''

            # Skip if no label was extracted
            if not label:
                continue

            options.append({
                'id': re.sub(r'[^a-z0-9_]', '_', label.lower()),
                'label': label,
                'description': desc
            })

        # Remove the OPTIONS block from text
        cleaned = text[:match.start()] + text[match.end():]
        return cleaned.strip(), {'options': options, 'style': 'buttons'}

    def _create_mcp_server(self):
        """Create MCP server with MATLAB/Simulink tools.

        Uses _McpToolAdapter to bridge tool classes to the SDK interface.
        Each adapter provides BOTH schema attributes AND an execute() method,
        which is required for the SDK to actually invoke the tools.
        """
        # Import tool class getters
        from ..matlab import get_all_matlab_tools
        from ..simulink import get_all_simulink_tools

        # Get all tool classes
        tool_classes = get_all_matlab_tools() + get_all_simulink_tools()

        # Create adapters with BOTH schema AND executor
        # The key fix: _McpToolAdapter provides execute() method
        all_tools = []
        for tool_class in tool_classes:
            tool_adapter = _McpToolAdapter(
                tool_class=tool_class,
                processor=self
            )
            all_tools.append(tool_adapter)

        self._logger.info("SessionProcessor", "mcp_server_created", {
            "tool_count": len(all_tools),
            "tool_names": [t.name for t in all_tools],
        })

        return create_sdk_mcp_server(
            name="matlab",
            version="1.0.0",
            tools=all_tools
        )

    def _get_allowed_tools(self) -> List[str]:
        """Get list of allowed tools based on current permissions.

        Returns:
            List of qualified tool names for SDK
        """
        from ..matlab import get_all_matlab_tools
        from ..simulink import get_all_simulink_tools

        # Get all actual tool classes (same source as MCP server uses)
        tool_classes = get_all_matlab_tools() + get_all_simulink_tools()
        allowed = []

        # Check permissions for each tool class by its ID
        for tool_class in tool_classes:
            tool_id = getattr(tool_class, 'id', None)
            if tool_id and Permission.is_allowed(tool_id):
                # MCP tools use format: mcp__matlab__{tool_id}
                qualified_name = f"mcp__matlab__{tool_id}"
                allowed.append(qualified_name)

        # Always include basic read tools if allowed
        basic_tools = ["Read", "Glob", "Grep"]
        for name in basic_tools:
            if Permission.is_allowed(name) and name not in allowed:
                allowed.append(name)

        return allowed

    @property
    def current_agent(self) -> Optional[AgentConfig]:
        """Get the current agent configuration.

        This performs a registry lookup. For repeated access,
        store the result: agent = processor.current_agent
        """
        if self._current_agent_name:
            return Agent.get(self._current_agent_name)
        return None

    @property
    def current_agent_name(self) -> Optional[str]:
        """Get the current agent name (string reference)."""
        return self._current_agent_name

    @property
    def session_id(self) -> Optional[str]:
        """Get the current session ID."""
        return self._session_id

    @property
    def turn_count(self) -> int:
        """Get the conversation turn count."""
        return self._turn_count

    @property
    def is_running(self) -> bool:
        """Check if a session is currently running."""
        return self._client is not None

    def set_model(self, model: str) -> None:
        """Set the model for future sessions.

        Args:
            model: Claude model ID
        """
        self._model = model

    def set_extended_context(self, enabled: bool) -> None:
        """Enable or disable extended context for future sessions.

        Args:
            enabled: Whether to enable 1M token context beta
        """
        self._extended_context = enabled

    # =========================================================================
    # Doom Loop Detection API
    # =========================================================================

    def set_doom_loop_callback(
        self,
        callback: Optional[Callable[[str, Dict], str]]
    ) -> None:
        """Set the callback for doom loop detection.

        The callback is called when a doom loop is detected. It receives
        the tool name and arguments, and should return one of:
        - DoomLoopAction.RETRY: Clear loop state and retry the tool
        - DoomLoopAction.SKIP: Skip this tool call and continue
        - DoomLoopAction.STOP: Stop the conversation

        If no callback is set, doom loops are detected and yielded as
        content but the conversation continues.

        Args:
            callback: Function(tool_name, tool_args) -> action string
        """
        self._doom_loop_callback = callback

    def clear_doom_loop_state(self) -> None:
        """Clear the doom loop detection state.

        Call this when starting a new conversation or after user
        intervention to reset the tool call history.
        """
        self._doom_loop_state.clear()

    def get_doom_loop_info(self) -> Dict[str, Any]:
        """Get current doom loop detection state.

        Returns:
            Dict with 'repetition_count', 'last_tool_name', 'last_tool_args'
        """
        tool_name, tool_args = self._doom_loop_state.get_last_tool_info()
        return {
            "repetition_count": self._doom_loop_state.get_repetition_count(),
            "last_tool_name": tool_name,
            "last_tool_args": tool_args,
        }

    # =========================================================================
    # Context Compaction API
    # =========================================================================

    async def maybe_compact(
        self,
        messages: List[Dict[str, Any]],
        force: bool = False
    ) -> Tuple[List[Dict[str, Any]], bool]:
        """Check if compaction is needed and perform it if so.

        This implements OpenCode's intelligent context management:
        1. Estimate total tokens in message history
        2. If above threshold, trigger compaction
        3. Preserve recent messages, summarize older ones
        4. Insert summary as first message

        Args:
            messages: Full message history
            force: Force compaction even if under threshold

        Returns:
            Tuple of (possibly_compacted_messages, was_compacted)
        """
        if not messages:
            return messages, False

        # Don't compact very short conversations
        if len(messages) < COMPACTION_MIN_MESSAGES and not force:
            return messages, False

        # Estimate total tokens
        total_tokens = sum(_estimate_message_tokens(m) for m in messages)

        # Check if compaction is needed
        if total_tokens < COMPACTION_TOKEN_THRESHOLD and not force:
            return messages, False

        self._logger.info("SessionProcessor", "compaction_triggered", {
            "total_tokens": total_tokens,
            "message_count": len(messages),
            "threshold": COMPACTION_TOKEN_THRESHOLD,
            "forced": force,
        })

        try:
            compacted = await self._perform_compaction(messages)
            return compacted, True
        except Exception as e:
            self._logger.error("SessionProcessor", "compaction_failed", {
                "error": str(e),
            })
            # On failure, fall back to simple truncation
            return self._simple_truncation(messages), True

    async def _perform_compaction(
        self,
        messages: List[Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        """Perform intelligent compaction using the compaction agent.

        Args:
            messages: Full message history

        Returns:
            Compacted messages with summary prepended
        """
        # Import here to avoid circular imports
        from ..agent import get_compaction_agent

        # Calculate how many recent messages to preserve
        preserved_tokens = 0
        preserve_count = 0
        for msg in reversed(messages):
            msg_tokens = _estimate_message_tokens(msg)
            if preserved_tokens + msg_tokens > COMPACTION_TARGET_TOKENS:
                break
            preserved_tokens += msg_tokens
            preserve_count += 1

        # If we can't preserve any messages, just truncate
        if preserve_count == 0:
            return self._simple_truncation(messages)

        # Split messages
        to_summarize = messages[:-preserve_count] if preserve_count < len(messages) else []
        to_preserve = messages[-preserve_count:]

        if not to_summarize:
            # Nothing to summarize
            return messages

        # Get the compaction agent
        compaction_agent = get_compaction_agent()

        # Build prompt for compaction
        summary_prompt = self._build_compaction_prompt(to_summarize)

        # Use a simple API call for compaction (not the full SDK)
        # This avoids complexity of managing a separate session
        summary = await self._call_compaction_api(
            summary_prompt,
            compaction_agent.model_override,
            compaction_agent.max_tokens
        )

        # Build compacted message list
        summary_message = {
            "role": "system",
            "content": f"## Earlier Conversation Summary\n\n{summary}\n\n---\n\nContinuing from the summarized point:",
        }

        compacted = [summary_message] + to_preserve

        self._logger.info("SessionProcessor", "compaction_complete", {
            "original_messages": len(messages),
            "summarized_messages": len(to_summarize),
            "preserved_messages": len(to_preserve),
            "summary_length": len(summary),
        })

        return compacted

    def _build_compaction_prompt(self, messages: List[Dict[str, Any]]) -> str:
        """Build the prompt for the compaction agent.

        Args:
            messages: Messages to summarize

        Returns:
            Prompt string
        """
        lines = ["Please summarize the following conversation history:\n"]

        for msg in messages:
            role = msg.get("role", "unknown")
            content = msg.get("content", "")

            # Truncate very long messages
            if len(content) > 2000:
                content = content[:2000] + "... [truncated]"

            if role == "user":
                lines.append(f"**User:** {content}\n")
            elif role == "assistant":
                lines.append(f"**Assistant:** {content}\n")
            elif role == "system":
                lines.append(f"**System:** {content}\n")

        lines.append("\nCreate a concise summary that preserves key context.")
        return "\n".join(lines)

    async def _call_compaction_api(
        self,
        prompt: str,
        model: str,
        max_tokens: int
    ) -> str:
        """Call Claude API directly for compaction.

        This uses a simple API call rather than the full SDK to avoid
        the complexity of managing a separate session.

        Args:
            prompt: The compaction prompt
            model: Model to use
            max_tokens: Maximum response tokens

        Returns:
            Summary text
        """
        # For now, use a simple fallback since we don't have direct API access
        # In a full implementation, this would call the Claude API directly
        # or use a lightweight SDK client

        # Fallback: Extract key points heuristically
        return self._heuristic_summary(prompt)

    def _heuristic_summary(self, content: str) -> str:
        """Create a heuristic summary when API is not available.

        This is a fallback that extracts key information patterns.

        Args:
            content: Content to summarize

        Returns:
            Heuristic summary
        """
        lines = content.split('\n')
        summary_parts = []

        # Extract user questions (lines starting with **User:**)
        user_messages = [l for l in lines if l.startswith('**User:**')]
        if user_messages:
            summary_parts.append("**Topics Discussed:**")
            for msg in user_messages[:5]:  # First 5 user messages
                # Extract the question/request
                text = msg.replace('**User:**', '').strip()
                if len(text) > 100:
                    text = text[:100] + "..."
                summary_parts.append(f"- {text}")

        # Look for code blocks
        code_blocks = re.findall(r'```[\w]*\n(.*?)```', content, re.DOTALL)
        if code_blocks:
            summary_parts.append("\n**Code Discussed:**")
            for i, block in enumerate(code_blocks[:3]):  # First 3 code blocks
                snippet = block.strip()[:100]
                summary_parts.append(f"- Code block {i+1}: {snippet}...")

        # Look for tool uses
        tool_uses = re.findall(r'\[Using tool: ([^\]]+)\]', content)
        if tool_uses:
            unique_tools = list(dict.fromkeys(tool_uses))
            summary_parts.append(f"\n**Tools Used:** {', '.join(unique_tools[:5])}")

        if not summary_parts:
            summary_parts.append("Earlier conversation context (summarized due to length).")

        return '\n'.join(summary_parts)

    def _simple_truncation(
        self,
        messages: List[Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        """Simple truncation fallback when compaction fails.

        Keeps most recent messages up to the target token limit.

        Args:
            messages: Full message history

        Returns:
            Truncated messages
        """
        truncated, _ = truncate_context_if_needed(
            messages,
            max_tokens=COMPACTION_TARGET_TOKENS,
            logger=self._logger
        )

        if truncated != messages:
            # Prepend truncation notice
            notice = {
                "role": "system",
                "content": "[Earlier messages were truncated to fit context. Key context may be missing.]",
            }
            truncated = [notice] + truncated

        return truncated

    def estimate_context_tokens(self, messages: List[Dict[str, Any]]) -> int:
        """Estimate token count for a message list.

        Args:
            messages: Messages to estimate

        Returns:
            Estimated token count
        """
        return sum(_estimate_message_tokens(m) for m in messages)

    def should_compact(self, messages: List[Dict[str, Any]]) -> bool:
        """Check if messages should be compacted.

        Args:
            messages: Messages to check

        Returns:
            True if compaction is recommended
        """
        if len(messages) < COMPACTION_MIN_MESSAGES:
            return False
        total_tokens = self.estimate_context_tokens(messages)
        return total_tokens >= COMPACTION_TOKEN_THRESHOLD

"""
MATLAB Bridge - Simplified interface for MATLAB to call Python functionality.

This module provides a single class that wraps all functionality,
making it easy to call from MATLAB using py.derivux.MatlabBridge().

Restructured to use the new architecture:
- Agent registry for agent management
- Permission system for tool access control
- Session processor for Claude SDK interaction
- SessionState as single source of truth for session state (unified API)
"""

from typing import Any, Dict, List, Optional
from pathlib import Path
import threading
import asyncio
import atexit
import time
import os
import uuid

# Import new architecture components
from .agent import Agent, AgentConfig, RoutingResult, create_default_agents
from .permission import Permission, PermissionState, GlobalSettings
from .session import (
    SessionProcessor,
    SessionState,
    SessionError,
    Message,
    Role,
    TabStatus,
)


from .config import ConfigLoader, load_config
from .config.models import DEFAULT_MODEL_ID, get_models_for_ui, migrate_model_id
from .tool.builtin import register_builtin_tools

# Import utilities
from .image_queue import poll_images, clear_images
from .logger import get_logger, configure_logger
# Note: set_headless_mode was removed - figure capture is handled by subprocess worker

# Check SDK availability
try:
    from claude_agent_sdk import ClaudeAgentOptions
    AGENT_SDK_AVAILABLE = True
except ImportError:
    AGENT_SDK_AVAILABLE = False
    ClaudeAgentOptions = None


class MatlabBridge:
    """Bridge class for MATLAB integration.

    Provides a unified interface for MATLAB to access Claude
    functionality via Python. Uses the new architecture with:
    - Agent registry for agent management
    - Permission system for tool access control
    - Session processor for Claude SDK interaction

    Example (MATLAB):
        bridge = py.derivux.MatlabBridge();
        if bridge.is_claude_available()
            response = bridge.send_message("Hello Claude");
        end
    """

    def __init__(self, logging_config: Optional[Dict[str, Any]] = None):
        """Initialize the bridge.

        Requires Claude Agent SDK to be installed.

        Args:
            logging_config: Optional dict with logging settings from MATLAB.
                Keys: session_id, enabled, level, log_directory, log_sensitive_data.
                When provided, configures the logger before any writes occur,
                preventing an orphaned log file from the auto-generated session ID.
        """
        # Configure logger FIRST so all writes use the correct session ID
        if logging_config:
            configure_logger(
                enabled=logging_config.get("enabled", True),
                level=logging_config.get("level", "INFO"),
                log_directory=logging_config.get("log_directory") or None,
                log_sensitive_data=logging_config.get("log_sensitive_data", True),
                session_id=logging_config.get("session_id"),
            )
        self._logger = get_logger()

        if not AGENT_SDK_AVAILABLE:
            raise RuntimeError(
                "Claude Agent SDK not available. Install with: pip install claude-agent-sdk"
            )

        # Initialize new architecture
        self._initialize_new_architecture()

        # Model selection
        self._current_model: str = DEFAULT_MODEL_ID

        # Extended context (1M token beta)
        self._extended_context: bool = False

        # Session processor (replaces MatlabAgent)
        self._processor: Optional[SessionProcessor] = None
        self._processor_running = False

        # Current routing state (store primitives, not objects)
        self._current_agent_name: str = ""
        self._current_routing_type: str = ""
        self._current_routing_reason: str = ""
        self._current_trace_id: str = ""  # For cross-layer logging correlation

        # Async state
        self._async_response: Optional[Dict[str, Any]] = None
        self._async_chunks: List[str] = []
        self._async_content: List[Dict[str, Any]] = []
        self._async_complete: bool = False
        self._async_lock = threading.Lock()
        self._async_thread: Optional[threading.Thread] = None
        self._interrupt_requested: bool = False
        self._current_task: Optional[asyncio.Task] = None

        # Persistent event loop
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._loop_thread: Optional[threading.Thread] = None

        # Shutdown coordination
        self._shutdown_requested = False
        self._shutdown_lock = threading.Lock()
        self._atexit_registered = False

        # Conversation logger - writes Markdown transcripts
        from .session.conversation_log import ConversationLogger

        conversation_logger = None
        if self._config and self._config.conversation_log_enabled:
            log_dir = self._config.conversation_log_directory or self._config.log_directory
            if not log_dir:
                # Default to project logs/ directory
                package_dir = Path(__file__).parent
                log_dir = str(package_dir.parent.parent / "logs")
            conversation_logger = ConversationLogger(
                log_dir=log_dir,
                enabled=True,
            )

        # Session state - single source of truth for session/tab state
        # Uses the unified SessionState API with to_js() for JS-compatible exports
        self._session_state = SessionState(conversation_logger=conversation_logger)

        # Try to load persisted state
        self._session_state.load_persisted()

        # Initialize SDK mode
        self._processor = SessionProcessor(model=self._current_model, extended_context=self._extended_context)
        self._start_persistent_loop()

        # Engine pool initialization is DEFERRED - cannot connect to MATLAB
        # while we're inside a MATLAB->Python call (would deadlock).
        # Pool will be initialized on first tool use or explicit call.
        self._engine_pool_initialized = False

        self._logger.info("MatlabBridge", "bridge_initialized", {
            "sdk_available": AGENT_SDK_AVAILABLE,
            "model": self._current_model,
            "agents_loaded": len(Agent.list()),
        })

    def _initialize_new_architecture(self) -> None:
        """Initialize the new architecture components."""
        # Reset agent registry to ensure clean state
        # This is important when MATLAB restarts - the Python singleton may
        # persist across sessions with stale state
        Agent.reset()

        # Register built-in tools
        register_builtin_tools()

        # Load config
        try:
            config = load_config()
            self._config = config
        except Exception as e:
            self._logger.warn("MatlabBridge", "config_load_failed", {
                "error": str(e)
            })
            self._config = None

        # Try to load agents from .derivux/agents/
        # Find project root from package location (bridge.py is at <root>/python/derivux/)
        package_dir = Path(__file__).parent  # .../python/derivux/
        project_root = package_dir.parent.parent  # .../
        agents_dir = project_root / ".derivux" / "agents"

        if agents_dir.exists():
            count = Agent.load(str(agents_dir))
            self._logger.info("MatlabBridge", "agents_loaded_from_files", {
                "count": count,
                "path": str(agents_dir),
            })
        else:
            # Create default agents programmatically
            create_default_agents()
            self._logger.info("MatlabBridge", "default_agents_created", {
                "count": len(Agent.list()),
            })

        # Log debug state for troubleshooting
        self._logger.info("MatlabBridge", "agent_registry_state", Agent.debug_state())

    def connect_engine(self) -> bool:
        """Legacy method - no longer needed with subprocess architecture.

        The subprocess engine client is now used instead, which initializes
        lazily on first tool use. This avoids the deadlock that occurs when
        Python (called by MATLAB) tries to connect back to MATLAB.

        Returns:
            True (no-op for compatibility)
        """
        self._logger.info("MatlabBridge", "connect_engine_called", {
            "message": "Using subprocess architecture - engine connects on first tool use"
        })
        return True

    def is_engine_connected(self) -> bool:
        """Check if the subprocess engine client is connected."""
        from .engine.subprocess_client import get_subprocess_client
        client = get_subprocess_client()
        return client.is_connected

    def restart_engine(self) -> bool:
        """Force restart the subprocess engine - recovers from stuck state.

        Call this from MATLAB when the agent can't execute MATLAB code.
        Returns True if successfully restarted and reconnected.
        """
        from .engine.subprocess_client import restart_subprocess_engine

        self._logger.info("MatlabBridge", "restart_engine_requested", {})

        try:
            if not self._loop or not self._loop.is_running():
                self._start_persistent_loop()

            future = asyncio.run_coroutine_threadsafe(
                restart_subprocess_engine(), self._loop
            )
            success = future.result(timeout=30.0)

            self._logger.info("MatlabBridge", "restart_engine_complete", {
                "success": success
            })
            return success

        except Exception as e:
            self._logger.error("MatlabBridge", "restart_engine_error", {
                "error": str(e)
            })
            return False

    def _start_persistent_loop(self) -> None:
        """Start a persistent event loop in a background thread."""
        def run_loop():
            self._loop = asyncio.new_event_loop()
            asyncio.set_event_loop(self._loop)
            self._loop.run_forever()

        self._loop_thread = threading.Thread(target=run_loop, daemon=True)
        self._loop_thread.start()

        time.sleep(0.1)  # Give loop time to start

        atexit.register(self._cleanup_loop)
        self._atexit_registered = True

    def _cleanup_loop(self) -> None:
        """Clean up the persistent event loop."""
        if self._loop and self._loop.is_running():
            if self._processor_running and self._processor:
                future = asyncio.run_coroutine_threadsafe(
                    self._processor.stop(), self._loop
                )
                try:
                    future.result(timeout=5)
                except Exception:
                    pass
            self._loop.call_soon_threadsafe(self._loop.stop)

    def _run_in_loop(self, coro, timeout: float = 30.0):
        """Run a coroutine in the persistent event loop."""
        with self._shutdown_lock:
            if self._shutdown_requested:
                raise RuntimeError("Bridge is shutting down")

        if not self._loop or not self._loop.is_running():
            raise RuntimeError("Event loop not running")

        future = asyncio.run_coroutine_threadsafe(coro, self._loop)
        try:
            return future.result(timeout=timeout)
        except TimeoutError:
            future.cancel()
            raise

    def configure_logging(self, config: Dict[str, Any]) -> None:
        """Configure logging from MATLAB settings."""
        configure_logger(
            enabled=config.get("enabled", True),
            level=config.get("level", "INFO"),
            log_directory=config.get("log_directory") or None,
            log_sensitive_data=config.get("log_sensitive_data", True),
            session_id=config.get("session_id"),
        )

    @property
    def using_agent_sdk(self) -> bool:
        """Check if using Agent SDK mode (always True in new architecture)."""
        return True

    def is_claude_available(self) -> bool:
        """Check if Claude is available."""
        return AGENT_SDK_AVAILABLE

    def get_claude_path(self) -> str:
        """Get path to Claude CLI (deprecated - SDK mode only)."""
        return ""

    def dispatch_to_agent(
        self,
        message: str,
        context: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """Try to dispatch message to a local interceptor agent.

        Note: Local interceptor agents have been deprecated. This method
        now always returns 'not handled' for backward compatibility.
        Use the new Agent registry (agent/registry.py) for agent routing.
        """
        return {
            'handled': False,
            'response': '',
            'agent_name': ''
        }

    def send_message(
        self,
        prompt: str,
        context: str = "",
        allowed_tools: Optional[List[str]] = None,
        timeout: float = 300,
        resume_session: bool = True
    ) -> Dict[str, Any]:
        """Send a message to Claude (synchronous)."""
        prompt = str(prompt) if prompt else ""
        context = str(context) if context else ""

        return self._send_message_sdk(prompt, context)

    def _send_message_sdk(self, prompt: str, context: str) -> Dict[str, Any]:
        """Send message using Session Processor."""
        full_prompt = f"{context}\n\n{prompt}" if context else prompt

        try:
            response = self._run_in_loop(self._query_processor_async(full_prompt))
            return {
                'text': response.get('text', ''),
                'success': True,
                'error': '',
                'session_id': response.get('session_id', ''),
                'tool_uses': response.get('tool_uses', [])
            }
        except Exception as e:
            return {
                'text': '',
                'success': False,
                'error': str(e),
                'session_id': '',
                'tool_uses': []
            }

    async def _query_processor_async(self, prompt: str) -> Dict[str, Any]:
        """Query processor asynchronously."""
        if not self._processor:
            raise RuntimeError("Processor not initialized")

        # Start processor with current agent if needed
        if not self._processor_running:
            agent_name = Agent.default_name()
            if agent_name:
                await self._processor.start(agent_name)
                self._processor_running = True

        return await self._processor.query_full(prompt)

    def start_async_message(
        self,
        prompt: str,
        context: str = "",
        allowed_tools: Optional[List[str]] = None,
        resume_session: bool = True,
        trace_id: str = "",
        tab_id: str = ""
    ) -> None:
        """Start an async message to Claude.

        Args:
            prompt: User message
            context: Additional context string
            allowed_tools: Optional list of allowed tool names
            resume_session: Whether to resume existing session
            trace_id: Optional trace ID for cross-layer logging correlation
            tab_id: Tab ID that initiated this message (for session routing)
        """
        # Store trace ID for logging correlation
        self._current_trace_id = str(trace_id) if trace_id else ""

        with self._shutdown_lock:
            if self._shutdown_requested:
                with self._async_lock:
                    self._async_response = {
                        'text': '',
                        'images': [],
                        'success': False,
                        'error': 'Bridge is shutting down',
                        'session_id': '',
                        'agent_name': '',
                        'routing_reason': ''
                    }
                    self._async_complete = True
                return

        prompt = str(prompt) if prompt else ""
        context = str(context) if context else ""

        self._logger.info("MatlabBridge", "async_message_started", {
            "prompt_length": len(prompt),
            "context_length": len(context),
        }, trace_id=self._current_trace_id)

        with self._async_lock:
            self._async_response = None
            self._async_chunks = []
            self._async_content = []
            self._async_complete = False
            self._interrupt_requested = False

        clear_images()

        # Route message to appropriate agent
        routing = Agent.route(prompt)
        # Store routing info as primitives (strings), not objects
        self._current_agent_name = routing.agent_name
        self._current_routing_type = routing.routing_type
        self._current_routing_reason = routing.reason

        self._logger.info("MatlabBridge", "routing_decision", {
            "agent_name": routing.agent_name,
            "routing_type": routing.routing_type,
            "reason": routing.reason
        }, trace_id=self._current_trace_id)

        # Pass primitives (strings) to the async thread, not objects
        # Include tab_id for proper session routing
        target_tab_id = str(tab_id) if tab_id else ""
        self._async_thread = threading.Thread(
            target=self._run_sdk_async,
            args=(prompt, context, routing.agent_name, routing.cleaned_message, routing.reason, target_tab_id),
            daemon=True
        )
        self._async_thread.start()

    def _run_sdk_async(
        self,
        prompt: str,
        context: str,
        agent_name: str,
        cleaned_message: str,
        routing_reason: str,
        tab_id: str = ""
    ) -> None:
        """Run SDK query in background thread.

        Note: This method receives primitives (strings), not objects.
        This prevents serialization issues across thread boundaries.

        Args:
            prompt: Original user prompt
            context: Additional context string
            agent_name: Name of agent to use
            cleaned_message: Message with routing prefixes removed
            routing_reason: Reason for the routing decision
            tab_id: Tab ID that initiated this message (for session routing)
        """
        message = cleaned_message if cleaned_message else prompt
        full_prompt = f"{context}\n\n{message}" if context else message

        async def run():
            try:
                # Ensure processor is started with correct agent
                if agent_name:
                    # Use processor's actual state, not potentially-stale flag
                    processor_running = self._processor.is_running if self._processor else False
                    current_agent_name = self._processor.current_agent_name if self._processor else None

                    needs_restart = (
                        not processor_running or
                        not current_agent_name or
                        current_agent_name != agent_name
                    )

                    if needs_restart:
                        # Get conversation history from initiating tab for context preservation
                        # Use passed tab_id (from initiating message) or fall back to active tab
                        target_tab_id = tab_id if tab_id else self._session_state.active_tab_id
                        conversation_messages = []
                        if target_tab_id:
                            try:
                                session = self._session_state.get_session(target_tab_id)
                                # Convert Message objects to JS-compatible dicts for processor
                                conversation_messages = [msg.to_js() for msg in session.messages]
                                self._logger.info("MatlabBridge", "preserving_context", {
                                    "tab_id": target_tab_id,
                                    "initiating_tab_id": tab_id or "none",
                                    "active_tab_id": self._session_state.active_tab_id or "none",
                                    "message_count": len(conversation_messages),
                                    "from_agent": current_agent_name or "none",
                                    "to_agent": agent_name,
                                })
                            except SessionError:
                                pass  # Tab not found, continue without context

                        # Stop if actually running (processor handles if already stopped)
                        if processor_running and self._processor:
                            await self._processor.stop()

                        # Start new agent with conversation context (pass name, not object)
                        await self._processor.start(agent_name, conversation_messages)
                        self._processor_running = True

                elif not (self._processor.is_running if self._processor else False):
                    default_name = Agent.default_name()
                    if default_name and self._processor:
                        # Also preserve context for initial agent start if we have messages
                        # Use passed tab_id (from initiating message) or fall back to active tab
                        target_tab_id = tab_id if tab_id else self._session_state.active_tab_id
                        conversation_messages = []
                        if target_tab_id:
                            try:
                                session = self._session_state.get_session(target_tab_id)
                                conversation_messages = [msg.to_js() for msg in session.messages]
                            except SessionError:
                                pass

                        await self._processor.start(default_name, conversation_messages)
                        self._processor_running = True

                text_parts = []
                images = []
                tool_uses = []

                async for content in self._processor.query(full_prompt):
                    if self._interrupt_requested:
                        self._logger.info("MatlabBridge", "async_interrupted", {
                            "agent_name": agent_name,
                            "text_so_far": len(''.join(text_parts))
                        })
                        break

                    with self._async_lock:
                        self._async_content.append(content)

                        if content.get('type') == 'text':
                            self._async_chunks.append(content.get('text', ''))
                            text_parts.append(content.get('text', ''))
                        elif content.get('type') == 'image':
                            images.append(content.get('source', {}))
                        elif content.get('type') == 'tool_use':
                            tool_text = f"\n[Using tool: {content.get('name', 'unknown')}]\n"
                            self._async_chunks.append(tool_text)
                            text_parts.append(tool_text)
                            # Accumulate full tool use data for logging
                            tool_uses.append({
                                "name": content.get('name', 'unknown'),
                                "args": content.get('args', {})
                            })

                response_text = ''.join(text_parts)

                with self._async_lock:
                    self._async_response = {
                        'text': response_text,
                        'images': images,
                        'success': True,
                        'error': '',
                        'session_id': self._processor.session_id or '',
                        'agent_name': agent_name,
                        'routing_reason': routing_reason
                    }
                    self._async_complete = True

                self._logger.info("MatlabBridge", "async_complete", {
                    "agent_name": agent_name,
                    "response_text": response_text,
                    "response_length": len(response_text),
                    "tool_uses": tool_uses,
                    "tool_use_count": len(tool_uses),
                    "image_count": len(images),
                })

            except asyncio.CancelledError:
                self._logger.info("MatlabBridge", "async_cancelled", {
                    "agent_name": agent_name
                })
                with self._async_lock:
                    self._async_response = {
                        'text': '',
                        'images': [],
                        'success': False,
                        'error': 'Cancelled by user',
                        'session_id': '',
                        'agent_name': agent_name,
                        'routing_reason': routing_reason,
                        'interrupted': True
                    }
                    self._async_complete = True

            except Exception as e:
                import traceback
                self._logger.error("MatlabBridge", "async_error", {
                    "agent_name": agent_name,
                    "error": str(e),
                    "error_type": type(e).__name__,
                    "traceback": traceback.format_exc()
                })

                with self._async_lock:
                    self._async_response = {
                        'text': '',
                        'images': [],
                        'success': False,
                        'error': str(e),
                        'session_id': '',
                        'agent_name': agent_name,
                        'routing_reason': routing_reason
                    }
                    self._async_complete = True

            finally:
                with self._async_lock:
                    if not self._async_complete:
                        self._async_response = {
                            'text': '',
                            'images': [],
                            'success': False,
                            'error': 'Unexpected error',
                            'session_id': '',
                            'agent_name': agent_name,
                            'routing_reason': routing_reason
                        }
                        self._async_complete = True

        async def run_with_cancel_support():
            self._current_task = asyncio.current_task()
            try:
                await run()
            finally:
                self._current_task = None

        if self._loop and self._loop.is_running():
            asyncio.run_coroutine_threadsafe(run_with_cancel_support(), self._loop)
        else:
            asyncio.run(run_with_cancel_support())

    def poll_async_chunks(self) -> List[str]:
        """Poll for new async text chunks."""
        with self._async_lock:
            chunks = self._async_chunks.copy()
            self._async_chunks = []
            return chunks

    def poll_async_content(self) -> List[Dict[str, Any]]:
        """Poll for new async content."""
        with self._async_lock:
            content = self._async_content.copy()
            self._async_content = []

        direct_images = poll_images()
        for img in direct_images:
            content.append(img)

        # Log chunk emit at TRACE level (very verbose)
        if content:
            self._logger.trace("MatlabBridge", "chunk_emit", {
                "count": len(content),
                "types": [c.get("type", "unknown") for c in content],
            }, trace_id=self._current_trace_id)

        return content

    def is_async_complete(self) -> bool:
        """Check if async message is complete."""
        with self._async_lock:
            return self._async_complete

    def get_async_response(self) -> Optional[Dict[str, Any]]:
        """Get the complete async response."""
        with self._async_lock:
            return self._async_response

    def stop_process(self) -> None:
        """Stop any running process (deprecated - use interrupt_process)."""
        self.interrupt_process()

    def interrupt_process(self) -> bool:
        """Interrupt running async process."""
        self._logger.info("MatlabBridge", "interrupt_requested", {
            "async_complete": self._async_complete
        })

        with self._async_lock:
            if self._async_complete:
                return False

            self._interrupt_requested = True
            self._async_response = {
                'text': '',
                'images': [],
                'success': False,
                'error': 'Interrupted by user',
                'session_id': '',
                'agent_name': '',
                'routing_reason': '',
                'interrupted': True
            }
            self._async_complete = True

        if self._current_task and not self._current_task.done():
            if self._loop and self._loop.is_running():
                self._loop.call_soon_threadsafe(self._current_task.cancel)
                time.sleep(0.1)

        if self._processor_running and self._processor:
            try:
                if self._loop and self._loop.is_running():
                    async def stop_processor():
                        try:
                            await self._processor.stop()
                        except Exception:
                            pass
                        finally:
                            self._processor_running = False

                    future = asyncio.run_coroutine_threadsafe(stop_processor(), self._loop)
                    try:
                        future.result(timeout=2.0)
                    except Exception:
                        pass
            except Exception as e:
                self._logger.warn("MatlabBridge", "interrupt_processor_error", {
                    "error": str(e)
                })

        self._interrupt_requested = False
        return True

    def shutdown(self, timeout: float = 5.0) -> bool:
        """Gracefully shutdown the bridge."""
        self._logger.info("MatlabBridge", "shutdown_started", {
            "timeout": timeout,
        })

        with self._shutdown_lock:
            self._shutdown_requested = True

        with self._async_lock:
            if not self._async_complete:
                self._async_response = {
                    'text': '',
                    'images': [],
                    'success': False,
                    'error': 'Shutdown requested',
                    'session_id': '',
                    'agent_name': '',
                    'routing_reason': ''
                }
                self._async_complete = True

        # Clean up session store
        if hasattr(self, '_session_store'):
            try:
                self._session_state.cleanup()
                self._logger.info("MatlabBridge", "session_store_cleaned", {})
            except Exception as e:
                self._logger.warn("MatlabBridge", "session_store_cleanup_error", {
                    "error": str(e)
                })

        # Shutdown subprocess engine client
        # This must happen before the event loop is shut down
        try:
            from .engine.subprocess_client import shutdown_subprocess_engine
            if self._loop and self._loop.is_running():
                future = asyncio.run_coroutine_threadsafe(
                    shutdown_subprocess_engine(), self._loop
                )
                future.result(timeout=3.0)  # Wait up to 3 seconds
                self._logger.info("MatlabBridge", "subprocess_engine_shutdown", {})
        except Exception as e:
            self._logger.warn("MatlabBridge", "subprocess_shutdown_error", {
                "error": str(e)
            })

        clean_shutdown = self._shutdown_event_loop(timeout)

        if self._atexit_registered:
            try:
                atexit.unregister(self._cleanup_loop)
                self._atexit_registered = False
            except Exception:
                pass

        self._logger.info("MatlabBridge", "shutdown_complete", {
            "clean": clean_shutdown
        })

        return clean_shutdown

    def _shutdown_event_loop(self, timeout: float) -> bool:
        """Shutdown the event loop gracefully."""
        if not self._loop or not self._loop.is_running():
            return True

        try:
            if self._processor_running and self._processor:
                async def stop_with_timeout():
                    try:
                        await asyncio.wait_for(
                            self._processor.stop(),
                            timeout=timeout * 0.6
                        )
                    except asyncio.TimeoutError:
                        pass
                    except Exception:
                        pass

                future = asyncio.run_coroutine_threadsafe(
                    stop_with_timeout(), self._loop
                )
                try:
                    future.result(timeout=timeout * 0.7)
                except Exception:
                    pass
                finally:
                    self._processor_running = False

            self._loop.call_soon_threadsafe(self._loop.stop)

            if self._loop_thread and self._loop_thread.is_alive():
                self._loop_thread.join(timeout=timeout * 0.3)
                if self._loop_thread.is_alive():
                    return False

            return True

        except Exception as e:
            self._logger.error("MatlabBridge", "shutdown_event_loop_error", {
                "error": str(e)
            })
            return False

    def register_agent(self, agent: Any) -> None:
        """Register a local interceptor agent.

        Deprecated: Local interceptor agents have been removed.
        Use the new Agent registry (.derivux/agents/) instead.
        """
        self._logger.warn("MatlabBridge", "deprecated_method", {
            "method": "register_agent",
            "message": "Local interceptor agents deprecated. Use .derivux/agents/ markdown files."
        })

    def remove_agent(self, agent_name: str) -> bool:
        """Remove an agent by name.

        Deprecated: Local interceptor agents have been removed.
        """
        self._logger.warn("MatlabBridge", "deprecated_method", {
            "method": "remove_agent",
            "message": "Local interceptor agents deprecated."
        })
        return False

    def get_agent_names(self) -> List[str]:
        """Get list of registered agent names.

        Returns names from the new Agent registry instead of legacy system.
        """
        return Agent.list_names()

    def get_session_id(self) -> str:
        """Get current session ID."""
        if self._processor:
            return self._processor.session_id or ''
        return ''

    def clear_conversation(self) -> None:
        """Clear conversation history and reset."""
        self._current_agent_name = ""
        self._current_routing_type = ""
        self._current_routing_reason = ""

        if self._processor:
            if self._loop and self._loop.is_running():
                future = asyncio.run_coroutine_threadsafe(
                    self._reset_processor_async(), self._loop
                )
                try:
                    future.result(timeout=10)
                except Exception:
                    pass
            else:
                asyncio.run(self._reset_processor_async())

    async def _reset_processor_async(self) -> None:
        """Reset the processor asynchronously."""
        if self._processor_running and self._processor:
            await self._processor.stop()
            self._processor_running = False

        self._processor = SessionProcessor(model=self._current_model, extended_context=self._extended_context)

    def update_model(self, model_name: str) -> None:
        """Update the model for subsequent requests."""
        model_name = migrate_model_id(model_name)
        self._current_model = model_name
        if self._processor:
            self._processor.set_model(model_name)

    def get_model(self) -> str:
        """Get the currently configured model."""
        return self._current_model

    def get_available_models(self) -> list:
        """Get available models for UI dropdown population.

        Returns:
            List of dicts with model info (id, displayName, shortName, etc.)
        """
        return get_models_for_ui()

    def update_extended_context(self, enabled: bool) -> None:
        """Enable or disable extended context (1M token beta).

        Args:
            enabled: Whether to enable extended context
        """
        self._extended_context = bool(enabled)
        if self._processor:
            self._processor.set_extended_context(self._extended_context)

    def set_headless_mode(self, enabled: bool) -> None:
        """Set headless mode for figure/model window suppression.

        Note: This is a no-op. Figure visibility is managed at two levels:
        - Subprocess worker: Always suppresses figures (re-asserts DefaultFigureVisible
          before each execution and forces invisible before capture)
        - CodeExecutor (MATLAB-side): Manages its own HeadlessMode property,
          set directly by ChatUIController
        """
        pass

    def get_conversation_turns(self) -> int:
        """Get the current conversation turn count."""
        if self._processor:
            return self._processor.turn_count
        return 0

    # =========================================================================
    # Agent Routing API (Updated for new architecture)
    # =========================================================================

    def get_available_commands(self) -> List[str]:
        """Get list of available slash commands."""
        return Agent.list_commands()

    def get_specialized_agent_info(self) -> List[Dict[str, str]]:
        """Get information about all available agents."""
        return Agent.get_agent_info()

    def get_current_agent_name(self) -> str:
        """Get the name of the currently active agent."""
        if self._processor and self._processor.current_agent_name:
            return self._processor.current_agent_name
        return ""

    def get_last_routing_info(self) -> Dict[str, Any]:
        """Get information about the last routing decision."""
        # Use stored string values (not routing object)
        agent_name = getattr(self, '_current_agent_name', '')
        routing_type = getattr(self, '_current_routing_type', '')
        routing_reason = getattr(self, '_current_routing_reason', '')

        if not agent_name:
            return {
                'agent_name': '',
                'command': '',
                'is_explicit': False,
                'confidence': 0.0,
                'reason': ''
            }

        # Look up agent to get command
        agent = Agent.get(agent_name)
        agent_command = agent.command if agent else ''

        return {
            'agent_name': agent_name,
            'command': agent_command,
            'is_explicit': routing_type == 'command',
            'confidence': 1.0 if routing_type in ('command', 'mention') else 0.0,
            'reason': routing_reason
        }

    def force_agent(self, agent_name: str) -> bool:
        """Force selection of a specific agent by name."""
        agent = Agent.get(agent_name)
        return agent is not None

    def switch_primary_agent(self, agent_name: str) -> bool:
        """Switch to a different primary agent (build/plan)."""
        return Agent.switch(agent_name)

    def switch_agent(self, agent_name: str) -> Dict[str, Any]:
        """Switch to a specific agent by name.

        This is the preferred method for MATLAB to use when the UI
        has already determined which agent to switch to. Unlike
        toggle_primary_agent(), this sets a specific agent rather
        than cycling.

        Args:
            agent_name: Name of the agent to switch to ('build' or 'plan')

        Returns:
            Dict with:
                - success: True if switch was successful
                - pending: True if change will take effect on next message
                  (because a session is currently active)
        """
        success = Agent.switch(agent_name)

        # Check if there's an active session - if so, change is pending
        pending = False
        if success and self._processor_running and self._processor:
            current_agent_name = self._processor.current_agent_name
            if current_agent_name and current_agent_name != agent_name:
                pending = True

        if success:
            self._logger.info("MatlabBridge", "agent_switched", {
                "agent_name": agent_name,
                "pending": pending
            })
        else:
            self._logger.warn("MatlabBridge", "agent_switch_failed", {
                "agent_name": agent_name
            })

        return {"success": success, "pending": pending}

    # =========================================================================
    # Agent and Global Settings API (New Architecture)
    # =========================================================================

    def toggle_primary_agent(self) -> Dict[str, Any]:
        """Toggle between primary agents (build ↔ plan).

        Returns:
            Dict with:
                - agent: Name of the new agent
                - description: Agent description
                - pending: True if change will take effect on next message
                  (because a session is currently active)
        """
        result = Agent.toggle_primary()
        new_agent_name = result.get("agent", "")

        # Check if there's an active session - if so, change is pending
        pending = False
        if new_agent_name and self._processor_running and self._processor:
            current_agent_name = self._processor.current_agent_name
            if current_agent_name and current_agent_name != new_agent_name:
                pending = True

        result["pending"] = pending

        self._logger.info("MatlabBridge", "primary_agent_toggled", {
            "new_agent": new_agent_name,
            "description": result.get("description", ""),
            "pending": pending
        })

        return result

    def set_auto_execute(self, enabled: bool) -> None:
        """Set the auto-execute global setting.

        When enabled, tools that require ASK permission are
        automatically approved.

        Args:
            enabled: True to enable auto-execute
        """
        Permission.set_auto_execute(enabled)

        self._logger.info("MatlabBridge", "auto_execute_set", {
            "enabled": enabled
        })

    def set_bypass_mode(self, enabled: bool) -> None:
        """Set the bypass mode global setting.

        When enabled, CodeExecutor security blocks are disabled.
        This is dangerous and should only be used when explicitly needed.

        Args:
            enabled: True to enable bypass mode
        """
        Permission.set_bypass_mode(enabled)

        self._logger.info("MatlabBridge", "bypass_mode_set", {
            "enabled": enabled
        })

    def get_global_settings(self) -> Dict[str, Any]:
        """Get the current global settings.

        Returns:
            Dict with 'auto_execute', 'bypass_mode', and 'current_agent' keys
        """
        settings = Permission.get_global_settings()

        return {
            "auto_execute": settings.auto_execute,
            "bypass_mode": settings.bypass_mode,
            "current_agent": Agent.default_name() or "build"
        }

    # =========================================================================
    # Execution Mode API (Deprecated - kept for backward compatibility)
    # =========================================================================

    def set_execution_mode(self, mode: str) -> None:
        """DEPRECATED: Set the current code execution mode.

        This method is kept for backward compatibility. New code should use:
        - toggle_primary_agent() or switch_primary_agent() for agent switching
        - set_auto_execute(bool) for auto-execute toggle
        - set_bypass_mode(bool) for bypass toggle

        Args:
            mode: Execution mode ('plan', 'prompt', 'auto', 'bypass')
        """
        import warnings
        warnings.warn(
            "set_execution_mode is deprecated. Use agent switching and "
            "global settings (set_auto_execute, set_bypass_mode) instead.",
            DeprecationWarning,
            stacklevel=2
        )

        valid_modes = ('plan', 'prompt', 'auto', 'bypass')
        if mode not in valid_modes:
            raise ValueError(f"Invalid execution mode: {mode}")

        # Map old modes to new architecture
        if mode == 'plan':
            Agent.switch('plan')
            Permission.set_auto_execute(False)
            Permission.set_bypass_mode(False)
        elif mode == 'prompt':
            Agent.switch('build')
            Permission.set_auto_execute(False)
            Permission.set_bypass_mode(False)
        elif mode == 'auto':
            Agent.switch('build')
            Permission.set_auto_execute(True)
            Permission.set_bypass_mode(False)
        elif mode == 'bypass':
            Agent.switch('build')
            Permission.set_auto_execute(True)
            Permission.set_bypass_mode(True)

        self._logger.info("MatlabBridge", "execution_mode_set_deprecated", {
            "mode": mode,
            "primary_agent": Agent.default_name()
        })

    def get_execution_mode(self) -> str:
        """DEPRECATED: Get the current code execution mode.

        This method maps the new architecture back to old mode names
        for backward compatibility.

        Returns:
            Mode string ('plan', 'prompt', 'auto', 'bypass')
        """
        current_agent_name = Agent.default_name()
        settings = Permission.get_global_settings()

        if current_agent_name == 'plan':
            return 'plan'
        elif settings.bypass_mode:
            return 'bypass'
        elif settings.auto_execute:
            return 'auto'
        else:
            return 'prompt'

    def is_plan_mode(self) -> bool:
        """Check if currently using the plan agent."""
        return Agent.default_name() == 'plan'

    def is_bypass_mode(self) -> bool:
        """Check if bypass mode is enabled."""
        return Permission.is_bypass_mode()

    # =========================================================================
    # Tab State API (Delegating to SessionState)
    # =========================================================================

    def get_all_tab_state(self) -> Dict[str, Any]:
        """Get complete state for all tabs.

        Returns:
            Dict with tabs array, activeTabId, and nextTabNumber.
            Guaranteed to be JavaScript-compatible (arrays not objects).
        """
        return self._session_state.to_js()

    def get_tab_state(self, tab_id: str) -> Optional[Dict[str, Any]]:
        """Get state for a single tab.

        Args:
            tab_id: Tab ID

        Returns:
            Tab state dict or None if not found.
            Guaranteed to be JavaScript-compatible.
        """
        try:
            return self._session_state.to_js(tab_id)
        except SessionError:
            return None

    def create_tab(self, tab_id: str = "", label: str = "") -> Dict[str, Any]:
        """Create a new tab.

        Args:
            tab_id: Optional tab ID (uses JS-provided ID for sync)
            label: Optional label (generated if not provided)

        Returns:
            Tab state dict for the new tab (JavaScript-compatible)
        """
        # If tab_id provided and exists, return existing
        if tab_id:
            try:
                return self._session_state.to_js(tab_id)
            except SessionError:
                pass

        # Create new tab - returns JavaScript-compatible dict directly
        return self._session_state.create_tab(tab_id=tab_id, label=label)

    def close_tab(self, tab_id: str) -> bool:
        """Close and remove a tab.

        Args:
            tab_id: Tab ID to close

        Returns:
            True if successful
        """
        if not tab_id:
            return False
        try:
            return self._session_state.close_tab(tab_id)
        except SessionError:
            return False

    def get_conversation_dir(self, tab_id: str) -> str:
        """Get conversation log directory for a tab.

        Returns:
            Absolute path to the conversation directory, or empty string.
        """
        return self._session_state.get_conversation_dir(tab_id) or ""

    def switch_tab(
        self,
        from_tab_id: str,
        to_tab_id: str,
        scroll_position: int = 0
    ) -> Optional[Dict[str, Any]]:
        """Switch from one tab to another.

        Args:
            from_tab_id: Tab ID switching from (for saving scroll position)
            to_tab_id: Tab ID switching to
            scroll_position: Current scroll position to save

        Returns:
            Session render data for the new tab (JavaScript-compatible)
        """
        try:
            # switch_tab returns JavaScript-compatible dict directly
            return self._session_state.switch_tab(to_tab_id, scroll_position)
        except SessionError:
            # Tab doesn't exist in Python - create it with the requested ID
            # This handles the case where JS created a tab but Python didn't know
            # (e.g., during initialization race conditions)
            self._logger.info("MatlabBridge", "switch_tab_creating_missing", {
                "to_tab_id": to_tab_id,
                "from_tab_id": from_tab_id,
            })
            return self._session_state.create_tab(tab_id=to_tab_id)

    def add_message(
        self,
        tab_id: str,
        role: str,
        content: str,
        images: Optional[List[Dict[str, Any]]] = None
    ) -> bool:
        """Add a message to a tab's history.

        Args:
            tab_id: Tab ID
            role: Message role ('user' or 'assistant')
            content: Message content
            images: Optional list of image data

        Returns:
            True if successful
        """
        if not tab_id:
            return False
        try:
            self._session_state.add_message(tab_id, role, content, images)
            return True
        except SessionError:
            return False

    def update_streaming_state(
        self,
        tab_id: str,
        is_streaming: bool,
        current_text: str = ""
    ) -> bool:
        """Update streaming state for a tab.

        Args:
            tab_id: Tab ID
            is_streaming: Whether currently streaming
            current_text: Current accumulated text

        Returns:
            True if successful
        """
        if not tab_id:
            return False
        try:
            self._session_state.update_streaming_state(tab_id, is_streaming, current_text)
            return True
        except SessionError:
            return False

    def save_scroll_position(self, tab_id: str, scroll_position: int) -> bool:
        """Save scroll position for a tab.

        Args:
            tab_id: Tab ID
            scroll_position: Scroll position to save

        Returns:
            True if successful
        """
        if not tab_id:
            return False
        try:
            # Use switch_tab with same tab_id to update scroll position
            self._session_state.switch_tab(tab_id, scroll_position)
            return True
        except SessionError:
            return False

    def clear_tab(self, tab_id: str) -> bool:
        """Clear messages for a tab.

        Args:
            tab_id: Tab ID

        Returns:
            True if successful
        """
        if not tab_id:
            return False
        try:
            self._session_state.clear_messages(tab_id)
            return True
        except SessionError:
            return False

    def update_tab_status(self, tab_id: str, status: str) -> bool:
        """Update status indicator for a tab.

        Args:
            tab_id: Tab ID
            status: New status ('ready', 'working', 'attention', 'unread')

        Returns:
            True if successful
        """
        valid_statuses = ('ready', 'working', 'attention', 'unread')
        if status not in valid_statuses:
            return False

        if not tab_id:
            return False

        try:
            self._session_state.update_tab_status(tab_id, TabStatus(status))
            return True
        except (SessionError, ValueError):
            return False

    # =========================================================================
    # Question Group / Options API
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

        This is called when Claude responds with inline options/buttons.
        The options are stored in Python (source of truth) and persist
        across tab switches.

        If currently streaming, the question group is queued and will be
        attached when the stream finalizes. Otherwise, it's added to the
        last assistant message.

        Args:
            tab_id: Tab ID
            question_id: Unique ID for this question
            question: The question text
            header: Short label (e.g., "Auth method")
            options: List of options with {id, label, description}

        Returns:
            True if successful
        """
        if not tab_id:
            return False

        # Convert Python options to list of dicts if needed
        options_list = []
        for opt in options:
            if hasattr(opt, 'items'):  # dict-like
                options_list.append(dict(opt))
            else:
                options_list.append(opt)

        try:
            return self._session_state.add_question_group(
                tab_id=tab_id,
                question_id=question_id,
                question=question,
                header=header,
                options=options_list
            )
        except SessionError:
            self._logger.warn("MatlabBridge", "add_question_group_error", {
                "tab_id": tab_id
            })
            return False

    def add_streaming_image(
        self,
        tab_id: str,
        data: str,
        media_type: str = "image/png",
        caption: str = "",
        alt_text: str = "",
        source_tool: str = ""
    ) -> bool:
        """Add an image to the current streaming message for persistence.

        Images sent to JavaScript during streaming are ephemeral - they're
        displayed but lost on tab switch or refresh. This method queues them
        to be attached to the assistant message when streaming finalizes.

        Called from MATLAB's ChatUIController.sendImage() method.

        Args:
            tab_id: Tab ID for the streaming session
            data: Base64-encoded image data
            media_type: MIME type (e.g., 'image/png')
            caption: Figure caption for display below the image
            alt_text: Accessibility text for screen readers
            source_tool: Origin tool ('matlab_execute' or 'simulink_capture')

        Returns:
            True if image was queued, False if not streaming or error
        """
        if not tab_id:
            return False

        try:
            return self._session_state.add_pending_image(
                tab_id=str(tab_id),
                data=str(data),
                media_type=str(media_type) if media_type else "image/png",
                caption=str(caption) if caption else "",
                alt_text=str(alt_text) if alt_text else "",
                source_tool=str(source_tool) if source_tool else ""
            )
        except SessionError:
            self._logger.warn("MatlabBridge", "add_streaming_image_error", {
                "tab_id": tab_id
            })
            return False

    def get_image_by_id(self, image_id: str) -> Optional[Dict[str, Any]]:
        """Get an image from the ImageStore by its ID, with disk fallback.

        Retrieval order:
        1. In-memory ImageStore (fast path)
        2. Disk: ~/.derivux/session_assets/**/{image_id}.png (fallback for
           images evicted from ImageStore by TTL or capacity pruning)

        Args:
            image_id: The unique image ID from ImageStore

        Returns:
            Dict with base64 data and metadata, or None if not found
        """
        if not image_id:
            return None

        try:
            from .media import get_image_store
            store = get_image_store()

            image = store.get(image_id)
            if image:
                return {
                    "id": image.id,
                    "data": store.get_base64(image_id),
                    "media_type": image.media_type,
                    "caption": image.caption,
                    "alt_text": image.alt_text,
                    "source_tool": image.source_tool,
                }

            # Disk fallback — image may have been evicted from in-memory store
            disk_result = self._load_image_from_disk(image_id)
            if disk_result:
                return disk_result

            self._logger.debug("MatlabBridge", "image_not_found", {
                "image_id": image_id
            })
            return None

        except Exception as e:
            self._logger.warn("MatlabBridge", "get_image_error", {
                "image_id": image_id,
                "error": str(e)
            })
            return None

    def _load_image_from_disk(self, image_id: str) -> Optional[Dict[str, Any]]:
        """Load an image from session_assets on disk and re-populate ImageStore.

        Searches ~/.derivux/session_assets/**/{image_id}.* for the file,
        reads it, stores it back into ImageStore for future fast access,
        and returns the base64 payload.

        Args:
            image_id: The image ID (used as filename stem)

        Returns:
            Dict with base64 data and metadata, or None if not found on disk
        """
        import base64 as b64
        from pathlib import Path
        from .media import get_image_store

        assets_dir = Path.home() / ".derivux" / "session_assets"
        if not assets_dir.exists():
            return None

        # Search all session subdirectories for this image
        for img_file in assets_dir.glob(f"*/{image_id}.*"):
            try:
                img_bytes = img_file.read_bytes()
                ext = img_file.suffix.lower()
                media_type = "image/jpeg" if ext in (".jpg", ".jpeg") else "image/png"

                # Re-populate ImageStore so future requests are fast
                store = get_image_store()
                from .media.types import ImageData
                image_data = ImageData(
                    id=image_id,
                    data=img_bytes,
                    media_type=media_type,
                )
                with store._lock:
                    store._images[image_id] = image_data

                self._logger.info("MatlabBridge", "image_loaded_from_disk", {
                    "image_id": image_id,
                    "file_path": str(img_file),
                    "size_bytes": len(img_bytes),
                })

                return {
                    "id": image_id,
                    "data": b64.b64encode(img_bytes).decode("utf-8"),
                    "media_type": media_type,
                    "caption": "",
                    "alt_text": "",
                    "source_tool": "",
                }
            except Exception as e:
                self._logger.warn("MatlabBridge", "disk_image_read_error", {
                    "image_id": image_id,
                    "file_path": str(img_file),
                    "error": str(e),
                })

        return None

    def get_image_store_stats(self) -> Dict[str, Any]:
        """Get statistics about the ImageStore.

        Useful for debugging and monitoring memory usage.

        Returns:
            Dict with count, total_bytes, oldest_age_seconds
        """
        try:
            from .media import get_image_store
            return get_image_store().stats()
        except Exception:
            return {"count": 0, "total_bytes": 0, "oldest_age_seconds": 0}

    def export_session_to_folder(self, tab_id: str) -> Dict[str, Any]:
        """Export a chat session to a markdown file with images.

        Creates a timestamped folder in logs/exports/ containing:
        - conversation.md: The full conversation in markdown format
        - images/: Subfolder with all images as PNG files

        Args:
            tab_id: ID of the tab/session to export

        Returns:
            Dict with:
                - success: bool
                - folder_path: str (relative path to export folder)
                - error: str (error message if failed)
        """
        import base64
        from datetime import datetime

        try:
            # Get session data
            session_data = self._state.to_js(tab_id)
            messages = session_data.get("messages", [])
            tab_title = session_data.get("title", "Chat")

            if not messages:
                return {
                    "success": False,
                    "error": "No messages to export"
                }

            # Create export folder with timestamp
            timestamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
            # Sanitize title for folder name
            safe_title = "".join(c if c.isalnum() or c in " _-" else "_" for c in tab_title)
            safe_title = safe_title.strip()[:50] or "Chat"
            folder_name = f"{safe_title}_{timestamp}"

            # Use project root for exports
            project_root = Path(__file__).parent.parent.parent
            export_dir = project_root / "logs" / "exports" / folder_name
            images_dir = export_dir / "images"

            # Create directories
            export_dir.mkdir(parents=True, exist_ok=True)
            images_dir.mkdir(exist_ok=True)

            # Get ImageStore for fetching image data
            from .media import get_image_store
            image_store = get_image_store()

            # Track image counter for filenames
            image_counter = 0

            # Build markdown content
            md_lines = []
            md_lines.append(f"# {tab_title}")
            md_lines.append("")
            export_time = datetime.now().strftime("%B %d, %Y, %I:%M %p")
            md_lines.append(f"_Exported: {export_time}_")
            md_lines.append("")
            md_lines.append("---")
            md_lines.append("")

            for msg in messages:
                role = msg.get("role", "unknown")
                content = msg.get("content", "")
                timestamp_ms = msg.get("timestamp", 0)
                images = msg.get("images", [])

                # Format timestamp
                if timestamp_ms:
                    msg_time = datetime.fromtimestamp(timestamp_ms / 1000 if timestamp_ms > 1e10 else timestamp_ms)
                    time_str = msg_time.strftime("%I:%M:%S %p")
                else:
                    time_str = ""

                # Role header
                role_display = "User" if role == "user" else "Assistant"
                md_lines.append(f"## {role_display}")
                if time_str:
                    md_lines.append(f"_{time_str}_")
                md_lines.append("")

                # Message content
                md_lines.append(content)
                md_lines.append("")

                # Process images
                for img_data in images:
                    image_counter += 1
                    image_filename = f"figure_{image_counter:03d}.png"
                    image_path = images_dir / image_filename

                    # Try to get image data
                    image_bytes = None
                    caption = img_data.get("caption", "")
                    alt_text = img_data.get("alt_text", f"Figure {image_counter}")

                    # Check if we have direct base64 data
                    if "data" in img_data and img_data["data"]:
                        try:
                            image_bytes = base64.b64decode(img_data["data"])
                        except Exception:
                            pass

                    # Or try to fetch from ImageStore by ID
                    if not image_bytes and "id" in img_data:
                        image_id = img_data["id"]
                        stored_bytes = image_store.get_bytes(image_id)
                        if stored_bytes:
                            image_bytes = stored_bytes

                    # Write image file if we have data
                    if image_bytes:
                        with open(image_path, "wb") as f:
                            f.write(image_bytes)

                        # Add markdown image reference
                        md_lines.append(f"![{alt_text}](images/{image_filename})")
                        if caption:
                            md_lines.append(f"_{caption}_")
                        md_lines.append("")

                md_lines.append("---")
                md_lines.append("")

            # Write markdown file
            md_path = export_dir / "conversation.md"
            with open(md_path, "w", encoding="utf-8") as f:
                f.write("\n".join(md_lines))

            # Return relative path from project root
            relative_path = f"logs/exports/{folder_name}"

            self._logger.info("MatlabBridge", "session_exported", {
                "tab_id": tab_id,
                "folder_path": relative_path,
                "message_count": len(messages),
                "image_count": image_counter,
            })

            return {
                "success": True,
                "folder_path": relative_path
            }

        except SessionError as e:
            self._logger.warn("MatlabBridge", "export_session_error", {
                "tab_id": tab_id,
                "error": str(e)
            })
            return {
                "success": False,
                "error": str(e)
            }
        except Exception as e:
            self._logger.error("MatlabBridge", "export_session_error", {
                "tab_id": tab_id,
                "error": str(e)
            })
            return {
                "success": False,
                "error": f"Export failed: {str(e)}"
            }

    def handle_option_selected(
        self,
        tab_id: str,
        question_id: str,
        option_id: str,
        custom_text: str = ""
    ) -> Dict[str, Any]:
        """Handle user selection of an option/button.

        This is called from JavaScript when a user clicks an option button.
        It updates the stored selection in Python and checks if all questions
        are answered. If all answered, it returns a signal to auto-prompt
        the agent.

        Args:
            tab_id: Tab ID
            question_id: ID of the question that was answered
            option_id: ID of the selected option (or "custom" for custom input)
            custom_text: Custom text if "custom" was selected

        Returns:
            Dict with:
                - success: bool
                - all_answered: bool (True if all questions in message answered)
                - auto_prompt: str (text to send to agent if all answered)
                - message_id: str (ID of the message containing the question)
        """
        if not tab_id or not question_id or not option_id:
            return {
                "success": False,
                "all_answered": False,
                "auto_prompt": "",
                "message_id": ""
            }

        try:
            # Use the new SessionState API which returns camelCase keys
            result = self._session_state.select_option(
                tab_id=tab_id,
                question_id=question_id,
                option_id=option_id,
                custom_text=custom_text
            )
            # Convert camelCase to snake_case for MATLAB compatibility
            return {
                "success": result.get("success", False),
                "all_answered": result.get("allAnswered", False),
                "auto_prompt": result.get("autoPrompt", ""),
                "message_id": result.get("messageId", "")
            }
        except SessionError:
            self._logger.warn("MatlabBridge", "option_selected_error", {
                "tab_id": tab_id
            })
            return {
                "success": False,
                "all_answered": False,
                "auto_prompt": "",
                "message_id": ""
            }

    def get_unanswered_questions(self, tab_id: str) -> List[Dict[str, Any]]:
        """Get all unanswered question groups from the last assistant message.

        Args:
            tab_id: Tab ID

        Returns:
            List of unanswered question group data
        """
        if not tab_id:
            return []

        try:
            session = self._session_state.get_session(tab_id)
        except SessionError:
            return []

        # Find the last assistant message
        for msg in reversed(session.messages):
            if msg.role == Role.ASSISTANT:
                unanswered = []
                for block in msg.content:
                    if block.type.value == "question_group":
                        if not block.data.get("selectedId"):
                            unanswered.append(block.data)
                return unanswered

        return []

    # =========================================================================
    # Session Recovery API
    # =========================================================================

    def recover_session(self, session_id: str) -> Optional[Dict[str, Any]]:
        """Recover a session by its session ID.

        Args:
            session_id: The unique session identifier

        Returns:
            Session data dict or None if not found
        """
        return self._session_state.recover_session(session_id)

    def get_all_session_ids(self) -> List[Dict[str, str]]:
        """Get all session IDs and their associated tab IDs.

        Returns:
            List of dicts with sessionId and tabId keys
        """
        result = []
        for tab in self._session_state.get_all_tabs():
            result.append({
                "sessionId": tab.session_id,
                "tabId": tab.tab_id
            })
        return result

    # =========================================================================
    # Authentication API (Unchanged from original)
    # =========================================================================

    def _find_claude_cli(self) -> Optional[str]:
        """Find Claude CLI executable."""
        import shutil
        import glob

        claude_path = shutil.which('claude')
        if claude_path:
            return claude_path

        native_path = os.path.expanduser('~/.claude/local/bin/claude')
        if os.path.exists(native_path):
            return native_path

        nvm_pattern = os.path.expanduser('~/.nvm/versions/node/*/bin/claude')
        nvm_matches = glob.glob(nvm_pattern)
        if nvm_matches:
            return sorted(nvm_matches)[-1]

        common_paths = [
            '/usr/local/bin/claude',
            '/opt/homebrew/bin/claude',
            os.path.expanduser('~/.npm-global/bin/claude'),
        ]

        for path in common_paths:
            if os.path.exists(path):
                return path

        return None

    def set_auth_method(self, method: str) -> None:
        """Set the current authentication method."""
        if method not in ('subscription', 'api_key'):
            raise ValueError(f"Invalid auth method: {method}")
        self._auth_method = method

    def get_auth_method(self) -> str:
        """Get the current authentication method."""
        return getattr(self, '_auth_method', 'subscription')

    def set_api_key(self, api_key: str) -> None:
        """Set the API key in the environment."""
        if api_key:
            os.environ['ANTHROPIC_API_KEY'] = api_key
            # Log with masked key for debugging (show format validation passed)
            masked = api_key[:13] + '****' + api_key[-4:] if len(api_key) > 20 else '****'
            self._logger.info("MatlabBridge", "api_key_set", {
                "masked_key": masked,
                "key_length": len(api_key),
            })
        else:
            self.clear_api_key()

    def clear_api_key(self) -> None:
        """Remove the API key from the environment."""
        was_set = 'ANTHROPIC_API_KEY' in os.environ
        if was_set:
            del os.environ['ANTHROPIC_API_KEY']
            self._logger.info("MatlabBridge", "api_key_cleared", {
                "was_set": True,
            })

    def set_oauth_token(self, token: str) -> None:
        """Set OAuth token for subscription mode.

        This token is used when authenticating via Claude Pro/Max subscription
        instead of a direct API key.

        Args:
            token: The OAuth token string, or empty to clear
        """
        if token:
            os.environ['CLAUDE_CODE_OAUTH_TOKEN'] = token
            # Log with masked token for security
            masked = token[:8] + '****' + token[-4:] if len(token) > 20 else '****'
            self._logger.info("MatlabBridge", "oauth_token_set", {
                "masked_token": masked,
                "token_length": len(token),
            })
        else:
            self.clear_oauth_token()

    def clear_oauth_token(self) -> None:
        """Remove OAuth token from environment."""
        was_set = 'CLAUDE_CODE_OAUTH_TOKEN' in os.environ
        if was_set:
            del os.environ['CLAUDE_CODE_OAUTH_TOKEN']
            self._logger.info("MatlabBridge", "oauth_token_cleared", {
                "was_set": True,
            })

    def switch_auth_method(self, method: str, credentials: Optional[Dict] = None) -> Dict[str, Any]:
        """Switch authentication method with hot-reload.

        This is the core method for enabling auth hot-switching. It:
        1. Clears ALL auth environment variables
        2. Sets the correct env var for the new method
        3. Reinitializes the SessionProcessor to pick up new auth

        Args:
            method: 'api_key' or 'subscription'
            credentials: Optional dict with 'api_key' or 'oauth_token'

        Returns:
            Dict with:
                - success: bool
                - message: str describing result
                - auth_info: current auth state after switch
        """
        result = {
            'success': False,
            'message': '',
            'auth_info': {}
        }

        if method not in ('api_key', 'subscription'):
            self._logger.error("MatlabBridge", "auth_switch_invalid_method", {
                "method": method,
                "valid_methods": ['api_key', 'subscription'],
            })
            result['message'] = f"Invalid auth method: {method}"
            return result

        credentials = credentials or {}

        # Capture previous state for logging
        previous_method = getattr(self, '_auth_method', 'subscription')
        previous_has_api_key = bool(os.environ.get('ANTHROPIC_API_KEY'))
        previous_has_oauth = bool(os.environ.get('CLAUDE_CODE_OAUTH_TOKEN'))

        self._logger.info("MatlabBridge", "auth_switch_started", {
            "target_method": method,
            "previous_method": previous_method,
            "previous_has_api_key": previous_has_api_key,
            "previous_has_oauth_token": previous_has_oauth,
            "credentials_provided": {
                "api_key": bool(credentials.get('api_key')),
                "oauth_token": bool(credentials.get('oauth_token')),
            },
        })

        try:
            # Step 1: Clear ALL auth environment variables
            self._logger.debug("MatlabBridge", "auth_switch_step", {
                "step": 1,
                "action": "clearing_all_auth_env_vars",
            })
            self.clear_api_key()
            self.clear_oauth_token()

            # Step 2: Set the appropriate env var for the new method
            self._logger.debug("MatlabBridge", "auth_switch_step", {
                "step": 2,
                "action": "setting_new_credentials",
                "method": method,
            })

            if method == 'api_key':
                api_key = credentials.get('api_key', '')
                if not api_key:
                    self._logger.warn("MatlabBridge", "auth_switch_missing_credentials", {
                        "method": method,
                        "error": "API key required but not provided",
                    })
                    result['message'] = 'API key is required for api_key method'
                    return result

                # Validate format
                validation = self.validate_api_key(api_key)
                if not validation.get('valid', False):
                    self._logger.warn("MatlabBridge", "auth_switch_validation_failed", {
                        "method": method,
                        "validation_message": validation.get('message', 'Unknown validation error'),
                    })
                    result['message'] = validation.get('message', 'Invalid API key format')
                    return result

                self.set_api_key(api_key)

            elif method == 'subscription':
                # For subscription mode, OAuth token is optional
                # If not provided, Claude Agent SDK will use CLI-stored credentials
                oauth_token = credentials.get('oauth_token', '')
                if oauth_token:
                    self.set_oauth_token(oauth_token)
                    self._logger.info("MatlabBridge", "auth_switch_using_oauth_token", {
                        "method": method,
                    })
                else:
                    # Check if CLI auth is available
                    cli_status = self.check_cli_auth_status()
                    self._logger.info("MatlabBridge", "auth_switch_using_cli_auth", {
                        "method": method,
                        "cli_authenticated": cli_status.get('authenticated', False),
                        "cli_email": cli_status.get('email', ''),
                    })
                    if not cli_status.get('authenticated', False):
                        self._logger.warn("MatlabBridge", "auth_switch_cli_not_authenticated", {
                            "method": method,
                            "message": "CLI not authenticated - requests may fail",
                        })

            # Step 3: Update internal auth method state
            self._logger.debug("MatlabBridge", "auth_switch_step", {
                "step": 3,
                "action": "updating_internal_state",
                "method": method,
            })
            self._auth_method = method

            # Step 4: Reinitialize the processor to pick up new auth
            self._logger.debug("MatlabBridge", "auth_switch_step", {
                "step": 4,
                "action": "reinitializing_processor",
            })
            self._run_in_loop(self._reinitialize_processor_for_auth())

            # Get updated auth info to return
            result['auth_info'] = self.get_auth_info()
            result['success'] = True
            result['message'] = f"Switched to {method} authentication"

            # Log final state
            self._logger.info("MatlabBridge", "auth_switch_complete", {
                "method": method,
                "success": True,
                "previous_method": previous_method,
                "final_state": {
                    "has_api_key": result['auth_info'].get('has_api_key', False),
                    "has_oauth_token": result['auth_info'].get('has_oauth_token', False),
                    "cli_authenticated": result['auth_info'].get('cli_authenticated', False),
                },
            })

        except Exception as e:
            import traceback
            error_type = type(e).__name__
            result['message'] = f"Auth switch failed: {str(e)}"
            self._logger.error("MatlabBridge", "auth_switch_error", {
                "method": method,
                "previous_method": previous_method,
                "error": str(e),
                "error_type": error_type,
                "traceback": traceback.format_exc(),
                "env_state_at_error": {
                    "has_api_key": bool(os.environ.get('ANTHROPIC_API_KEY')),
                    "has_oauth_token": bool(os.environ.get('CLAUDE_CODE_OAUTH_TOKEN')),
                },
            })

        return result

    async def _reinitialize_processor_for_auth(self) -> None:
        """Stop the current processor and create a fresh instance for new auth.

        This is necessary because SessionProcessor reads auth environment
        variables at initialization time. To switch auth methods, we must
        create a new processor instance after updating the env vars.
        """
        processor_was_running = self._processor_running
        previous_agent = self._processor.current_agent_name if self._processor else None

        self._logger.info("MatlabBridge", "processor_reinit_starting", {
            "processor_was_running": processor_was_running,
            "previous_agent": previous_agent,
            "model": self._current_model,
        })

        # Stop current processor if running
        if self._processor_running and self._processor:
            try:
                self._logger.debug("MatlabBridge", "processor_stopping", {
                    "reason": "auth_switch",
                })
                await self._processor.stop()
                self._logger.debug("MatlabBridge", "processor_stopped", {
                    "success": True,
                })
            except Exception as e:
                self._logger.warn("MatlabBridge", "processor_stop_warning", {
                    "error": str(e),
                    "error_type": type(e).__name__,
                })
            finally:
                self._processor_running = False

        # Create fresh processor - it will read new env vars on start
        # We don't start it here; it starts lazily on first message
        self._processor = SessionProcessor(model=self._current_model, extended_context=self._extended_context)

        # Log the environment state the new processor will see
        self._logger.info("MatlabBridge", "processor_reinitialized_for_auth", {
            "model": self._current_model,
            "processor_was_running": processor_was_running,
            "env_state": {
                "has_api_key": bool(os.environ.get('ANTHROPIC_API_KEY')),
                "has_oauth_token": bool(os.environ.get('CLAUDE_CODE_OAUTH_TOKEN')),
            },
            "note": "Processor will start lazily on first message",
        })

    def validate_api_key(self, api_key: str) -> Dict[str, Any]:
        """Validate an API key format."""
        result = {'valid': False, 'message': '', 'tested': False}

        if not api_key:
            self._logger.debug("MatlabBridge", "api_key_validation_failed", {
                "reason": "empty_key",
            })
            result['message'] = 'API key is empty'
            return result

        if not api_key.startswith('sk-ant-'):
            self._logger.debug("MatlabBridge", "api_key_validation_failed", {
                "reason": "invalid_prefix",
                "expected_prefix": "sk-ant-",
                "actual_prefix": api_key[:7] if len(api_key) >= 7 else api_key,
            })
            result['message'] = 'API key should start with "sk-ant-"'
            return result

        if len(api_key) < 100:
            self._logger.debug("MatlabBridge", "api_key_validation_failed", {
                "reason": "too_short",
                "key_length": len(api_key),
                "min_length": 100,
            })
            result['message'] = 'API key appears too short'
            return result

        self._logger.debug("MatlabBridge", "api_key_validation_passed", {
            "key_length": len(api_key),
        })
        result['valid'] = True
        result['message'] = 'API key format is valid'
        return result

    def check_cli_auth_status(self) -> Dict[str, Any]:
        """Check the authentication status of the Claude CLI.

        Note: The `claude auth status` command can timeout when called from subprocess,
        especially from within MATLAB's Python environment. In this case, we fall back
        to checking for credential files directly, as the Claude Agent SDK has its own
        internal auth mechanism that doesn't rely on calling the CLI.
        """
        import subprocess
        from pathlib import Path

        result = {
            'authenticated': False,
            'email': '',
            'method': '',
            'message': 'Not authenticated',
            'cli_installed': False,
            'check_method': 'cli_command',  # Track how we determined auth status
        }

        claude_path = self._find_claude_cli()

        if not claude_path:
            result['message'] = 'Click "Login with Claude" to install and authenticate.'
            return result

        result['cli_installed'] = True

        claude_dir = Path.home() / '.claude'
        if not claude_dir.exists():
            result['message'] = 'Not logged in. Click "Login with Claude" to authenticate.'
            return result

        try:
            # Use a shorter timeout since we have a fallback
            proc = subprocess.run(
                [claude_path, 'auth', 'status'],
                capture_output=True,
                text=True,
                timeout=5,
                env={**os.environ, 'NO_COLOR': '1'}  # Disable colors for parsing
            )

            output = proc.stdout + proc.stderr

            if proc.returncode == 0:
                result['authenticated'] = True
                result['method'] = 'cli'
                result['message'] = 'Authenticated via Claude CLI'

                import re
                for line in output.split('\n'):
                    email_match = re.search(r'[\w\.-]+@[\w\.-]+', line)
                    if email_match:
                        result['email'] = email_match.group(0)
                        break
            else:
                result['message'] = 'Not logged in. Click "Login with Claude" to authenticate.'

        except subprocess.TimeoutExpired:
            # CLI command timed out - this is common in subprocess environments
            # Fall back to checking for credential indicators
            result['check_method'] = 'file_presence'
            result = self._check_cli_auth_by_files(result, claude_dir)

        except Exception as e:
            # On any error, try the file-based fallback
            result['check_method'] = 'file_presence_fallback'
            result = self._check_cli_auth_by_files(result, claude_dir)
            if not result['authenticated']:
                result['message'] = f'Auth check error: {str(e)[:50]}'

        return result

    def _check_cli_auth_by_files(self, result: Dict[str, Any], claude_dir) -> Dict[str, Any]:
        """Fallback auth check by examining Claude config files.

        When `claude auth status` times out, we can infer authentication status
        by checking for files that indicate successful prior authentication.
        The Claude Agent SDK will use these same credentials.
        """
        from pathlib import Path

        # Check for indicators that suggest prior successful authentication:
        # 1. session-env directory with recent files (active sessions)
        # 2. history.jsonl with content (prior usage)
        # 3. stats-cache.json (usage stats require auth)

        session_env = claude_dir / 'session-env'
        history_file = claude_dir / 'history.jsonl'
        stats_cache = claude_dir / 'stats-cache.json'

        has_sessions = session_env.exists() and any(session_env.iterdir())
        has_history = history_file.exists() and history_file.stat().st_size > 0
        has_stats = stats_cache.exists() and stats_cache.stat().st_size > 0

        if has_sessions or has_history or has_stats:
            # Files indicate prior successful authentication
            # The Claude Agent SDK should be able to authenticate
            result['authenticated'] = True
            result['method'] = 'inferred'
            result['message'] = 'Auth detected (CLI check timed out, inferred from config files)'

            self._logger.debug("MatlabBridge", "cli_auth_inferred", {
                "has_sessions": has_sessions,
                "has_history": has_history,
                "has_stats": has_stats,
            })
        else:
            result['message'] = 'No authentication detected. Click "Login with Claude" to authenticate.'

        return result

    def get_auth_info(self) -> Dict[str, Any]:
        """Get comprehensive authentication information."""
        info = {
            'auth_method': self.get_auth_method(),
            'cli_authenticated': False,
            'cli_email': '',
            'has_api_key': False,
            'api_key_masked': '',
            'has_oauth_token': False,
            'oauth_token_masked': ''
        }

        cli_status = self.check_cli_auth_status()
        info['cli_authenticated'] = cli_status['authenticated']
        info['cli_email'] = cli_status['email']

        api_key = os.environ.get('ANTHROPIC_API_KEY', '')
        if api_key:
            info['has_api_key'] = True
            if len(api_key) > 20:
                info['api_key_masked'] = api_key[:13] + '****' + api_key[-4:]
            else:
                info['api_key_masked'] = '****'

        oauth_token = os.environ.get('CLAUDE_CODE_OAUTH_TOKEN', '')
        if oauth_token:
            info['has_oauth_token'] = True
            if len(oauth_token) > 20:
                info['oauth_token_masked'] = oauth_token[:8] + '****' + oauth_token[-4:]
            else:
                info['oauth_token_masked'] = '****'

        return info

    def test_auth_connection(self, make_api_call: bool = True) -> Dict[str, Any]:
        """Test the current authentication configuration.

        This diagnostic method verifies that authentication is properly configured
        and optionally makes a real API call to confirm it works.

        Args:
            make_api_call: If True, makes a minimal API call to test auth

        Returns:
            Dict with:
                - success: bool - Whether auth appears to be working
                - auth_method: str - Current method ('api_key' or 'subscription')
                - env_state: dict - Current environment variable state
                - cli_status: dict - CLI authentication status
                - api_test: dict - Result of API test (if make_api_call=True)
                - diagnosis: str - Human-readable diagnosis
                - recommendations: list - Suggested fixes if issues found
        """
        import time

        result = {
            'success': False,
            'auth_method': self.get_auth_method(),
            'env_state': {
                'ANTHROPIC_API_KEY': bool(os.environ.get('ANTHROPIC_API_KEY')),
                'CLAUDE_CODE_OAUTH_TOKEN': bool(os.environ.get('CLAUDE_CODE_OAUTH_TOKEN')),
                'api_key_length': len(os.environ.get('ANTHROPIC_API_KEY', '')),
                'oauth_token_length': len(os.environ.get('CLAUDE_CODE_OAUTH_TOKEN', '')),
            },
            'cli_status': {},
            'api_test': {
                'performed': False,
                'success': False,
                'response_time_ms': 0,
                'error': '',
                'model_used': '',
            },
            'diagnosis': '',
            'recommendations': [],
        }

        self._logger.info("MatlabBridge", "auth_test_started", {
            "auth_method": result['auth_method'],
            "make_api_call": make_api_call,
            "env_state": result['env_state'],
        })

        # Check CLI status
        cli_status = self.check_cli_auth_status()
        result['cli_status'] = {
            'authenticated': cli_status.get('authenticated', False),
            'email': cli_status.get('email', ''),
            'cli_installed': cli_status.get('cli_installed', False),
            'message': cli_status.get('message', ''),
            'check_method': cli_status.get('check_method', 'unknown'),
        }

        # Analyze current state
        auth_method = result['auth_method']
        has_api_key = result['env_state']['ANTHROPIC_API_KEY']
        has_oauth = result['env_state']['CLAUDE_CODE_OAUTH_TOKEN']
        cli_authenticated = result['cli_status']['authenticated']
        cli_check_method = result['cli_status']['check_method']

        # Diagnose configuration
        if auth_method == 'api_key':
            if has_api_key:
                result['diagnosis'] = 'API Key mode: API key is set in environment'
                if has_oauth:
                    result['recommendations'].append(
                        'OAuth token is also set - this is unnecessary in API key mode'
                    )
            else:
                result['diagnosis'] = 'API Key mode: NO API key found in environment!'
                result['recommendations'].append(
                    'Enter and validate an API key in the Authentication settings'
                )

        elif auth_method == 'subscription':
            if has_oauth:
                result['diagnosis'] = 'Subscription mode: Using OAuth token from environment'
            elif cli_authenticated:
                if cli_check_method == 'inferred':
                    # Auth was inferred from files because CLI command timed out
                    result['diagnosis'] = 'Subscription mode: SDK credentials detected'
                    result['recommendations'].append(
                        'Auth detected via config files (CLI check timed out)'
                    )
                else:
                    result['diagnosis'] = 'Subscription mode: Using CLI-stored credentials'
                    if result['cli_status']['email']:
                        result['recommendations'].append(
                            f'Authenticated as: {result["cli_status"]["email"]}'
                        )
            else:
                result['diagnosis'] = 'Subscription mode: No credentials detected'
                result['recommendations'].append(
                    'Click "Login with Claude" to authenticate via browser'
                )

            if has_api_key:
                result['recommendations'].append(
                    'API key is also set - this will be ignored in subscription mode'
                )

        # Perform API test if requested
        if make_api_call:
            result['api_test']['performed'] = True
            start_time = time.time()

            try:
                # Use a minimal prompt to test auth
                test_prompt = "Say 'Auth test successful' and nothing else."

                self._logger.debug("MatlabBridge", "auth_test_api_call_starting", {
                    "model": self._current_model,
                })

                # We need to make a synchronous call for testing
                # Use the processor to make a quick query
                if not self._processor:
                    self._processor = SessionProcessor(model=self._current_model, extended_context=self._extended_context)

                # Start processor if needed (this is where auth is actually used)
                async def test_query():
                    if not self._processor_running:
                        from .agent import Agent
                        agent_name = Agent.default_name()
                        if agent_name:
                            await self._processor.start(agent_name)
                            self._processor_running = True

                    # Make a minimal query
                    response_text = ""
                    async for content in self._processor.query(test_prompt):
                        if content.get('type') == 'text':
                            response_text += content.get('text', '')
                        # Stop after getting some response
                        if len(response_text) > 10:
                            break
                    return response_text

                response = self._run_in_loop(test_query(), timeout=30.0)

                elapsed_ms = int((time.time() - start_time) * 1000)
                result['api_test']['response_time_ms'] = elapsed_ms
                result['api_test']['success'] = True
                result['api_test']['model_used'] = self._current_model
                result['api_test']['response_preview'] = response[:100] if response else ''

                result['success'] = True
                result['diagnosis'] += f' - API call succeeded ({elapsed_ms}ms)'

                self._logger.info("MatlabBridge", "auth_test_api_success", {
                    "response_time_ms": elapsed_ms,
                    "model": self._current_model,
                    "auth_method": auth_method,
                })

            except Exception as e:
                elapsed_ms = int((time.time() - start_time) * 1000)
                result['api_test']['response_time_ms'] = elapsed_ms
                result['api_test']['error'] = str(e)

                error_str = str(e).lower()

                # Provide specific recommendations based on error
                if 'authentication' in error_str or 'unauthorized' in error_str or '401' in error_str:
                    result['diagnosis'] += ' - API call FAILED: Authentication error!'
                    if auth_method == 'api_key':
                        result['recommendations'].append(
                            'API key may be invalid or expired. Try re-entering it.'
                        )
                    else:
                        result['recommendations'].append(
                            'Subscription auth failed. Try logging in again with "Login with Claude".'
                        )
                elif 'credit' in error_str or 'billing' in error_str or '402' in error_str:
                    result['diagnosis'] += ' - API call FAILED: Billing/credit issue'
                    result['recommendations'].append(
                        'Check your Anthropic account for billing status or credit balance.'
                    )
                elif 'rate' in error_str or '429' in error_str:
                    result['diagnosis'] += ' - API call FAILED: Rate limited'
                    result['recommendations'].append(
                        'Rate limited - wait a moment and try again.'
                    )
                elif 'timeout' in error_str:
                    result['diagnosis'] += ' - API call FAILED: Request timed out'
                    result['recommendations'].append(
                        'Network issue or API is slow. Try again.'
                    )
                else:
                    result['diagnosis'] += f' - API call FAILED: {str(e)[:100]}'
                    result['recommendations'].append(
                        'Check the logs for more details about the error.'
                    )

                self._logger.warn("MatlabBridge", "auth_test_api_failed", {
                    "error": str(e),
                    "error_type": type(e).__name__,
                    "response_time_ms": elapsed_ms,
                    "auth_method": auth_method,
                })

        else:
            # No API call - just report config status
            if auth_method == 'api_key' and has_api_key:
                result['success'] = True
            elif auth_method == 'subscription' and (has_oauth or cli_authenticated):
                result['success'] = True

        self._logger.info("MatlabBridge", "auth_test_complete", {
            "success": result['success'],
            "auth_method": auth_method,
            "diagnosis": result['diagnosis'],
            "recommendations_count": len(result['recommendations']),
        })

        return result

    def start_cli_login(self) -> Dict[str, Any]:
        """Start the Claude CLI login process."""
        import subprocess

        result = {
            'started': False,
            'message': '',
            'installing': False
        }

        claude_path = self._find_claude_cli()

        if not claude_path:
            install_result = self._install_claude_cli()
            if not install_result['success']:
                result['message'] = install_result['message']
                return result

            result['installing'] = True
            result['message'] = install_result['message']
            claude_path = self._find_claude_cli()

        if not claude_path:
            result['message'] = 'CLI not found after installation. Restart MATLAB.'
            return result

        def run_login():
            try:
                subprocess.run([claude_path, 'auth', 'login'], timeout=120)
            except Exception:
                pass

        try:
            thread = threading.Thread(target=run_login, daemon=True)
            thread.start()

            result['started'] = True
            if result['installing']:
                result['message'] = 'Claude CLI installed! Complete authentication in browser.'
            else:
                result['message'] = 'Login started. Complete authentication in browser.'

        except Exception as e:
            result['message'] = f'Error starting login: {str(e)}'

        return result

    def _install_claude_cli(self) -> Dict[str, Any]:
        """Install Claude CLI using the native installer."""
        import subprocess
        import shutil

        result = {'success': False, 'message': ''}

        curl_path = shutil.which('curl')
        if not curl_path:
            result['message'] = 'curl not found. Install manually or use API key.'
            return result

        try:
            proc = subprocess.run(
                ['bash', '-c', 'curl -fsSL https://claude.ai/install.sh | bash'],
                capture_output=True,
                text=True,
                timeout=120
            )

            if proc.returncode == 0:
                result['success'] = True
                result['message'] = 'Claude CLI installed successfully!'
            else:
                result['message'] = f'Installation failed: {proc.stderr[:200]}'

        except subprocess.TimeoutExpired:
            result['message'] = 'Installation timed out.'
        except Exception as e:
            result['message'] = f'Installation error: {str(e)}'

        return result

    # =========================================================================
    # Checkpoint System (Conversation Undo/Redo)
    # =========================================================================

    def _init_checkpoint_system(self) -> None:
        """Initialize checkpoint system storage."""
        if not hasattr(self, '_checkpoints'):
            self._checkpoints: Dict[str, List[Dict[str, Any]]] = {}  # tab_id -> checkpoints
            self._checkpoint_index: Dict[str, int] = {}  # tab_id -> current index
            self._max_checkpoints = 20  # Maximum checkpoints per tab

    def create_checkpoint(
        self,
        tab_id: str,
        label: str = ""
    ) -> Dict[str, Any]:
        """Create a checkpoint of the current conversation state.

        Checkpoints store conversation state at key moments, allowing
        users to "undo" back to a previous state if the AI response
        goes off-track.

        Note: Per user preference, this only stores conversation state,
        not workspace variables or file changes.

        Args:
            tab_id: Tab to checkpoint
            label: Optional label for the checkpoint

        Returns:
            Dict with checkpoint_id and timestamp
        """
        self._init_checkpoint_system()

        try:
            session = self._session_state.get_session(tab_id)
            tab = self._session_state.get_tab(tab_id)
        except SessionError:
            return {"error": "Tab not found", "checkpoint_id": ""}

        # Create checkpoint
        import copy

        # Get messages as JS-compatible dicts for checkpoint storage
        messages_copy = [msg.to_js() for msg in session.messages]

        checkpoint = {
            "id": f"ckpt_{uuid.uuid4().hex[:8]}",
            "timestamp": time.time(),
            "label": label or f"Checkpoint at message {len(session.messages)}",
            "message_count": len(session.messages),
            "messages": messages_copy,
            "agent_name": self.get_current_agent_name(),
            "scroll_position": tab.scroll_position,
        }

        # Initialize tab checkpoint list if needed
        if tab_id not in self._checkpoints:
            self._checkpoints[tab_id] = []
            self._checkpoint_index[tab_id] = -1

        # Truncate any checkpoints after current index (new branch)
        current_idx = self._checkpoint_index[tab_id]
        if current_idx < len(self._checkpoints[tab_id]) - 1:
            self._checkpoints[tab_id] = self._checkpoints[tab_id][:current_idx + 1]

        # Add new checkpoint
        self._checkpoints[tab_id].append(checkpoint)
        self._checkpoint_index[tab_id] = len(self._checkpoints[tab_id]) - 1

        # Enforce max checkpoints (remove oldest)
        while len(self._checkpoints[tab_id]) > self._max_checkpoints:
            self._checkpoints[tab_id].pop(0)
            self._checkpoint_index[tab_id] -= 1

        self._logger.info("MatlabBridge", "checkpoint_created", {
            "tab_id": tab_id,
            "checkpoint_id": checkpoint["id"],
            "message_count": checkpoint["message_count"],
            "total_checkpoints": len(self._checkpoints[tab_id]),
        })

        return {
            "checkpoint_id": checkpoint["id"],
            "timestamp": checkpoint["timestamp"],
            "label": checkpoint["label"],
        }

    def restore_checkpoint(
        self,
        tab_id: str,
        checkpoint_id: str
    ) -> Dict[str, Any]:
        """Restore conversation state to a checkpoint.

        Args:
            tab_id: Tab to restore
            checkpoint_id: ID of checkpoint to restore to

        Returns:
            Dict with success status and restored message count
        """
        self._init_checkpoint_system()

        if tab_id not in self._checkpoints:
            return {"success": False, "error": "No checkpoints for this tab"}

        # Find checkpoint by ID
        checkpoint = None
        checkpoint_idx = -1
        for i, ckpt in enumerate(self._checkpoints[tab_id]):
            if ckpt["id"] == checkpoint_id:
                checkpoint = ckpt
                checkpoint_idx = i
                break

        if not checkpoint:
            return {"success": False, "error": "Checkpoint not found"}

        try:
            session = self._session_state.get_session(tab_id)
            tab = self._session_state.get_tab(tab_id)
        except SessionError:
            return {"success": False, "error": "Tab not found"}

        # Restore state by clearing and re-adding messages
        from .session import message_from_legacy
        session.messages = [message_from_legacy(msg) for msg in checkpoint["messages"]]
        tab.scroll_position = checkpoint.get("scroll_position", 0)

        # Update checkpoint index
        self._checkpoint_index[tab_id] = checkpoint_idx

        self._logger.info("MatlabBridge", "checkpoint_restored", {
            "tab_id": tab_id,
            "checkpoint_id": checkpoint_id,
            "message_count": len(session.messages),
        })

        return {
            "success": True,
            "message_count": len(session.messages),
            "checkpoint_label": checkpoint["label"],
        }

    def undo_checkpoint(self, tab_id: str) -> Dict[str, Any]:
        """Undo to the previous checkpoint.

        Args:
            tab_id: Tab to undo

        Returns:
            Dict with success status and checkpoint info
        """
        self._init_checkpoint_system()

        if tab_id not in self._checkpoints or not self._checkpoints[tab_id]:
            return {"success": False, "error": "No checkpoints available"}

        current_idx = self._checkpoint_index.get(tab_id, -1)
        if current_idx <= 0:
            return {"success": False, "error": "Already at oldest checkpoint"}

        # Go to previous checkpoint
        new_idx = current_idx - 1
        checkpoint = self._checkpoints[tab_id][new_idx]

        return self.restore_checkpoint(tab_id, checkpoint["id"])

    def redo_checkpoint(self, tab_id: str) -> Dict[str, Any]:
        """Redo to the next checkpoint.

        Args:
            tab_id: Tab to redo

        Returns:
            Dict with success status and checkpoint info
        """
        self._init_checkpoint_system()

        if tab_id not in self._checkpoints or not self._checkpoints[tab_id]:
            return {"success": False, "error": "No checkpoints available"}

        current_idx = self._checkpoint_index.get(tab_id, -1)
        max_idx = len(self._checkpoints[tab_id]) - 1

        if current_idx >= max_idx:
            return {"success": False, "error": "Already at newest checkpoint"}

        # Go to next checkpoint
        new_idx = current_idx + 1
        checkpoint = self._checkpoints[tab_id][new_idx]

        return self.restore_checkpoint(tab_id, checkpoint["id"])

    def list_checkpoints(self, tab_id: str) -> List[Dict[str, Any]]:
        """List all checkpoints for a tab.

        Args:
            tab_id: Tab to list checkpoints for

        Returns:
            List of checkpoint info dicts
        """
        self._init_checkpoint_system()

        if tab_id not in self._checkpoints:
            return []

        current_idx = self._checkpoint_index.get(tab_id, -1)

        return [
            {
                "id": ckpt["id"],
                "timestamp": ckpt["timestamp"],
                "label": ckpt["label"],
                "message_count": ckpt["message_count"],
                "is_current": i == current_idx,
            }
            for i, ckpt in enumerate(self._checkpoints[tab_id])
        ]

    def clear_checkpoints(self, tab_id: str) -> bool:
        """Clear all checkpoints for a tab.

        Args:
            tab_id: Tab to clear checkpoints for

        Returns:
            True if checkpoints were cleared
        """
        self._init_checkpoint_system()

        if tab_id in self._checkpoints:
            del self._checkpoints[tab_id]
        if tab_id in self._checkpoint_index:
            del self._checkpoint_index[tab_id]

        return True

    # =========================================================================
    # Intervention System (Plan Mode Execution Intent)
    # =========================================================================

    def get_pending_intervention(self) -> Optional[Dict[str, Any]]:
        """Get pending intervention (e.g., execution intent in Plan mode).

        Returns:
            Intervention dict or None if no intervention pending
        """
        # For now, this is a placeholder for the execution intent detection
        # that would be populated when Plan mode detects code that should
        # be executed but can't in plan mode
        return getattr(self, '_pending_intervention', None)

    def set_pending_intervention(self, intervention: Dict[str, Any]) -> None:
        """Set a pending intervention for the UI to handle.

        Args:
            intervention: Dict with type, message, and other info
        """
        self._pending_intervention = intervention

    def dismiss_intervention(self) -> None:
        """Dismiss the pending intervention."""
        self._pending_intervention = None

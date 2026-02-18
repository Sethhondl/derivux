"""
E2E Agent - Wraps SessionProcessor for headless end-to-end testing.

This agent drives prompts through the real Derivux pipeline:
  agent routing -> Claude API -> tool execution -> MATLAB engine

Unlike StandaloneAgent (which uses Claude CLI in --print mode without
real tools), E2EAgent uses SessionProcessor to get actual tool calls,
agent routing, and MCP tool execution.

Supports two modes:
  - Mock MATLAB: Uses inject_mock_engine() for offline testing
  - Real MATLAB: Uses SubprocessEngineClient for actual MATLAB execution
"""

import logging
import os
from pathlib import Path
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)


class E2EAgent:
    """End-to-end agent wrapping SessionProcessor for evaluation.

    Matches the query_full() interface expected by the Evaluator,
    while driving prompts through the full Derivux processing pipeline.
    """

    def __init__(
        self,
        use_real_matlab: bool = False,
        agent_name: str = "general",
        matlab_session_name: Optional[str] = None,
    ):
        self.use_real_matlab = use_real_matlab
        self.agent_name = agent_name
        self.matlab_session_name = matlab_session_name
        self._processor = None
        self._engine_client = None
        self._mock_engine = None
        self._started = False

    async def start(self) -> None:
        """Initialize the pipeline: register tools, load agents, start processor."""
        from derivux.tool.builtin import register_builtin_tools
        from derivux.agent.registry import Agent
        from derivux.session.processor import SessionProcessor

        # Reset and register tools
        Agent.reset()
        register_builtin_tools()

        # Load agent definitions from project .derivux/agents/
        agents_dir = self._find_agents_dir()
        if agents_dir and agents_dir.exists():
            count = Agent.load(str(agents_dir))
            logger.info(f"E2EAgent: Loaded {count} agents from {agents_dir}")
        else:
            # Fall back to built-in defaults
            from derivux.agent.registry import create_default_agents
            create_default_agents()
            logger.info("E2EAgent: Using default built-in agents")

        # Set up MATLAB engine
        if self.use_real_matlab:
            await self._setup_real_matlab()
        else:
            self._setup_mock_matlab()

        # Create and start SessionProcessor
        self._processor = SessionProcessor()
        await self._processor.start(self.agent_name)
        self._started = True
        logger.info(f"E2EAgent: Started with agent={self.agent_name}, "
                     f"real_matlab={self.use_real_matlab}")

    async def stop(self) -> None:
        """Tear down processor and engine."""
        if self._processor:
            await self._processor.stop()
            self._processor = None

        if self._engine_client:
            await self._engine_client.stop()
            self._engine_client = None

        if not self.use_real_matlab and self._mock_engine:
            from evals.mock_matlab import restore_real_engine
            restore_real_engine()
            self._mock_engine = None

        self._started = False

    async def query_full(self, prompt: str) -> Dict[str, Any]:
        """Send a prompt through the full pipeline and return results.

        Returns a dict matching the evaluator interface:
            {text, images, tool_uses, session_id}

        The key normalization here: SessionProcessor.query_full() returns
        tool_uses as bare strings ["tool_name", ...], but the evaluator
        expects [{"name": "tool_name"}, ...]. We wrap each string.
        """
        if not self._started:
            raise RuntimeError("E2EAgent not started. Call start() first.")

        result = await self._processor.query_full(prompt)

        # Normalize tool_uses: processor returns strings, evaluator expects dicts
        raw_tools = result.get("tool_uses", [])
        normalized_tools = []
        for tool in raw_tools:
            if isinstance(tool, str):
                normalized_tools.append({"name": tool})
            elif isinstance(tool, dict):
                normalized_tools.append(tool)
            else:
                normalized_tools.append({"name": str(tool)})
        result["tool_uses"] = normalized_tools

        return result

    async def cleanup_workspace(self) -> None:
        """Reset MATLAB workspace between test cases.

        In mock mode, resets the mock engine state.
        In real mode, executes 'clear all; close all;' in MATLAB.
        """
        if self.use_real_matlab and self._engine_client:
            await self._engine_client.execute("clear all; close all;")
        elif self._mock_engine:
            self._mock_engine.reset()
            self._mock_engine.connect()

    async def _setup_real_matlab(self) -> None:
        """Connect to a real MATLAB shared session."""
        from derivux.engine.subprocess_client import SubprocessEngineClient

        self._engine_client = SubprocessEngineClient()
        await self._engine_client.start()

        if self.matlab_session_name:
            await self._engine_client.connect(
                session_name=self.matlab_session_name
            )
        else:
            await self._engine_client.connect()

    def _setup_mock_matlab(self) -> None:
        """Inject the mock MATLAB engine for offline testing."""
        from evals.mock_matlab import inject_mock_engine

        self._mock_engine = inject_mock_engine()
        self._mock_engine.connect()

    def _find_agents_dir(self) -> Optional[Path]:
        """Locate the .derivux/agents/ directory.

        Walks up from the evals package to find the project root,
        then looks for .derivux/agents/.
        """
        # Start from the project root (derivux/)
        # evals/ is at python/evals/, project root has .derivux/
        current = Path(__file__).resolve().parent  # python/evals/
        for _ in range(5):
            candidate = current / ".derivux" / "agents"
            if candidate.exists():
                return candidate
            current = current.parent

        # Also check CWD
        cwd_candidate = Path.cwd() / ".derivux" / "agents"
        if cwd_candidate.exists():
            return cwd_candidate

        return None

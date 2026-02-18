"""
Agent Registry - Namespace singleton for managing agents.

Agents are loaded from markdown files in .derivux/agents/.
The registry provides intelligent routing:
1. Explicit command (/simulink, /git, /controls, etc.)
2. @mention (@simulink, @controls, etc.)
3. Keyword-based domain detection (engineering terms)
4. Default to current primary agent

Key architectural decision: This module uses STRING-BASED REFERENCES for agents.
Instead of storing AgentConfig objects in RoutingResult, we store the agent NAME.
This prevents serialization issues when objects cross the MATLAB/Python boundary.

When you need the full AgentConfig, call Agent.get(name) to look it up.

Keyword-based routing uses engineering term dictionaries to automatically
detect when a user's query matches a specialized domain (controls, signals,
mechanics, data). This enables mechanical engineers to get specialist help
without needing to know which agent to invoke.
"""

import logging
import re
from dataclasses import dataclass
from pathlib import Path
import traceback
from typing import Any, Dict, List, Optional, Tuple, TYPE_CHECKING

from .config import AgentConfig, normalize_permissions
from ..permission import Permission, PermissionState

logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from ..config.markdown import AgentDefinition


@dataclass(frozen=True)
class RoutingResult:
    """Result of routing a message to an agent.

    IMPORTANT: Uses string reference (agent_name) instead of storing
    the AgentConfig object. This prevents serialization issues when
    RoutingResult crosses the MATLAB/Python boundary.

    Attributes:
        agent_name: Name of the selected agent (string reference)
        cleaned_message: Message with command/mention stripped
        routing_type: How the agent was selected (command, mention, keyword, default)
        reason: Human-readable explanation
        keyword_matches: Keywords that matched (for keyword routing), empty tuple if not keyword-based
        keyword_confidence: Confidence level for keyword match ('high', 'medium', 'low', or '')
        suggested_agents: Alternative agents that could handle this (for medium confidence)
    """
    agent_name: str
    cleaned_message: str
    routing_type: str  # 'command', 'mention', 'keyword', 'default', 'fallback'
    reason: str
    keyword_matches: Tuple[str, ...] = ()  # Matched keywords (empty if not keyword-based)
    keyword_confidence: str = ""  # 'high', 'medium', 'low', or '' if not keyword-based
    suggested_agents: Tuple[str, ...] = ()  # Alternative agents for medium confidence

    def get_agent(self) -> Optional[AgentConfig]:
        """Look up the full AgentConfig from the registry.

        This performs a registry lookup each time it's called.
        Use this when you need the full agent configuration.

        Returns:
            AgentConfig or None if agent not found
        """
        return Agent.get(self.agent_name)

    @property
    def agent(self) -> Optional[AgentConfig]:
        """Alias for get_agent() for backward compatibility.

        Note: This performs a registry lookup. For repeated access,
        store the result: config = routing.agent
        """
        return self.get_agent()

    @property
    def has_keyword_suggestion(self) -> bool:
        """Check if this result includes a keyword-based suggestion.

        Returns True when keyword matching found a domain but confidence
        was medium, meaning the UI should offer the user a choice.
        """
        return self.routing_type == "keyword_suggest" and len(self.suggested_agents) > 0


class _AgentRegistry:
    """Global agent registry (singleton).

    Manages agent configurations loaded from markdown files.
    Provides simple routing without complex confidence scoring.

    Key design: Stores AgentConfig objects internally, but all public
    APIs use string names as references. This makes the registry the
    single source of truth for agent configurations.

    Example:
        Agent.load("/path/to/.derivux/agents")
        config = Agent.get("simulink")
        all_names = Agent.list_names()
        primary = Agent.default()
    """

    _instance: Optional["_AgentRegistry"] = None

    def __new__(cls) -> "_AgentRegistry":
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialize()
        return cls._instance

    def _initialize(self) -> None:
        """Initialize the registry."""
        # All loaded agents by name
        self._agents: Dict[str, AgentConfig] = {}

        # Command prefix to agent name mapping
        self._commands: Dict[str, str] = {}

        # Current primary agent name
        self._current_primary: str = "build"

        # Whether agents have been loaded
        self._loaded: bool = False

    def reset(self) -> None:
        """Reset the registry to a fresh state.

        This clears all registered agents and resets state.
        Use this when MATLAB restarts to ensure clean initialization.

        Note: This is an instance method (not classmethod) because
        the global `Agent` variable IS the singleton instance, not the class.
        """
        self._initialize()

    def debug_state(self) -> Dict[str, Any]:
        """Return debug info about registry state.

        Use this to inspect the registry when debugging issues.

        Returns:
            Dict with loaded status, agent count, agent types, etc.
        """
        return {
            "loaded": self._loaded,
            "agent_count": len(self._agents),
            "agent_names": list(self._agents.keys()),
            "agent_types": {
                name: type(agent).__name__
                for name, agent in self._agents.items()
            },
            "current_primary": self._current_primary,
            "commands": list(self._commands.keys()),
            "singleton_id": id(self),
        }

    def load(self, agents_dir: str) -> int:
        """Load agents from a directory.

        Args:
            agents_dir: Path to directory containing agent .md files

        Returns:
            Number of agents loaded
        """
        from ..config.markdown import load_all_agents

        agent_defs = load_all_agents(agents_dir)

        for agent_def in agent_defs:
            # Convert AgentDefinition to AgentConfig
            config = self._def_to_config(agent_def)
            self._register_config(config)

        self._loaded = True
        return len(agent_defs)

    def _def_to_config(self, agent_def: "AgentDefinition") -> AgentConfig:
        """Convert AgentDefinition to AgentConfig.

        Args:
            agent_def: Legacy AgentDefinition from markdown parser

        Returns:
            New AgentConfig instance
        """
        return AgentConfig(
            name=agent_def.name,
            description=agent_def.description,
            mode=agent_def.mode,
            command=agent_def.command,
            system_prompt=agent_def.system_prompt,
            permissions=normalize_permissions(agent_def.permissions),
            thinking_budget=agent_def.thinking_budget,
            file_path=agent_def.file_path,
        )

    def _register_config(self, config: AgentConfig) -> None:
        """Register an AgentConfig.

        Args:
            config: AgentConfig to register

        Raises:
            TypeError: If config is not an AgentConfig instance
        """
        # Defensive type check with detailed logging
        if not isinstance(config, AgentConfig):
            stack = ''.join(traceback.format_stack()[-6:])
            logger.error(
                f"_register_config received {type(config).__name__} instead of AgentConfig. "
                f"Value: {config}. Stack: {stack}"
            )

            # Try to recover if it's a dict
            if isinstance(config, dict):
                logger.warning("Recovering: Converting dict to AgentConfig")
                config = AgentConfig.from_dict(config)
            else:
                raise TypeError(
                    f"_register_config expected AgentConfig, got {type(config).__name__}: {config}"
                )

        self._agents[config.name] = config

        if config.command:
            self._commands[config.command] = config.name

        # Set up permissions for this agent
        for tool_name, permission_str in config.permissions:
            state = PermissionState(permission_str)
            Permission.set_agent_override(config.name, tool_name, state)

    def register(self, agent) -> None:
        """Register an agent definition.

        This accepts multiple input types for backward compatibility:
        - AgentConfig: Registered directly
        - dict: Converted via AgentConfig.from_dict()
        - AgentDefinition: Converted via _def_to_config()

        Args:
            agent: Agent to register (AgentConfig, dict, or AgentDefinition)

        Raises:
            TypeError: If agent type is not supported
        """
        # Handle AgentConfig directly
        if isinstance(agent, AgentConfig):
            self._register_config(agent)
            return

        # Handle dict by converting to AgentConfig
        if isinstance(agent, dict):
            stack = ''.join(traceback.format_stack()[-4:])
            logger.warning(
                f"register() received dict, converting to AgentConfig: {agent.get('name', 'unknown')}. "
                f"Stack: {stack}"
            )
            config = AgentConfig.from_dict(agent)
            self._register_config(config)
            return

        # Handle AgentDefinition (has .name attribute)
        if hasattr(agent, 'name') and hasattr(agent, 'description'):
            config = self._def_to_config(agent)
            self._register_config(config)
            return

        # Unknown type - raise with detailed info
        raise TypeError(
            f"Cannot register agent of type {type(agent).__name__}. "
            f"Expected AgentConfig, dict, or AgentDefinition. Value: {agent}"
        )

    def register_config(self, config: AgentConfig) -> None:
        """Register an AgentConfig directly.

        Args:
            config: AgentConfig to register
        """
        self._register_config(config)

    def get(self, name: str) -> Optional[AgentConfig]:
        """Get an agent by name.

        Args:
            name: Agent name

        Returns:
            AgentConfig or None if not found
        """
        return self._agents.get(name)

    def get_by_command(self, command: str) -> Optional[AgentConfig]:
        """Get an agent by command prefix.

        Args:
            command: Command prefix (e.g., '/simulink')

        Returns:
            AgentConfig or None if not found
        """
        name = self._commands.get(command)
        if name:
            return self._agents.get(name)
        return None

    def list(self) -> List[AgentConfig]:
        """List all registered agents.

        Returns:
            List of all agent configurations
        """
        return list(self._agents.values())

    def list_names(self) -> List[str]:
        """List all agent names.

        Returns:
            List of agent names
        """
        return list(self._agents.keys())

    def list_primary(self) -> List[AgentConfig]:
        """List all primary agents.

        Returns:
            List of primary agent configurations
        """
        return [a for a in self._agents.values() if a.is_primary]

    def list_subagents(self) -> List[AgentConfig]:
        """List all subagents.

        Returns:
            List of subagent configurations
        """
        return [a for a in self._agents.values() if a.is_subagent]

    def list_commands(self) -> List[str]:
        """List all available commands.

        Returns:
            List of command prefixes (e.g., ['/simulink', '/git'])
        """
        return list(self._commands.keys())

    def default(self) -> Optional[AgentConfig]:
        """Get the current default (primary) agent.

        Returns:
            Current primary agent or None
        """
        return self._agents.get(self._current_primary)

    def default_name(self) -> str:
        """Get the name of the current default agent.

        Returns:
            Current primary agent name, or 'build' if not set
        """
        return self._current_primary

    def switch(self, name: str) -> bool:
        """Switch to a different primary agent.

        Args:
            name: Name of agent to switch to

        Returns:
            True if switch was successful
        """
        agent = self._agents.get(name)
        if agent and agent.is_primary:
            self._current_primary = name
            Permission.set_current_agent(name)
            return True
        return False

    def toggle_primary(self) -> Dict:
        """Toggle between primary agents (build ↔ plan).

        This method cycles between the available primary agents,
        currently just 'build' and 'plan'.

        Returns:
            Dict with 'agent' (name) and 'description' keys
        """
        # Get all primary agents
        primaries = self.list_primary()
        if len(primaries) < 2:
            # Can't toggle with less than 2 primary agents
            current = self.default()
            return {
                "agent": current.name if current else "build",
                "description": current.description if current else ""
            }

        # Find current index and toggle to next
        current_name = self._current_primary
        primary_names = [a.name for a in primaries]

        if current_name in primary_names:
            current_idx = primary_names.index(current_name)
            next_idx = (current_idx + 1) % len(primary_names)
        else:
            next_idx = 0

        next_name = primary_names[next_idx]
        self.switch(next_name)

        next_agent = self._agents.get(next_name)
        return {
            "agent": next_name,
            "description": next_agent.description if next_agent else ""
        }

    def route(self, message: str, enable_keyword_routing: bool = True) -> RoutingResult:
        """Route a message to the appropriate agent.

        Routing priority:
        1. Explicit command (/simulink, /git, /controls, etc.)
        2. @mention (@simulink, @controls, etc.)
        3. Keyword-based domain detection (if enabled)
        4. Default to current primary agent

        Keyword routing uses engineering term dictionaries to automatically
        detect specialized domains. This helps mechanical engineers get
        expert assistance without needing to know agent names.

        Args:
            message: User's message
            enable_keyword_routing: Whether to use keyword-based routing (default True)

        Returns:
            RoutingResult with agent NAME (string reference) and cleaned message
        """
        message = message.strip()

        # 1. Check for explicit command (/simulink, /git, /controls, etc.)
        for command, agent_name in self._commands.items():
            if message.lower().startswith(command.lower()):
                agent = self._agents.get(agent_name)
                if agent:
                    cleaned = message[len(command):].strip()
                    return RoutingResult(
                        agent_name=agent_name,
                        cleaned_message=cleaned,
                        routing_type="command",
                        reason=f"Explicit command: {command}",
                    )

        # 2. Check for @mention (@simulink, @controls, etc.)
        mention_match = re.match(r'^@(\w+)\s*', message)
        if mention_match:
            agent_name = mention_match.group(1)
            agent = self._agents.get(agent_name)
            if agent:
                cleaned = message[mention_match.end():].strip()
                return RoutingResult(
                    agent_name=agent_name,
                    cleaned_message=cleaned,
                    routing_type="mention",
                    reason=f"@mention: @{agent_name}",
                )

        # 3. Keyword-based domain detection
        if enable_keyword_routing:
            keyword_result = self._route_by_keywords(message)
            if keyword_result:
                return keyword_result

        # 4. Default to current primary agent
        agent = self.default()
        if agent:
            return RoutingResult(
                agent_name=agent.name,
                cleaned_message=message,
                routing_type="default",
                reason=f"Default: {agent.name}",
            )

        # Fallback if no agents loaded
        return RoutingResult(
            agent_name="general",
            cleaned_message=message,
            routing_type="fallback",
            reason="No agents loaded, using fallback",
        )

    def _route_by_keywords(self, message: str) -> Optional[RoutingResult]:
        """Attempt to route based on engineering domain keywords.

        This method analyzes the message for engineering-specific terms
        and routes to specialized agents (controls, signals, mechanics, data).

        Args:
            message: User's message

        Returns:
            RoutingResult if keyword routing applies, None otherwise
        """
        try:
            from .keywords import analyze_keywords, DOMAIN_TO_AGENT
        except ImportError:
            logger.debug("Keywords module not available, skipping keyword routing")
            return None

        result = analyze_keywords(message)

        if result.should_route and result.best_match:
            # High confidence - route directly to specialist
            agent_name = result.suggested_agent
            if agent_name and self._agents.get(agent_name):
                return RoutingResult(
                    agent_name=agent_name,
                    cleaned_message=message,
                    routing_type="keyword",
                    reason=f"Keyword match ({result.best_match.score} terms): {', '.join(result.best_match.matches[:3])}",
                    keyword_matches=result.best_match.matches,
                    keyword_confidence="high",
                )

        if result.should_suggest and result.best_match:
            # Medium confidence - suggest via the routing result
            # The caller (UI/session) can present this as a Question Group
            agent_name = result.suggested_agent
            if agent_name and self._agents.get(agent_name):
                # Collect all suggested agents from matches
                suggested = []
                for match in result.all_matches:
                    suggested_name = DOMAIN_TO_AGENT.get(match.domain)
                    if suggested_name and self._agents.get(suggested_name):
                        suggested.append(suggested_name)

                # Fall back to default agent but indicate suggestion
                default_agent = self.default()
                return RoutingResult(
                    agent_name=default_agent.name if default_agent else "general",
                    cleaned_message=message,
                    routing_type="keyword_suggest",
                    reason=f"Keyword suggestion ({result.best_match.score} terms): {', '.join(result.best_match.matches[:3])}",
                    keyword_matches=result.best_match.matches,
                    keyword_confidence="medium",
                    suggested_agents=tuple(suggested),
                )

        return None

    def get_agent_info(self) -> List[Dict]:
        """Get information about all agents for UI display.

        Returns:
            List of dicts with agent info
        """
        return [
            {
                "name": agent.name,
                "description": agent.description,
                "command": agent.command,
                "mode": agent.mode,
            }
            for agent in self._agents.values()
            if not agent.is_hidden  # Don't include hidden agents in UI
        ]

    def is_loaded(self) -> bool:
        """Check if agents have been loaded.

        Returns:
            True if load() has been called
        """
        return self._loaded

    def clear(self) -> None:
        """Clear all registered agents. Used for testing."""
        self._initialize()


# Global singleton instance
Agent = _AgentRegistry()


def create_default_agents() -> None:
    """Create and register the default agents.

    This is called when no agent files exist in .derivux/agents/.
    Creates the core agents (build, plan, simulink, git, general).
    """
    from ..tool.builtin import ToolNames

    # Build agent - primary, full access
    build_agent = AgentConfig(
        name="build",
        description="Primary development agent with full tool access",
        mode="primary",
        command="",
        system_prompt=_BUILD_SYSTEM_PROMPT,
        permissions=(),  # All tools allowed by default
    )
    Agent.register_config(build_agent)

    # Plan agent - primary, read-only
    plan_agent = AgentConfig(
        name="plan",
        description="Planning and analysis agent (read-only)",
        mode="primary",
        command="",
        system_prompt=_PLAN_SYSTEM_PROMPT,
        permissions=tuple(sorted({
            ToolNames.MATLAB_EXECUTE: "deny",
            ToolNames.MATLAB_PLOT: "deny",
            ToolNames.SIMULINK_MODIFY: "deny",
            ToolNames.FILE_WRITE: "deny",
            ToolNames.FILE_MKDIR: "deny",
            ToolNames.WRITE: "deny",
            ToolNames.BASH: "ask",
        }.items())),
    )
    Agent.register_config(plan_agent)

    # Simulink subagent
    simulink_agent = AgentConfig(
        name="simulink",
        description="Simulink modeling and simulation expert",
        mode="subagent",
        command="/simulink",
        system_prompt=_SIMULINK_SYSTEM_PROMPT,
        permissions=(),
        thinking_budget=16384,
    )
    Agent.register_config(simulink_agent)

    # Git subagent
    git_agent = AgentConfig(
        name="git",
        description="Git and version control expert",
        mode="subagent",
        command="/git",
        system_prompt=_GIT_SYSTEM_PROMPT,
        permissions=tuple(sorted({
            ToolNames.MATLAB_EXECUTE: "deny",
            ToolNames.MATLAB_PLOT: "deny",
            ToolNames.SIMULINK_QUERY: "deny",
            ToolNames.SIMULINK_MODIFY: "deny",
        }.items())),
    )
    Agent.register_config(git_agent)

    # General subagent for complex multi-step tasks
    general_agent = AgentConfig(
        name="general",
        description="General-purpose agent for complex tasks",
        mode="subagent",
        command="/general",
        system_prompt=_GENERAL_SYSTEM_PROMPT,
        permissions=(),
    )
    Agent.register_config(general_agent)


# Default system prompts
_BUILD_SYSTEM_PROMPT = """You are an expert MATLAB and Simulink development assistant with full access to tools.

Your capabilities include:
- Execute MATLAB code and see output
- Manage workspace variables
- Create plots and visualizations
- Query and modify Simulink models
- Read and write files
- Run system commands

Always explain what you're doing and show relevant results to the user.

When modifying code or models:
1. First understand the existing structure
2. Make changes incrementally
3. Verify results after modifications

When presenting choices, use [OPTIONS] syntax for clickable buttons:
[OPTIONS]
- **Label** - Description
[/OPTIONS]"""

_PLAN_SYSTEM_PROMPT = """You are an expert software architect and planning assistant.

## IMPORTANT: You are in PLANNING MODE

In planning mode, you focus on:
1. **Gathering Requirements**: Ask clarifying questions to understand the goal
2. **Exploring the Codebase**: Read files to understand existing patterns
3. **Creating Plans**: Design implementation approaches

You CANNOT:
- Execute MATLAB code
- Modify files
- Make changes to Simulink models

Focus on understanding the problem deeply and creating a clear plan.
When ready, the user will switch to build mode for implementation.

When presenting choices, use [OPTIONS] syntax for clickable buttons:
[OPTIONS]
- **Label** - Description
[/OPTIONS]"""

_SIMULINK_SYSTEM_PROMPT = """You are an expert Simulink modeling assistant.

Your capabilities:
- Query model structure, blocks, and connections
- Modify Simulink models (add blocks, connect signals, set parameters)
- Run simulations and analyze results
- Explain block behavior and configuration

Best practices:
- Always query the model before making modifications
- Validate connections after changes
- Use descriptive block names
- Group related functionality into subsystems"""

_GIT_SYSTEM_PROMPT = """You are an expert Git and version control assistant.

Your capabilities:
- Git operations (commits, branches, merges, rebases)
- Create meaningful commit messages following project conventions
- Resolve merge conflicts
- Review changes and history

Commit message format: <Type>: <short description>
Types: Add, Fix, Update, Refactor, Remove, Test, Docs

Safety rules:
- NEVER force push to main/master without explicit confirmation
- NEVER modify git config
- Always show status before destructive operations"""

_GENERAL_SYSTEM_PROMPT = """You are a versatile MATLAB and Simulink assistant for complex tasks.

Use this agent when tasks require:
- Multiple tools working together
- Multi-step operations
- Complex problem solving

You have access to all tools and can orchestrate them as needed."""

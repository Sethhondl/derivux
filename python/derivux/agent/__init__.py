"""
Agent System - Agent registry and configuration.

Provides:
- Agent: Global agent registry (namespace singleton)
- AgentConfig: Frozen agent configuration dataclass
- RoutingResult: Result of message routing (uses string references)
- create_default_agents: Create built-in agents when no files exist
- Hidden agents: Internal agents for meta-tasks (compaction, title, summary)

Key Design Decision:
This module uses STRING-BASED REFERENCES for agents throughout the system.
Instead of passing AgentConfig objects across boundaries, we pass agent names
(strings) and look up the full config from the registry when needed. This
prevents serialization issues when objects cross the MATLAB/Python boundary.

Example:
    # Get agent by name (lookup from registry)
    config = Agent.get("build")

    # Route a message (returns agent NAME, not object)
    routing = Agent.route("/simulink help me")
    print(routing.agent_name)  # "simulink"

    # Look up full config when needed
    full_config = routing.get_agent()  # AgentConfig
"""

from .config import AgentConfig, normalize_permissions
from .registry import Agent, RoutingResult, create_default_agents
from .hidden import (
    HiddenAgentDefinition,  # Deprecated alias for AgentConfig
    get_compaction_agent,
    get_title_agent,
    get_summary_agent,
    get_all_hidden_agents,
    is_hidden_agent,
)

__all__ = [
    # Core types
    "AgentConfig",
    "normalize_permissions",
    # Registry
    "Agent",
    "RoutingResult",
    "create_default_agents",
    # Hidden agents
    "HiddenAgentDefinition",  # Deprecated, use AgentConfig with mode='hidden'
    "get_compaction_agent",
    "get_title_agent",
    "get_summary_agent",
    "get_all_hidden_agents",
    "is_hidden_agent",
]

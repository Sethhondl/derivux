"""
Hidden Agents - Internal agents for meta-tasks (inspired by OpenCode).

Hidden agents are not exposed to users but handle important background tasks:
- _compaction: Summarizes long conversations to preserve context
- _title: Generates conversation titles for tab display
- _summary: Summarizes code analysis and model state

These agents:
- Have mode='hidden' and don't appear in user-facing lists
- Use the cost-efficient model by default (configurable via model_override)
- Have restricted tool access (typically read-only)
- Run automatically when triggered by the system

Note: This module uses AgentConfig directly instead of a separate
HiddenAgentDefinition class. The mode='hidden' flag distinguishes
hidden agents from primary/subagents.
"""

from typing import List, Optional

from ..config.models import COST_EFFICIENT_MODEL_ID
from .config import AgentConfig, normalize_permissions


# ==============================================================================
# Hidden Agent System Prompts
# ==============================================================================

COMPACTION_SYSTEM_PROMPT = """You are a conversation summarizer. Your task is to create a concise summary of the conversation history that preserves the essential context while reducing token count.

Rules:
1. Preserve key decisions, conclusions, and important facts
2. Keep any code snippets that are referenced later in the conversation
3. Summarize tool outputs but preserve structure names and error messages
4. Note any unresolved questions or pending tasks
5. Keep the summary under {max_tokens} tokens

Format your summary as:
## Context Summary
[High-level overview of what was discussed]

## Key Decisions
- [Decision 1]
- [Decision 2]

## Important Code/Data
```
[Any critical code or data that needs to be preserved]
```

## Pending Items
- [Any unresolved items]
"""

TITLE_SYSTEM_PROMPT = """Generate a short, descriptive title for this conversation.

Rules:
1. Maximum 6 words
2. Focus on the main topic or task
3. Be specific (not "MATLAB Help" but "PID Controller Tuning")
4. Use title case

Return only the title, nothing else."""

SUMMARY_SYSTEM_PROMPT = """Summarize the current state of the code or model being worked on.

Include:
1. What exists (files, functions, models)
2. What was changed
3. Current status (working, broken, in progress)
4. Next steps if any were discussed

Keep the summary focused and technical. Maximum 500 words."""


# ==============================================================================
# Hidden Agent Factory Functions
# ==============================================================================

def create_compaction_agent(max_tokens: int = 2000) -> AgentConfig:
    """Create the compaction agent for summarizing long conversations.

    Args:
        max_tokens: Maximum tokens for the summary output

    Returns:
        AgentConfig for compaction agent
    """
    return AgentConfig(
        name="_compaction",
        description="Summarizes long conversations to preserve context",
        mode="hidden",
        command="",  # No slash command for hidden agents
        system_prompt=COMPACTION_SYSTEM_PROMPT.format(max_tokens=max_tokens),
        permissions=normalize_permissions({
            # Compaction agent is read-only
            "matlab_execute": "deny",
            "matlab_plot": "deny",
            "simulink_modify": "deny",
            "file_write": "deny",
            "file_mkdir": "deny",
            "Write": "deny",
            "Bash": "deny",
        }),
        thinking_budget=0,  # No extended thinking needed
        model_override=COST_EFFICIENT_MODEL_ID,
        max_tokens=max_tokens,
    )


def create_title_agent() -> AgentConfig:
    """Create the title agent for generating conversation titles.

    Returns:
        AgentConfig for title generation
    """
    return AgentConfig(
        name="_title",
        description="Generates conversation titles",
        mode="hidden",
        command="",
        system_prompt=TITLE_SYSTEM_PROMPT,
        permissions=normalize_permissions({
            # Title agent has no tool access
            "matlab_execute": "deny",
            "matlab_plot": "deny",
            "matlab_workspace": "deny",
            "simulink_model": "deny",
            "simulink_capture": "deny",
            "simulink_modify": "deny",
            "file_read": "deny",
            "file_write": "deny",
            "file_mkdir": "deny",
            "file_list": "deny",
            "Read": "deny",
            "Write": "deny",
            "Bash": "deny",
        }),
        thinking_budget=0,
        model_override=COST_EFFICIENT_MODEL_ID,  # Fast model for simple task
        max_tokens=50,  # Titles are short
    )


def create_summary_agent() -> AgentConfig:
    """Create the summary agent for code/model state summaries.

    Returns:
        AgentConfig for summary generation
    """
    return AgentConfig(
        name="_summary",
        description="Summarizes code and model analysis",
        mode="hidden",
        command="",
        system_prompt=SUMMARY_SYSTEM_PROMPT,
        permissions=normalize_permissions({
            # Summary agent is read-only but can read files and workspace
            "matlab_execute": "deny",
            "matlab_plot": "deny",
            "simulink_modify": "deny",
            "file_write": "deny",
            "file_mkdir": "deny",
            "Write": "deny",
            "Bash": "deny",
            # Allow read operations
            "matlab_workspace": "allow",
            "simulink_model": "allow",  # For model queries
            "simulink_capture": "allow",  # For screenshots
            "file_read": "allow",
            "file_list": "allow",
            "Read": "allow",
        }),
        thinking_budget=0,
        model_override=COST_EFFICIENT_MODEL_ID,
        max_tokens=1000,
    )


# ==============================================================================
# Lazy Initialization Singletons
# ==============================================================================

_compaction_agent: Optional[AgentConfig] = None
_title_agent: Optional[AgentConfig] = None
_summary_agent: Optional[AgentConfig] = None


def get_compaction_agent() -> AgentConfig:
    """Get the compaction agent (lazy initialization)."""
    global _compaction_agent
    if _compaction_agent is None:
        _compaction_agent = create_compaction_agent()
    return _compaction_agent


def get_title_agent() -> AgentConfig:
    """Get the title agent (lazy initialization)."""
    global _title_agent
    if _title_agent is None:
        _title_agent = create_title_agent()
    return _title_agent


def get_summary_agent() -> AgentConfig:
    """Get the summary agent (lazy initialization)."""
    global _summary_agent
    if _summary_agent is None:
        _summary_agent = create_summary_agent()
    return _summary_agent


def get_all_hidden_agents() -> List[AgentConfig]:
    """Get all hidden agents.

    Returns:
        List of all hidden agent configurations
    """
    return [
        get_compaction_agent(),
        get_title_agent(),
        get_summary_agent(),
    ]


def is_hidden_agent(agent_name: str) -> bool:
    """Check if an agent name refers to a hidden agent.

    Hidden agents have names starting with underscore.

    Args:
        agent_name: Name to check

    Returns:
        True if this is a hidden agent name
    """
    return agent_name.startswith("_")


# Backward compatibility alias
# Note: HiddenAgentDefinition is deprecated; use AgentConfig with mode='hidden'
HiddenAgentDefinition = AgentConfig

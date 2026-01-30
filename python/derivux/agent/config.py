"""
AgentConfig - Frozen (immutable) dataclass for agent configuration.

This replaces AgentDefinition for internal use. Key differences:
- frozen=True: Immutable, safe for hashing and comparison
- permissions is a tuple of pairs, not a dict (for hashability)
- Designed to safely serialize across MATLAB/Python boundary

The "frozen" pattern is important: once an AgentConfig is created, it cannot
be modified. This prevents subtle bugs where shared references might be
accidentally mutated.
"""

from dataclasses import dataclass, field
from typing import Any, Dict, Optional, Tuple


@dataclass(frozen=True)
class AgentConfig:
    """Frozen agent configuration.

    This dataclass is immutable (frozen=True), making it:
    - Safe to use as dict keys or in sets
    - Safe to share across threads without locks
    - Predictable: no surprising mutations

    The permissions field uses tuple of (tool, state) pairs instead of a dict
    for hashability. Use to_dict() when you need a regular dict.

    Attributes:
        name: Unique agent identifier (used for registry lookups)
        description: Human-readable description for UI display
        mode: Agent mode - 'primary', 'subagent', or 'hidden'
        command: Slash command for invocation (e.g., '/simulink')
        system_prompt: Full system prompt content
        permissions: Tuple of (tool_name, permission_state) pairs
        thinking_budget: Optional extended thinking token budget
        model_override: Optional model to use instead of default
        max_tokens: Maximum response tokens (mainly for hidden agents)
        file_path: Path to source markdown file (if loaded from file)

    Example:
        config = AgentConfig(
            name="build",
            description="Primary development agent",
            mode="primary",
            permissions=(("matlab_execute", "allow"), ("bash", "ask")),
        )

        # Check if primary
        if config.is_primary:
            print(f"{config.name} is a primary agent")

        # Convert to dict for serialization
        data = config.to_dict()
    """

    name: str
    description: str = ""
    mode: str = "subagent"  # 'primary', 'subagent', 'hidden'
    command: str = ""
    system_prompt: str = ""
    permissions: Tuple[Tuple[str, str], ...] = ()  # Frozen tuple of (tool, state) pairs
    thinking_budget: Optional[int] = None
    model_override: Optional[str] = None
    max_tokens: int = 4096
    file_path: Optional[str] = None

    @property
    def is_primary(self) -> bool:
        """Check if this is a primary agent."""
        return self.mode == "primary"

    @property
    def is_subagent(self) -> bool:
        """Check if this is a subagent."""
        return self.mode == "subagent"

    @property
    def is_hidden(self) -> bool:
        """Check if this is a hidden (internal) agent."""
        return self.mode == "hidden"

    @property
    def is_internal(self) -> bool:
        """Alias for is_hidden, for backward compatibility."""
        return self.is_hidden

    def get_permissions_dict(self) -> Dict[str, str]:
        """Get permissions as a regular dict.

        Returns:
            Dict mapping tool names to permission states
        """
        return dict(self.permissions)

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for serialization.

        This is safe to serialize to JSON or pass across the MATLAB boundary.

        Returns:
            Dict representation of this AgentConfig
        """
        return {
            "name": self.name,
            "description": self.description,
            "mode": self.mode,
            "command": self.command,
            "system_prompt": self.system_prompt,
            "permissions": dict(self.permissions),  # Convert back to dict
            "thinking_budget": self.thinking_budget,
            "model_override": self.model_override,
            "max_tokens": self.max_tokens,
            "file_path": self.file_path,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "AgentConfig":
        """Create an AgentConfig from a dictionary.

        This is the inverse of to_dict(). Use this when receiving agent
        config data from serialized sources (files, MATLAB, etc.).

        Args:
            data: Dict with agent config fields

        Returns:
            New AgentConfig instance
        """
        # Convert permissions dict to tuple of pairs
        perms = data.get("permissions", {})
        if isinstance(perms, dict):
            permissions = tuple(sorted(perms.items()))
        elif isinstance(perms, (list, tuple)):
            permissions = tuple(perms)
        else:
            permissions = ()

        return cls(
            name=data.get("name", "unknown"),
            description=data.get("description", ""),
            mode=data.get("mode", "subagent"),
            command=data.get("command", ""),
            system_prompt=data.get("system_prompt", ""),
            permissions=permissions,
            thinking_budget=data.get("thinking_budget"),
            model_override=data.get("model_override"),
            max_tokens=data.get("max_tokens", 4096),
            file_path=data.get("file_path"),
        )

    def with_updates(self, **kwargs) -> "AgentConfig":
        """Create a new AgentConfig with some fields updated.

        Since AgentConfig is frozen, this returns a NEW instance.

        Args:
            **kwargs: Fields to update

        Returns:
            New AgentConfig with updates applied

        Example:
            new_config = config.with_updates(description="Updated description")
        """
        data = self.to_dict()
        data.update(kwargs)
        return AgentConfig.from_dict(data)


def normalize_permissions(
    permissions: Any
) -> Tuple[Tuple[str, str], ...]:
    """Normalize permissions to frozen tuple format.

    Handles various input formats:
    - Dict: {"tool": "allow"} -> (("tool", "allow"),)
    - List of tuples: [("tool", "allow")] -> (("tool", "allow"),)
    - Tuple of tuples: (("tool", "allow"),) -> (("tool", "allow"),)
    - None: () -> ()

    Args:
        permissions: Permissions in any supported format

    Returns:
        Tuple of (tool_name, state) pairs, sorted by tool name
    """
    if permissions is None:
        return ()

    if isinstance(permissions, dict):
        return tuple(sorted(permissions.items()))

    if isinstance(permissions, (list, tuple)):
        # Ensure each item is a tuple
        result = []
        for item in permissions:
            if isinstance(item, (list, tuple)) and len(item) == 2:
                result.append((str(item[0]), str(item[1])))
        return tuple(sorted(result))

    return ()

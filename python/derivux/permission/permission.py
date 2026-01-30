"""
Permission System - Two-tier permission model with enhanced approval cascading.

Permissions cascade in this order (later overrides earlier):
1. Global defaults (from config)
2. Agent-specific overrides (from agent definition)

Global settings (auto_execute, bypass_mode) modify behavior without
changing the underlying permission cascade.

Each permission can be:
- allow: Tool can be used without prompting
- ask: Tool requires user approval before each use
- deny: Tool cannot be used at all

Enhanced Features (inspired by OpenCode):
- Session-scoped approval caching: Approvals can be remembered for the session
- Pattern-based wildcards: e.g., 'matlab_*' approves all MATLAB tools
- "Always" cascading: Persistent approvals that survive restarts

Approval Scopes:
- once: Single use (default)
- session: Lasts until bridge restart
- always: Persists to config file
"""

from dataclasses import dataclass, field
from enum import Enum
from fnmatch import fnmatch
from typing import Any, Callable, Dict, List, Optional, Set
import asyncio
import uuid
import json
import os


@dataclass
class GlobalSettings:
    """Global settings that apply across all agents.

    These settings modify permission behavior without changing the
    underlying permission cascade:
    - auto_execute: When True, ASK permissions become ALLOW
    - bypass_mode: When True, enables dangerous operations in CodeExecutor

    Attributes:
        auto_execute: Auto-approve tools that would normally require ASK
        bypass_mode: Disable CodeExecutor security blocks
    """
    auto_execute: bool = False
    bypass_mode: bool = False


class PermissionState(Enum):
    """Permission state for a tool."""
    ALLOW = "allow"
    ASK = "ask"
    DENY = "deny"


class ApprovalScope(Enum):
    """Scope for approval caching.

    Determines how long an approval remains valid:
    - ONCE: Single use, expires immediately after use
    - SESSION: Lasts until the bridge is restarted
    - ALWAYS: Persisted to config, survives restarts
    """
    ONCE = "once"
    SESSION = "session"
    ALWAYS = "always"


@dataclass
class PermissionRequest:
    """A request for permission approval.

    When a tool has PermissionState.ASK, a request is created and
    passed to the approval callback for user decision.

    Attributes:
        request_id: Unique identifier for this request
        tool_name: Name of the tool requesting permission
        agent_name: Name of the agent making the request
        context: Additional context about the tool usage
        approved: Whether the request was approved (None if pending)
        remember: If approved, whether to remember for future requests (deprecated)
        scope: Approval scope (once, session, always) - replaces remember
        pattern: Optional pattern for wildcard approvals (e.g., "matlab_*")
    """
    request_id: str
    tool_name: str
    agent_name: str
    context: Dict = field(default_factory=dict)
    approved: Optional[bool] = None
    remember: bool = False  # Deprecated, kept for backward compatibility
    scope: ApprovalScope = ApprovalScope.ONCE
    pattern: Optional[str] = None  # For wildcard approvals

    @classmethod
    def create(
        cls,
        tool_name: str,
        agent_name: str = "",
        context: Optional[Dict] = None
    ) -> "PermissionRequest":
        """Create a new permission request.

        Args:
            tool_name: Tool requesting permission
            agent_name: Agent making the request
            context: Additional context

        Returns:
            New PermissionRequest instance
        """
        return cls(
            request_id=str(uuid.uuid4()),
            tool_name=tool_name,
            agent_name=agent_name,
            context=context or {},
        )


class _PermissionRegistry:
    """Global permission registry (singleton).

    Manages permission states for tools with cascading overrides:
    1. Global defaults
    2. Agent-specific permissions

    Global settings (auto_execute, bypass_mode) modify behavior at check time.

    Example:
        Permission.set_default("matlab_execute", PermissionState.ALLOW)
        Permission.set_agent_override("plan", "matlab_execute", PermissionState.DENY)

        state = Permission.check("matlab_execute", agent="build")  # ALLOW
        state = Permission.check("matlab_execute", agent="plan")   # DENY

        # With auto_execute enabled:
        Permission.set_auto_execute(True)
        state = Permission.check("some_tool")  # ASK becomes ALLOW
    """

    _instance: Optional["_PermissionRegistry"] = None

    def __new__(cls) -> "_PermissionRegistry":
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialize()
        return cls._instance

    def _initialize(self) -> None:
        """Initialize the permission registry."""
        # Global default permissions
        self._defaults: Dict[str, PermissionState] = {}

        # Agent-specific overrides: {agent_name: {tool_name: state}}
        self._agent_overrides: Dict[str, Dict[str, PermissionState]] = {}

        # Global settings (replaces runtime overrides)
        self._global_settings: GlobalSettings = GlobalSettings()

        # Current agent name for context
        self._current_agent: str = ""

        # Approval callback for "ask" permissions
        self._approval_callback: Optional[Callable] = None

        # Pending requests
        self._pending_requests: Dict[str, PermissionRequest] = {}

        # Remembered approvals (tool_name -> True means always allow)
        # Deprecated: use session/persistent approvals instead
        self._remembered: Dict[str, bool] = {}

        # Session-scoped approvals (cleared on restart)
        # {tool_name: True} for exact matches
        self._session_approvals: Dict[str, bool] = {}

        # Session-scoped pattern approvals (e.g., "matlab_*")
        self._session_patterns: Set[str] = set()

        # Persistent approvals (saved to config file)
        # Loaded on init, saved when "always" scope is used
        self._persistent_approvals: Dict[str, bool] = {}
        self._persistent_patterns: Set[str] = set()

        # Config file path for persistent approvals
        self._config_dir = os.path.expanduser("~/.derivux")
        self._approvals_file = os.path.join(self._config_dir, "approvals.json")

        # Load persistent approvals
        self._load_persistent_approvals()

    def set_default(self, tool_name: str, state: PermissionState) -> None:
        """Set the global default permission for a tool.

        Args:
            tool_name: Tool to set permission for
            state: Permission state
        """
        self._defaults[tool_name] = state

    def set_defaults_bulk(self, permissions: Dict[str, PermissionState]) -> None:
        """Set multiple default permissions at once.

        Args:
            permissions: Dict mapping tool names to states
        """
        self._defaults.update(permissions)

    def set_agent_override(
        self,
        agent_name: str,
        tool_name: str,
        state: PermissionState
    ) -> None:
        """Set an agent-specific permission override.

        Args:
            agent_name: Agent this override applies to
            tool_name: Tool to override
            state: Permission state for this agent
        """
        if agent_name not in self._agent_overrides:
            self._agent_overrides[agent_name] = {}
        self._agent_overrides[agent_name][tool_name] = state

    def set_agent_overrides_bulk(
        self,
        agent_name: str,
        permissions: Dict[str, PermissionState]
    ) -> None:
        """Set multiple agent-specific overrides at once.

        Args:
            agent_name: Agent these overrides apply to
            permissions: Dict mapping tool names to states
        """
        if agent_name not in self._agent_overrides:
            self._agent_overrides[agent_name] = {}
        self._agent_overrides[agent_name].update(permissions)

    def set_auto_execute(self, enabled: bool) -> None:
        """Set the global auto-execute setting.

        When enabled, ASK permissions are automatically converted to ALLOW.

        Args:
            enabled: True to auto-approve tools, False to require approval
        """
        self._global_settings.auto_execute = enabled

    def set_bypass_mode(self, enabled: bool) -> None:
        """Set the global bypass mode setting.

        When enabled, CodeExecutor security blocks are disabled.

        Args:
            enabled: True to disable security blocks
        """
        self._global_settings.bypass_mode = enabled

    def get_global_settings(self) -> GlobalSettings:
        """Get the current global settings.

        Returns:
            GlobalSettings dataclass with current values
        """
        return self._global_settings

    def is_auto_execute(self) -> bool:
        """Check if auto-execute is enabled.

        Returns:
            True if auto-execute is enabled
        """
        return self._global_settings.auto_execute

    def is_bypass_mode(self) -> bool:
        """Check if bypass mode is enabled.

        Returns:
            True if bypass mode is enabled
        """
        return self._global_settings.bypass_mode

    def set_current_agent(self, agent_name: str) -> None:
        """Set the current agent for permission checks.

        Args:
            agent_name: Name of the current agent
        """
        self._current_agent = agent_name

    def check(
        self,
        tool_name: str,
        agent: Optional[str] = None
    ) -> PermissionState:
        """Check the permission state for a tool.

        Cascading order (later overrides earlier):
        1. Global default (or ALLOW if not set)
        2. Agent-specific override (if exists)

        After cascade, approval caches are checked (in order):
        1. Persistent (always) approvals - exact match and patterns
        2. Session approvals - exact match and patterns
        3. Remembered approvals (legacy, single-use)

        Finally, global settings are applied:
        - If auto_execute is enabled, ASK becomes ALLOW

        Args:
            tool_name: Tool to check
            agent: Agent name (uses current agent if not specified)

        Returns:
            PermissionState for this tool/agent combination
        """
        agent_name = agent or self._current_agent

        # Start with default (ALLOW if not specified)
        state = self._defaults.get(tool_name, PermissionState.ALLOW)

        # Apply agent override if exists
        if agent_name and agent_name in self._agent_overrides:
            agent_perms = self._agent_overrides[agent_name]
            if tool_name in agent_perms:
                state = agent_perms[tool_name]

        # For ASK state, check approval caches
        if state == PermissionState.ASK:
            # Check persistent (always) approvals first
            if self._check_persistent_approval(tool_name):
                state = PermissionState.ALLOW

            # Check session approvals
            elif self._check_session_approval(tool_name):
                state = PermissionState.ALLOW

            # Check legacy remembered approvals (backward compatibility)
            elif self._remembered.get(tool_name):
                state = PermissionState.ALLOW

        # Apply auto_execute setting: ASK becomes ALLOW
        if state == PermissionState.ASK and self._global_settings.auto_execute:
            state = PermissionState.ALLOW

        return state

    def is_allowed(
        self,
        tool_name: str,
        agent: Optional[str] = None
    ) -> bool:
        """Check if a tool is currently allowed.

        Args:
            tool_name: Tool to check
            agent: Agent name (uses current agent if not specified)

        Returns:
            True if tool is allowed (permission is ALLOW)
        """
        return self.check(tool_name, agent) == PermissionState.ALLOW

    def is_denied(
        self,
        tool_name: str,
        agent: Optional[str] = None
    ) -> bool:
        """Check if a tool is denied.

        Args:
            tool_name: Tool to check
            agent: Agent name (uses current agent if not specified)

        Returns:
            True if tool is denied
        """
        return self.check(tool_name, agent) == PermissionState.DENY

    def needs_approval(
        self,
        tool_name: str,
        agent: Optional[str] = None
    ) -> bool:
        """Check if a tool requires approval.

        Args:
            tool_name: Tool to check
            agent: Agent name (uses current agent if not specified)

        Returns:
            True if tool requires approval (permission is ASK)
        """
        return self.check(tool_name, agent) == PermissionState.ASK

    def set_approval_callback(
        self,
        callback: Callable[[PermissionRequest], None]
    ) -> None:
        """Set the callback for approval requests.

        The callback receives a PermissionRequest and should update
        its `approved` field when the user responds.

        Args:
            callback: Function to call when approval is needed
        """
        self._approval_callback = callback

    async def request_approval(
        self,
        tool_name: str,
        agent_name: str = "",
        context: Optional[Dict] = None
    ) -> bool:
        """Request approval for a tool.

        Creates a PermissionRequest and waits for approval via callback.
        When approved, the approval is cached according to the scope
        specified in the response.

        Args:
            tool_name: Tool requesting approval
            agent_name: Agent making the request
            context: Additional context for the request

        Returns:
            True if approved, False if denied
        """
        request = PermissionRequest.create(tool_name, agent_name, context)
        self._pending_requests[request.request_id] = request

        # Call approval callback if set
        if self._approval_callback:
            self._approval_callback(request)

            # Wait for approval (poll for response)
            for _ in range(300):  # 30 second timeout
                if request.approved is not None:
                    break
                await asyncio.sleep(0.1)

        # Clean up and return result
        self._pending_requests.pop(request.request_id, None)

        if request.approved:
            # Apply cascading approval based on scope
            if request.pattern:
                # Pattern-based approval
                self.approve_with_cascade(
                    tool_name,
                    scope=request.scope,
                    pattern=request.pattern
                )
            elif request.scope != ApprovalScope.ONCE:
                # Non-pattern approval with session/always scope
                self.approve_with_cascade(
                    tool_name,
                    scope=request.scope
                )
            elif request.remember:
                # Legacy backward compatibility
                self._remembered[tool_name] = True

        return request.approved or False

    def approve(
        self,
        request_id: str,
        remember: bool = False,
        scope: ApprovalScope = ApprovalScope.ONCE,
        pattern: Optional[str] = None
    ) -> bool:
        """Approve a pending permission request.

        Args:
            request_id: ID of the request to approve
            remember: If True, remember this approval (deprecated, use scope)
            scope: Approval scope (once, session, always)
            pattern: Optional pattern for wildcard approval

        Returns:
            True if request was found and approved
        """
        request = self._pending_requests.get(request_id)
        if request:
            request.approved = True
            request.remember = remember  # Backward compatibility
            request.scope = scope
            request.pattern = pattern
            return True
        return False

    def deny(self, request_id: str) -> bool:
        """Deny a pending permission request.

        Args:
            request_id: ID of the request to deny

        Returns:
            True if request was found and denied
        """
        request = self._pending_requests.get(request_id)
        if request:
            request.approved = False
            return True
        return False

    def get_allowed_tools(
        self,
        agent: Optional[str] = None,
        all_tools: Optional[List[str]] = None
    ) -> List[str]:
        """Get list of allowed tools for an agent.

        Args:
            agent: Agent name (uses current agent if not specified)
            all_tools: List of all tool names to check. If None, returns
                      tools from defaults only.

        Returns:
            List of tool names that are allowed
        """
        tools_to_check = all_tools or list(self._defaults.keys())
        return [
            tool for tool in tools_to_check
            if self.check(tool, agent) == PermissionState.ALLOW
        ]

    def get_denied_tools(
        self,
        agent: Optional[str] = None,
        all_tools: Optional[List[str]] = None
    ) -> List[str]:
        """Get list of denied tools for an agent.

        Args:
            agent: Agent name (uses current agent if not specified)
            all_tools: List of all tool names to check

        Returns:
            List of tool names that are denied
        """
        tools_to_check = all_tools or list(self._defaults.keys())
        return [
            tool for tool in tools_to_check
            if self.check(tool, agent) == PermissionState.DENY
        ]

    def clear_remembered(self) -> None:
        """Clear all remembered approvals."""
        self._remembered.clear()

    def clear_session_approvals(self) -> None:
        """Clear session-scoped approvals (not persistent ones)."""
        self._session_approvals.clear()
        self._session_patterns.clear()

    def clear(self) -> None:
        """Clear all permissions. Used for testing."""
        self._initialize()

    # =========================================================================
    # Enhanced Approval Cascading (inspired by OpenCode)
    # =========================================================================

    def approve_with_cascade(
        self,
        tool_name: str,
        scope: ApprovalScope = ApprovalScope.SESSION,
        pattern: Optional[str] = None
    ) -> None:
        """Approve a tool with specified scope and optional pattern.

        This is the primary method for granting approvals with different
        persistence levels. When a pattern is provided, it applies to all
        matching tools (e.g., "matlab_*" approves matlab_execute, matlab_plot, etc.)

        Args:
            tool_name: Exact tool name to approve (ignored if pattern provided)
            scope: How long the approval lasts (once, session, always)
            pattern: Optional wildcard pattern (e.g., "matlab_*", "*_execute")

        Example:
            # Approve all MATLAB tools for this session
            Permission.approve_with_cascade("", ApprovalScope.SESSION, "matlab_*")

            # Approve a single tool persistently
            Permission.approve_with_cascade("bash", ApprovalScope.ALWAYS)
        """
        if pattern:
            # Pattern-based approval
            if scope == ApprovalScope.SESSION:
                self._session_patterns.add(pattern)
            elif scope == ApprovalScope.ALWAYS:
                self._persistent_patterns.add(pattern)
                self._save_persistent_approvals()
            # ONCE scope doesn't make sense for patterns
        else:
            # Exact tool name approval
            if scope == ApprovalScope.ONCE:
                # Single use - handled by the remembered dict (backward compat)
                self._remembered[tool_name] = True
            elif scope == ApprovalScope.SESSION:
                self._session_approvals[tool_name] = True
            elif scope == ApprovalScope.ALWAYS:
                self._persistent_approvals[tool_name] = True
                self._save_persistent_approvals()

    def revoke_approval(
        self,
        tool_name: str,
        scope: Optional[ApprovalScope] = None,
        pattern: Optional[str] = None
    ) -> None:
        """Revoke an approval for a tool or pattern.

        Args:
            tool_name: Tool name to revoke (ignored if pattern provided)
            scope: Specific scope to revoke from (None = all scopes)
            pattern: Optional pattern to revoke
        """
        if pattern:
            if scope is None or scope == ApprovalScope.SESSION:
                self._session_patterns.discard(pattern)
            if scope is None or scope == ApprovalScope.ALWAYS:
                self._persistent_patterns.discard(pattern)
                self._save_persistent_approvals()
        else:
            if scope is None or scope == ApprovalScope.ONCE:
                self._remembered.pop(tool_name, None)
            if scope is None or scope == ApprovalScope.SESSION:
                self._session_approvals.pop(tool_name, None)
            if scope is None or scope == ApprovalScope.ALWAYS:
                self._persistent_approvals.pop(tool_name, None)
                self._save_persistent_approvals()

    def _check_session_approval(self, tool_name: str) -> bool:
        """Check if a tool has session-scoped approval.

        Args:
            tool_name: Tool to check

        Returns:
            True if tool is approved for this session
        """
        # Check exact match
        if self._session_approvals.get(tool_name):
            return True

        # Check patterns
        return self._check_pattern_match(tool_name, self._session_patterns)

    def _check_persistent_approval(self, tool_name: str) -> bool:
        """Check if a tool has persistent (always) approval.

        Args:
            tool_name: Tool to check

        Returns:
            True if tool has persistent approval
        """
        # Check exact match
        if self._persistent_approvals.get(tool_name):
            return True

        # Check patterns
        return self._check_pattern_match(tool_name, self._persistent_patterns)

    def _check_pattern_match(self, tool_name: str, patterns: Set[str]) -> bool:
        """Check if tool name matches any pattern in the set.

        Uses fnmatch-style patterns:
        - * matches everything
        - ? matches any single character
        - [seq] matches any character in seq
        - [!seq] matches any character not in seq

        Args:
            tool_name: Tool name to check
            patterns: Set of patterns to match against

        Returns:
            True if tool name matches any pattern
        """
        for pattern in patterns:
            if fnmatch(tool_name, pattern):
                return True
        return False

    def _load_persistent_approvals(self) -> None:
        """Load persistent approvals from config file."""
        if not os.path.exists(self._approvals_file):
            return

        try:
            with open(self._approvals_file, "r") as f:
                data = json.load(f)

            # Load exact approvals
            self._persistent_approvals = data.get("approvals", {})

            # Load patterns
            self._persistent_patterns = set(data.get("patterns", []))

        except (json.JSONDecodeError, IOError):
            # Invalid or inaccessible file - start fresh
            pass

    def _save_persistent_approvals(self) -> None:
        """Save persistent approvals to config file."""
        # Ensure config directory exists
        os.makedirs(self._config_dir, exist_ok=True)

        data = {
            "approvals": self._persistent_approvals,
            "patterns": list(self._persistent_patterns),
        }

        try:
            with open(self._approvals_file, "w") as f:
                json.dump(data, f, indent=2)
        except IOError:
            # Can't save - silently fail (approvals still work for session)
            pass

    def get_approval_status(self, tool_name: str) -> Dict[str, bool]:
        """Get detailed approval status for a tool.

        Useful for debugging and UI display.

        Args:
            tool_name: Tool to check

        Returns:
            Dict with keys: remembered, session, session_pattern,
            persistent, persistent_pattern, effective
        """
        session_pattern = self._check_pattern_match(tool_name, self._session_patterns)
        persistent_pattern = self._check_pattern_match(tool_name, self._persistent_patterns)

        return {
            "remembered": self._remembered.get(tool_name, False),
            "session": self._session_approvals.get(tool_name, False),
            "session_pattern": session_pattern,
            "persistent": self._persistent_approvals.get(tool_name, False),
            "persistent_pattern": persistent_pattern,
            "effective": (
                self._remembered.get(tool_name, False) or
                self._session_approvals.get(tool_name, False) or
                session_pattern or
                self._persistent_approvals.get(tool_name, False) or
                persistent_pattern
            ),
        }

    def list_approvals(self) -> Dict[str, Any]:
        """List all current approvals for debugging/UI.

        Returns:
            Dict with keys: session_tools, session_patterns,
            persistent_tools, persistent_patterns
        """
        return {
            "session_tools": list(self._session_approvals.keys()),
            "session_patterns": list(self._session_patterns),
            "persistent_tools": list(self._persistent_approvals.keys()),
            "persistent_patterns": list(self._persistent_patterns),
        }


# Global singleton instance
Permission = _PermissionRegistry()


def configure_permissions_for_mode(mode: str) -> None:
    """DEPRECATED: Configure permissions for an execution mode.

    This function is kept for backward compatibility during migration.
    The new architecture uses agent-based permissions with global settings.

    New approach:
    - Use Agent.switch('build') or Agent.switch('plan') for agent switching
    - Use Permission.set_auto_execute(True/False) for auto-execute toggle
    - Use Permission.set_bypass_mode(True/False) for bypass toggle

    Args:
        mode: Execution mode ('plan', 'prompt', 'auto', 'bypass')
    """
    import warnings
    warnings.warn(
        "configure_permissions_for_mode is deprecated. "
        "Use agent switching and global settings instead.",
        DeprecationWarning,
        stacklevel=2
    )

    # Map old modes to new architecture
    if mode == "plan":
        # Plan agent has its own permission restrictions
        Permission.set_auto_execute(False)
        Permission.set_bypass_mode(False)

    elif mode == "prompt":
        # Normal mode: no auto-execute, no bypass
        Permission.set_auto_execute(False)
        Permission.set_bypass_mode(False)

    elif mode == "auto":
        # Auto mode: enable auto-execute
        Permission.set_auto_execute(True)
        Permission.set_bypass_mode(False)

    elif mode == "bypass":
        # Bypass mode: enable both
        Permission.set_auto_execute(True)
        Permission.set_bypass_mode(True)

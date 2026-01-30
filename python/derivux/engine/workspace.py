"""MATLAB workspace management and tracking.

Provides workspace state tracking including:
- Snapshot/diff of workspace variables
- Cleanup of temporary variables
- Workspace backup/restore
- Change detection between operations

This enables Claude to understand what changed after code execution
and to provide meaningful feedback about created/modified variables.
"""

import asyncio
import logging
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Any
from datetime import datetime

from .executor import MatlabExecutor
from .errors import MatlabWorkspaceError

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class VariableInfo:
    """Information about a MATLAB workspace variable.

    Frozen dataclass for immutable comparisons.
    """
    name: str
    class_name: str
    size: str  # e.g., "[3 3]"
    bytes: int
    is_complex: bool = False
    is_sparse: bool = False

    @property
    def size_tuple(self) -> tuple:
        """Parse size string to tuple."""
        try:
            # Parse "[3 3]" -> (3, 3)
            clean = self.size.strip('[]')
            return tuple(int(x) for x in clean.split())
        except (ValueError, AttributeError):
            return ()

    @property
    def is_scalar(self) -> bool:
        """Check if variable is a scalar."""
        return self.size_tuple == (1, 1)

    @property
    def is_vector(self) -> bool:
        """Check if variable is a vector."""
        dims = self.size_tuple
        return len(dims) == 2 and (dims[0] == 1 or dims[1] == 1)

    @property
    def is_matrix(self) -> bool:
        """Check if variable is a 2D matrix."""
        dims = self.size_tuple
        return len(dims) == 2 and dims[0] > 1 and dims[1] > 1

    def __eq__(self, other):
        if not isinstance(other, VariableInfo):
            return False
        # Compare by name, class, and size (not bytes, which may vary)
        return (self.name == other.name and
                self.class_name == other.class_name and
                self.size == other.size)


@dataclass
class WorkspaceChanges:
    """Changes detected between workspace snapshots."""
    added: List[VariableInfo] = field(default_factory=list)
    removed: List[str] = field(default_factory=list)
    modified: List[VariableInfo] = field(default_factory=list)
    unchanged: List[str] = field(default_factory=list)

    @property
    def has_changes(self) -> bool:
        """Check if any changes occurred."""
        return bool(self.added or self.removed or self.modified)

    def summary(self) -> str:
        """Generate a human-readable summary."""
        parts = []

        if self.added:
            names = [v.name for v in self.added]
            parts.append(f"Created: {', '.join(names)}")

        if self.modified:
            names = [v.name for v in self.modified]
            parts.append(f"Modified: {', '.join(names)}")

        if self.removed:
            parts.append(f"Removed: {', '.join(self.removed)}")

        return "; ".join(parts) if parts else "No changes"


class WorkspaceManager:
    """Manages MATLAB workspace state and tracking.

    Provides:
    - Snapshot capture for before/after comparison
    - Change detection (what variables changed)
    - Temporary variable cleanup
    - Workspace backup/restore

    Example:
        manager = WorkspaceManager(executor)

        # Take initial snapshot
        await manager.take_snapshot()

        # Execute some code
        await executor.eval("x = magic(3); y = rand(5);")

        # Get changes
        changes = await manager.get_changes()
        print(changes.summary())  # "Created: x, y"
    """

    # Prefix for Derivux temporary variables (excluded from user snapshots)
    TEMP_PREFIX = "__derivux_"

    def __init__(self, executor: MatlabExecutor):
        """Initialize with a MatlabExecutor.

        Args:
            executor: MatlabExecutor instance for MATLAB access
        """
        self._executor = executor
        self._snapshot: Dict[str, VariableInfo] = {}
        self._temp_vars: Set[str] = set()
        self._snapshot_time: Optional[datetime] = None

    async def take_snapshot(self) -> Dict[str, VariableInfo]:
        """Capture current workspace state.

        Returns:
            Dict mapping variable names to VariableInfo
        """
        result = await self._executor.eval("""
            __derivux_vars__ = whos;
            __derivux_output__ = '';
            for __i__ = 1:length(__derivux_vars__)
                __v__ = __derivux_vars__(__i__);
                __derivux_output__ = [__derivux_output__ sprintf('%s|%s|%s|%d|%d|%d\\n', ...
                    __v__.name, __v__.class, mat2str(__v__.size), __v__.bytes, ...
                    __v__.complex, __v__.sparse)];
            end
            disp(__derivux_output__);
            clear __derivux_vars__ __derivux_output__ __i__ __v__;
        """, capture_output=True)

        self._snapshot = {}
        self._snapshot_time = datetime.now()

        for line in result.strip().split('\n'):
            if '|' in line:
                parts = line.strip().split('|')
                if len(parts) >= 6:
                    name = parts[0]
                    # Skip our internal temp variables
                    if not name.startswith(self.TEMP_PREFIX):
                        self._snapshot[name] = VariableInfo(
                            name=name,
                            class_name=parts[1],
                            size=parts[2],
                            bytes=int(parts[3]),
                            is_complex=parts[4] == '1',
                            is_sparse=parts[5] == '1'
                        )

        logger.debug(f"Snapshot captured: {len(self._snapshot)} variables")
        return self._snapshot

    async def get_changes(self) -> WorkspaceChanges:
        """Get changes since last snapshot.

        Returns:
            WorkspaceChanges with added, removed, modified, unchanged lists
        """
        old_snapshot = self._snapshot
        current = await self.take_snapshot()

        old_names = set(old_snapshot.keys())
        new_names = set(current.keys())

        changes = WorkspaceChanges(
            added=[current[name] for name in (new_names - old_names)],
            removed=list(old_names - new_names),
            modified=[
                current[name]
                for name in (old_names & new_names)
                if current[name] != old_snapshot[name]
            ],
            unchanged=[
                name
                for name in (old_names & new_names)
                if current[name] == old_snapshot[name]
            ]
        )

        if changes.has_changes:
            logger.debug(f"Workspace changes: {changes.summary()}")

        return changes

    async def get_variable_value(
        self,
        name: str,
        max_display_size: int = 1000
    ) -> str:
        """Get a formatted string representation of a variable.

        Args:
            name: Variable name
            max_display_size: Max characters in output

        Returns:
            Formatted string representation
        """
        # First check if variable exists
        result = await self._executor.eval(f"""
            if exist('{name}', 'var')
                __derivux_v__ = {name};
                __derivux_info__ = whos('{name}');
                disp(['Type: ' class(__derivux_v__)]);
                disp(['Size: ' mat2str(__derivux_info__.size)]);
                disp(['Bytes: ' num2str(__derivux_info__.bytes)]);
                disp('---');
                % Display value (may be truncated)
                if __derivux_info__.bytes < 10000
                    disp(__derivux_v__);
                else
                    disp('[Value too large to display]');
                end
                clear __derivux_v__ __derivux_info__;
            else
                disp(['Variable ''' '{name}' ''' not found']);
            end
        """, capture_output=True)

        # Truncate if needed
        if len(result) > max_display_size:
            result = result[:max_display_size] + "\n... [output truncated]"

        return result

    async def clear_variables(self, names: List[str]) -> None:
        """Clear specific variables from workspace.

        Args:
            names: List of variable names to clear
        """
        if not names:
            return

        # Validate names to prevent injection
        safe_names = [n for n in names if self._executor.validate_identifier(n)]
        if safe_names:
            var_list = ' '.join(safe_names)
            await self._executor.eval(f"clear {var_list};", capture_output=False)
            logger.debug(f"Cleared variables: {safe_names}")

    async def cleanup_temp_vars(self) -> int:
        """Clean up any temporary variables created by Derivux.

        Returns:
            Number of variables cleaned up
        """
        # Find all our temp variables
        result = await self._executor.eval("""
            __derivux_temp_list__ = who('-regexp', '^__derivux_');
            for __i__ = 1:length(__derivux_temp_list__)
                evalin('base', ['clear ' __derivux_temp_list__{__i__}]);
            end
            disp(num2str(length(__derivux_temp_list__)));
            clear __derivux_temp_list__ __i__;
        """, capture_output=True)

        try:
            count = int(result.strip())
        except ValueError:
            count = 0

        if count > 0:
            logger.debug(f"Cleaned up {count} temporary variables")

        self._temp_vars.clear()
        return count

    async def register_temp_var(self, name: str) -> None:
        """Register a variable as temporary (for later cleanup).

        Args:
            name: Variable name (should start with TEMP_PREFIX)
        """
        self._temp_vars.add(name)

    async def save_backup(
        self,
        path: str = ".derivux_workspace_backup.mat"
    ) -> None:
        """Save workspace to a .mat file for recovery.

        Args:
            path: File path for backup
        """
        safe_path = self._executor.escape_path(path)
        await self._executor.eval(
            f"save({safe_path});",
            capture_output=False
        )
        logger.info(f"Workspace saved to {path}")

    async def restore_backup(
        self,
        path: str = ".derivux_workspace_backup.mat"
    ) -> None:
        """Restore workspace from a .mat file.

        Args:
            path: File path to restore from
        """
        safe_path = self._executor.escape_path(path)
        await self._executor.eval(
            f"load({safe_path});",
            capture_output=False
        )
        logger.info(f"Workspace restored from {path}")

    def format_workspace_summary(self) -> str:
        """Format current snapshot as a readable summary.

        Returns:
            Formatted string showing all variables
        """
        if not self._snapshot:
            return "Workspace is empty"

        lines = ["Current workspace:"]
        lines.append("-" * 50)
        lines.append(f"{'Name':<20} {'Type':<15} {'Size':<15}")
        lines.append("-" * 50)

        for name, info in sorted(self._snapshot.items()):
            lines.append(f"{name:<20} {info.class_name:<15} {info.size:<15}")

        lines.append("-" * 50)
        lines.append(f"Total: {len(self._snapshot)} variables")

        return "\n".join(lines)

    async def get_workspace_for_display(
        self,
        include_values: bool = False,
        max_vars: int = 50
    ) -> List[Dict[str, Any]]:
        """Get workspace data formatted for UI display.

        Args:
            include_values: Whether to include variable values
            max_vars: Maximum number of variables to return

        Returns:
            List of dicts with variable information
        """
        await self.take_snapshot()

        result = []
        for name, info in sorted(self._snapshot.items())[:max_vars]:
            var_data = {
                'name': name,
                'type': info.class_name,
                'size': info.size,
                'bytes': info.bytes,
                'is_scalar': info.is_scalar,
                'is_vector': info.is_vector,
                'is_matrix': info.is_matrix,
            }

            if include_values and info.bytes < 1000:
                try:
                    val = await self._executor.get_variable(name)
                    var_data['value'] = str(val)
                except Exception:
                    var_data['value'] = '<error reading value>'

            result.append(var_data)

        return result

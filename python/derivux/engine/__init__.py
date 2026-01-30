"""MATLAB Engine integration module.

Provides async execution, connection pooling, and workspace management
for MATLAB operations:

- MatlabExecutor: Async code execution with timeout
- MatlabEnginePool: Connection pooling for concurrent operations
- WorkspaceManager: Workspace state tracking and change detection

Example:
    from derivux.engine import initialize_pool, get_engine_pool

    # Initialize on startup
    await initialize_pool(pool_size=2)

    # Use the pool
    pool = get_engine_pool()
    async with pool.acquire() as executor:
        result = await executor.eval("magic(3)")
        workspace = WorkspaceManager(executor)
        changes = await workspace.get_changes()

    # Shutdown on exit
    await shutdown_pool()
"""

from .errors import (
    # Base
    MatlabError,
    # Execution errors
    MatlabExecutionError,
    MatlabTimeoutError,
    MatlabConnectionError,
    MatlabWorkspaceError,
    MatlabEngineNotAvailableError,
    MatlabPathError,
    # Simulink errors
    SimulinkError,
    SimulinkModelNotFoundError,
    SimulinkModelLoadError,
    SimulinkBlockNotFoundError,
    SimulinkSimulationError,
    SimulinkExportError,
)

from .executor import (
    MatlabExecutor,
    ExecutionResult,
    MATLAB_AVAILABLE,
    set_headless_mode,
    get_headless_mode,
)

from .manager import (
    MatlabEnginePool,
    PooledEngine,
    get_engine_pool,
    initialize_pool,
    shutdown_pool,
    reset_pool,
)

from .workspace import (
    WorkspaceManager,
    VariableInfo,
    WorkspaceChanges,
)

__all__ = [
    # Errors
    "MatlabError",
    "MatlabExecutionError",
    "MatlabTimeoutError",
    "MatlabConnectionError",
    "MatlabWorkspaceError",
    "MatlabEngineNotAvailableError",
    "MatlabPathError",
    "SimulinkError",
    "SimulinkModelNotFoundError",
    "SimulinkModelLoadError",
    "SimulinkBlockNotFoundError",
    "SimulinkSimulationError",
    "SimulinkExportError",
    # Executor
    "MatlabExecutor",
    "ExecutionResult",
    "MATLAB_AVAILABLE",
    # Pool
    "MatlabEnginePool",
    "PooledEngine",
    "get_engine_pool",
    "initialize_pool",
    "shutdown_pool",
    "reset_pool",
    # Workspace
    "WorkspaceManager",
    "VariableInfo",
    "WorkspaceChanges",
]

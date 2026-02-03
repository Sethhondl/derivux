"""MATLAB Engine integration module.

Provides subprocess-based MATLAB execution to avoid deadlock when
Python runs inside MATLAB (via the bridge).

Architecture:
    - SubprocessEngineClient: Communicates with worker process via pipes
    - worker.py: Separate Python process that connects to MATLAB engine

Example:
    from derivux.engine.subprocess_client import (
        get_subprocess_client,
        initialize_subprocess_engine,
    )

    # Initialize subprocess connection to MATLAB
    await initialize_subprocess_engine()

    # Execute code
    client = get_subprocess_client()
    result = await client.execute("magic(3)")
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

from .subprocess_client import (
    SubprocessEngineClient,
    ExecutionResult,
    get_subprocess_client,
    initialize_subprocess_engine,
    shutdown_subprocess_engine,
    restart_subprocess_engine,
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
    # Subprocess client
    "SubprocessEngineClient",
    "ExecutionResult",
    "get_subprocess_client",
    "initialize_subprocess_engine",
    "shutdown_subprocess_engine",
    "restart_subprocess_engine",
]

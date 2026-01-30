"""MATLAB Engine-specific error types.

These errors provide clear, actionable information about what went wrong
during MATLAB/Simulink operations. Each error type maps to a specific
failure mode, enabling proper error handling and user feedback.
"""

from typing import Optional, Dict, Any
from ..core.errors import DerivuxError


class MatlabError(DerivuxError):
    """Base class for all MATLAB/Simulink errors."""
    code = "MATLAB_ERROR"


class MatlabExecutionError(MatlabError):
    """Error during MATLAB code execution.

    Raised when MATLAB encounters a runtime error such as:
    - Syntax errors
    - Undefined variables or functions
    - Dimension mismatches
    - Type errors

    The `code` attribute contains the MATLAB code that failed,
    enabling better error messages and debugging.
    """
    code = "MATLAB_EXECUTION_ERROR"

    def __init__(
        self,
        message: str,
        matlab_code: str = "",
        line_number: Optional[int] = None,
        **kwargs
    ):
        context = {"matlab_code": matlab_code}
        if line_number is not None:
            context["line_number"] = line_number
        context.update(kwargs)

        super().__init__(message, context=context)
        self.matlab_code = matlab_code
        self.line_number = line_number


class MatlabTimeoutError(MatlabError):
    """MATLAB operation timed out.

    Raised when an operation exceeds its timeout limit. The operation
    is cancelled to prevent hung sessions. Common causes:
    - Infinite loops
    - Large computations
    - Blocking I/O
    """
    code = "MATLAB_TIMEOUT"

    def __init__(self, message: str, timeout: float = 0, operation: str = ""):
        super().__init__(
            message,
            context={"timeout": timeout, "operation": operation}
        )
        self.timeout = timeout
        self.operation = operation


class MatlabConnectionError(MatlabError):
    """Lost connection to MATLAB Engine.

    Raised when the Python-MATLAB bridge fails, typically due to:
    - MATLAB crashed or was closed
    - Engine session terminated
    - Network issues (for remote engines)
    """
    code = "MATLAB_CONNECTION_ERROR"

    def __init__(self, message: str, session_name: Optional[str] = None):
        super().__init__(
            message,
            context={"session_name": session_name}
        )
        self.session_name = session_name


class MatlabWorkspaceError(MatlabError):
    """Error accessing MATLAB workspace.

    Raised when workspace operations fail:
    - Variable not found
    - Cannot serialize variable type
    - Workspace corruption
    """
    code = "MATLAB_WORKSPACE_ERROR"

    def __init__(self, message: str, variable: Optional[str] = None):
        super().__init__(
            message,
            context={"variable": variable}
        )
        self.variable = variable


class MatlabEngineNotAvailableError(MatlabError):
    """No MATLAB engine available in the pool.

    Raised when all engines are busy and the timeout for acquiring
    an engine has been exceeded.
    """
    code = "MATLAB_ENGINE_NOT_AVAILABLE"

    def __init__(self, pool_size: int, wait_timeout: float):
        super().__init__(
            f"No engine available (pool_size={pool_size}, waited {wait_timeout}s)",
            context={"pool_size": pool_size, "wait_timeout": wait_timeout}
        )
        self.pool_size = pool_size
        self.wait_timeout = wait_timeout


class MatlabPathError(MatlabError):
    """Error with MATLAB path operations.

    Raised when:
    - Path doesn't exist
    - Path contains invalid characters
    - addpath/rmpath fails
    """
    code = "MATLAB_PATH_ERROR"

    def __init__(self, message: str, path: str = ""):
        super().__init__(message, context={"path": path})
        self.path = path


# ============================================================================
# Simulink-Specific Errors
# ============================================================================

class SimulinkError(MatlabError):
    """Base class for Simulink-specific errors."""
    code = "SIMULINK_ERROR"


class SimulinkModelNotFoundError(SimulinkError):
    """Simulink model not found.

    Raised when attempting to load or access a model that doesn't exist.
    """
    code = "SIMULINK_MODEL_NOT_FOUND"

    def __init__(self, model_name: str, search_paths: Optional[list] = None):
        super().__init__(
            f"Model '{model_name}' not found",
            context={"model_name": model_name, "search_paths": search_paths or []}
        )
        self.model_name = model_name
        self.search_paths = search_paths or []


class SimulinkModelLoadError(SimulinkError):
    """Failed to load Simulink model.

    Raised when a model exists but cannot be loaded due to:
    - Missing dependencies
    - Incompatible version
    - Corrupted file
    """
    code = "SIMULINK_MODEL_LOAD_ERROR"

    def __init__(self, model_name: str, reason: str = ""):
        super().__init__(
            f"Failed to load model '{model_name}': {reason}",
            context={"model_name": model_name, "reason": reason}
        )
        self.model_name = model_name
        self.reason = reason


class SimulinkBlockNotFoundError(SimulinkError):
    """Simulink block not found in model.

    Raised when attempting to access a block that doesn't exist
    in the specified model or subsystem.
    """
    code = "SIMULINK_BLOCK_NOT_FOUND"

    def __init__(self, block_path: str, model_name: str = ""):
        super().__init__(
            f"Block '{block_path}' not found",
            context={"block_path": block_path, "model_name": model_name}
        )
        self.block_path = block_path
        self.model_name = model_name


class SimulinkSimulationError(SimulinkError):
    """Simulink simulation failed.

    Raised when a simulation cannot complete due to:
    - Model configuration errors
    - Algebraic loops
    - Solver failures
    """
    code = "SIMULINK_SIMULATION_ERROR"

    def __init__(self, model_name: str, message: str, stop_time: float = 0):
        super().__init__(
            f"Simulation of '{model_name}' failed: {message}",
            context={"model_name": model_name, "stop_time": stop_time}
        )
        self.model_name = model_name
        self.stop_time = stop_time


class SimulinkExportError(SimulinkError):
    """Failed to export Simulink diagram.

    Raised when diagram capture/export fails.
    """
    code = "SIMULINK_EXPORT_ERROR"

    def __init__(self, model_name: str, format: str, reason: str = ""):
        super().__init__(
            f"Failed to export '{model_name}' as {format}: {reason}",
            context={"model_name": model_name, "format": format, "reason": reason}
        )
        self.model_name = model_name
        self.format = format
        self.reason = reason

"""Async MATLAB execution with timeout support.

This module provides the MatlabExecutor class that wraps MATLAB Engine
with proper async execution, timeout handling, and error classification.

Key features:
- Async execution using background=True (no blocking)
- Configurable timeout with cancellation
- Proper error classification (execution vs connection vs timeout)
- Path escaping for injection protection
- Output capture (stdout/stderr)

Design decisions:
- Uses asyncio.to_thread for blocking operations
- Futures are cancelled on timeout to free MATLAB
- All paths are escaped to prevent injection
"""

import asyncio
import io
import logging
import re
from typing import Any, Optional, Tuple, List
from dataclasses import dataclass

from .errors import (
    MatlabExecutionError,
    MatlabTimeoutError,
    MatlabConnectionError,
)

logger = logging.getLogger(__name__)

# Global headless mode setting (suppresses figure windows)
_headless_mode: bool = True


def set_headless_mode(enabled: bool) -> None:
    """Set the global headless mode for figure suppression.

    Args:
        enabled: If True, figures will not appear on screen during execution.
    """
    global _headless_mode
    _headless_mode = enabled
    logger.info(f"Headless mode {'enabled' if enabled else 'disabled'}")


def get_headless_mode() -> bool:
    """Get the current headless mode setting."""
    return _headless_mode


# Try to import matlab.engine - may not be available in all environments
try:
    import matlab.engine
    from matlab.engine import MatlabExecutionError as _MatlabExecError
    from matlab.engine import EngineError as _EngineError
    MATLAB_AVAILABLE = True
except ImportError:
    MATLAB_AVAILABLE = False
    _MatlabExecError = Exception
    _EngineError = Exception


@dataclass
class ExecutionResult:
    """Result from MATLAB code execution."""
    output: str
    error_output: str
    success: bool
    execution_time: float = 0.0


class MatlabExecutor:
    """Execute MATLAB code with timeout and proper error handling.

    This class wraps a MATLAB Engine connection and provides:
    - Async execution with configurable timeout
    - Cancellation support (via future.cancel())
    - Output capture
    - Proper error classification

    Example:
        async with pool.acquire() as executor:
            result = await executor.eval("x = magic(3)")
            value = await executor.call_function("det", x)
    """

    def __init__(self, engine: Any):
        """Initialize with a MATLAB Engine instance.

        Args:
            engine: matlab.engine.MatlabEngine instance
        """
        self._engine = engine
        self._stdout = io.StringIO()
        self._stderr = io.StringIO()

    @property
    def engine(self) -> Any:
        """Get the underlying MATLAB Engine."""
        return self._engine

    def is_connected(self) -> bool:
        """Check if engine is still connected."""
        try:
            # Simple connectivity check
            self._engine.eval("1;", nargout=0)
            return True
        except Exception:
            return False

    async def eval(
        self,
        code: str,
        timeout: float = 30.0,
        capture_output: bool = True
    ) -> str:
        """Execute MATLAB code with timeout.

        Args:
            code: MATLAB code to execute
            timeout: Maximum execution time in seconds
            capture_output: Whether to capture stdout/stderr

        Returns:
            Captured output string

        Raises:
            MatlabTimeoutError: If execution exceeds timeout
            MatlabExecutionError: If MATLAB raises an error
            MatlabConnectionError: If engine connection is lost
        """
        if not MATLAB_AVAILABLE:
            raise MatlabConnectionError("MATLAB Engine not available")

        # Reset output buffers
        self._stdout = io.StringIO()
        self._stderr = io.StringIO()

        try:
            # Use background=True for async execution
            future = self._engine.eval(
                code,
                nargout=0,
                background=True,
                stdout=self._stdout if capture_output else None,
                stderr=self._stderr if capture_output else None
            )

            # Wait with timeout
            try:
                await asyncio.wait_for(
                    asyncio.to_thread(future.result),
                    timeout=timeout
                )
            except asyncio.TimeoutError:
                # Cancel the MATLAB operation
                try:
                    future.cancel()
                except Exception:
                    pass  # Best effort cancellation
                raise MatlabTimeoutError(
                    f"Execution timed out after {timeout}s",
                    timeout=timeout,
                    operation="eval"
                )

            output = self._stdout.getvalue() if capture_output else ""
            return output

        except _MatlabExecError as e:
            # MATLAB runtime error (syntax, undefined variable, etc.)
            error_msg = str(e)
            stderr = self._stderr.getvalue()
            if stderr:
                error_msg = f"{error_msg}\n{stderr}"

            raise MatlabExecutionError(
                error_msg,
                matlab_code=code
            )

        except _EngineError as e:
            # Connection or engine-level error
            raise MatlabConnectionError(str(e))

        except MatlabTimeoutError:
            raise  # Re-raise timeout errors

        except Exception as e:
            # Unexpected error - likely connection issue
            logger.exception("Unexpected error during MATLAB eval")
            raise MatlabConnectionError(f"Unexpected error: {e}")

    async def call_function(
        self,
        func_name: str,
        *args,
        timeout: float = 30.0,
        nargout: int = 1
    ) -> Any:
        """Call a MATLAB function with explicit arguments.

        This is preferred over eval() for function calls as it:
        - Avoids string interpolation
        - Handles complex types better
        - Is cleaner and more explicit

        Args:
            func_name: Name of MATLAB function to call
            *args: Arguments to pass to the function
            timeout: Maximum execution time
            nargout: Number of output arguments expected

        Returns:
            Function result(s)

        Raises:
            MatlabTimeoutError: If execution exceeds timeout
            MatlabExecutionError: If MATLAB raises an error
            MatlabConnectionError: If engine connection is lost
        """
        if not MATLAB_AVAILABLE:
            raise MatlabConnectionError("MATLAB Engine not available")

        try:
            func = getattr(self._engine, func_name)
            future = func(*args, nargout=nargout, background=True)

            try:
                result = await asyncio.wait_for(
                    asyncio.to_thread(future.result),
                    timeout=timeout
                )
                return result

            except asyncio.TimeoutError:
                try:
                    future.cancel()
                except Exception:
                    pass
                raise MatlabTimeoutError(
                    f"{func_name} timed out after {timeout}s",
                    timeout=timeout,
                    operation=func_name
                )

        except _MatlabExecError as e:
            raise MatlabExecutionError(
                str(e),
                matlab_code=f"{func_name}({', '.join(repr(a) for a in args)})"
            )

        except _EngineError as e:
            raise MatlabConnectionError(str(e))

        except MatlabTimeoutError:
            raise

        except Exception as e:
            logger.exception(f"Unexpected error calling {func_name}")
            raise MatlabConnectionError(f"Unexpected error: {e}")

    async def get_variable(
        self,
        name: str,
        workspace: str = "base",
        timeout: float = 10.0
    ) -> Any:
        """Get a variable from MATLAB workspace.

        Args:
            name: Variable name
            workspace: Workspace to get from ('base' or 'caller')
            timeout: Maximum time to wait

        Returns:
            Variable value (converted to Python type)
        """
        if workspace == "base":
            return await self.call_function("evalin", "base", name, timeout=timeout)
        else:
            # Use a helper to access caller workspace
            code = f"__derivux_temp__ = {name};"
            await self.eval(code, timeout=timeout, capture_output=False)
            result = await self.call_function("evalin", "base", "__derivux_temp__", timeout=timeout)
            await self.eval("clear __derivux_temp__;", timeout=5.0, capture_output=False)
            return result

    async def set_variable(
        self,
        name: str,
        value: Any,
        workspace: str = "base",
        timeout: float = 10.0
    ) -> None:
        """Set a variable in MATLAB workspace.

        Args:
            name: Variable name
            value: Value to set
            workspace: Target workspace
            timeout: Maximum time to wait
        """
        self._engine.workspace[name] = value

    async def workspace_info(self, timeout: float = 10.0) -> List[dict]:
        """Get information about all workspace variables.

        Returns:
            List of dicts with keys: name, class, size, bytes
        """
        result = await self.eval("""
            __derivux_vars__ = whos;
            __derivux_info__ = '';
            for __i__ = 1:length(__derivux_vars__)
                __v__ = __derivux_vars__(__i__);
                __derivux_info__ = [__derivux_info__ sprintf('%s|%s|%s|%d\\n', ...
                    __v__.name, __v__.class, mat2str(__v__.size), __v__.bytes)];
            end
            disp(__derivux_info__);
            clear __derivux_vars__ __derivux_info__ __i__ __v__;
        """, timeout=timeout)

        variables = []
        for line in result.strip().split('\n'):
            if '|' in line:
                parts = line.strip().split('|')
                if len(parts) >= 4:
                    name = parts[0]
                    # Skip our internal temp variables
                    if not name.startswith('__derivux_'):
                        variables.append({
                            'name': name,
                            'class': parts[1],
                            'size': parts[2],
                            'bytes': int(parts[3])
                        })

        return variables

    @staticmethod
    def escape_path(path: str) -> str:
        """Safely escape a path for MATLAB eval.

        Prevents injection attacks by properly escaping quotes.

        Args:
            path: File system path

        Returns:
            Escaped path safe for use in MATLAB strings
        """
        # Replace single quotes with escaped quotes (MATLAB's escape)
        return "'" + path.replace("'", "''") + "'"

    @staticmethod
    def escape_string(s: str) -> str:
        """Safely escape a string for MATLAB eval.

        Args:
            s: String to escape

        Returns:
            Escaped string safe for use in MATLAB
        """
        # Escape single quotes and backslashes
        escaped = s.replace("'", "''")
        return f"'{escaped}'"

    @staticmethod
    def validate_identifier(name: str) -> bool:
        """Check if a string is a valid MATLAB identifier.

        Args:
            name: String to validate

        Returns:
            True if valid MATLAB identifier
        """
        # MATLAB identifiers: start with letter, contain letters/digits/underscores
        return bool(re.match(r'^[a-zA-Z][a-zA-Z0-9_]*$', name))

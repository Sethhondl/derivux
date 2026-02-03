"""Subprocess Client - Communicates with the MATLAB Engine Worker.

This client spawns a separate Python process that can connect to MATLAB's
shared engine without deadlocking.

Usage:
    client = SubprocessEngineClient()
    await client.start()
    await client.connect()
    result = await client.execute("disp('hello')")
    await client.stop()
"""

import asyncio
import json
import os
import sys
import uuid
from typing import Any, Dict, List, Optional
from dataclasses import dataclass
import logging

logger = logging.getLogger(__name__)


@dataclass
class ExecutionResult:
    """Result from MATLAB code execution."""
    success: bool
    output: str = ""
    error: str = ""
    figures: List[Dict[str, Any]] = None

    def __post_init__(self):
        if self.figures is None:
            self.figures = []


class SubprocessEngineClient:
    """Client for communicating with the MATLAB engine worker subprocess."""

    def __init__(self, python_path: Optional[str] = None):
        """Initialize the client.

        Args:
            python_path: Path to Python executable. If None, uses the same
                        Python that's running this code.
        """
        self._python_path = python_path or sys.executable
        self._process: Optional[asyncio.subprocess.Process] = None
        self._connected = False
        self._session_name: Optional[str] = None
        self._lock = asyncio.Lock()
        self._pending_requests: Dict[str, asyncio.Future] = {}
        self._reader_task: Optional[asyncio.Task] = None
        self._stderr_task: Optional[asyncio.Task] = None

    @property
    def is_running(self) -> bool:
        """Check if the worker process is running."""
        if self._process is None:
            return False
        # Poll to update returncode (handles external kills)
        try:
            # For asyncio.subprocess.Process, we check returncode directly
            # returncode is set to None while running, and to exit code when done
            if self._process.returncode is not None:
                # Process has exited - clean up stale state
                self._connected = False
                self._session_name = None
                return False
            return True
        except Exception:
            return False

    @property
    def is_connected(self) -> bool:
        """Check if connected to MATLAB."""
        # Can't be connected if process isn't running
        if not self.is_running:
            self._connected = False
            self._session_name = None
        return self._connected

    @property
    def session_name(self) -> Optional[str]:
        """Get the connected MATLAB session name."""
        return self._session_name

    async def start(self) -> bool:
        """Start the worker subprocess.

        Returns:
            True if started successfully
        """
        if self.is_running:
            logger.warning("Worker already running")
            return True

        # Get path to worker script
        worker_path = os.path.join(os.path.dirname(__file__), "worker.py")

        if not os.path.exists(worker_path):
            logger.error(f"Worker script not found: {worker_path}")
            return False

        try:
            self._process = await asyncio.create_subprocess_exec(
                self._python_path,
                worker_path,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )

            # Start reader task to handle responses
            self._reader_task = asyncio.create_task(self._read_responses())

            # Start stderr reader to capture worker errors
            self._stderr_task = asyncio.create_task(self._read_stderr())

            logger.info(f"Engine worker started (PID: {self._process.pid})")
            return True

        except Exception as e:
            logger.error(f"Failed to start engine worker: {e}")
            return False

    async def stop(self) -> None:
        """Stop the worker subprocess."""
        if not self.is_running:
            return

        try:
            # Send quit command
            await self._send_command({"type": "quit", "request_id": "quit"})
            await asyncio.sleep(0.1)
        except Exception:
            pass

        # Cancel reader tasks
        for task in [self._reader_task, self._stderr_task]:
            if task:
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass

        # Terminate process
        if self._process:
            try:
                self._process.terminate()
                await asyncio.wait_for(self._process.wait(), timeout=2.0)
            except asyncio.TimeoutError:
                self._process.kill()
            except Exception:
                pass

        self._process = None
        self._connected = False
        self._session_name = None
        logger.info("Engine worker stopped")

    async def connect(self, session_name: Optional[str] = None) -> bool:
        """Connect to a MATLAB shared session.

        Args:
            session_name: Name of session to connect to. If None, connects
                         to the first available session.

        Returns:
            True if connected successfully
        """
        if not self.is_running:
            if not await self.start():
                return False

        response = await self._send_request({
            "type": "connect",
            "session_name": session_name
        })

        if response and response.get("success"):
            self._connected = True
            self._session_name = response.get("session_name")
            logger.info(f"Connected to MATLAB session: {self._session_name}")
            return True
        else:
            error = response.get("error", "Unknown error") if response else "No response"
            logger.error(f"Failed to connect: {error}")
            return False

    async def execute(
        self,
        code: str,
        capture_figures: bool = True,
        timeout: float = 60.0
    ) -> ExecutionResult:
        """Execute MATLAB code.

        Args:
            code: MATLAB code to execute
            capture_figures: Whether to capture figure images
            timeout: Execution timeout in seconds

        Returns:
            ExecutionResult with output and any figures
        """
        logger.debug("SubprocessClient.execute: code_length=%d, timeout=%.1f", len(code), timeout)

        if not self._connected:
            logger.warning("SubprocessClient.execute: not connected to MATLAB")
            return ExecutionResult(
                success=False,
                error="Not connected to MATLAB"
            )

        response = await self._send_request({
            "type": "execute",
            "code": code,
            "capture_figures": capture_figures
        }, timeout=timeout)

        if response is None:
            return ExecutionResult(
                success=False,
                error="No response from worker"
            )

        # Process figures: read file paths and convert to base64 data
        figures = response.get("figures", [])
        processed_figures = []
        for fig in figures:
            if "file_path" in fig:
                # Worker passed a file path to avoid JSON buffer overflow
                file_path = fig["file_path"]
                try:
                    import base64
                    with open(file_path, "rb") as f:
                        img_data = base64.b64encode(f.read()).decode("utf-8")
                    # Replace file_path with data
                    processed_fig = {k: v for k, v in fig.items() if k != "file_path"}
                    processed_fig["data"] = img_data
                    processed_figures.append(processed_fig)
                    # Clean up temp file
                    try:
                        import os
                        os.unlink(file_path)
                    except Exception:
                        pass
                except Exception as e:
                    logger.warning("Failed to read figure file %s: %s", file_path, e)
            else:
                # Already has data embedded (legacy format)
                processed_figures.append(fig)

        return ExecutionResult(
            success=response.get("success", False),
            output=response.get("output", ""),
            error=response.get("error", ""),
            figures=processed_figures
        )

    async def eval(self, expression: str, timeout: float = 30.0) -> Any:
        """Evaluate a MATLAB expression and return the result.

        Args:
            expression: MATLAB expression to evaluate
            timeout: Evaluation timeout in seconds

        Returns:
            The result of the expression
        """
        if not self._connected:
            raise RuntimeError("Not connected to MATLAB")

        response = await self._send_request({
            "type": "eval",
            "expression": expression
        }, timeout=timeout)

        if response is None:
            raise RuntimeError("No response from worker")

        if not response.get("success"):
            raise RuntimeError(response.get("error", "Evaluation failed"))

        return response.get("result")

    async def whos(self, timeout: float = 10.0) -> str:
        """Get workspace variable information.

        Returns:
            Output of MATLAB's 'whos' command
        """
        if not self._connected:
            return "Not connected to MATLAB"

        response = await self._send_request({
            "type": "whos"
        }, timeout=timeout)

        if response and response.get("success"):
            return response.get("output", "")
        else:
            return response.get("error", "Failed to get workspace info") if response else "No response"

    async def ping(self) -> bool:
        """Check if worker is responsive.

        Returns:
            True if worker responds
        """
        if not self.is_running:
            return False

        try:
            response = await self._send_request({"type": "ping"}, timeout=5.0)
            return response is not None and response.get("success", False)
        except Exception:
            return False

    async def _send_command(self, command: dict) -> None:
        """Send a command to the worker without waiting for response."""
        if not self._process or not self._process.stdin:
            raise RuntimeError("Worker not running")

        data = json.dumps(command) + "\n"
        self._process.stdin.write(data.encode())
        await self._process.stdin.drain()

    async def _send_request(
        self,
        command: dict,
        timeout: float = 30.0
    ) -> Optional[dict]:
        """Send a command and wait for response.

        Args:
            command: Command dict to send
            timeout: Response timeout in seconds

        Returns:
            Response dict or None on timeout
        """
        request_id = str(uuid.uuid4())[:8]
        command["request_id"] = request_id

        # Create future for this request
        future: asyncio.Future = asyncio.get_event_loop().create_future()
        self._pending_requests[request_id] = future

        try:
            async with self._lock:
                await self._send_command(command)

            # Wait for response
            return await asyncio.wait_for(future, timeout=timeout)

        except asyncio.TimeoutError:
            logger.warning("Request %s timed out after %.1fs", request_id, timeout)
            return None
        except Exception as e:
            logger.exception("_send_request error: %s", e)
            return None
        finally:
            self._pending_requests.pop(request_id, None)

    async def _read_responses(self) -> None:
        """Background task to read responses from worker."""
        if not self._process or not self._process.stdout:
            return

        try:
            while True:
                line = await self._process.stdout.readline()
                if not line:
                    logger.debug("Worker stdout closed")
                    break

                line = line.decode().strip()
                if not line:
                    continue

                try:
                    response = json.loads(line)
                    request_id = response.get("request_id")

                    if request_id and request_id in self._pending_requests:
                        future = self._pending_requests[request_id]
                        if not future.done():
                            future.set_result(response)

                except json.JSONDecodeError as e:
                    logger.warning("Invalid JSON from worker: %s", e)

        except asyncio.CancelledError:
            pass
        except Exception as e:
            logger.error("Error reading worker responses: %s", e)

    async def _read_stderr(self) -> None:
        """Background task to read stderr from worker (for debugging)."""
        if not self._process or not self._process.stderr:
            return

        try:
            while True:
                line = await self._process.stderr.readline()
                if not line:
                    break

                line = line.decode().strip()
                if line:
                    logger.warning(f"Worker stderr: {line}")

        except asyncio.CancelledError:
            pass
        except Exception as e:
            logger.error(f"Error reading worker stderr: {e}")


# Global client instance
_global_client: Optional[SubprocessEngineClient] = None


def get_subprocess_client() -> SubprocessEngineClient:
    """Get the global subprocess engine client."""
    global _global_client
    if _global_client is None:
        _global_client = SubprocessEngineClient()
    return _global_client


async def initialize_subprocess_engine(session_name: Optional[str] = None) -> bool:
    """Initialize the subprocess engine client and connect to MATLAB.

    Args:
        session_name: Optional specific session to connect to

    Returns:
        True if connected successfully
    """
    client = get_subprocess_client()

    logger.info(f"Initializing subprocess engine (running={client.is_running}, connected={client.is_connected})")

    if not client.is_running:
        logger.info("Starting subprocess worker...")
        started = await client.start()
        if not started:
            logger.error("Failed to start subprocess worker")
            return False
        logger.info("Subprocess worker started successfully")

    if not client.is_connected:
        logger.info(f"Connecting to MATLAB session: {session_name or 'auto-detect'}")
        connected = await client.connect(session_name)
        if not connected:
            logger.error("Failed to connect to MATLAB session")
            return False
        logger.info(f"Connected to MATLAB session: {client.session_name}")

    return True


async def shutdown_subprocess_engine() -> None:
    """Shutdown the subprocess engine client."""
    global _global_client
    if _global_client is not None:
        await _global_client.stop()
        _global_client = None


async def restart_subprocess_engine(session_name: Optional[str] = None) -> bool:
    """Force restart the subprocess engine - kills existing and starts fresh.

    Use this when the subprocess gets stuck or stops responding.

    Args:
        session_name: Optional specific session to connect to

    Returns:
        True if restarted and connected successfully
    """
    logger.info("Force restarting subprocess engine...")

    # Shutdown existing client (force kill if needed)
    await shutdown_subprocess_engine()

    # Small delay to ensure clean state
    await asyncio.sleep(0.5)

    # Initialize fresh
    return await initialize_subprocess_engine(session_name)

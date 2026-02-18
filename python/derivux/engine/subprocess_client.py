"""Subprocess Client - Communicates with the MATLAB Engine Worker.

This client spawns a separate Python process that can connect to MATLAB's
shared engine without deadlocking.

The worker sends structured JSON logs via stderr in the format:
    LOG:{"level":"info","component":"Worker","event":"connected","data":{...}}

These are parsed and routed to the main Derivux logging system.

Usage:
    client = SubprocessEngineClient()
    await client.start()
    await client.connect()
    result = await client.execute("disp('hello')")
    await client.stop()
"""

import asyncio
import base64
import json
import os
import sys
import uuid
from typing import Any, Dict, List, Optional
from dataclasses import dataclass, field
import logging

from ..media import get_image_store, ImageRef
from ..logger import get_logger

# Standard Python logger for fallback
logger = logging.getLogger(__name__)


@dataclass
class ExecutionResult:
    """Result from MATLAB code execution.

    Contains the execution output and any captured figures as ImageRefs.
    The actual image data is stored in the global ImageStore and can be
    retrieved using the ImageRef IDs.
    """
    success: bool
    output: str = ""
    error: str = ""
    figures: List[ImageRef] = field(default_factory=list)

    # Legacy: also provide raw figure data for backward compatibility
    raw_figures: List[Dict[str, Any]] = field(default_factory=list)


class SubprocessEngineClient:
    """Client for communicating with the MATLAB engine worker subprocess.

    Handles:
    - Starting/stopping the worker subprocess
    - Sending commands and receiving responses via stdin/stdout
    - Parsing structured logs from stderr
    - Storing captured images in ImageStore
    """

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
        self._logger = get_logger()

    @property
    def is_running(self) -> bool:
        """Check if the worker process is running."""
        if self._process is None:
            return False
        try:
            if self._process.returncode is not None:
                self._connected = False
                self._session_name = None
                return False
            return True
        except Exception:
            return False

    @property
    def is_connected(self) -> bool:
        """Check if connected to MATLAB."""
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
            self._logger.warn("SubprocessClient", "already_running", {})
            return True

        worker_path = os.path.join(os.path.dirname(__file__), "worker.py")

        if not os.path.exists(worker_path):
            self._logger.error("SubprocessClient", "worker_not_found", {
                "path": worker_path
            })
            return False

        try:
            self._process = await asyncio.create_subprocess_exec(
                self._python_path,
                worker_path,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )

            self._reader_task = asyncio.create_task(self._read_responses())
            self._stderr_task = asyncio.create_task(self._read_stderr())

            self._logger.info("SubprocessClient", "worker_started", {
                "pid": self._process.pid
            })
            return True

        except Exception as e:
            self._logger.error("SubprocessClient", "start_failed", {
                "error": str(e)
            })
            return False

    async def stop(self) -> None:
        """Stop the worker subprocess."""
        if not self.is_running:
            return

        try:
            await self._send_command({"type": "quit", "request_id": "quit"})
            await asyncio.sleep(0.1)
        except Exception:
            pass

        for task in [self._reader_task, self._stderr_task]:
            if task:
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass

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
        self._logger.info("SubprocessClient", "worker_stopped", {})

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
            self._logger.info("SubprocessClient", "connected", {
                "session": self._session_name
            })
            return True
        else:
            error = response.get("error", "Unknown error") if response else "No response"
            self._logger.error("SubprocessClient", "connect_failed", {
                "error": error
            })
            return False

    async def execute(
        self,
        code: str,
        capture_figures: bool = True,
        timeout: float = 60.0,
        resolution: int = 300
    ) -> ExecutionResult:
        """Execute MATLAB code.

        Figures are captured, stored in ImageStore, and returned as ImageRefs.
        This allows efficient handling without passing large base64 strings.

        Args:
            code: MATLAB code to execute
            capture_figures: Whether to capture figure images
            timeout: Execution timeout in seconds
            resolution: Figure capture resolution in DPI (72-600)

        Returns:
            ExecutionResult with output and figure references
        """
        if not self._connected:
            return ExecutionResult(
                success=False,
                error="Not connected to MATLAB"
            )

        response = await self._send_request({
            "type": "execute",
            "code": code,
            "capture_figures": capture_figures,
            "resolution": resolution
        }, timeout=timeout)

        if response is None:
            return ExecutionResult(
                success=False,
                error="No response from worker"
            )

        # Process figures: read from file, store in ImageStore, return refs
        raw_figures = response.get("figures", [])
        image_refs: List[ImageRef] = []
        legacy_figures: List[Dict[str, Any]] = []

        store = get_image_store()

        for fig in raw_figures:
            try:
                if "file_path" in fig:
                    file_path = fig["file_path"]
                    with open(file_path, "rb") as f:
                        img_bytes = f.read()

                    # Clean up temp file
                    try:
                        os.unlink(file_path)
                    except Exception:
                        pass

                    # Store in ImageStore and get ref
                    ref = store.store(
                        data=img_bytes,
                        media_type=fig.get("media_type", "image/png"),
                        caption=fig.get("caption", ""),
                        alt_text=fig.get("alt_text", ""),
                        source_tool=fig.get("source_tool", "matlab_execute")
                    )
                    image_refs.append(ref)

                    # Also provide legacy format with base64 data
                    legacy_fig = {k: v for k, v in fig.items() if k != "file_path"}
                    legacy_fig["data"] = base64.b64encode(img_bytes).decode("utf-8")
                    legacy_fig["id"] = ref.id  # Include ID for new flow
                    legacy_figures.append(legacy_fig)

                elif "data" in fig:
                    # Already has base64 data (legacy format)
                    img_bytes = base64.b64decode(fig["data"])
                    ref = store.store(
                        data=img_bytes,
                        media_type=fig.get("media_type", "image/png"),
                        caption=fig.get("caption", ""),
                        alt_text=fig.get("alt_text", ""),
                        source_tool=fig.get("source_tool", "matlab_execute")
                    )
                    image_refs.append(ref)

                    legacy_fig = dict(fig)
                    legacy_fig["id"] = ref.id
                    legacy_figures.append(legacy_fig)

            except Exception as e:
                self._logger.warn("SubprocessClient", "figure_process_failed", {
                    "error": str(e)
                })

        self._logger.debug("SubprocessClient", "execute_complete", {
            "success": response.get("success"),
            "output_length": len(response.get("output", "")),
            "figures": len(image_refs)
        })

        return ExecutionResult(
            success=response.get("success", False),
            output=response.get("output", ""),
            error=response.get("error", ""),
            figures=image_refs,
            raw_figures=legacy_figures
        )

    async def eval(self, expression: str, timeout: float = 30.0) -> Any:
        """Evaluate a MATLAB expression and return the result."""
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
        """Get workspace variable information."""
        if not self._connected:
            return "Not connected to MATLAB"

        response = await self._send_request({
            "type": "whos"
        }, timeout=timeout)

        if response and response.get("success"):
            return response.get("output", "")
        return response.get("error", "Failed") if response else "No response"

    async def ping(self) -> bool:
        """Check if worker is responsive."""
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
        """Send a command and wait for response."""
        request_id = str(uuid.uuid4())[:8]
        command["request_id"] = request_id

        future: asyncio.Future = asyncio.get_event_loop().create_future()
        self._pending_requests[request_id] = future

        try:
            async with self._lock:
                await self._send_command(command)

            return await asyncio.wait_for(future, timeout=timeout)

        except asyncio.TimeoutError:
            self._logger.warn("SubprocessClient", "request_timeout", {
                "request_id": request_id,
                "timeout": timeout
            })
            return None
        except Exception as e:
            self._logger.error("SubprocessClient", "request_error", {
                "error": str(e)
            })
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
                    self._logger.warn("SubprocessClient", "invalid_json", {
                        "error": str(e)
                    })

        except asyncio.CancelledError:
            pass
        except Exception as e:
            self._logger.error("SubprocessClient", "reader_error", {
                "error": str(e)
            })

    async def _read_stderr(self) -> None:
        """Background task to read and route stderr from worker.

        Parses structured JSON logs (LOG:{...}) and routes them to the
        main Derivux logging system. Non-JSON lines are logged as warnings.
        """
        if not self._process or not self._process.stderr:
            return

        try:
            while True:
                line = await self._process.stderr.readline()
                if not line:
                    break

                line = line.decode().strip()
                if not line:
                    continue

                # Check for structured log format
                if line.startswith("LOG:"):
                    try:
                        log_data = json.loads(line[4:])
                        self._route_worker_log(log_data)
                    except json.JSONDecodeError:
                        # Malformed log, treat as plain message
                        self._logger.debug("SubprocessClient", "worker_stderr", {
                            "message": line
                        })
                else:
                    # Plain stderr message (legacy format)
                    self._logger.debug("SubprocessClient", "worker_stderr", {
                        "message": line
                    })

        except asyncio.CancelledError:
            pass
        except Exception as e:
            self._logger.error("SubprocessClient", "stderr_reader_error", {
                "error": str(e)
            })

    def _route_worker_log(self, log_data: Dict[str, Any]) -> None:
        """Route a structured log from the worker to the main logger.

        Args:
            log_data: Parsed log dict with level, component, event, data
        """
        level = log_data.get("level", "debug")
        component = log_data.get("component", "Worker")
        event = log_data.get("event", "unknown")
        data = log_data.get("data", {})

        # Map to logger methods
        if level == "error":
            self._logger.error(component, event, data)
        elif level == "warn":
            self._logger.warn(component, event, data)
        elif level == "info":
            self._logger.info(component, event, data)
        else:
            self._logger.debug(component, event, data)


# Global client instance
_global_client: Optional[SubprocessEngineClient] = None


def get_subprocess_client() -> SubprocessEngineClient:
    """Get the global subprocess engine client."""
    global _global_client
    if _global_client is None:
        _global_client = SubprocessEngineClient()
    return _global_client


async def initialize_subprocess_engine(session_name: Optional[str] = None) -> bool:
    """Initialize the subprocess engine client and connect to MATLAB."""
    client = get_subprocess_client()
    logger = get_logger()

    logger.info("SubprocessClient", "initializing", {
        "running": client.is_running,
        "connected": client.is_connected
    })

    if not client.is_running:
        started = await client.start()
        if not started:
            return False

    if not client.is_connected:
        connected = await client.connect(session_name)
        if not connected:
            return False

    return True


async def shutdown_subprocess_engine() -> None:
    """Shutdown the subprocess engine client."""
    global _global_client
    if _global_client is not None:
        await _global_client.stop()
        _global_client = None


async def restart_subprocess_engine(session_name: Optional[str] = None) -> bool:
    """Force restart the subprocess engine."""
    logger = get_logger()
    logger.info("SubprocessClient", "restarting", {})

    await shutdown_subprocess_engine()
    await asyncio.sleep(0.5)
    return await initialize_subprocess_engine(session_name)

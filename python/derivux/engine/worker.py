"""MATLAB Engine Worker - Subprocess for MATLAB code execution.

This module runs as a SEPARATE PROCESS to execute MATLAB code.
It avoids the deadlock that occurs when Python (called by MATLAB)
tries to connect back to MATLAB via the Engine API.

Architecture:
    MATLAB Process                    Engine Worker Process
    ┌─────────────────┐              ┌─────────────────────┐
    │ DerivuxApp      │              │ EngineWorker        │
    │ MatlabBridge    │◄── pipes ───►│ matlab.engine API   │
    │ (Python in-proc)│              │ (can connect!)      │
    └─────────────────┘              └─────────────────────┘

The worker communicates via stdin/stdout JSON messages.
"""

import json
import sys
import traceback
from typing import Optional


def run_worker():
    """Main worker loop - reads commands from stdin, writes results to stdout."""
    import matlab.engine

    engine = None
    session_name = None

    def send_response(response: dict):
        """Send JSON response to parent process."""
        print(json.dumps(response), flush=True)

    def send_error(request_id: str, error: str):
        """Send error response."""
        send_response({
            "request_id": request_id,
            "success": False,
            "error": error,
            "output": "",
            "figures": []
        })

    # Read commands from stdin
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue

        try:
            cmd = json.loads(line)
        except json.JSONDecodeError as e:
            send_response({"error": f"Invalid JSON: {e}", "success": False})
            continue

        cmd_type = cmd.get("type")
        request_id = cmd.get("request_id", "unknown")

        try:
            if cmd_type == "connect":
                # Connect to shared MATLAB session
                session_name = cmd.get("session_name")
                if session_name:
                    engine = matlab.engine.connect_matlab(session_name)
                else:
                    # Find and connect to first available session
                    sessions = matlab.engine.find_matlab()
                    if sessions:
                        session_name = sessions[0]
                        engine = matlab.engine.connect_matlab(session_name)
                    else:
                        send_error(request_id, "No shared MATLAB sessions found")
                        continue

                send_response({
                    "request_id": request_id,
                    "success": True,
                    "session_name": session_name
                })

            elif cmd_type == "execute":
                # Execute MATLAB code
                if engine is None:
                    send_error(request_id, "Not connected to MATLAB")
                    continue

                code = cmd.get("code", "")
                capture_figures = cmd.get("capture_figures", False)

                # Execute code and capture output
                try:
                    output = engine.evalc(code, nargout=1)
                except Exception as exec_err:
                    send_error(request_id, str(exec_err))
                    continue

                # Capture figures if requested
                figures = []
                if capture_figures:
                    try:
                        # Get list of figure handles
                        fig_handles = engine.findall(0, 'Type', 'figure', nargout=1)
                        if fig_handles:
                            import tempfile
                            import base64
                            import os

                            for fig in fig_handles:
                                try:
                                    # Save figure to temp file
                                    with tempfile.NamedTemporaryFile(suffix='.png', delete=False) as f:
                                        temp_path = f.name

                                    engine.saveas(fig, temp_path, 'png', nargout=0)

                                    # Read and encode as base64
                                    with open(temp_path, 'rb') as f:
                                        img_data = base64.b64encode(f.read()).decode('utf-8')

                                    figures.append({
                                        "type": "image",
                                        "media_type": "image/png",
                                        "data": img_data
                                    })

                                    os.unlink(temp_path)
                                except Exception:
                                    pass  # Skip figures that can't be captured
                    except Exception:
                        pass  # Figure capture is best-effort

                send_response({
                    "request_id": request_id,
                    "success": True,
                    "output": output or "",
                    "figures": figures
                })

            elif cmd_type == "eval":
                # Simple eval (return value)
                if engine is None:
                    send_error(request_id, "Not connected to MATLAB")
                    continue

                expression = cmd.get("expression", "")
                try:
                    result = engine.eval(expression, nargout=1)
                    # Convert MATLAB types to Python
                    if hasattr(result, 'tolist'):
                        result = result.tolist()
                    send_response({
                        "request_id": request_id,
                        "success": True,
                        "result": result
                    })
                except Exception as eval_err:
                    send_error(request_id, str(eval_err))

            elif cmd_type == "whos":
                # Get workspace variables
                if engine is None:
                    send_error(request_id, "Not connected to MATLAB")
                    continue

                try:
                    output = engine.evalc("whos", nargout=1)
                    send_response({
                        "request_id": request_id,
                        "success": True,
                        "output": output or ""
                    })
                except Exception as whos_err:
                    send_error(request_id, str(whos_err))

            elif cmd_type == "ping":
                # Health check
                connected = engine is not None
                send_response({
                    "request_id": request_id,
                    "success": True,
                    "connected": connected,
                    "session_name": session_name
                })

            elif cmd_type == "quit":
                # Graceful shutdown
                send_response({
                    "request_id": request_id,
                    "success": True
                })
                break

            else:
                send_error(request_id, f"Unknown command type: {cmd_type}")

        except Exception as e:
            send_error(request_id, f"Worker error: {e}\n{traceback.format_exc()}")

    # Cleanup
    if engine is not None:
        try:
            engine.quit()
        except Exception:
            pass


if __name__ == "__main__":
    run_worker()

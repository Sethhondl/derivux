"""
Conftest for integration tests requiring real MATLAB.

MATLAB is detected and managed automatically:
  1. If a shared MATLAB session already exists → connect to it (fast).
  2. If matlab.engine is importable but no sessions exist → auto-start
     MATLAB headlessly in a launcher subprocess, share its engine, and
     connect. The launcher is shut down after all tests finish.
  3. If matlab.engine is not importable → skip all tests.

Usage:
    # Auto-starts MATLAB if needed, skips if not installed
    pytest python/tests/integration/ -v

    # Connect to a specific pre-existing session (skips auto-start)
    MATLAB_SESSION=MATLAB_R2025b pytest python/tests/integration/ -v

    # Force-skip even if MATLAB is available
    DERIVUX_SKIP_MATLAB=1 pytest python/tests/integration/ -v
"""

import os
import sys
import asyncio
import subprocess
import time
import pytest
from pathlib import Path

# Add derivux package to path
derivux_root = Path(__file__).parent.parent.parent
sys.path.insert(0, str(derivux_root))


# ============================================================================
# MATLAB availability detection and auto-start
# ============================================================================

# Module-level state for the auto-started launcher process
_matlab_launcher_proc = None

# Script run in a *separate* Python process to start and share MATLAB.
# This avoids the limitation where connect_matlab() cannot connect to an
# engine started by start_matlab() from the same Python process.
_LAUNCHER_SCRIPT = """
import matlab.engine, sys, time
eng = matlab.engine.start_matlab("-nodesktop -nosplash")
eng.eval("matlab.engine.shareEngine", nargout=0)
# Wait for session to be discoverable
for _ in range(20):
    sessions = matlab.engine.find_matlab()
    if sessions:
        break
    time.sleep(0.5)
print("READY", flush=True)
# Keep alive until parent process terminates this subprocess
try:
    while True:
        time.sleep(1)
except (KeyboardInterrupt, BrokenPipeError):
    pass
finally:
    eng.quit()
"""


def _check_matlab_available():
    """Check if MATLAB is available, auto-starting if needed.

    Returns (available: bool, session_name: str | None).
    """
    global _matlab_launcher_proc

    if os.environ.get("DERIVUX_SKIP_MATLAB", "").strip() in ("1", "true", "yes"):
        return False, None

    try:
        import matlab.engine
    except ImportError:
        return False, None

    # Check for an explicit session name from env
    explicit_session = os.environ.get("MATLAB_SESSION")
    if explicit_session:
        return True, explicit_session

    # Look for existing shared sessions
    try:
        sessions = matlab.engine.find_matlab()
        if sessions:
            return True, sessions[0]
    except Exception:
        pass

    # No sessions found — auto-start MATLAB in a launcher subprocess
    print("\n╔══════════════════════════════════════════════════════════╗")
    print("║  No shared MATLAB session found — starting one now...  ║")
    print("║  (This takes ~10-30s. Pre-share a session with         ║")
    print("║   matlab.engine.shareEngine to skip this wait.)        ║")
    print("╚══════════════════════════════════════════════════════════╝\n")

    t0 = time.time()
    try:
        _matlab_launcher_proc = subprocess.Popen(
            [sys.executable, "-c", _LAUNCHER_SCRIPT],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )

        # Wait for "READY" signal from the launcher
        ready_line = _matlab_launcher_proc.stdout.readline().decode().strip()
        if ready_line != "READY":
            print(f"  WARNING: Expected 'READY', got '{ready_line}'")
            _matlab_launcher_proc.terminate()
            _matlab_launcher_proc = None
            return False, None

        # Discover the session name
        sessions = matlab.engine.find_matlab()
        if not sessions:
            print("  WARNING: MATLAB started but no session discoverable")
            _matlab_launcher_proc.terminate()
            _matlab_launcher_proc = None
            return False, None

        session_name = sessions[0]
        elapsed = time.time() - t0
        print(f"  MATLAB session '{session_name}' ready ({elapsed:.1f}s)\n")
        return True, session_name

    except Exception as exc:
        print(f"  Failed to auto-start MATLAB: {exc}\n")
        if _matlab_launcher_proc is not None:
            _matlab_launcher_proc.terminate()
            _matlab_launcher_proc = None
        return False, None


MATLAB_AVAILABLE, _DISCOVERED_SESSION = _check_matlab_available()
SKIP_REASON = "MATLAB not available (not installed or DERIVUX_SKIP_MATLAB=1)"


def pytest_collection_modifyitems(config, items):
    """Skip all integration tests if MATLAB is not available."""
    if not MATLAB_AVAILABLE:
        skip_marker = pytest.mark.skip(reason=SKIP_REASON)
        for item in items:
            item.add_marker(skip_marker)


# ============================================================================
# Fixtures
# ============================================================================

@pytest.fixture(scope="session")
def event_loop():
    """Create event loop for async fixtures."""
    loop = asyncio.new_event_loop()
    yield loop
    loop.close()


@pytest.fixture(scope="session")
def engine_client(event_loop):
    """Session-scoped SubprocessEngineClient connected to real MATLAB.

    Connects to the session discovered at import time (either pre-existing
    or auto-started). The worker subprocess is started once and reused for
    the entire test session.
    """
    global _matlab_launcher_proc
    from derivux.engine.subprocess_client import SubprocessEngineClient

    session_name = os.environ.get("MATLAB_SESSION") or _DISCOVERED_SESSION
    client = SubprocessEngineClient()

    async def setup():
        started = await client.start()
        assert started, "Failed to start worker subprocess"
        connected = await client.connect(session_name)
        assert connected, f"Failed to connect to MATLAB (session={session_name})"
        return client

    client = event_loop.run_until_complete(setup())
    yield client

    # Teardown: stop the worker, then terminate the launcher if we started one
    async def teardown():
        await client.stop()

    event_loop.run_until_complete(teardown())

    if _matlab_launcher_proc is not None:
        print("\n  Shutting down auto-started MATLAB engine...")
        _matlab_launcher_proc.terminate()
        try:
            _matlab_launcher_proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            _matlab_launcher_proc.kill()
        _matlab_launcher_proc = None


@pytest.fixture(autouse=True)
def clean_workspace(engine_client, event_loop):
    """Clear MATLAB workspace between tests.

    Uses `clear all; close all;` to ensure each test starts
    with a clean slate.
    """
    yield

    async def cleanup():
        await engine_client.execute("clear all; close all;", capture_figures=False)

    event_loop.run_until_complete(cleanup())


@pytest.fixture
def check_simulink(engine_client, event_loop):
    """Skip test if Simulink license is not available."""
    async def check():
        result = await engine_client.execute(
            "try; load_system('simulink'); close_system('simulink', 0); disp('ok'); catch; disp('no'); end",
            capture_figures=False,
        )
        return result.success and "ok" in result.output

    has_simulink = event_loop.run_until_complete(check())
    if not has_simulink:
        pytest.skip("Simulink license not available")

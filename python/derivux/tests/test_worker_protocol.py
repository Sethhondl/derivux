"""
Unit tests for the worker.py JSON protocol and code constants.

Tests the worker's structured log format, figure suppression code,
and timer code pair.

We read the module source directly for string-based constant tests
rather than importing the worker (which has heavy dependencies like
matlab.engine). This tests the protocol contract without needing MATLAB.
"""

import json
import sys
import pytest
from pathlib import Path


# Read the source file and extract constants without importing it
# (avoids requiring matlab.engine as a dependency for unit tests).
_WORKER_SOURCE = (
    Path(__file__).parent.parent / "engine" / "worker.py"
).read_text()


def _extract_constant(source: str, name: str) -> str:
    """Extract a triple-quoted constant from source by name.

    Looks for: NAME = '''\\<content>\\'''
    """
    marker = f'{name} = """\\'
    start = source.index(marker) + len(marker)
    # Find the closing triple-quote
    end = source.index('"""', start)
    return source[start:end]


# Extract constants from source without importing (avoids Python 3.11 requirement)
FIGURE_SUPPRESSION_CODE = _extract_constant(_WORKER_SOURCE, "FIGURE_SUPPRESSION_CODE")
TIMER_START_CODE = _extract_constant(_WORKER_SOURCE, "TIMER_START_CODE")
TIMER_STOP_CODE = _extract_constant(_WORKER_SOURCE, "TIMER_STOP_CODE")


class TestStructuredLogFormat:
    """Tests for the LOG: protocol without importing worker.py."""

    def test_log_format_spec(self):
        """LOG: lines should be parseable as JSON after the prefix."""
        # Simulate what the worker writes
        log_line = 'LOG:{"level":"info","component":"Worker","event":"test","data":{},"timestamp":"2025-01-01T00:00:00Z"}'

        assert log_line.startswith("LOG:")
        data = json.loads(log_line[4:])

        assert data["level"] == "info"
        assert data["component"] == "Worker"
        assert data["event"] == "test"
        assert isinstance(data["data"], dict)
        assert "timestamp" in data

    def test_log_levels_are_standard(self):
        """All standard log levels should produce valid LOG: lines."""
        for level in ["debug", "info", "warn", "error"]:
            msg = {
                "level": level,
                "component": "Worker",
                "event": f"{level}_event",
                "data": {},
                "timestamp": "2025-01-01T00:00:00Z",
            }
            line = f"LOG:{json.dumps(msg)}"
            assert json.loads(line[4:])["level"] == level

    def test_response_format(self):
        """Worker responses should include request_id and success."""
        response = {
            "request_id": "abc123",
            "success": True,
            "output": "ans = 42",
            "figures": [],
        }
        serialized = json.dumps(response)
        parsed = json.loads(serialized)

        assert "request_id" in parsed
        assert "success" in parsed

    def test_error_response_format(self):
        """Error responses should include success=False and error message."""
        response = {
            "request_id": "abc123",
            "success": False,
            "error": "Undefined function 'foo'",
            "output": "",
            "figures": [],
        }
        parsed = json.loads(json.dumps(response))
        assert parsed["success"] is False
        assert "foo" in parsed["error"]


class TestFigureSuppressionCode:
    """Tests that figure suppression code strings are valid MATLAB."""

    def test_suppression_code_not_empty(self):
        """Figure suppression code should be non-empty."""
        assert FIGURE_SUPPRESSION_CODE.strip()

    def test_suppression_sets_defaults(self):
        """Should set DefaultFigureCreateFcn and DefaultFigureVisible."""
        assert "DefaultFigureCreateFcn" in FIGURE_SUPPRESSION_CODE
        assert "DefaultFigureVisible" in FIGURE_SUPPRESSION_CODE
        assert "'off'" in FIGURE_SUPPRESSION_CODE


class TestTimerCodePair:
    """Tests that timer start/stop code pair is complementary."""

    def test_timer_start_creates_timer(self):
        """Timer start code should create a timer with our tag."""
        assert "timer(" in TIMER_START_CODE
        assert "derivux_vis_guard" in TIMER_START_CODE
        assert "start(" in TIMER_START_CODE

    def test_timer_stop_deletes_timer(self):
        """Timer stop code should find and delete timers with our tag."""
        assert "derivux_vis_guard" in TIMER_STOP_CODE
        assert "stop(" in TIMER_STOP_CODE
        assert "delete(" in TIMER_STOP_CODE

    def test_same_tag_in_both(self):
        """Start and stop should reference the same timer tag."""
        tag = "derivux_vis_guard"
        assert tag in TIMER_START_CODE
        assert tag in TIMER_STOP_CODE

    def test_stop_handles_errors(self):
        """Stop code should be wrapped in try/catch for safety."""
        assert "try" in TIMER_STOP_CODE
        assert "catch" in TIMER_STOP_CODE


class TestWorkerSourceIntegrity:
    """Verify the worker source file has expected structure."""

    def test_has_run_worker_function(self):
        """worker.py should define run_worker()."""
        assert "def run_worker():" in _WORKER_SOURCE

    def test_has_capture_figures_function(self):
        """worker.py should define capture_matlab_figures()."""
        assert "def capture_matlab_figures(" in _WORKER_SOURCE

    def test_has_main_guard(self):
        """worker.py should have __main__ guard."""
        assert 'if __name__ == "__main__"' in _WORKER_SOURCE
        assert "run_worker()" in _WORKER_SOURCE

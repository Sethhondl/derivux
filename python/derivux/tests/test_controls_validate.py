"""
Unit tests for controls_validate tool and workflow engine checkpoint enforcement.

Tests cover:
- Overshoot PASS/FAIL scenarios
- Ki windup risk detection
- Observer pole speed warnings
- Workflow engine checkpoint blocking
- Retry step functionality
"""

import pytest

from ..tool.controls_validate import execute_controls_validate, _parse_poles
from ..workflow.engine import (
    WorkflowEngine,
    WorkflowState,
    StepResult,
    StepStatus,
)
from ..workflow.parser import (
    WorkflowDefinition,
    WorkflowStep,
    WorkflowCheckpoint,
)


class TestControlsValidateTool:
    """Tests for the controls_validate tool function."""

    def test_overshoot_pass(self):
        """0.8% overshoot vs 1% spec should PASS."""
        result = execute_controls_validate({
            "overshoot_percent": 0.8,
            "max_overshoot_percent": 1.0,
        })

        validation = result["validation"]
        assert validation["overall_status"] == "pass"
        assert validation["failures"] == 0
        assert validation["iteration_needed"] is False

        # Check that the overshoot check specifically passed
        checks = {c["name"]: c for c in validation["checks"]}
        assert "nonlinear_overshoot" in checks
        assert checks["nonlinear_overshoot"]["status"] == "pass"

    def test_overshoot_fail(self):
        """1.8% overshoot vs 1% spec should WARN (within 5x threshold)."""
        result = execute_controls_validate({
            "overshoot_percent": 1.8,
            "max_overshoot_percent": 1.0,
        })

        validation = result["validation"]
        # 1.8% is within 5x of 1% threshold, so it's WARN not FAIL
        assert validation["overall_status"] == "warn"
        assert validation["warnings"] >= 1

    def test_overshoot_catastrophic_fail(self):
        """361% overshoot vs 5% spec should FAIL catastrophically."""
        result = execute_controls_validate({
            "overshoot_percent": 361.0,
            "max_overshoot_percent": 5.0,
        })

        validation = result["validation"]
        assert validation["overall_status"] == "fail"
        assert validation["failures"] >= 1
        assert validation["iteration_needed"] is True

        checks = {c["name"]: c for c in validation["checks"]}
        assert checks["nonlinear_overshoot"]["status"] == "fail"
        assert "catastrophic" in checks["nonlinear_overshoot"]["message"].lower()

    def test_ki_windup_risk_high(self):
        """Ki=1459, ic_distance=2.18 should detect HIGH windup risk."""
        result = execute_controls_validate({
            "ki_magnitude": 1459.0,
            "ic_distance": 2.18,
        })

        validation = result["validation"]
        checks = {c["name"]: c for c in validation["checks"]}
        assert "integrator_windup_risk" in checks
        windup = checks["integrator_windup_risk"]
        assert windup["status"] == "fail"
        assert "0.001" in windup["details"]  # Should recommend Ki scaling

    def test_ki_windup_risk_low(self):
        """Small Ki with close ICs should PASS windup check."""
        result = execute_controls_validate({
            "ki_magnitude": 5.0,
            "ic_distance": 0.1,
        })

        validation = result["validation"]
        checks = {c["name"]: c for c in validation["checks"]}
        assert "integrator_windup_risk" in checks
        assert checks["integrator_windup_risk"]["status"] == "pass"

    def test_observer_poles_too_fast_nonlinear(self):
        """Observer poles 6x faster than controller on nonlinear plant should FAIL."""
        result = execute_controls_validate({
            "observer_poles": [-6.0, -7.0, -8.0],
            "controller_poles": [-1.0, -1.1, -1.2],
            "is_nonlinear": True,
        })

        validation = result["validation"]
        checks = {c["name"]: c for c in validation["checks"]}
        assert "observer_speed_ratio" in checks
        assert checks["observer_speed_ratio"]["status"] == "fail"

    def test_observer_poles_conservative_nonlinear(self):
        """Observer poles slower than controller on nonlinear plant should PASS."""
        result = execute_controls_validate({
            "observer_poles": [-0.9, -0.95, -1.0],
            "controller_poles": [-1.0, -1.1, -1.2],
            "is_nonlinear": True,
        })

        validation = result["validation"]
        checks = {c["name"]: c for c in validation["checks"]}
        assert "observer_speed_ratio" in checks
        assert checks["observer_speed_ratio"]["status"] == "pass"

    def test_settling_time_pass(self):
        """Settling time within spec should PASS."""
        result = execute_controls_validate({
            "settling_time": 2.5,
            "max_settling_time": 4.0,
        })

        validation = result["validation"]
        checks = {c["name"]: c for c in validation["checks"]}
        assert "nonlinear_settling_time" in checks
        assert checks["nonlinear_settling_time"]["status"] == "pass"

    def test_settling_time_fail(self):
        """Settling time way over spec should FAIL."""
        result = execute_controls_validate({
            "settling_time": 15.5,
            "max_settling_time": 4.0,
        })

        validation = result["validation"]
        checks = {c["name"]: c for c in validation["checks"]}
        assert "nonlinear_settling_time" in checks
        assert checks["nonlinear_settling_time"]["status"] == "fail"
        assert validation["iteration_needed"] is True

    def test_sse_pass(self):
        """SSE within 2% spec should PASS."""
        result = execute_controls_validate({
            "steady_state_error": 0.005,
            "max_sse": 0.02,
        })

        validation = result["validation"]
        checks = {c["name"]: c for c in validation["checks"]}
        assert "nonlinear_sse" in checks
        assert checks["nonlinear_sse"]["status"] == "pass"

    def test_sse_fail(self):
        """SSE exceeding 2% spec should FAIL."""
        result = execute_controls_validate({
            "steady_state_error": 0.05,
            "max_sse": 0.02,
        })

        validation = result["validation"]
        checks = {c["name"]: c for c in validation["checks"]}
        assert "nonlinear_sse" in checks
        assert checks["nonlinear_sse"]["status"] == "fail"

    def test_combined_chemostat_scenario(self):
        """Full chemostat exam scenario: should detect all issues."""
        result = execute_controls_validate({
            "settling_time": 15.5,
            "overshoot_percent": 361.0,
            "steady_state_error": 0.001,
            "max_settling_time": 4.0,
            "max_overshoot_percent": 1.0,
            "max_sse": 0.02,
            "ki_magnitude": 1459.0,
            "ic_distance": 2.18,
            "observer_poles": [-5.0, -6.0, -7.0],
            "controller_poles": [-1.0, -1.1, -1.2],
            "is_nonlinear": True,
        })

        validation = result["validation"]
        assert validation["overall_status"] == "fail"
        assert validation["iteration_needed"] is True
        assert validation["failures"] >= 3  # overshoot, settling, windup, observer
        assert len(validation["remediations"]) >= 1

    def test_empty_args(self):
        """Empty args should return unknown with no checks."""
        result = execute_controls_validate({})

        validation = result["validation"]
        assert validation["overall_status"] == "unknown"  # no checks = unknown
        assert validation["failures"] == 0
        assert validation["passed"] == 0

    def test_peak_value_overshoot_computation(self):
        """Overshoot computed from peak_value and setpoint should work."""
        result = execute_controls_validate({
            "peak_value": 1.05,
            "setpoint": 1.0,
            "max_overshoot_percent": 10.0,
        })

        validation = result["validation"]
        checks = {c["name"]: c for c in validation["checks"]}
        assert "nonlinear_overshoot" in checks
        assert checks["nonlinear_overshoot"]["status"] == "pass"

    def test_text_output_format(self):
        """Text output should contain structured sections."""
        result = execute_controls_validate({
            "overshoot_percent": 0.5,
            "max_overshoot_percent": 1.0,
        })

        text = result["content"][0]["text"]
        assert "CONTROLS VALIDATION" in text
        assert "PASS" in text


class TestParsePoles:
    """Tests for the pole parsing helper."""

    def test_parse_real_numbers(self):
        poles = _parse_poles([-1.0, -2.0, -3.0])
        assert len(poles) == 3
        assert poles[0] == complex(-1.0, 0)

    def test_parse_complex_dicts(self):
        poles = _parse_poles([
            {"real": -1.0, "imag": 0.5},
            {"real": -1.0, "imag": -0.5},
        ])
        assert len(poles) == 2
        assert poles[0] == complex(-1.0, 0.5)

    def test_parse_strings(self):
        poles = _parse_poles(["-1+0.5j", "-2", "-3.0"])
        assert len(poles) == 3
        assert poles[0] == complex(-1, 0.5)

    def test_parse_integers(self):
        poles = _parse_poles([-1, -2, -3])
        assert len(poles) == 3

    def test_parse_empty(self):
        assert _parse_poles([]) == []
        assert _parse_poles(None) == []


class TestWorkflowEngineCheckpoints:
    """Tests for workflow engine checkpoint enforcement."""

    def _make_workflow_with_checkpoints(self):
        """Create a test workflow with checkpoint-bearing steps."""
        step1 = WorkflowStep(
            name="design",
            description="Design controller",
        )
        step2 = WorkflowStep(
            name="verify",
            description="Verify on nonlinear plant",
            checkpoints=(
                WorkflowCheckpoint(
                    check="nonlinear_overshoot",
                    threshold=5.0,
                    unit="%",
                    comparison="<=",
                ),
                WorkflowCheckpoint(
                    check="nonlinear_sse",
                    threshold=2.0,
                    unit="%",
                    comparison="<=",
                ),
            ),
        )
        step3 = WorkflowStep(
            name="deliver",
            description="Final delivery",
        )
        return WorkflowDefinition(
            name="test_workflow",
            trigger_phrases=frozenset(["test"]),
            agent="controls",
            steps=(step1, step2, step3),
        )

    def test_checkpoint_pass_advances(self):
        """When all checkpoints pass, step advances normally."""
        engine = WorkflowEngine()
        workflow = self._make_workflow_with_checkpoints()
        state = engine.start_workflow(workflow)

        # Complete step 1 (no checkpoints)
        result1 = StepResult(
            step_name="design",
            status=StepStatus.COMPLETED,
        )
        state = engine.complete_step(state, workflow, result1)
        assert state.current_step_name == "verify"

        # Complete step 2 with passing metrics
        result2 = StepResult(
            step_name="verify",
            status=StepStatus.COMPLETED,
            outputs={
                "nonlinear_overshoot": 3.0,
                "nonlinear_sse": 1.5,
            },
        )
        state = engine.complete_step(state, workflow, result2)

        # Should have advanced to step 3
        assert state.current_step_name == "deliver"
        assert state.step_statuses["verify"] == StepStatus.COMPLETED

    def test_checkpoint_fail_blocks(self):
        """When a checkpoint fails, step is FAILED and workflow doesn't advance."""
        engine = WorkflowEngine()
        workflow = self._make_workflow_with_checkpoints()
        state = engine.start_workflow(workflow)

        # Complete step 1
        result1 = StepResult(step_name="design", status=StepStatus.COMPLETED)
        state = engine.complete_step(state, workflow, result1)

        # Try to complete step 2 with failing overshoot
        result2 = StepResult(
            step_name="verify",
            status=StepStatus.COMPLETED,
            outputs={
                "nonlinear_overshoot": 15.0,  # Exceeds 5% threshold
                "nonlinear_sse": 1.0,
            },
        )
        state = engine.complete_step(state, workflow, result2)

        # Should NOT have advanced — step should be FAILED
        assert state.step_statuses["verify"] == StepStatus.FAILED
        assert result2.error is not None
        assert "nonlinear_overshoot" in result2.error
        assert state.current_step_name == "verify"

    def test_retry_step_resets(self):
        """retry_step should reset a failed step to IN_PROGRESS."""
        engine = WorkflowEngine()
        workflow = self._make_workflow_with_checkpoints()
        state = engine.start_workflow(workflow)

        # Skip to step 2
        result1 = StepResult(step_name="design", status=StepStatus.COMPLETED)
        state = engine.complete_step(state, workflow, result1)

        # Fail step 2
        result2 = StepResult(
            step_name="verify",
            status=StepStatus.COMPLETED,
            outputs={"nonlinear_overshoot": 20.0, "nonlinear_sse": 1.0},
        )
        state = engine.complete_step(state, workflow, result2)
        assert state.step_statuses["verify"] == StepStatus.FAILED

        # Retry
        state = engine.retry_step(state, workflow)
        assert state.step_statuses["verify"] == StepStatus.IN_PROGRESS
        assert "verify" not in state.step_results  # Result cleared

    def test_checkpoint_missing_metric_skipped(self):
        """If a metric isn't in outputs, that checkpoint is skipped (not failed)."""
        engine = WorkflowEngine()
        workflow = self._make_workflow_with_checkpoints()
        state = engine.start_workflow(workflow)

        result1 = StepResult(step_name="design", status=StepStatus.COMPLETED)
        state = engine.complete_step(state, workflow, result1)

        # Only provide one of the two checkpoint metrics
        result2 = StepResult(
            step_name="verify",
            status=StepStatus.COMPLETED,
            outputs={"nonlinear_overshoot": 3.0},  # SSE metric missing
        )
        state = engine.complete_step(state, workflow, result2)

        # Should advance since the one checked metric passed
        assert state.current_step_name == "deliver"

    def test_complete_step_without_checkpoints(self):
        """Steps without checkpoints should advance normally."""
        engine = WorkflowEngine()
        workflow = self._make_workflow_with_checkpoints()
        state = engine.start_workflow(workflow)

        result = StepResult(
            step_name="design",
            status=StepStatus.COMPLETED,
            outputs={"K": "[1, 2, 3]"},
        )
        state = engine.complete_step(state, workflow, result)
        assert state.current_step_name == "verify"

"""
Workflow Engine - Execute and manage workflow state.

This module provides the WorkflowEngine class which:
- Tracks workflow execution state
- Generates prompts for each step
- Manages step transitions
- Integrates with Question Groups for user interaction
- Validates checkpoints

The engine is designed to work with the session state system,
generating Question Groups and system prompts that guide the
agent through each workflow step.
"""

import logging
import uuid
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .parser import (
    WorkflowDefinition,
    WorkflowStep,
    WorkflowCheckpoint,
    load_all_workflows,
    find_matching_workflow,
)

logger = logging.getLogger(__name__)


class StepStatus(Enum):
    """Status of a workflow step."""
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    WAITING_INPUT = "waiting_input"  # Waiting for user response to question
    COMPLETED = "completed"
    SKIPPED = "skipped"
    FAILED = "failed"


@dataclass
class StepResult:
    """Result of executing a workflow step.

    Attributes:
        step_name: Name of the step
        status: Final status of the step
        outputs: Any outputs produced
        checkpoint_results: Results of checkpoint validations
        user_selections: User's answers to question groups
        error: Error message if step failed
    """
    step_name: str
    status: StepStatus
    outputs: Dict[str, Any] = field(default_factory=dict)
    checkpoint_results: Dict[str, bool] = field(default_factory=dict)
    user_selections: Dict[str, str] = field(default_factory=dict)
    error: Optional[str] = None


@dataclass
class WorkflowState:
    """Current state of a workflow execution.

    This tracks the execution progress through a workflow,
    including completed steps, current step, and accumulated results.

    Attributes:
        workflow_id: Unique identifier for this execution
        workflow_name: Name of the workflow being executed
        current_step_index: Index of current step
        current_step_name: Name of current step
        step_statuses: Status of each step
        step_results: Results from completed steps
        context: Accumulated context from the workflow
        started_at: Timestamp when workflow started
    """
    workflow_id: str
    workflow_name: str
    current_step_index: int = 0
    current_step_name: str = ""
    step_statuses: Dict[str, StepStatus] = field(default_factory=dict)
    step_results: Dict[str, StepResult] = field(default_factory=dict)
    context: Dict[str, Any] = field(default_factory=dict)
    started_at: float = 0.0

    @property
    def is_complete(self) -> bool:
        """Check if all steps are complete."""
        return all(
            status in (StepStatus.COMPLETED, StepStatus.SKIPPED)
            for status in self.step_statuses.values()
        )

    @property
    def is_waiting_input(self) -> bool:
        """Check if waiting for user input."""
        if self.current_step_name:
            status = self.step_statuses.get(self.current_step_name)
            return status == StepStatus.WAITING_INPUT
        return False

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for serialization."""
        return {
            "workflowId": self.workflow_id,
            "workflowName": self.workflow_name,
            "currentStepIndex": self.current_step_index,
            "currentStepName": self.current_step_name,
            "stepStatuses": {k: v.value for k, v in self.step_statuses.items()},
            "context": self.context,
            "isComplete": self.is_complete,
            "isWaitingInput": self.is_waiting_input,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "WorkflowState":
        """Create from dictionary."""
        state = cls(
            workflow_id=data.get("workflowId", ""),
            workflow_name=data.get("workflowName", ""),
            current_step_index=data.get("currentStepIndex", 0),
            current_step_name=data.get("currentStepName", ""),
            context=data.get("context", {}),
        )
        # Parse step statuses
        for step_name, status_str in data.get("stepStatuses", {}).items():
            state.step_statuses[step_name] = StepStatus(status_str)
        return state


class WorkflowEngine:
    """Engine for executing workflows.

    The WorkflowEngine manages workflow execution, generating appropriate
    prompts and question groups for each step. It integrates with the
    session system to provide a guided experience.

    Example usage:
        engine = WorkflowEngine()
        engine.load_workflows(".derivux/workflows")

        # Check if message triggers a workflow
        workflow = engine.detect_workflow("validate my model against data")
        if workflow:
            state = engine.start_workflow(workflow)
            prompt = engine.get_current_step_prompt(state, workflow)
            question_group = engine.get_current_question_group(state, workflow)
    """

    def __init__(self):
        """Initialize the workflow engine."""
        self._workflows: Dict[str, WorkflowDefinition] = {}
        self._active_workflows: Dict[str, WorkflowState] = {}  # By workflow_id

    def load_workflows(self, workflows_dir: str) -> int:
        """Load workflows from a directory.

        Args:
            workflows_dir: Path to workflows directory

        Returns:
            Number of workflows loaded
        """
        workflows = load_all_workflows(workflows_dir)
        for workflow in workflows:
            self._workflows[workflow.name] = workflow
            logger.info(f"Loaded workflow: {workflow.name}")
        return len(workflows)

    def register_workflow(self, workflow: WorkflowDefinition) -> None:
        """Register a workflow definition.

        Args:
            workflow: WorkflowDefinition to register
        """
        self._workflows[workflow.name] = workflow

    def get_workflow(self, name: str) -> Optional[WorkflowDefinition]:
        """Get a workflow by name.

        Args:
            name: Workflow name

        Returns:
            WorkflowDefinition or None
        """
        return self._workflows.get(name)

    def list_workflows(self) -> List[str]:
        """List all registered workflow names.

        Returns:
            List of workflow names
        """
        return list(self._workflows.keys())

    def detect_workflow(self, message: str) -> Optional[WorkflowDefinition]:
        """Detect if a message should trigger a workflow.

        Checks all registered workflows for trigger phrase matches.

        Args:
            message: User's message

        Returns:
            Matching WorkflowDefinition or None
        """
        return find_matching_workflow(message, list(self._workflows.values()))

    def start_workflow(self, workflow: WorkflowDefinition) -> WorkflowState:
        """Start a new workflow execution.

        Creates initial state and sets up step tracking.

        Args:
            workflow: WorkflowDefinition to start

        Returns:
            Initial WorkflowState
        """
        import time

        state = WorkflowState(
            workflow_id=str(uuid.uuid4()),
            workflow_name=workflow.name,
            current_step_index=0,
            current_step_name=workflow.first_step.name if workflow.first_step else "",
            started_at=time.time(),
        )

        # Initialize step statuses
        for step in workflow.steps:
            state.step_statuses[step.name] = StepStatus.PENDING

        # Set first step to in_progress
        if workflow.first_step:
            state.step_statuses[workflow.first_step.name] = StepStatus.IN_PROGRESS

        # Store active workflow
        self._active_workflows[state.workflow_id] = state

        logger.info(f"Started workflow: {workflow.name} (id: {state.workflow_id})")
        return state

    def get_active_workflow(self, workflow_id: str) -> Optional[WorkflowState]:
        """Get an active workflow state.

        Args:
            workflow_id: Workflow execution ID

        Returns:
            WorkflowState or None
        """
        return self._active_workflows.get(workflow_id)

    def get_current_step(
        self,
        state: WorkflowState,
        workflow: WorkflowDefinition
    ) -> Optional[WorkflowStep]:
        """Get the current step for a workflow.

        Args:
            state: Current workflow state
            workflow: Workflow definition

        Returns:
            Current WorkflowStep or None
        """
        if state.current_step_name:
            return workflow.get_step(state.current_step_name)
        return None

    def get_current_step_prompt(
        self,
        state: WorkflowState,
        workflow: WorkflowDefinition
    ) -> str:
        """Generate the system prompt for the current step.

        Creates a prompt that guides the agent through this step,
        including context from previous steps.

        Args:
            state: Current workflow state
            workflow: Workflow definition

        Returns:
            System prompt string
        """
        step = self.get_current_step(state, workflow)
        if not step:
            return ""

        lines = [
            f"## Workflow: {workflow.name}",
            f"**Current Step**: {step.name} ({state.current_step_index + 1}/{len(workflow.steps)})",
            "",
        ]

        if step.description:
            lines.append(f"**Objective**: {step.description}")
            lines.append("")

        # Add prompts
        if step.prompts:
            lines.append("**Your tasks:**")
            for prompt in step.prompts:
                lines.append(f"- {prompt}")
            lines.append("")

        # Add auto-actions
        if step.auto_actions:
            lines.append("**Actions to perform:**")
            for action in step.auto_actions:
                lines.append(f"- {action}")
            lines.append("")

        # Add checkpoints to verify
        if step.checkpoints:
            lines.append("**Verification checkpoints:**")
            for cp in step.checkpoints:
                if cp.threshold is not None:
                    lines.append(f"- {cp.check}: {cp.comparison} {cp.threshold} {cp.unit}")
                else:
                    lines.append(f"- {cp.description or cp.check}")
            lines.append("")

        # Add expected outputs
        if step.outputs:
            lines.append("**Expected outputs:**")
            for output in step.outputs:
                lines.append(f"- {output}")
            lines.append("")

        # Add context from previous steps
        if state.context:
            lines.append("**Context from previous steps:**")
            for key, value in state.context.items():
                lines.append(f"- {key}: {value}")
            lines.append("")

        return "\n".join(lines)

    def get_current_question_group(
        self,
        state: WorkflowState,
        workflow: WorkflowDefinition
    ) -> Optional[Dict[str, Any]]:
        """Get the question group for the current step if one exists.

        Returns a dictionary suitable for creating a ContentBlock.question_group().

        Args:
            state: Current workflow state
            workflow: Workflow definition

        Returns:
            Question group dict or None
        """
        step = self.get_current_step(state, workflow)
        if not step or not step.question_group:
            return None

        qg = step.question_group
        return {
            "question_id": f"{state.workflow_id}_{step.name}",
            "question": qg.text,
            "header": qg.header,
            "options": [
                {
                    "id": opt.get("id", f"opt_{i}"),
                    "label": opt.get("label", ""),
                    "description": opt.get("description", ""),
                }
                for i, opt in enumerate(qg.options)
            ],
        }

    def handle_user_selection(
        self,
        state: WorkflowState,
        workflow: WorkflowDefinition,
        selection_id: str,
        custom_text: str = ""
    ) -> WorkflowState:
        """Handle user's selection for a question group.

        Updates state with user's choice and advances to next step if appropriate.

        Args:
            state: Current workflow state
            workflow: Workflow definition
            selection_id: ID of selected option
            custom_text: Custom text if "other" was selected

        Returns:
            Updated WorkflowState
        """
        step = self.get_current_step(state, workflow)
        if not step:
            return state

        # Record selection in context
        selection_key = f"{step.name}_selection"
        state.context[selection_key] = custom_text if custom_text else selection_id

        # Mark step as completed
        state.step_statuses[step.name] = StepStatus.COMPLETED

        # Move to next step
        return self.advance_step(state, workflow)

    def advance_step(
        self,
        state: WorkflowState,
        workflow: WorkflowDefinition
    ) -> WorkflowState:
        """Advance to the next step in the workflow.

        Args:
            state: Current workflow state
            workflow: Workflow definition

        Returns:
            Updated WorkflowState
        """
        current_step = self.get_current_step(state, workflow)
        if not current_step:
            return state

        # Mark current step as completed if not already
        if state.step_statuses.get(current_step.name) == StepStatus.IN_PROGRESS:
            state.step_statuses[current_step.name] = StepStatus.COMPLETED

        # Determine next step
        if current_step.next_step:
            # Explicit next step
            next_step_name = current_step.next_step
        else:
            # Sequential - go to next index
            next_index = state.current_step_index + 1
            if next_index < len(workflow.steps):
                next_step_name = workflow.steps[next_index].name
            else:
                # Workflow complete
                state.current_step_index = len(workflow.steps)
                state.current_step_name = ""
                logger.info(f"Workflow complete: {workflow.name}")
                return state

        # Update state
        next_step = workflow.get_step(next_step_name)
        if next_step:
            state.current_step_index = workflow.get_step_index(next_step_name)
            state.current_step_name = next_step_name
            state.step_statuses[next_step_name] = StepStatus.IN_PROGRESS
            logger.debug(f"Advanced to step: {next_step_name}")

        return state

    def complete_step(
        self,
        state: WorkflowState,
        workflow: WorkflowDefinition,
        result: StepResult
    ) -> WorkflowState:
        """Complete a step with results, enforcing checkpoint validation.

        If the step has checkpoints and the result includes metrics in its
        outputs, the checkpoints are validated automatically. If any
        checkpoint fails, the step is marked FAILED and the workflow does
        NOT advance — the agent must fix the issue and retry.

        Args:
            state: Current workflow state
            workflow: Workflow definition
            result: Step execution result

        Returns:
            Updated WorkflowState
        """
        state.step_results[result.step_name] = result

        # Add outputs to context
        for key, value in result.outputs.items():
            state.context[f"{result.step_name}_{key}"] = value

        # Auto-validate checkpoints if step has them and result has metrics
        step = workflow.get_step(result.step_name)
        if (
            step
            and step.checkpoints
            and result.outputs
            and result.status == StepStatus.COMPLETED
        ):
            checkpoint_results = self.validate_checkpoints(step, result.outputs)
            result.checkpoint_results = checkpoint_results

            if any(not passed for passed in checkpoint_results.values()):
                failed_checks = [k for k, v in checkpoint_results.items() if not v]
                result.status = StepStatus.FAILED
                result.error = f"Checkpoint(s) failed: {', '.join(failed_checks)}"
                state.step_statuses[result.step_name] = StepStatus.FAILED
                logger.warning(
                    f"Step {result.step_name} failed checkpoints: {failed_checks}"
                )
                return state

        # Set status and advance if completed
        state.step_statuses[result.step_name] = result.status
        if result.status == StepStatus.COMPLETED:
            return self.advance_step(state, workflow)

        return state

    def retry_step(
        self,
        state: WorkflowState,
        workflow: WorkflowDefinition,
    ) -> WorkflowState:
        """Reset the current step for re-iteration after a checkpoint failure.

        Clears the previous result and sets the step back to IN_PROGRESS
        so the agent can adjust gains, re-simulate, and re-validate.

        Args:
            state: Current workflow state
            workflow: Workflow definition

        Returns:
            Updated WorkflowState with step reset to IN_PROGRESS
        """
        if state.current_step_name:
            state.step_statuses[state.current_step_name] = StepStatus.IN_PROGRESS
            state.step_results.pop(state.current_step_name, None)
            logger.info(f"Retrying step: {state.current_step_name}")
        return state

    def validate_checkpoints(
        self,
        step: WorkflowStep,
        metrics: Dict[str, float]
    ) -> Dict[str, bool]:
        """Validate checkpoint metrics against thresholds.

        Args:
            step: Step with checkpoints to validate
            metrics: Measured metric values

        Returns:
            Dict mapping checkpoint name to pass/fail
        """
        results = {}
        for checkpoint in step.checkpoints:
            if checkpoint.check in metrics and checkpoint.threshold is not None:
                value = metrics[checkpoint.check]
                threshold = checkpoint.threshold

                if checkpoint.comparison == ">=":
                    passed = value >= threshold
                elif checkpoint.comparison == "<=":
                    passed = value <= threshold
                elif checkpoint.comparison == ">":
                    passed = value > threshold
                elif checkpoint.comparison == "<":
                    passed = value < threshold
                elif checkpoint.comparison == "==":
                    passed = abs(value - threshold) < 1e-9
                else:
                    passed = False

                results[checkpoint.check] = passed
                logger.debug(
                    f"Checkpoint {checkpoint.check}: {value} {checkpoint.comparison} "
                    f"{threshold} -> {'PASS' if passed else 'FAIL'}"
                )

        return results

    def get_workflow_summary(
        self,
        state: WorkflowState,
        workflow: WorkflowDefinition
    ) -> str:
        """Generate a summary of workflow progress.

        Args:
            state: Current workflow state
            workflow: Workflow definition

        Returns:
            Summary string
        """
        lines = [
            f"## Workflow Summary: {workflow.name}",
            "",
            "### Progress:",
        ]

        for i, step in enumerate(workflow.steps):
            status = state.step_statuses.get(step.name, StepStatus.PENDING)
            status_icon = {
                StepStatus.COMPLETED: "✅",
                StepStatus.IN_PROGRESS: "🔄",
                StepStatus.WAITING_INPUT: "⏳",
                StepStatus.PENDING: "⬜",
                StepStatus.SKIPPED: "⏭️",
                StepStatus.FAILED: "❌",
            }.get(status, "⬜")

            lines.append(f"{status_icon} {i + 1}. {step.name}: {status.value}")

        if state.context:
            lines.extend([
                "",
                "### Collected Information:",
            ])
            for key, value in state.context.items():
                lines.append(f"- **{key}**: {value}")

        return "\n".join(lines)


# Global workflow engine instance
_engine: Optional[WorkflowEngine] = None


def get_workflow_engine() -> WorkflowEngine:
    """Get the global workflow engine instance.

    Returns:
        WorkflowEngine singleton
    """
    global _engine
    if _engine is None:
        _engine = WorkflowEngine()
    return _engine

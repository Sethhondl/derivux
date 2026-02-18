"""
Workflow Parser - Parse YAML workflow definitions.

This module handles loading and parsing workflow templates from YAML files.
Workflows define multi-step engineering processes with:
- Trigger phrases for automatic detection
- Agent assignment
- Step definitions with prompts, actions, and checkpoints
- Question groups for user interaction

YAML Structure:
```yaml
name: Workflow Name
trigger_phrases: ["phrase1", "phrase2"]
agent: controls
description: What this workflow does
workflow:
  - step: step_name
    description: What this step does
    question_group:
      text: Question to ask
      options:
        - {id: opt1, label: "Option 1", description: "Details"}
    prompts:
      - "Prompt to guide the agent"
    auto_actions:
      - "Action to perform automatically"
    checkpoints:
      - {check: "metric_name", threshold: 6, unit: "dB"}
```
"""

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, FrozenSet, List, Optional, Tuple

import yaml

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class WorkflowQuestionGroup:
    """A question group within a workflow step.

    Question groups provide interactive choices to guide the workflow.
    They integrate with the session's Question Group UI.

    Attributes:
        text: The question text to display
        header: Short header for the question (shown as chip/tag)
        options: List of options, each with id, label, description
        multi_select: Whether multiple options can be selected
    """
    text: str
    header: str
    options: Tuple[Dict[str, str], ...]  # Frozen tuple for hashability
    multi_select: bool = False

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "WorkflowQuestionGroup":
        """Create from dictionary."""
        options = tuple(data.get("options", []))
        return cls(
            text=data.get("text", ""),
            header=data.get("header", "Step"),
            options=options,
            multi_select=data.get("multi_select", False),
        )


@dataclass(frozen=True)
class WorkflowCheckpoint:
    """A verification checkpoint within a workflow step.

    Checkpoints define metrics that should be checked after a step
    completes. They enable automatic validation of engineering results.

    Attributes:
        check: Name of the check/metric (e.g., "stability_margin")
        threshold: Numeric threshold value
        unit: Unit for the threshold (e.g., "dB", "deg", "%")
        comparison: Comparison operator (">=", "<=", "==", ">", "<")
        description: Human-readable description of the check
    """
    check: str
    threshold: Optional[float] = None
    unit: str = ""
    comparison: str = ">="
    description: str = ""

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "WorkflowCheckpoint":
        """Create from dictionary."""
        if isinstance(data, str):
            # Simple string format: just a description
            return cls(check=data, description=data)
        return cls(
            check=data.get("check", ""),
            threshold=data.get("threshold"),
            unit=data.get("unit", ""),
            comparison=data.get("comparison", ">="),
            description=data.get("description", data.get("check", "")),
        )


@dataclass(frozen=True)
class WorkflowStep:
    """A single step in a workflow.

    Each step represents a phase in the engineering process.
    Steps can have prompts, auto-actions, question groups, and checkpoints.

    Attributes:
        name: Step identifier (e.g., "gather_requirements")
        description: What this step accomplishes
        prompts: List of prompts to guide the agent
        auto_actions: Actions to perform automatically
        question_group: Optional interactive question
        checkpoints: Verification checks after this step
        outputs: Expected outputs from this step
        next_step: Name of next step (or None for sequential)
    """
    name: str
    description: str = ""
    prompts: Tuple[str, ...] = ()
    auto_actions: Tuple[str, ...] = ()
    question_group: Optional[WorkflowQuestionGroup] = None
    checkpoints: Tuple[WorkflowCheckpoint, ...] = ()
    outputs: Tuple[str, ...] = ()
    next_step: Optional[str] = None

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "WorkflowStep":
        """Create from dictionary."""
        # Parse question group if present
        qg_data = data.get("question_group")
        question_group = WorkflowQuestionGroup.from_dict(qg_data) if qg_data else None

        # Parse checkpoints
        checkpoints = tuple(
            WorkflowCheckpoint.from_dict(cp)
            for cp in data.get("checkpoints", [])
        )

        return cls(
            name=data.get("step", data.get("name", "")),
            description=data.get("description", ""),
            prompts=tuple(data.get("prompts", [])),
            auto_actions=tuple(data.get("auto_actions", [])),
            question_group=question_group,
            checkpoints=checkpoints,
            outputs=tuple(data.get("outputs", [])),
            next_step=data.get("next_step"),
        )


@dataclass(frozen=True)
class WorkflowDefinition:
    """Complete workflow definition loaded from YAML.

    This is an immutable representation of a workflow template.
    It includes metadata for workflow detection and routing,
    plus the step definitions that make up the workflow.

    Attributes:
        name: Human-readable workflow name
        trigger_phrases: Phrases that trigger this workflow
        agent: Preferred agent for this workflow
        description: What this workflow accomplishes
        steps: Ordered list of workflow steps
        file_path: Source YAML file path (for debugging)
    """
    name: str
    trigger_phrases: FrozenSet[str]
    agent: str
    description: str = ""
    steps: Tuple[WorkflowStep, ...] = ()
    file_path: Optional[str] = None

    def get_step(self, name: str) -> Optional[WorkflowStep]:
        """Get a step by name.

        Args:
            name: Step name to find

        Returns:
            WorkflowStep or None if not found
        """
        for step in self.steps:
            if step.name == name:
                return step
        return None

    def get_step_index(self, name: str) -> int:
        """Get the index of a step by name.

        Args:
            name: Step name to find

        Returns:
            Step index or -1 if not found
        """
        for i, step in enumerate(self.steps):
            if step.name == name:
                return i
        return -1

    @property
    def first_step(self) -> Optional[WorkflowStep]:
        """Get the first step in the workflow."""
        return self.steps[0] if self.steps else None

    @property
    def step_names(self) -> List[str]:
        """Get list of all step names."""
        return [step.name for step in self.steps]

    def matches_trigger(self, message: str) -> bool:
        """Check if a message matches any trigger phrase.

        Args:
            message: User's message to check

        Returns:
            True if message contains a trigger phrase
        """
        message_lower = message.lower()
        for phrase in self.trigger_phrases:
            if phrase.lower() in message_lower:
                return True
        return False

    @classmethod
    def from_dict(cls, data: Dict[str, Any], file_path: Optional[str] = None) -> "WorkflowDefinition":
        """Create from dictionary (parsed YAML).

        Args:
            data: Parsed YAML dictionary
            file_path: Optional source file path

        Returns:
            WorkflowDefinition instance
        """
        # Parse steps
        steps = tuple(
            WorkflowStep.from_dict(step_data)
            for step_data in data.get("workflow", [])
        )

        # Parse trigger phrases
        trigger_phrases = frozenset(data.get("trigger_phrases", []))

        return cls(
            name=data.get("name", "Unnamed Workflow"),
            trigger_phrases=trigger_phrases,
            agent=data.get("agent", "general"),
            description=data.get("description", ""),
            steps=steps,
            file_path=file_path,
        )


def parse_workflow(yaml_content: str, file_path: Optional[str] = None) -> WorkflowDefinition:
    """Parse a workflow from YAML content.

    Args:
        yaml_content: YAML string to parse
        file_path: Optional source file path for error messages

    Returns:
        WorkflowDefinition instance

    Raises:
        yaml.YAMLError: If YAML is invalid
        ValueError: If required fields are missing
    """
    data = yaml.safe_load(yaml_content)

    if not data:
        raise ValueError(f"Empty workflow file: {file_path}")

    if "name" not in data:
        raise ValueError(f"Workflow missing 'name' field: {file_path}")

    return WorkflowDefinition.from_dict(data, file_path)


def load_workflow(file_path: str) -> WorkflowDefinition:
    """Load a workflow from a YAML file.

    Args:
        file_path: Path to the YAML file

    Returns:
        WorkflowDefinition instance

    Raises:
        FileNotFoundError: If file doesn't exist
        yaml.YAMLError: If YAML is invalid
        ValueError: If required fields are missing
    """
    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"Workflow file not found: {file_path}")

    with open(path, 'r', encoding='utf-8') as f:
        content = f.read()

    return parse_workflow(content, file_path=str(path))


def load_all_workflows(workflows_dir: str) -> List[WorkflowDefinition]:
    """Load all workflows from a directory.

    Args:
        workflows_dir: Path to directory containing YAML workflow files

    Returns:
        List of WorkflowDefinition instances
    """
    path = Path(workflows_dir)
    if not path.exists():
        logger.warning(f"Workflows directory not found: {workflows_dir}")
        return []

    workflows = []
    for yaml_file in path.glob("*.yaml"):
        try:
            workflow = load_workflow(str(yaml_file))
            workflows.append(workflow)
            logger.debug(f"Loaded workflow: {workflow.name} from {yaml_file}")
        except Exception as e:
            logger.error(f"Failed to load workflow {yaml_file}: {e}")

    # Also check .yml extension
    for yml_file in path.glob("*.yml"):
        try:
            workflow = load_workflow(str(yml_file))
            workflows.append(workflow)
            logger.debug(f"Loaded workflow: {workflow.name} from {yml_file}")
        except Exception as e:
            logger.error(f"Failed to load workflow {yml_file}: {e}")

    return workflows


def find_matching_workflow(
    message: str,
    workflows: List[WorkflowDefinition]
) -> Optional[WorkflowDefinition]:
    """Find a workflow that matches a user message.

    Checks each workflow's trigger phrases against the message.

    Args:
        message: User's message
        workflows: List of available workflows

    Returns:
        Matching WorkflowDefinition or None
    """
    for workflow in workflows:
        if workflow.matches_trigger(message):
            logger.debug(f"Message matches workflow: {workflow.name}")
            return workflow
    return None

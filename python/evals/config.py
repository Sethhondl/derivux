"""
Configuration settings for the evaluation framework.
"""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional


@dataclass
class EvalConfig:
    """Configuration for evaluation runs."""

    # Paths
    test_cases_dir: Path = field(default_factory=lambda: Path(__file__).parent / "test_cases")
    output_dir: Path = field(default_factory=lambda: Path(__file__).parent / "results")

    # Timeouts (in seconds)
    default_timeout: int = 60
    judge_timeout: int = 30

    # Pass/fail thresholds
    pass_threshold: float = 0.7  # Minimum score to pass a test case

    # Judge model configuration
    judge_model: str = "claude-sonnet-4-5"
    judge_max_tokens: int = 1024

    # Agent configuration
    agent_model: Optional[str] = None  # Use default if None
    agent_max_turns: int = 10

    # Retry configuration
    max_retries: int = 2
    retry_delay: float = 1.0  # seconds

    # Mock MATLAB settings
    use_mock_matlab: bool = True

    # E2E mode: drive prompts through the real SessionProcessor pipeline
    e2e_mode: bool = False
    agent_name: str = "general"
    matlab_session_name: Optional[str] = None

    def __post_init__(self):
        """Ensure directories exist and adjust defaults for E2E mode."""
        self.test_cases_dir = Path(self.test_cases_dir)
        self.output_dir = Path(self.output_dir)

        # E2E tests need more time (SDK startup + tool execution)
        if self.e2e_mode and self.default_timeout < 120:
            self.default_timeout = 120


# Default configuration instance
DEFAULT_CONFIG = EvalConfig()

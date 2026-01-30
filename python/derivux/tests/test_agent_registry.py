"""
Unit tests for the Agent Registry.
"""

import pytest
import tempfile
from pathlib import Path
from ..agent.registry import Agent, RoutingResult, create_default_agents
from ..config.markdown import AgentDefinition
from ..permission import Permission


class TestAgentRegistry:
    """Tests for the global Agent registry."""

    def setup_method(self):
        """Clear registry before each test."""
        Agent.clear()
        Permission.clear()

    def teardown_method(self):
        """Clear registry after each test."""
        Agent.clear()
        Permission.clear()

    def test_register_agent(self):
        """Test registering an agent directly."""
        agent = AgentDefinition(
            name="test",
            description="Test agent",
            mode="subagent",
            command="/test",
            system_prompt="You are a test agent."
        )
        Agent.register(agent)

        result = Agent.get("test")
        assert result is not None
        assert result.name == "test"
        assert result.command == "/test"

    def test_get_by_command(self):
        """Test getting an agent by command prefix."""
        agent = AgentDefinition(
            name="git",
            command="/git",
            mode="subagent"
        )
        Agent.register(agent)

        result = Agent.get_by_command("/git")
        assert result is not None
        assert result.name == "git"

        missing = Agent.get_by_command("/unknown")
        assert missing is None

    def test_list_agents(self):
        """Test listing all agents."""
        Agent.register(AgentDefinition(name="a", mode="subagent"))
        Agent.register(AgentDefinition(name="b", mode="subagent"))
        Agent.register(AgentDefinition(name="c", mode="primary"))

        agents = Agent.list()
        assert len(agents) == 3

        names = Agent.list_names()
        assert "a" in names
        assert "b" in names
        assert "c" in names

    def test_list_primary_and_subagents(self):
        """Test filtering by agent mode."""
        Agent.register(AgentDefinition(name="build", mode="primary"))
        Agent.register(AgentDefinition(name="plan", mode="primary"))
        Agent.register(AgentDefinition(name="git", mode="subagent"))

        primary = Agent.list_primary()
        assert len(primary) == 2
        assert all(a.is_primary for a in primary)

        subagents = Agent.list_subagents()
        assert len(subagents) == 1
        assert all(a.is_subagent for a in subagents)

    def test_list_commands(self):
        """Test listing available commands."""
        Agent.register(AgentDefinition(name="git", command="/git", mode="subagent"))
        Agent.register(AgentDefinition(name="sim", command="/simulink", mode="subagent"))
        Agent.register(AgentDefinition(name="build", command="", mode="primary"))  # No command

        commands = Agent.list_commands()
        assert "/git" in commands
        assert "/simulink" in commands
        assert "" not in commands

    def test_default_agent(self):
        """Test getting the default primary agent."""
        Agent.register(AgentDefinition(name="build", mode="primary"))
        Agent.register(AgentDefinition(name="plan", mode="primary"))

        # Default should be 'build' (initial setting)
        default = Agent.default()
        assert default is not None
        assert default.name == "build"

    def test_switch_primary(self):
        """Test switching primary agent."""
        Agent.register(AgentDefinition(name="build", mode="primary"))
        Agent.register(AgentDefinition(name="plan", mode="primary"))

        success = Agent.switch("plan")
        assert success
        assert Agent.default().name == "plan"

        success = Agent.switch("build")
        assert success
        assert Agent.default().name == "build"

        # Can't switch to non-primary
        Agent.register(AgentDefinition(name="git", mode="subagent"))
        success = Agent.switch("git")
        assert not success
        assert Agent.default().name == "build"  # Unchanged

    def test_load_from_directory(self):
        """Test loading agents from markdown files."""
        with tempfile.TemporaryDirectory() as tmpdir:
            agents_dir = Path(tmpdir)

            # Create agent files
            (agents_dir / "build.md").write_text("""---
description: Build agent
mode: primary
---
Build system prompt.
""")
            (agents_dir / "git.md").write_text("""---
description: Git agent
mode: subagent
command: /git
---
Git system prompt.
""")

            count = Agent.load(str(agents_dir))
            assert count == 2

            build = Agent.get("build")
            assert build is not None
            assert build.is_primary

            git = Agent.get("git")
            assert git is not None
            assert git.is_subagent
            assert git.command == "/git"


class TestAgentRouting:
    """Tests for message routing."""

    def setup_method(self):
        """Set up agents for routing tests."""
        Agent.clear()
        Permission.clear()

        # Register test agents
        Agent.register(AgentDefinition(
            name="build",
            mode="primary",
            description="Build agent"
        ))
        Agent.register(AgentDefinition(
            name="git",
            mode="subagent",
            command="/git",
            description="Git agent"
        ))
        Agent.register(AgentDefinition(
            name="simulink",
            mode="subagent",
            command="/simulink",
            description="Simulink agent"
        ))

    def teardown_method(self):
        Agent.clear()
        Permission.clear()

    def test_route_explicit_command(self):
        """Test routing via explicit /command."""
        result = Agent.route("/git status")

        assert result.routing_type == "command"
        assert result.agent.name == "git"
        assert result.cleaned_message == "status"
        assert "Explicit command" in result.reason

    def test_route_explicit_command_case_insensitive(self):
        """Test that commands are case-insensitive."""
        result = Agent.route("/GIT status")

        assert result.routing_type == "command"
        assert result.agent.name == "git"

    def test_route_mention(self):
        """Test routing via @mention."""
        result = Agent.route("@simulink help me with this model")

        assert result.routing_type == "mention"
        assert result.agent.name == "simulink"
        assert result.cleaned_message == "help me with this model"
        assert "@mention" in result.reason

    def test_route_default_fallback(self):
        """Test routing to default agent when no match."""
        result = Agent.route("just a regular message")

        assert result.routing_type == "default"
        assert result.agent.name == "build"  # Current primary
        assert result.cleaned_message == "just a regular message"

    def test_route_command_priority_over_mention(self):
        """Test that /command takes priority over @mention."""
        result = Agent.route("/git @simulink do something")

        assert result.routing_type == "command"
        assert result.agent.name == "git"


class TestCreateDefaultAgents:
    """Tests for default agent creation."""

    def setup_method(self):
        Agent.clear()
        Permission.clear()

    def teardown_method(self):
        Agent.clear()
        Permission.clear()

    def test_create_default_agents(self):
        """Test that default agents are created correctly."""
        create_default_agents()

        # Check core agents exist
        assert Agent.get("build") is not None
        assert Agent.get("plan") is not None
        assert Agent.get("simulink") is not None
        assert Agent.get("git") is not None
        assert Agent.get("general") is not None

        # Check modes
        assert Agent.get("build").is_primary
        assert Agent.get("plan").is_primary
        assert Agent.get("simulink").is_subagent
        assert Agent.get("git").is_subagent

        # Check commands
        assert Agent.get("simulink").command == "/simulink"
        assert Agent.get("git").command == "/git"

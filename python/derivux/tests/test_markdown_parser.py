"""
Unit tests for the Markdown Parser.
"""

import pytest
import tempfile
from pathlib import Path
from ..config.markdown import MarkdownParser, AgentDefinition, load_agent_from_file, load_all_agents


class TestMarkdownParser:
    """Tests for the MarkdownParser class."""

    def test_parse_full_frontmatter(self):
        """Test parsing markdown with complete frontmatter."""
        content = """---
description: Test agent description
mode: primary
command: /test
thinking_budget: 16384
permissions:
  matlab_execute: allow
  file_write: deny
---

This is the system prompt content.

## Capabilities

- Do things
- Do other things
"""
        parser = MarkdownParser()
        agent = parser.parse_content(content, "test")

        assert agent.name == "test"
        assert agent.description == "Test agent description"
        assert agent.mode == "primary"
        assert agent.command == "/test"
        assert agent.thinking_budget == 16384
        assert agent.permissions.get("matlab_execute") == "allow"
        assert agent.permissions.get("file_write") == "deny"
        assert "This is the system prompt content." in agent.system_prompt
        assert "## Capabilities" in agent.system_prompt

    def test_parse_minimal_frontmatter(self):
        """Test parsing with minimal frontmatter."""
        content = """---
description: Minimal agent
---

Just a simple prompt.
"""
        parser = MarkdownParser()
        agent = parser.parse_content(content, "minimal")

        assert agent.name == "minimal"
        assert agent.description == "Minimal agent"
        assert agent.mode == "subagent"  # Default
        assert agent.command == "/minimal"  # Auto-generated
        assert agent.thinking_budget is None
        assert agent.permissions == {}
        assert agent.system_prompt.strip() == "Just a simple prompt."

    def test_parse_no_frontmatter(self):
        """Test parsing markdown without frontmatter."""
        content = """# Agent

This is just markdown content without YAML frontmatter.
"""
        parser = MarkdownParser()
        agent = parser.parse_content(content, "no_front")

        assert agent.name == "no_front"
        assert agent.description == ""
        assert agent.mode == "subagent"
        assert agent.system_prompt == content.strip()

    def test_parse_file(self):
        """Test parsing from a file."""
        with tempfile.TemporaryDirectory() as tmpdir:
            file_path = Path(tmpdir) / "my_agent.md"
            file_path.write_text("""---
description: File-based agent
mode: subagent
---

Agent loaded from file.
""")

            parser = MarkdownParser()
            agent = parser.parse_file(str(file_path))

            assert agent.name == "my_agent"
            assert agent.description == "File-based agent"
            assert agent.file_path == str(file_path)

    def test_parse_file_not_found(self):
        """Test that missing file raises error."""
        parser = MarkdownParser()

        with pytest.raises(FileNotFoundError):
            parser.parse_file("/nonexistent/path.md")


class TestAgentDefinition:
    """Tests for the AgentDefinition dataclass."""

    def test_is_primary(self):
        """Test is_primary property."""
        primary = AgentDefinition(name="build", mode="primary")
        subagent = AgentDefinition(name="git", mode="subagent")

        assert primary.is_primary
        assert not primary.is_subagent

        assert subagent.is_subagent
        assert not subagent.is_primary


class TestLoadAgentFunctions:
    """Tests for the convenience loading functions."""

    def test_load_agent_from_file(self):
        """Test load_agent_from_file function."""
        with tempfile.TemporaryDirectory() as tmpdir:
            file_path = Path(tmpdir) / "agent.md"
            file_path.write_text("""---
description: Test
---
Prompt.
""")

            agent = load_agent_from_file(str(file_path))
            assert agent.name == "agent"
            assert agent.description == "Test"

    def test_load_all_agents(self):
        """Test load_all_agents function."""
        with tempfile.TemporaryDirectory() as tmpdir:
            agents_dir = Path(tmpdir)

            (agents_dir / "agent_a.md").write_text("""---
description: Agent A
---
Prompt A.
""")
            (agents_dir / "agent_b.md").write_text("""---
description: Agent B
---
Prompt B.
""")
            # Non-markdown file should be ignored
            (agents_dir / "notes.txt").write_text("Not an agent")

            agents = load_all_agents(str(agents_dir))

            assert len(agents) == 2
            names = [a.name for a in agents]
            assert "agent_a" in names
            assert "agent_b" in names

    def test_load_all_agents_empty_dir(self):
        """Test loading from empty directory."""
        with tempfile.TemporaryDirectory() as tmpdir:
            agents = load_all_agents(tmpdir)
            assert agents == []

    def test_load_all_agents_nonexistent_dir(self):
        """Test loading from nonexistent directory."""
        agents = load_all_agents("/nonexistent/path")
        assert agents == []

"""
Unit tests for the Config Loader.
"""

import pytest
import tempfile
import json
import os
from pathlib import Path
from ..config.loader import ConfigLoader, DerivuxConfig, load_config
from ..config.models import DEFAULT_MODEL_ID


class TestConfigLoader:
    """Tests for the ConfigLoader class."""

    def test_default_config(self):
        """Test loading config with no files returns defaults."""
        with tempfile.TemporaryDirectory() as tmpdir:
            loader = ConfigLoader(
                project_root=tmpdir,
                home_dir=tmpdir
            )
            config = loader.load()

            assert config.model == DEFAULT_MODEL_ID
            assert config.primary_agent == "build"
            assert config.agents_dir == ".derivux/agents"
            assert config.log_level == "INFO"

    def test_load_global_config(self):
        """Test loading global config from home directory."""
        with tempfile.TemporaryDirectory() as tmpdir:
            # Create global config
            global_dir = Path(tmpdir) / ".derivux"
            global_dir.mkdir()
            global_config = {
                "model": "claude-opus-4-5-20251101",
                "log_level": "DEBUG"
            }
            with open(global_dir / "config.json", "w") as f:
                json.dump(global_config, f)

            loader = ConfigLoader(
                project_root=tmpdir,
                home_dir=tmpdir
            )
            config = loader.load()

            # Legacy ID should be auto-migrated
            assert config.model == "claude-opus-4-6"
            assert config.log_level == "DEBUG"
            # Default for unset values
            assert config.primary_agent == "build"

    def test_project_config_overrides_global(self):
        """Test that project config overrides global config."""
        with tempfile.TemporaryDirectory() as tmpdir:
            # Create global config
            global_dir = Path(tmpdir) / ".derivux"
            global_dir.mkdir()
            global_config = {
                "model": "claude-opus-4-5-20251101",
                "log_level": "DEBUG"
            }
            with open(global_dir / "config.json", "w") as f:
                json.dump(global_config, f)

            # Create project config
            project_dir = Path(tmpdir) / "project"
            project_dir.mkdir()
            project_config_dir = project_dir / ".derivux"
            project_config_dir.mkdir()
            project_config = {
                "log_level": "INFO"  # Override
            }
            with open(project_config_dir / "config.json", "w") as f:
                json.dump(project_config, f)

            loader = ConfigLoader(
                project_root=str(project_dir),
                home_dir=tmpdir
            )
            config = loader.load()

            # Model from global (migrated), log_level from project
            assert config.model == "claude-opus-4-6"
            assert config.log_level == "INFO"

    def test_environment_variable_override(self):
        """Test that environment variables override file config."""
        with tempfile.TemporaryDirectory() as tmpdir:
            # Set environment variable
            os.environ["DERIVUX_MODEL"] = "claude-haiku-3-5-20241101"
            os.environ["DERIVUX_LOG_LEVEL"] = "WARNING"

            try:
                loader = ConfigLoader(
                    project_root=tmpdir,
                    home_dir=tmpdir
                )
                config = loader.load()

                assert config.model == "claude-haiku-3-5-20241101"
                assert config.log_level == "WARNING"
            finally:
                # Clean up
                del os.environ["DERIVUX_MODEL"]
                del os.environ["DERIVUX_LOG_LEVEL"]

    def test_get_agents_dir_relative(self):
        """Test getting agents directory with relative path."""
        with tempfile.TemporaryDirectory() as tmpdir:
            loader = ConfigLoader(project_root=tmpdir, home_dir=tmpdir)
            agents_dir = loader.get_agents_dir()

            assert str(agents_dir) == str(Path(tmpdir) / ".derivux" / "agents")

    def test_list_agent_files(self):
        """Test listing agent markdown files."""
        with tempfile.TemporaryDirectory() as tmpdir:
            # Create agents directory with files
            agents_dir = Path(tmpdir) / ".derivux" / "agents"
            agents_dir.mkdir(parents=True)

            (agents_dir / "build.md").write_text("# Build Agent")
            (agents_dir / "plan.md").write_text("# Plan Agent")
            (agents_dir / "not_agent.txt").write_text("Not an agent")

            loader = ConfigLoader(project_root=tmpdir, home_dir=tmpdir)
            files = loader.list_agent_files()

            assert len(files) == 2
            names = [f.stem for f in files]
            assert "build" in names
            assert "plan" in names

    def test_invalid_json_gracefully_handled(self):
        """Test that invalid JSON config files are handled gracefully."""
        with tempfile.TemporaryDirectory() as tmpdir:
            # Create invalid config
            config_dir = Path(tmpdir) / ".derivux"
            config_dir.mkdir()
            with open(config_dir / "config.json", "w") as f:
                f.write("{ invalid json }")

            loader = ConfigLoader(
                project_root=tmpdir,
                home_dir=tmpdir
            )
            # Should not raise, returns defaults
            config = loader.load()

            assert config.model == DEFAULT_MODEL_ID


class TestDerivuxConfig:
    """Tests for the DerivuxConfig dataclass."""

    def test_to_dict(self):
        """Test converting config to dictionary."""
        config = DerivuxConfig(
            model="test-model",
            primary_agent="test",
            log_level="DEBUG"
        )

        d = config.to_dict()

        assert d["model"] == "test-model"
        assert d["primary_agent"] == "test"
        assert d["log_level"] == "DEBUG"


class TestModelMigration:
    """Tests for automatic model ID migration in the config loader."""

    def test_opus_4_5_migrates_to_4_6(self):
        """Config with claude-opus-4-5-20251101 should auto-migrate to claude-opus-4-6."""
        with tempfile.TemporaryDirectory() as tmpdir:
            config_dir = Path(tmpdir) / ".derivux"
            config_dir.mkdir()
            with open(config_dir / "config.json", "w") as f:
                json.dump({"model": "claude-opus-4-5-20251101"}, f)

            loader = ConfigLoader(project_root=tmpdir, home_dir=tmpdir)
            config = loader.load()
            assert config.model == "claude-opus-4-6"

    def test_opus_alias_migrates(self):
        """Config with bare claude-opus-4-5 alias should migrate to claude-opus-4-6."""
        with tempfile.TemporaryDirectory() as tmpdir:
            config_dir = Path(tmpdir) / ".derivux"
            config_dir.mkdir()
            with open(config_dir / "config.json", "w") as f:
                json.dump({"model": "claude-opus-4-5"}, f)

            loader = ConfigLoader(project_root=tmpdir, home_dir=tmpdir)
            config = loader.load()
            assert config.model == "claude-opus-4-6"

    def test_sonnet_date_stamped_migrates(self):
        """Config with date-stamped sonnet should migrate to alias."""
        with tempfile.TemporaryDirectory() as tmpdir:
            config_dir = Path(tmpdir) / ".derivux"
            config_dir.mkdir()
            with open(config_dir / "config.json", "w") as f:
                json.dump({"model": "claude-sonnet-4-5-20250929"}, f)

            loader = ConfigLoader(project_root=tmpdir, home_dir=tmpdir)
            config = loader.load()
            assert config.model == "claude-sonnet-4-5"

    def test_canonical_id_unchanged(self):
        """Config with current canonical ID should remain unchanged."""
        with tempfile.TemporaryDirectory() as tmpdir:
            config_dir = Path(tmpdir) / ".derivux"
            config_dir.mkdir()
            with open(config_dir / "config.json", "w") as f:
                json.dump({"model": "claude-opus-4-6"}, f)

            loader = ConfigLoader(project_root=tmpdir, home_dir=tmpdir)
            config = loader.load()
            assert config.model == "claude-opus-4-6"

    def test_env_var_model_also_migrates(self):
        """Model set via DERIVUX_MODEL env var should also be migrated."""
        with tempfile.TemporaryDirectory() as tmpdir:
            os.environ["DERIVUX_MODEL"] = "claude-opus-4-5-20251101"
            try:
                loader = ConfigLoader(project_root=tmpdir, home_dir=tmpdir)
                config = loader.load()
                assert config.model == "claude-opus-4-6"
            finally:
                del os.environ["DERIVUX_MODEL"]


class TestLoadConfigFunction:
    """Tests for the convenience load_config function."""

    def test_load_config(self):
        """Test the load_config convenience function."""
        with tempfile.TemporaryDirectory() as tmpdir:
            config = load_config(project_root=tmpdir)
            assert isinstance(config, DerivuxConfig)

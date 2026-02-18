# CLAUDE.md - Project Context for Claude Code

## Overview

**Derivux for MATLAB** — A MATLAB toolbox integrating Claude AI into MATLAB and Simulink.
Target users: mechanical engineers and MATLAB developers working on control systems and simulation.
Architecture: MATLAB frontend (webwindow UI) → Python backend (MatlabBridge) → Claude Agent SDK.
Quick start: `derivux.launch()` in MATLAB.

## Project Structure

```
derivux/
├── python/
│   ├── derivux/
│   │   ├── agent/              # Agent config, registry, keyword routing, hidden prompts
│   │   ├── config/             # Config loader, models, cascading settings
│   │   ├── context/            # Conversation context analyzer
│   │   ├── core/               # Event bus, state management, error types
│   │   ├── engine/             # Subprocess engine (worker.py, subprocess_client.py)
│   │   ├── matlab/             # MATLAB command execution (execute.py)
│   │   ├── media/              # Image/media handling
│   │   ├── permission/         # Execution permission checks
│   │   ├── session/            # Session lifecycle, processor, conversation logging
│   │   ├── simulink/           # Model ops, hierarchy, layout, simulation, capture
│   │   ├── tool/               # Tool base class, builtins, registry, validation
│   │   ├── verify/             # Verification checks (controls.py, signals.py)
│   │   ├── workflow/           # Workflow parser and engine
│   │   ├── bridge.py           # MatlabBridge — single entry point to MATLAB engine
│   │   ├── logger.py           # StructuredLogger with JSON-lines output
│   │   └── tests/              # Tier 1: Python unit tests (pytest, no MATLAB)
│   ├── tests/
│   │   └── integration/        # Tier 2: Integration tests (real MATLAB, auto-skip)
│   └── evals/
│       ├── runner.py           # Eval runner (python -m evals.runner)
│       ├── evaluator.py        # LLM-as-judge evaluation
│       ├── mock_matlab.py      # Mock MATLAB for CI/offline
│       └── test_cases/         # YAML eval definitions (controls, simulink, matlab)
├── toolbox/
│   ├── +derivux/
│   │   ├── +config/            # CredentialStore, Settings
│   │   ├── +logging/           # LogConfig, Logger
│   │   ├── DerivuxApp.m        # Main application class
│   │   ├── CodeExecutor.m      # MATLAB code execution
│   │   ├── SimulinkBridge.m    # Simulink integration
│   │   ├── ChatUIController.m  # Web UI controller
│   │   └── launch.m            # Entry point
│   └── chat_ui/                # Web UI (HTML/CSS/JS)
│       ├── index.html
│       ├── css/
│       └── js/                 # app.js, components/ (auth, messages, settings), core/
├── .derivux/
│   ├── agents/                 # Agent markdown definitions (controls, signals, simulink, etc.)
│   ├── workflows/              # YAML workflow definitions (pid_design, state_space, etc.)
│   └── onboarding/             # First-run onboarding content
├── tests/                      # MATLAB unit tests (runAllTests.m, t*.m files)
├── scripts/                    # Helper scripts (worktree.sh)
└── logs/                       # Runtime logs (JSON-lines + plain text)
```

## Architecture

### Subprocess Engine
All MATLAB execution goes through the subprocess engine (`engine/worker.py` + `engine/subprocess_client.py`).
This avoids deadlocks that occur when the MATLAB engine API is called from async Python contexts.
The worker runs in a separate process and communicates via IPC.

### MatlabBridge
`bridge.py` is the single entry point between Python and the MATLAB engine.
Changes here require testing from both the MATLAB and Python sides.

### Agent System
Agent behavior is defined in markdown files under `.derivux/agents/` (not in Python code).
The registry (`agent/registry.py`) routes to agents based on keyword matching and configuration.

### Config Cascading
Settings resolve in order: global (`~/.derivux`) < project (`.derivux`) < env vars < runtime overrides.
Config models are in `config/models.py`, loading logic in `config/loader.py`.

## Requirements

- MATLAB R2025b+
- Python 3.10+
- `pip install -r python/requirements.txt` (claude-agent-sdk, anyio, pyyaml, anthropic)
- `matlabengine` package optional (install separately; falls back to CLI wrapper mode)

## Testing

Three-tier testing architecture: fast unit tests at the base, integration tests with real MATLAB in the middle, agent evals at the top.

```
            /\
           /  \   Tier 3: Agent Evals (22 cases)
          / E2E\   Real MATLAB + Claude API
         /______\   python -m evals.runner --e2e --use-real-matlab
        /        \
       /  Tier 2  \   Integration Tests (~20 tests)
      / Real MATLAB\   pytest, no Claude API
     /______________\   pytest python/tests/integration/ -v
    /                \
   /     Tier 1       \   Unit Tests (~240 tests)
  /   No dependencies  \   Fast, mocked, every commit
 /______________________\   pytest python/derivux/tests/ -v
```

### Tier 1: Python Unit Tests (fast, no MATLAB)
```bash
pytest python/derivux/tests/ -v
```
Run after any Python code changes. All MATLAB dependencies are mocked at the `SubprocessEngineClient` boundary. Runs in <1s.

### Tier 2: Integration Tests (real MATLAB, no Claude API)
```bash
# Auto-starts MATLAB if needed, skips if not installed
pytest python/tests/integration/ -v

# Connect to a specific pre-existing session (faster, skips auto-start)
MATLAB_SESSION=MATLAB_R2025b pytest python/tests/integration/ -v

# Force-skip even if MATLAB is available
DERIVUX_SKIP_MATLAB=1 pytest python/tests/integration/ -v
```
Tests the full pipeline: `ToolContext → SubprocessEngineClient → Worker → MATLAB → Results`. If no shared MATLAB session exists, the conftest auto-starts one in a launcher subprocess (~10-30s). Pre-share a session with `matlab.engine.shareEngine` in MATLAB for faster startup. Skips cleanly when MATLAB is not installed.

### Tier 3: Agent Evaluation (real MATLAB + Claude API)
```bash
python -m evals.runner --list                                        # List available tests
python -m evals.runner --e2e --use-real-matlab --tags controls -v    # Run controls evals
python -m evals.runner --e2e --use-real-matlab -o results/eval.json  # Full eval with output
python -m evals.runner                                               # Mock MATLAB (CI/offline)
```
Run after agent, tool, or workflow changes. Uses mock MATLAB by default for CI/offline.

### MATLAB Unit Tests
```matlab
results = runAllTests();
results = runAllTests('Verbose', true);
```
Run after toolbox changes.

## Conventions

### Architecture Rules
- MATLAB execution MUST go through the subprocess engine — never call matlabengine directly from async code
- `bridge.py` is a critical boundary; changes require testing both MATLAB and Python sides
- New tools: extend `Tool` base class (`tool/base.py`), register in the tool registry
- Agent definitions go in `.derivux/agents/*.md`, not in Python code
- Workflows are YAML in `.derivux/workflows/`, parsed by `workflow/parser.py`
- Verification checks live in `verify/` (controls.py, signals.py) and are referenced by workflow checkpoints

### Testing Rules
- Run Tier 1 (`pytest python/derivux/tests/`) after any Python changes — fast, no MATLAB needed
- Run Tier 2 (`pytest python/tests/integration/`) when modifying bridge, engine, or tool execution paths
- Run Tier 3 (`python -m evals.runner`) after agent, tool, or workflow changes
- Mock boundary is `SubprocessEngineClient` — mock at this level for unit tests
- New tools need both a unit test (`derivux/tests/`) and an eval test case (`evals/test_cases/`)
- Integration tests auto-skip without MATLAB — safe to run in CI
- MATLAB tests via `runAllTests()` after toolbox changes

## Logs

Runtime logs are written to `logs/` using `StructuredLogger`.
Format: JSON-lines (structured) + plain text (human-readable), with session correlation IDs.

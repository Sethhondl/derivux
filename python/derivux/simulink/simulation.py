"""Simulink simulation execution.

Provides tools for running Simulink simulations:
- Single simulation with parameter overrides
- Batch simulation with parameter sweeps
- Simulation output capture
- Progress monitoring
"""

import logging
from typing import Any, Dict, List

from ..tool.base import Tool, ToolResult, ToolCategory, ParameterDef
from ..tool.context import ToolContext
from ..engine.errors import SimulinkSimulationError

logger = logging.getLogger(__name__)


class SimulinkSimulateTool(Tool):
    """Run Simulink simulations with parameter control.

    Features:
    - Single simulation with parameter overrides
    - Batch simulation for parameter sweeps
    - Configurable stop time and solver settings
    - Progress monitoring for long simulations
    """

    id = "simulink_simulate"
    description = "Run Simulink simulation with parameter control"
    category = ToolCategory.SIMULINK
    requires_engine = True
    timeout = 600.0  # 10 minutes for simulations

    parameters = {
        "model": ParameterDef(
            name="model",
            description="Model name to simulate",
            type="string",
            required=True
        ),
        "stop_time": ParameterDef(
            name="stop_time",
            description="Simulation stop time",
            type="string",
            required=False,
            default="10"
        ),
        "parameters": ParameterDef(
            name="parameters",
            description="Dict of block parameter overrides",
            type="object",
            required=False
        ),
        "batch": ParameterDef(
            name="batch",
            description="List of parameter sets for batch simulation",
            type="array",
            required=False
        ),
        "outputs": ParameterDef(
            name="outputs",
            description="List of signal names to log (empty = use model config)",
            type="array",
            required=False
        )
    }

    async def execute(self, args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
        """Run simulation."""
        model = args.get("model", "")
        stop_time = args.get("stop_time", "10")
        params = args.get("parameters", {})
        batch = args.get("batch", [])
        outputs = args.get("outputs", [])

        if not model:
            return ToolResult.error("Model name required")

        safe_model = model.replace("'", "''")

        ctx.report_progress(0, 100, f"Loading {model}...")

        # Ensure model is loaded
        try:
            load_result = await ctx.engine.execute(f"load_system('{safe_model}');", capture_figures=False, timeout=60.0)
            if not load_result.success:
                return ToolResult.error(f"Failed to load model: {load_result.error}")
        except Exception as e:
            return ToolResult.error(f"Failed to load model: {e}")

        if batch:
            return await self._batch_simulation(
                safe_model, stop_time, batch, outputs, ctx
            )
        else:
            return await self._single_simulation(
                safe_model, stop_time, params, outputs, ctx
            )

    async def _single_simulation(
        self,
        model: str,
        stop_time: str,
        params: Dict[str, Any],
        outputs: List[str],
        ctx: ToolContext
    ) -> ToolResult:
        """Run a single simulation."""
        ctx.report_progress(10, 100, "Configuring simulation...")

        # Apply parameter overrides
        if params:
            for block_path, value in params.items():
                safe_block = block_path.replace("'", "''")
                safe_value = str(value).replace("'", "''")

                await ctx.engine.execute(f"""
                    try
                        set_param('{safe_block}', 'Value', '{safe_value}');
                    catch ME
                        warning(['Could not set parameter: ' ME.message]);
                    end
                """, capture_figures=False, timeout=5.0)

        ctx.report_progress(30, 100, "Running simulation...")

        # Build sim command with options
        sim_options = f"'StopTime', '{stop_time}'"

        # Configure logging if specific outputs requested
        if outputs:
            outputs_str = "', '".join(outputs)
            # Note: Proper signal logging configuration is complex
            # This is a simplified version

        exec_result = await ctx.engine.execute(f"""
            try
                % Run simulation
                tic;
                out = sim('{model}', {sim_options});
                elapsedTime = toc;

                output = ['# Simulation Results: `{model}`' char(10) char(10)];

                % Timing info
                output = [output '## Timing' char(10)];
                output = [output '- Stop Time: ' num2str(out.SimulationMetadata.ModelInfo.StopTime) char(10)];

                try
                    execTime = out.SimulationMetadata.TimingInfo.ExecutionElapsedWallTime;
                    output = [output '- Execution Time: ' num2str(execTime, '%.2f') ' s' char(10)];
                catch
                    output = [output '- Execution Time: ' num2str(elapsedTime, '%.2f') ' s' char(10)];
                end

                output = [output char(10)];

                % Get logged signals
                output = [output '## Logged Signals' char(10)];
                if isempty(out.who)
                    output = [output '- No signals logged' char(10)];
                else
                    logged = out.who;
                    for i = 1:length(logged)
                        sigName = logged{{i}};
                        sigData = out.get(sigName);
                        if isa(sigData, 'timeseries')
                            output = [output '- **' sigName '**: timeseries, ' ...
                                num2str(length(sigData.Time)) ' samples' char(10)];
                        elseif isa(sigData, 'Simulink.SimulationData.Dataset')
                            output = [output '- **' sigName '**: Dataset, ' ...
                                num2str(sigData.numElements) ' elements' char(10)];
                        else
                            output = [output '- **' sigName '**: ' class(sigData) char(10)];
                        end
                    end
                end

                output = [output char(10)];

                % Check for errors/warnings
                output = [output '## Status' char(10)];
                try
                    diagInfo = out.SimulationMetadata.ExecutionInfo;
                    if diagInfo.ErrorDiagnostic.length > 0
                        output = [output '- **Errors**: ' num2str(diagInfo.ErrorDiagnostic.length) char(10)];
                    end
                    if diagInfo.WarningDiagnostic.length > 0
                        output = [output '- **Warnings**: ' num2str(diagInfo.WarningDiagnostic.length) char(10)];
                    end
                catch
                end

                output = [output '- Simulation completed successfully' char(10)];

                disp(output);

            catch ME
                disp(['Simulation Error: ' ME.message]);

                % Try to get more diagnostic info
                try
                    cause = ME.cause;
                    if ~isempty(cause)
                        disp(['Cause: ' cause{{1}}.message]);
                    end
                catch
                end
            end
        """, capture_figures=False, timeout=300.0)  # 5 min timeout for simulation

        ctx.report_progress(100, 100, "Complete")

        if not exec_result.success:
            return ToolResult.error(exec_result.error)
        result = exec_result.output

        if "Simulation Error:" in result:
            return ToolResult.error(result)

        return ToolResult.text(result.strip())

    async def _batch_simulation(
        self,
        model: str,
        stop_time: str,
        batch: List[Dict[str, Any]],
        outputs: List[str],
        ctx: ToolContext
    ) -> ToolResult:
        """Run batch simulation with parameter sweeps."""
        num_cases = len(batch)
        ctx.report_progress(0, num_cases, f"Starting batch simulation ({num_cases} cases)...")

        results = []

        for i, param_set in enumerate(batch):
            ctx.raise_if_cancelled()
            ctx.report_progress(i, num_cases, f"Running case {i+1}/{num_cases}")

            # Apply parameters for this case
            for block_path, value in param_set.items():
                safe_block = block_path.replace("'", "''")
                safe_value = str(value).replace("'", "''")

                await ctx.engine.execute(f"""
                    try
                        set_param('{safe_block}', 'Value', '{safe_value}');
                    catch
                    end
                """, capture_figures=False, timeout=5.0)

            # Run this case
            exec_result = await ctx.engine.execute(f"""
                try
                    tic;
                    out = sim('{model}', 'StopTime', '{stop_time}');
                    elapsed = toc;
                    disp(['Case {i+1}: OK (' num2str(elapsed, '%.1f') 's)']);
                catch ME
                    disp(['Case {i+1}: FAILED - ' ME.message]);
                end
            """, capture_figures=False, timeout=120.0)

            case_output = exec_result.output.strip() if exec_result.success else f"FAILED - {exec_result.error}"
            results.append(f"Case {i+1}: {case_output}")

        ctx.report_progress(num_cases, num_cases, "Batch complete")

        # Format results
        output = f"# Batch Simulation Results: `{model}`\n\n"
        output += f"**Cases:** {num_cases}\n"
        output += f"**Stop Time:** {stop_time}\n\n"
        output += "## Results\n\n"
        output += "\n".join(f"- {r}" for r in results)

        # Summary
        passed = sum(1 for r in results if "OK" in r)
        failed = num_cases - passed

        output += f"\n\n## Summary\n"
        output += f"- Passed: {passed}/{num_cases}\n"
        output += f"- Failed: {failed}/{num_cases}\n"

        return ToolResult.text(output)


class SimulinkQuickSimTool(Tool):
    """Quick simulation for testing (no detailed output)."""

    id = "simulink_quicksim"
    description = "Quick Simulink simulation for testing"
    category = ToolCategory.SIMULINK
    requires_engine = True
    timeout = 120.0

    parameters = {
        "model": ParameterDef(
            name="model",
            description="Model name",
            type="string",
            required=True
        ),
        "stop_time": ParameterDef(
            name="stop_time",
            description="Stop time",
            type="string",
            required=False,
            default="1"
        )
    }

    async def execute(self, args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
        """Run quick simulation."""
        model = args.get("model", "")
        stop_time = args.get("stop_time", "1")

        if not model:
            return ToolResult.error("Model name required")

        safe_model = model.replace("'", "''")

        exec_result = await ctx.engine.execute(f"""
            try
                tic;
                load_system('{safe_model}');
                sim('{safe_model}', 'StopTime', '{stop_time}');
                elapsed = toc;
                disp(['Simulation OK: ' num2str(elapsed, '%.2f') 's']);
            catch ME
                disp(['FAILED: ' ME.message]);
            end
        """, capture_figures=False, timeout=self.timeout)

        if not exec_result.success:
            return ToolResult.error(exec_result.error)
        result = exec_result.output

        if "FAILED:" in result:
            return ToolResult.error(result)

        return ToolResult.text(result.strip())

"""Simulink diagram layout optimization.

Provides layout algorithms for Simulink models:
- engine: Uses derivux.SimulinkLayoutEngine (6-phase pipeline with
  crossing minimization and orthogonal wire routing) — default
- builtin: Use Simulink's built-in arrangeSystem
- hierarchical: Layered left-to-right layout
- force_directed: Physics-based optimal layout

The engine algorithm delegates to the MATLAB SimulinkLayoutEngine class
which provides the highest quality results with proper layer assignment,
crossing minimization, coordinate assignment, and orthogonal wire routing.

Layout operations automatically capture a screenshot after completion
since layout is inherently visual.
"""

import logging
from typing import Any, Dict

from ..tool.base import Tool, ToolResult, ToolCategory, ParameterDef
from ..tool.context import ToolContext
from .capture import capture_simulink_screenshot

logger = logging.getLogger(__name__)


class SimulinkLayoutTool(Tool):
    """Optimize Simulink diagram layout.

    Algorithms:
    - engine: Best quality — uses derivux.SimulinkLayoutEngine (default)
    - builtin: Fast, uses MATLAB's arrangeSystem
    - hierarchical: Layered, good for signal flow diagrams
    - force_directed: Physics-based, best for complex interconnected models
    """

    id = "simulink_layout"
    description = "Optimize Simulink diagram layout"
    category = ToolCategory.SIMULINK
    requires_engine = True
    timeout = 120.0  # Layout can be slow for large models

    parameters = {
        "model": ParameterDef(
            name="model",
            description="Model or subsystem to lay out",
            type="string",
            required=True
        ),
        "algorithm": ParameterDef(
            name="algorithm",
            description="Layout algorithm to use",
            type="string",
            required=False,
            default="engine",
            enum=["engine", "builtin", "hierarchical", "force_directed"]
        ),
        "spacing": ParameterDef(
            name="spacing",
            description="Target spacing between blocks (pixels)",
            type="number",
            required=False,
            default=50
        ),
        "iterations": ParameterDef(
            name="iterations",
            description="Number of iterations (for force_directed)",
            type="integer",
            required=False,
            default=100
        )
    }

    async def execute(self, args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
        """Execute layout optimization."""
        model = args.get("model", "")
        algorithm = args.get("algorithm", "engine")
        spacing = args.get("spacing", 50)
        iterations = args.get("iterations", 100)

        if not model:
            return ToolResult.error("Model name required")

        ctx.report_progress(0, 100, f"Loading model {model}...")

        safe_model = model.replace("'", "''")

        if algorithm == "engine":
            return await self._engine_layout(safe_model, spacing, ctx)
        elif algorithm == "builtin":
            return await self._builtin_layout(safe_model, ctx)
        elif algorithm == "hierarchical":
            return await self._hierarchical_layout(safe_model, spacing, ctx)
        elif algorithm == "force_directed":
            return await self._force_directed_layout(safe_model, spacing, iterations, ctx)
        else:
            return ToolResult.error(f"Unknown algorithm: {algorithm}")

    async def _engine_layout(
        self,
        model: str,
        spacing: int,
        ctx: ToolContext
    ) -> ToolResult:
        """Use derivux.SimulinkLayoutEngine for high-quality layout.

        This delegates to the MATLAB class which provides a 6-phase pipeline:
        1. Graph extraction
        2. Auto-sizing blocks to fit text
        3. Layer assignment (topological)
        4. Crossing minimization (barycenter heuristic)
        5. Coordinate assignment with vertical alignment
        6. Orthogonal wire routing
        """
        ctx.report_progress(20, 100, "Running SimulinkLayoutEngine...")

        exec_result = await ctx.engine.execute(f"""
            try
                load_system('{model}');
                engine = derivux.SimulinkLayoutEngine('{model}');
                engine.optimize('Spacing', {spacing});
                blocks = engine.Blocks;
                edges = engine.Edges;
                disp(['Layout engine complete: ' num2str(length(blocks)) ...
                      ' blocks, ' num2str(length(edges)) ' edges optimized']);
            catch ME
                disp(['Error: ' ME.message]);
            end
        """, capture_figures=False, timeout=120.0)

        if not exec_result.success:
            return ToolResult.error(exec_result.error)
        result = exec_result.output

        ctx.report_progress(90, 100, "Capturing screenshot...")

        if "Error:" not in result:
            await capture_simulink_screenshot(
                ctx, model, caption=f"Engine layout: {model}"
            )

        ctx.report_progress(100, 100, "Complete")
        return ToolResult.text(result.strip())

    async def _builtin_layout(self, model: str, ctx: ToolContext) -> ToolResult:
        """Use Simulink's built-in layout."""
        ctx.report_progress(20, 100, "Applying built-in layout...")

        exec_result = await ctx.engine.execute(f"""
            try
                load_system('{model}');
                Simulink.BlockDiagram.arrangeSystem('{model}');
                disp(['Layout applied to: ' '{model}']);
                blocks = find_system('{model}', 'SearchDepth', 1, 'Type', 'block');
                disp(['Arranged ' num2str(length(blocks)-1) ' blocks']);
            catch ME
                disp(['Error: ' ME.message]);
            end
        """, capture_figures=False, timeout=60.0)

        if not exec_result.success:
            return ToolResult.error(exec_result.error)
        result = exec_result.output

        ctx.report_progress(90, 100, "Capturing screenshot...")

        # Always capture screenshot after layout (layout is visual by nature)
        if "Error:" not in result:
            await capture_simulink_screenshot(
                ctx, model, caption=f"Layout applied: {model}"
            )

        ctx.report_progress(100, 100, "Complete")
        return ToolResult.text(result.strip())

    async def _hierarchical_layout(
        self,
        model: str,
        spacing: int,
        ctx: ToolContext
    ) -> ToolResult:
        """Apply hierarchical (layered) layout."""
        ctx.report_progress(20, 100, "Analyzing model structure...")

        exec_result = await ctx.engine.execute(f"""
            model = '{model}';
            spacing = {spacing};

            try
                load_system(model);

                % Get all blocks (excluding parent)
                blocks = find_system(model, 'SearchDepth', 1, 'Type', 'block');
                blocks = blocks(2:end);  % Skip model itself

                n = length(blocks);
                if n == 0
                    disp('No blocks to arrange');
                    return;
                end

                % Build adjacency matrix from connections
                adj = zeros(n, n);
                for i = 1:n
                    ph = get_param(blocks{{i}}, 'PortHandles');
                    for p = 1:length(ph.Outport)
                        line = get_param(ph.Outport(p), 'Line');
                        if line > 0
                            dstPorts = get_param(line, 'DstPortHandle');
                            for dp = 1:length(dstPorts)
                                if dstPorts(dp) > 0
                                    dstBlk = get_param(dstPorts(dp), 'Parent');
                                    dstIdx = find(strcmp(blocks, dstBlk));
                                    if ~isempty(dstIdx)
                                        adj(i, dstIdx) = 1;
                                    end
                                end
                            end
                        end
                    end
                end

                % Topological sort for layer assignment
                inDegree = sum(adj, 1);
                layers = zeros(1, n);
                layer = 1;
                while any(layers == 0)
                    % Find blocks with no incoming edges from unplaced blocks
                    candidates = find(inDegree == 0 & layers == 0);
                    if isempty(candidates)
                        % Cycle - just place remaining
                        candidates = find(layers == 0);
                    end

                    for idx = candidates
                        layers(idx) = layer;
                        % Remove outgoing edges
                        for j = 1:n
                            if adj(idx, j) == 1
                                inDegree(j) = inDegree(j) - 1;
                            end
                        end
                    end
                    layer = layer + 1;
                end

                % Position blocks by layer
                numLayers = max(layers);
                layerY = cell(numLayers, 1);
                for i = 1:numLayers
                    layerY{{i}} = find(layers == i);
                end

                % Set positions (preserve each block's actual size)
                xOffset = 50;
                yOffset = 50;

                for L = 1:numLayers
                    blocksInLayer = layerY{{L}};
                    numInLayer = length(blocksInLayer);

                    for j = 1:numInLayer
                        idx = blocksInLayer(j);
                        pos = get_param(blocks{{idx}}, 'Position');
                        blockWidth = max(pos(3) - pos(1), 60);
                        blockHeight = max(pos(4) - pos(2), 40);

                        x = xOffset + (L - 1) * (blockWidth + spacing);
                        y = yOffset + (j - 1) * (blockHeight + spacing);

                        try
                            set_param(blocks{{idx}}, 'Position', ...
                                [x, y, x + blockWidth, y + blockHeight]);
                        catch
                            % Some blocks can't be moved
                        end
                    end
                end

                disp(['Hierarchical layout applied: ' num2str(n) ' blocks in ' num2str(numLayers) ' layers']);

            catch ME
                disp(['Error: ' ME.message]);
            end
        """, capture_figures=False, timeout=90.0)

        if not exec_result.success:
            return ToolResult.error(exec_result.error)
        result = exec_result.output

        ctx.report_progress(90, 100, "Capturing screenshot...")

        # Always capture screenshot after layout (layout is visual by nature)
        if "Error:" not in result:
            await capture_simulink_screenshot(
                ctx, model, caption=f"Hierarchical layout: {model}"
            )

        ctx.report_progress(100, 100, "Complete")
        return ToolResult.text(result.strip())

    async def _force_directed_layout(
        self,
        model: str,
        spacing: int,
        iterations: int,
        ctx: ToolContext
    ) -> ToolResult:
        """Apply force-directed layout algorithm."""
        ctx.report_progress(10, 100, "Analyzing model structure...")

        exec_result = await ctx.engine.execute(f"""
            model = '{model}';
            k = {spacing};  % Natural spring length
            maxIter = {iterations};

            try
                load_system(model);

                % Get all blocks
                blocks = find_system(model, 'SearchDepth', 1, 'Type', 'block');
                blocks = blocks(2:end);
                n = length(blocks);

                if n == 0
                    disp('No blocks to arrange');
                    return;
                end

                % Build adjacency from connections
                adj = zeros(n, n);
                for i = 1:n
                    ph = get_param(blocks{{i}}, 'PortHandles');
                    for p = 1:length(ph.Outport)
                        line = get_param(ph.Outport(p), 'Line');
                        if line > 0
                            dstPorts = get_param(line, 'DstPortHandle');
                            for dp = 1:length(dstPorts)
                                if dstPorts(dp) > 0
                                    dstBlk = get_param(dstPorts(dp), 'Parent');
                                    dstIdx = find(strcmp(blocks, dstBlk));
                                    if ~isempty(dstIdx)
                                        adj(i, dstIdx) = 1;
                                        adj(dstIdx, i) = 1;  % Symmetric for force calc
                                    end
                                end
                            end
                        end
                    end
                end

                % Initialize with current positions or random
                positions = zeros(n, 2);
                for i = 1:n
                    try
                        pos = get_param(blocks{{i}}, 'Position');
                        positions(i, :) = [(pos(1)+pos(3))/2, (pos(2)+pos(4))/2];
                    catch
                        positions(i, :) = rand(1, 2) * 500 + 50;
                    end
                end

                % Force-directed iteration
                temp = 100;  % Initial temperature for simulated annealing
                cooling = 0.95;

                for iter = 1:maxIter
                    forces = zeros(n, 2);

                    % Repulsive forces (Coulomb's law)
                    for i = 1:n
                        for j = i+1:n
                            diff = positions(i,:) - positions(j,:);
                            dist = max(norm(diff), 1);
                            force = (k^2 / dist^2) * diff/dist;
                            forces(i,:) = forces(i,:) + force;
                            forces(j,:) = forces(j,:) - force;
                        end
                    end

                    % Attractive forces (Hooke's law) for connected blocks
                    for i = 1:n
                        for j = 1:n
                            if adj(i,j) == 1
                                diff = positions(j,:) - positions(i,:);
                                dist = max(norm(diff), 1);
                                force = (dist - k) * diff / dist * 0.2;
                                forces(i,:) = forces(i,:) + force;
                            end
                        end
                    end

                    % Apply forces with temperature damping
                    for i = 1:n
                        forceNorm = norm(forces(i,:));
                        if forceNorm > 0
                            scaledForce = min(forceNorm, temp) * forces(i,:) / forceNorm;
                            positions(i,:) = positions(i,:) + scaledForce;
                        end
                    end

                    % Cool down
                    temp = temp * cooling;

                    % Progress update every 20 iterations
                    if mod(iter, 20) == 0
                        disp(['Iteration ' num2str(iter) '/' num2str(maxIter)]);
                    end
                end

                % Shift to positive coordinates
                minPos = min(positions);
                positions = positions - minPos + 50;

                % Apply positions to blocks (preserve actual block sizes)
                for i = 1:n
                    try
                        pos = get_param(blocks{{i}}, 'Position');
                        blockWidth = max(pos(3) - pos(1), 60);
                        blockHeight = max(pos(4) - pos(2), 40);
                        newPos = [positions(i,1), positions(i,2), ...
                                  positions(i,1)+blockWidth, positions(i,2)+blockHeight];
                        set_param(blocks{{i}}, 'Position', round(newPos));
                    catch
                        % Some blocks can't be repositioned
                    end
                end

                disp(['Force-directed layout complete: ' num2str(n) ' blocks repositioned']);

            catch ME
                disp(['Error: ' ME.message]);
            end
        """, capture_figures=False, timeout=120.0)

        if not exec_result.success:
            return ToolResult.error(exec_result.error)
        result = exec_result.output

        ctx.report_progress(90, 100, "Capturing screenshot...")

        # Always capture screenshot after layout (layout is visual by nature)
        if "Error:" not in result:
            await capture_simulink_screenshot(
                ctx, model, caption=f"Force-directed layout: {model}"
            )

        ctx.report_progress(100, 100, "Complete")
        return ToolResult.text(result.strip())

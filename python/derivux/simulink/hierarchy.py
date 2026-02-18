"""Simulink model reference hierarchy introspection.

Provides tools for analyzing model reference structures:
- List all model references
- Show reference hierarchy (tree view)
- Identify variants and configurations
- Find dependency chains

This is crucial for understanding complex multi-model systems
used in automotive, aerospace, and industrial applications.
"""

import logging
from typing import Any, Dict

from ..tool.base import Tool, ToolResult, ToolCategory, ParameterDef
from ..tool.context import ToolContext

logger = logging.getLogger(__name__)


class SimulinkHierarchyTool(Tool):
    """Analyze Simulink model reference hierarchy.

    Operations:
    - tree: Show complete model reference tree
    - references: List all model references
    - dependencies: Show dependency chain
    - variants: Show variant configurations
    """

    id = "simulink_hierarchy"
    description = "Analyze Simulink model reference structure"
    category = ToolCategory.SIMULINK
    requires_engine = True
    read_only = True
    timeout = 60.0

    parameters = {
        "model": ParameterDef(
            name="model",
            description="Root model name",
            type="string",
            required=True
        ),
        "operation": ParameterDef(
            name="operation",
            description="Analysis operation",
            type="string",
            required=False,
            default="tree",
            enum=["tree", "references", "dependencies", "variants"]
        ),
        "max_depth": ParameterDef(
            name="max_depth",
            description="Maximum recursion depth",
            type="integer",
            required=False,
            default=10
        )
    }

    async def execute(self, args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
        """Execute hierarchy analysis."""
        model = args.get("model", "")
        operation = args.get("operation", "tree")
        max_depth = args.get("max_depth", 10)

        if not model:
            return ToolResult.error("Model name required")

        safe_model = model.replace("'", "''")

        ctx.report_progress(0, 100, f"Analyzing {model}...")

        if operation == "tree":
            return await self._get_tree(safe_model, max_depth, ctx)
        elif operation == "references":
            return await self._list_references(safe_model, ctx)
        elif operation == "dependencies":
            return await self._get_dependencies(safe_model, ctx)
        elif operation == "variants":
            return await self._get_variants(safe_model, ctx)
        else:
            return ToolResult.error(f"Unknown operation: {operation}")

    async def _get_tree(
        self,
        model: str,
        max_depth: int,
        ctx: ToolContext
    ) -> ToolResult:
        """Get complete model reference tree."""
        result = await ctx.engine.execute(f"""
            function output = getModelHierarchy(modelName, depth, prefix, maxDepth)
                if nargin < 2, depth = 0; end
                if nargin < 3, prefix = ''; end
                if nargin < 4, maxDepth = 10; end

                output = '';

                if depth > maxDepth
                    output = [prefix '... (max depth reached)' char(10)];
                    return;
                end

                try
                    load_system(modelName);
                catch
                    output = [prefix modelName ' (could not load)' char(10)];
                    return;
                end

                % Model header
                if depth == 0
                    output = ['# Model Hierarchy: ' modelName char(10) char(10)];
                    output = [output '```' char(10)];
                    output = [output modelName char(10)];
                else
                    output = [prefix modelName char(10)];
                end

                % Find model references
                refBlocks = find_system(modelName, 'SearchDepth', 1, 'BlockType', 'ModelReference');

                for i = 1:length(refBlocks)
                    refModelName = get_param(refBlocks{{i}}, 'ModelName');
                    blockName = get_param(refBlocks{{i}}, 'Name');

                    % Check for variant
                    try
                        variant = get_param(refBlocks{{i}}, 'Variant');
                    catch
                        variant = '';
                    end

                    newPrefix = [prefix '  '];
                    connector = '├── ';
                    if i == length(refBlocks)
                        connector = '└── ';
                        newPrefix = [prefix '    '];
                    else
                        newPrefix = [prefix '│   '];
                    end

                    entry = [prefix connector blockName ' -> ' refModelName];
                    if ~isempty(variant)
                        entry = [entry ' (Variant: ' variant ')'];
                    end
                    output = [output entry char(10)];

                    % Recursively process referenced model
                    try
                        childOutput = getModelHierarchy(refModelName, depth + 1, newPrefix, maxDepth);
                        output = [output childOutput];
                    catch
                        output = [output newPrefix '(could not load referenced model)' char(10)];
                    end
                end

                if depth == 0
                    output = [output '```' char(10)];
                end
            end

            output = getModelHierarchy('{model}', 0, '', {max_depth});
            disp(output);
        """, capture_figures=False, timeout=60.0)

        ctx.report_progress(100, 100, "Complete")
        if not result.success:
            return ToolResult.error(result.error)
        return ToolResult.text(result.output.strip())

    async def _list_references(self, model: str, ctx: ToolContext) -> ToolResult:
        """List all model references (flat list)."""
        result = await ctx.engine.execute(f"""
            try
                load_system('{model}');

                output = ['# Model References in `{model}`' char(10) char(10)];

                % Find all model references recursively
                refs = find_system('{model}', 'BlockType', 'ModelReference');

                if isempty(refs)
                    output = [output 'No model references found.'];
                else
                    output = [output '| Block | Referenced Model | Simulation Mode |' char(10)];
                    output = [output '|-------|------------------|-----------------|' char(10)];

                    for i = 1:length(refs)
                        blockPath = refs{{i}};
                        refModel = get_param(blockPath, 'ModelName');

                        try
                            simMode = get_param(blockPath, 'SimulationMode');
                        catch
                            simMode = 'Normal';
                        end

                        % Get just the block name
                        parts = strsplit(blockPath, '/');
                        blockName = strjoin(parts(2:end), '/');

                        output = [output '| ' blockName ' | ' refModel ' | ' simMode ' |' char(10)];
                    end

                    output = [output char(10) 'Total: ' num2str(length(refs)) ' model references'];
                end

                disp(output);
            catch ME
                disp(['Error: ' ME.message]);
            end
        """, capture_figures=False, timeout=30.0)

        ctx.report_progress(100, 100, "Complete")
        if not result.success:
            return ToolResult.error(result.error)
        return ToolResult.text(result.output.strip())

    async def _get_dependencies(self, model: str, ctx: ToolContext) -> ToolResult:
        """Get model dependencies (files needed to simulate)."""
        result = await ctx.engine.execute(f"""
            try
                load_system('{model}');

                output = ['# Dependencies for `{model}`' char(10) char(10)];

                % Get model dependencies using Simulink.fileGenControl
                deps = dependencies.fileDependencyAnalysis('{model}');

                output = [output '## Referenced Models' char(10)];
                refModels = deps.findobj('Type', 'slmodel');
                if isempty(refModels)
                    output = [output '- None' char(10)];
                else
                    for i = 1:length(refModels)
                        output = [output '- ' refModels(i).FileName char(10)];
                    end
                end
                output = [output char(10)];

                output = [output '## Library Blocks' char(10)];
                libs = deps.findobj('Type', 'slblock_library');
                if isempty(libs)
                    output = [output '- None' char(10)];
                else
                    for i = 1:length(libs)
                        output = [output '- ' libs(i).FileName char(10)];
                    end
                end
                output = [output char(10)];

                output = [output '## MATLAB Files' char(10)];
                mfiles = deps.findobj('Type', 'mfile');
                if isempty(mfiles)
                    output = [output '- None' char(10)];
                else
                    for i = 1:min(length(mfiles), 20)
                        output = [output '- ' mfiles(i).FileName char(10)];
                    end
                    if length(mfiles) > 20
                        output = [output '... and ' num2str(length(mfiles)-20) ' more' char(10)];
                    end
                end

                disp(output);

            catch ME
                % Fallback to simpler dependency check
                load_system('{model}');

                output = ['# Dependencies for `{model}`' char(10) char(10)];
                output = [output '## Model References' char(10)];

                refs = find_system('{model}', 'BlockType', 'ModelReference');
                uniqueRefs = unique(cellfun(@(b) get_param(b, 'ModelName'), refs, 'UniformOutput', false));

                if isempty(uniqueRefs)
                    output = [output '- None' char(10)];
                else
                    for i = 1:length(uniqueRefs)
                        refPath = which(uniqueRefs{{i}});
                        output = [output '- ' uniqueRefs{{i}}];
                        if ~isempty(refPath)
                            output = [output ' (' refPath ')'];
                        end
                        output = [output char(10)];
                    end
                end

                output = [output char(10) '_Note: Full dependency analysis requires Simulink Report Generator_'];
                disp(output);
            end
        """, capture_figures=False, timeout=60.0)

        ctx.report_progress(100, 100, "Complete")
        if not result.success:
            return ToolResult.error(result.error)
        return ToolResult.text(result.output.strip())

    async def _get_variants(self, model: str, ctx: ToolContext) -> ToolResult:
        """Get variant configurations in the model."""
        result = await ctx.engine.execute(f"""
            try
                load_system('{model}');

                output = ['# Variant Configurations in `{model}`' char(10) char(10)];

                % Find variant subsystems
                variantSS = find_system('{model}', 'BlockType', 'SubSystem', ...
                    'Variant', 'on');

                output = [output '## Variant Subsystems' char(10)];
                if isempty(variantSS)
                    output = [output '- None found' char(10)];
                else
                    for i = 1:length(variantSS)
                        vpath = variantSS{{i}};
                        output = [output '- `' vpath '`' char(10)];

                        % Try to get variant info
                        try
                            varCtrl = get_param(vpath, 'VariantControl');
                            output = [output '  - Control: ' varCtrl char(10)];
                        catch
                        end
                    end
                end
                output = [output char(10)];

                % Find variant model references
                variantRefs = find_system('{model}', 'BlockType', 'ModelReference');
                hasVariants = false;

                output = [output '## Variant Model References' char(10)];
                for i = 1:length(variantRefs)
                    try
                        variant = get_param(variantRefs{{i}}, 'Variant');
                        if strcmp(variant, 'on')
                            hasVariants = true;
                            vpath = variantRefs{{i}};
                            output = [output '- `' vpath '`' char(10)];

                            % Get variant choices
                            try
                                choices = get_param(vpath, 'VariantChoices');
                                output = [output '  - Choices: ' strjoin(choices, ', ') char(10)];
                            catch
                            end
                        end
                    catch
                    end
                end

                if ~hasVariants
                    output = [output '- None found' char(10)];
                end

                disp(output);

            catch ME
                disp(['Error: ' ME.message]);
            end
        """, capture_figures=False, timeout=30.0)

        ctx.report_progress(100, 100, "Complete")
        if not result.success:
            return ToolResult.error(result.error)
        return ToolResult.text(result.output.strip())

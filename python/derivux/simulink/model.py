"""Simulink model management tools.

Provides tools for loading, querying, and manipulating Simulink models:
- Load/close models
- Query blocks and connections
- Modify block parameters
- Get model metadata
"""

import logging
from typing import Any, Dict, List, Optional

from ..tool.base import Tool, ToolResult, ToolCategory, ParameterDef
from ..tool.context import ToolContext
from ..engine.errors import (
    SimulinkModelNotFoundError,
    SimulinkModelLoadError,
    SimulinkBlockNotFoundError,
)

logger = logging.getLogger(__name__)


class SimulinkModelTool(Tool):
    """Load and manage Simulink models.

    Operations:
    - load: Load a model (opens without showing)
    - close: Close a model
    - info: Get model information
    - list: List loaded models
    - blocks: List blocks in a model/subsystem
    - connections: Show signal connections
    """

    id = "simulink_model"
    description = "Load and manage Simulink models"
    category = ToolCategory.SIMULINK
    requires_engine = True

    parameters = {
        "operation": ParameterDef(
            name="operation",
            description="Operation to perform",
            type="string",
            required=True,
            enum=["load", "close", "info", "list", "blocks", "connections"]
        ),
        "model": ParameterDef(
            name="model",
            description="Model name or path",
            type="string",
            required=False
        ),
        "subsystem": ParameterDef(
            name="subsystem",
            description="Subsystem path (for blocks/connections)",
            type="string",
            required=False
        ),
        "depth": ParameterDef(
            name="depth",
            description="Search depth (1 = immediate children only)",
            type="integer",
            required=False,
            default=1
        )
    }

    async def execute(self, args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
        """Execute model operation."""
        operation = args.get("operation", "list")

        if operation == "load":
            return await self._load_model(args, ctx)
        elif operation == "close":
            return await self._close_model(args, ctx)
        elif operation == "info":
            return await self._model_info(args, ctx)
        elif operation == "list":
            return await self._list_models(args, ctx)
        elif operation == "blocks":
            return await self._list_blocks(args, ctx)
        elif operation == "connections":
            return await self._show_connections(args, ctx)
        else:
            return ToolResult.error(f"Unknown operation: {operation}")

    async def _load_model(self, args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
        """Load a Simulink model."""
        model = args.get("model", "")
        if not model:
            return ToolResult.error("Model name required")

        safe_model = model.replace("'", "''")

        ctx.report_progress(0, 100, f"Loading {model}...")

        result = await ctx.engine.eval(f"""
            try
                % Load without opening GUI
                load_system('{safe_model}');

                % Get basic info
                mdlInfo = Simulink.MDLInfo('{safe_model}');

                output = ['Model loaded: ' '{safe_model}' char(10)];
                output = [output 'Simulink Version: ' mdlInfo.SimulinkVersion char(10)];
                output = [output 'Creator: ' mdlInfo.Creator char(10)];
                output = [output 'Last Modified: ' mdlInfo.LastModifiedDateStr char(10)];

                % Count blocks
                blocks = find_system('{safe_model}', 'SearchDepth', 1, 'Type', 'block');
                output = [output 'Top-level blocks: ' num2str(length(blocks)) char(10)];

                disp(output);
            catch ME
                if contains(ME.message, 'Unable to find')
                    error('MODEL_NOT_FOUND: Model ''''{safe_model}'''' not found');
                else
                    error(['LOAD_ERROR: ' ME.message]);
                end
            end
        """, timeout=30.0)

        ctx.report_progress(100, 100, "Loaded")

        if "MODEL_NOT_FOUND" in result:
            return ToolResult.error(f"Model '{model}' not found in MATLAB path")
        if "LOAD_ERROR" in result:
            return ToolResult.error(result.split("LOAD_ERROR:")[-1].strip())

        return ToolResult.text(result.strip())

    async def _close_model(self, args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
        """Close a Simulink model."""
        model = args.get("model", "")
        if not model:
            return ToolResult.error("Model name required")

        safe_model = model.replace("'", "''")

        result = await ctx.engine.eval(f"""
            try
                close_system('{safe_model}', 0);  % 0 = don't save
                disp(['Model closed: ' '{safe_model}']);
            catch ME
                disp(['Error: ' ME.message]);
            end
        """, timeout=10.0)

        return ToolResult.text(result.strip())

    async def _model_info(self, args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
        """Get detailed model information."""
        model = args.get("model", "")
        if not model:
            return ToolResult.error("Model name required")

        safe_model = model.replace("'", "''")

        result = await ctx.engine.eval(f"""
            try
                % Ensure model is loaded
                load_system('{safe_model}');

                output = ['# Model: {safe_model}' char(10) char(10)];

                % MDL Info
                mdlInfo = Simulink.MDLInfo('{safe_model}');
                output = [output '## Metadata' char(10)];
                output = [output '- Simulink Version: ' mdlInfo.SimulinkVersion char(10)];
                output = [output '- Creator: ' mdlInfo.Creator char(10)];
                output = [output '- Last Modified: ' mdlInfo.LastModifiedDateStr char(10)];
                output = [output '- Description: ' mdlInfo.Description char(10)];
                output = [output char(10)];

                % Configuration
                output = [output '## Configuration' char(10)];
                output = [output '- Solver: ' get_param('{safe_model}', 'Solver') char(10)];
                output = [output '- Stop Time: ' get_param('{safe_model}', 'StopTime') char(10)];
                output = [output '- Fixed Step: ' get_param('{safe_model}', 'FixedStep') char(10)];
                output = [output char(10)];

                % Block counts by type
                output = [output '## Block Statistics' char(10)];
                allBlocks = find_system('{safe_model}', 'Type', 'block');
                output = [output '- Total blocks: ' num2str(length(allBlocks)) char(10)];

                subsystems = find_system('{safe_model}', 'BlockType', 'SubSystem');
                output = [output '- Subsystems: ' num2str(length(subsystems)) char(10)];

                inports = find_system('{safe_model}', 'BlockType', 'Inport');
                outports = find_system('{safe_model}', 'BlockType', 'Outport');
                output = [output '- Inports: ' num2str(length(inports)) char(10)];
                output = [output '- Outports: ' num2str(length(outports)) char(10)];

                modelRefs = find_system('{safe_model}', 'BlockType', 'ModelReference');
                if ~isempty(modelRefs)
                    output = [output '- Model References: ' num2str(length(modelRefs)) char(10)];
                end

                disp(output);
            catch ME
                disp(['Error: ' ME.message]);
            end
        """, timeout=20.0)

        return ToolResult.text(result.strip())

    async def _list_models(self, args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
        """List all loaded models."""
        result = await ctx.engine.eval("""
            models = find_system('SearchDepth', 0);

            if isempty(models)
                disp('No models currently loaded.');
            else
                output = ['# Loaded Models' char(10) char(10)];
                for i = 1:length(models)
                    mdl = models{i};
                    output = [output '- **' mdl '**'];

                    % Check if dirty
                    if strcmp(get_param(mdl, 'Dirty'), 'on')
                        output = [output ' (modified)'];
                    end

                    output = [output char(10)];
                end
                disp(output);
            end
        """, timeout=10.0)

        return ToolResult.text(result.strip())

    async def _list_blocks(self, args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
        """List blocks in a model or subsystem."""
        model = args.get("model", "")
        subsystem = args.get("subsystem", "")
        depth = args.get("depth", 1)

        target = subsystem if subsystem else model
        if not target:
            return ToolResult.error("Model or subsystem required")

        safe_target = target.replace("'", "''")

        result = await ctx.engine.eval(f"""
            try
                blocks = find_system('{safe_target}', 'SearchDepth', {depth}, 'Type', 'block');

                output = ['# Blocks in `{safe_target}`' char(10) char(10)];
                output = [output '| Name | Type | Position |' char(10)];
                output = [output '|------|------|----------|' char(10)];

                for i = 1:length(blocks)
                    blk = blocks{{i}};
                    if ~strcmp(blk, '{safe_target}')  % Skip the parent
                        [~, name] = fileparts(blk);
                        blockType = get_param(blk, 'BlockType');
                        pos = get_param(blk, 'Position');
                        posStr = sprintf('[%d,%d]', pos(1), pos(2));
                        output = [output '| ' name ' | ' blockType ' | ' posStr ' |' char(10)];
                    end
                end

                output = [output char(10) 'Total: ' num2str(length(blocks)-1) ' blocks'];
                disp(output);
            catch ME
                disp(['Error: ' ME.message]);
            end
        """, timeout=15.0)

        return ToolResult.text(result.strip())

    async def _show_connections(self, args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
        """Show signal connections in a model."""
        model = args.get("model", "")
        subsystem = args.get("subsystem", "")

        target = subsystem if subsystem else model
        if not target:
            return ToolResult.error("Model or subsystem required")

        safe_target = target.replace("'", "''")

        result = await ctx.engine.eval(f"""
            try
                lines = find_system('{safe_target}', 'SearchDepth', 1, ...
                    'FindAll', 'on', 'Type', 'line');

                output = ['# Signal Connections in `{safe_target}`' char(10) char(10)];

                if isempty(lines)
                    output = [output 'No signal connections found.'];
                else
                    output = [output '| Source | Destination | Signal Name |' char(10)];
                    output = [output '|--------|-------------|-------------|' char(10)];

                    for i = 1:length(lines)
                        srcBlk = get_param(lines(i), 'SrcBlockHandle');
                        dstBlk = get_param(lines(i), 'DstBlockHandle');
                        sigName = get_param(lines(i), 'Name');

                        if srcBlk > 0 && dstBlk > 0
                            srcName = get_param(srcBlk, 'Name');
                            dstName = get_param(dstBlk, 'Name');
                            if isempty(sigName)
                                sigName = '-';
                            end
                            output = [output '| ' srcName ' | ' dstName ' | ' sigName ' |' char(10)];
                        end
                    end

                    output = [output char(10) 'Total: ' num2str(length(lines)) ' connections'];
                end

                disp(output);
            catch ME
                disp(['Error: ' ME.message]);
            end
        """, timeout=15.0)

        return ToolResult.text(result.strip())


class SimulinkModifyTool(Tool):
    """Modify Simulink model elements.

    Operations:
    - set_param: Set block parameter
    - add_block: Add a new block
    - delete_block: Remove a block
    - connect: Connect two blocks
    - disconnect: Remove a connection
    """

    id = "simulink_modify"
    description = "Modify Simulink model blocks and connections"
    category = ToolCategory.SIMULINK
    requires_engine = True
    read_only = False

    parameters = {
        "operation": ParameterDef(
            name="operation",
            description="Modification operation",
            type="string",
            required=True,
            enum=["set_param", "add_block", "delete_block", "connect", "disconnect"]
        ),
        "block": ParameterDef(
            name="block",
            description="Block path (model/block_name)",
            type="string",
            required=False
        ),
        "param": ParameterDef(
            name="param",
            description="Parameter name (for set_param)",
            type="string",
            required=False
        ),
        "value": ParameterDef(
            name="value",
            description="Parameter value (for set_param)",
            type="string",
            required=False
        ),
        "block_type": ParameterDef(
            name="block_type",
            description="Block type for add_block (e.g., 'simulink/Sources/Constant')",
            type="string",
            required=False
        ),
        "source_port": ParameterDef(
            name="source_port",
            description="Source block/port for connect (e.g., 'model/Block1/1')",
            type="string",
            required=False
        ),
        "dest_port": ParameterDef(
            name="dest_port",
            description="Destination block/port for connect",
            type="string",
            required=False
        )
    }

    async def execute(self, args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
        """Execute modification operation."""
        operation = args.get("operation")

        if operation == "set_param":
            return await self._set_param(args, ctx)
        elif operation == "add_block":
            return await self._add_block(args, ctx)
        elif operation == "delete_block":
            return await self._delete_block(args, ctx)
        elif operation == "connect":
            return await self._connect_blocks(args, ctx)
        elif operation == "disconnect":
            return await self._disconnect_blocks(args, ctx)
        else:
            return ToolResult.error(f"Unknown operation: {operation}")

    async def _set_param(self, args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
        """Set a block parameter."""
        block = args.get("block", "")
        param = args.get("param", "")
        value = args.get("value", "")

        if not all([block, param]):
            return ToolResult.error("Block and param required")

        safe_block = block.replace("'", "''")
        safe_param = param.replace("'", "''")
        safe_value = str(value).replace("'", "''")

        result = await ctx.engine.eval(f"""
            try
                set_param('{safe_block}', '{safe_param}', '{safe_value}');
                disp(['Parameter set: ' '{safe_param}' ' = ' '{safe_value}']);
            catch ME
                disp(['Error: ' ME.message]);
            end
        """, timeout=10.0)

        return ToolResult.text(result.strip())

    async def _add_block(self, args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
        """Add a new block to the model."""
        block_type = args.get("block_type", "")
        block = args.get("block", "")  # Destination path

        if not all([block_type, block]):
            return ToolResult.error("block_type and block (destination path) required")

        safe_type = block_type.replace("'", "''")
        safe_block = block.replace("'", "''")

        result = await ctx.engine.eval(f"""
            try
                add_block('{safe_type}', '{safe_block}');
                disp(['Block added: ' '{safe_block}']);
            catch ME
                disp(['Error: ' ME.message]);
            end
        """, timeout=10.0)

        return ToolResult.text(result.strip())

    async def _delete_block(self, args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
        """Delete a block from the model."""
        block = args.get("block", "")
        if not block:
            return ToolResult.error("Block path required")

        safe_block = block.replace("'", "''")

        result = await ctx.engine.eval(f"""
            try
                delete_block('{safe_block}');
                disp(['Block deleted: ' '{safe_block}']);
            catch ME
                disp(['Error: ' ME.message]);
            end
        """, timeout=10.0)

        return ToolResult.text(result.strip())

    async def _connect_blocks(self, args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
        """Connect two blocks."""
        source = args.get("source_port", "")
        dest = args.get("dest_port", "")

        if not all([source, dest]):
            return ToolResult.error("source_port and dest_port required")

        safe_src = source.replace("'", "''")
        safe_dst = dest.replace("'", "''")

        result = await ctx.engine.eval(f"""
            try
                add_line('{safe_src}', '{safe_dst}', 'autorouting', 'on');
                disp(['Connected: ' '{safe_src}' ' -> ' '{safe_dst}']);
            catch ME
                disp(['Error: ' ME.message]);
            end
        """, timeout=10.0)

        return ToolResult.text(result.strip())

    async def _disconnect_blocks(self, args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
        """Disconnect two blocks."""
        source = args.get("source_port", "")
        dest = args.get("dest_port", "")

        if not all([source, dest]):
            return ToolResult.error("source_port and dest_port required")

        safe_src = source.replace("'", "''")
        safe_dst = dest.replace("'", "''")

        result = await ctx.engine.eval(f"""
            try
                delete_line('{safe_src}', '{safe_dst}');
                disp(['Disconnected: ' '{safe_src}' ' -> ' '{safe_dst}']);
            catch ME
                disp(['Error: ' ME.message]);
            end
        """, timeout=10.0)

        return ToolResult.text(result.strip())

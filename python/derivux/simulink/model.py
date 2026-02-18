"""Simulink model management tools.

Provides tools for loading, querying, and manipulating Simulink models:
- Load/close models
- Query blocks and connections
- Modify block parameters
- Get model metadata

Supports automatic screenshot capture when models are modified.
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
from .capture import capture_simulink_screenshot, get_parent_subsystem, _extract_model_name

logger = logging.getLogger(__name__)


def _sanitize_block_name(name: str) -> str:
    """Strip newline chars from Simulink block names/paths.

    Block names like 'Transfer\\nFunction' break string interpolation
    in MATLAB commands. Replace with spaces (MATLAB display equivalent).
    """
    return name.replace('\n', ' ').replace('\r', '')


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
        ),
        "include_screenshot": ParameterDef(
            name="include_screenshot",
            description="Include a screenshot of the model/subsystem in the response",
            type="boolean",
            required=False,
            default=False
        )
    }

    async def execute(self, args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
        """Execute model operation."""
        operation = args.get("operation", "list")
        include_screenshot = args.get("include_screenshot", False)

        if operation == "load":
            return await self._load_model(args, ctx, include_screenshot)
        elif operation == "close":
            return await self._close_model(args, ctx)
        elif operation == "info":
            return await self._model_info(args, ctx, include_screenshot)
        elif operation == "list":
            return await self._list_models(args, ctx)
        elif operation == "blocks":
            return await self._list_blocks(args, ctx, include_screenshot)
        elif operation == "connections":
            return await self._show_connections(args, ctx, include_screenshot)
        else:
            return ToolResult.error(f"Unknown operation: {operation}")

    async def _load_model(
        self, args: Dict[str, Any], ctx: ToolContext, include_screenshot: bool = False
    ) -> ToolResult:
        """Load a Simulink model."""
        model = args.get("model", "")
        if not model:
            return ToolResult.error("Model name required")

        # Use full path for load_system (supports paths with spaces)
        safe_model = model.replace("'", "''")
        # Extract model name for operations that require it (MDLInfo, find_system, get_param)
        # After load_system, MATLAB references the model by NAME, not by path
        model_name = _extract_model_name(model)
        safe_name = model_name.replace("'", "''")

        ctx.report_progress(0, 100, f"Loading {model}...")

        load_code = f"""
            try
                % Load without opening GUI (accepts full paths)
                load_system('{safe_model}');

                % Get basic info - use model NAME, not path
                mdlInfo = Simulink.MDLInfo('{safe_name}');

                output = ['Model loaded: ' '{safe_name}' char(10)];
                try
                    output = [output 'Simulink Version: ' mdlInfo.SimulinkVersion char(10)];
                catch
                end
                try
                    output = [output 'Creator: ' mdlInfo.Creator char(10)];
                catch
                    % Creator property not available in all MATLAB versions
                end
                try
                    output = [output 'Last Modified: ' mdlInfo.LastModifiedDateStr char(10)];
                catch
                end

                % Count blocks - use model NAME, not path
                blocks = find_system('{safe_name}', 'SearchDepth', 1, 'Type', 'block');
                output = [output 'Top-level blocks: ' num2str(length(blocks)) char(10)];

                disp(output);
            catch ME
                if contains(ME.message, 'Unable to find')
                    error('MODEL_NOT_FOUND: Model ''''{safe_name}'''' not found');
                else
                    error(['LOAD_ERROR: ' ME.message]);
                end
            end
        """

        exec_result = await ctx.engine.execute(load_code, capture_figures=False, timeout=60.0)

        # Retry once with longer timeout if first attempt timed out
        if not exec_result.success and "timeout" in (exec_result.error or "").lower():
            logger.warning("Model load timed out at 60s, retrying with 120s: %s", model)
            exec_result = await ctx.engine.execute(load_code, capture_figures=False, timeout=120.0)

        ctx.report_progress(100, 100, "Loaded")

        # Handle execution errors — report exact error, do NOT fall back to load_system() via matlab_execute
        if not exec_result.success:
            return ToolResult.error(exec_result.error)

        result = exec_result.output
        if "MODEL_NOT_FOUND" in result:
            return ToolResult.error(f"Model '{model}' not found in MATLAB path")
        if "LOAD_ERROR" in result:
            return ToolResult.error(result.split("LOAD_ERROR:")[-1].strip())

        # Capture screenshot if requested
        if include_screenshot:
            await capture_simulink_screenshot(
                ctx, model, caption=f"Model loaded: {model}"
            )

        return ToolResult.text(result.strip())

    async def _close_model(self, args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
        """Close a Simulink model."""
        model = args.get("model", "")
        if not model:
            return ToolResult.error("Model name required")

        safe_model = model.replace("'", "''")

        exec_result = await ctx.engine.execute(f"""
            try
                close_system('{safe_model}', 0);  % 0 = don't save
                disp(['Model closed: ' '{safe_model}']);
            catch ME
                disp(['Error: ' ME.message]);
            end
        """, capture_figures=False, timeout=10.0)

        if not exec_result.success:
            return ToolResult.error(exec_result.error)
        return ToolResult.text(exec_result.output.strip())

    async def _model_info(
        self, args: Dict[str, Any], ctx: ToolContext, include_screenshot: bool = False
    ) -> ToolResult:
        """Get detailed model information."""
        model = args.get("model", "")
        if not model:
            return ToolResult.error("Model name required")

        # Use full path for load_system, model name for other operations
        safe_model = model.replace("'", "''")
        model_name = _extract_model_name(model)
        safe_name = model_name.replace("'", "''")

        exec_result = await ctx.engine.execute(f"""
            try
                % Ensure model is loaded (accepts full paths)
                load_system('{safe_model}');

                output = ['# Model: {safe_name}' char(10) char(10)];

                % MDL Info (wrap each property in try-catch for version compatibility)
                output = [output '## Metadata' char(10)];
                try
                    mdlInfo = Simulink.MDLInfo('{safe_name}');
                    try output = [output '- Simulink Version: ' mdlInfo.SimulinkVersion char(10)]; catch, end
                    try output = [output '- Creator: ' mdlInfo.Creator char(10)]; catch, end
                    try output = [output '- Last Modified: ' mdlInfo.LastModifiedDateStr char(10)]; catch, end
                    try output = [output '- Description: ' mdlInfo.Description char(10)]; catch, end
                catch
                    output = [output '- (MDLInfo not available)' char(10)];
                end
                output = [output char(10)];

                % Configuration - use model NAME for get_param
                output = [output '## Configuration' char(10)];
                output = [output '- Solver: ' get_param('{safe_name}', 'Solver') char(10)];
                output = [output '- Stop Time: ' get_param('{safe_name}', 'StopTime') char(10)];
                output = [output '- Fixed Step: ' get_param('{safe_name}', 'FixedStep') char(10)];
                output = [output char(10)];

                % Block counts by type - use model NAME for find_system
                output = [output '## Block Statistics' char(10)];
                allBlocks = find_system('{safe_name}', 'Type', 'block');
                output = [output '- Total blocks: ' num2str(length(allBlocks)) char(10)];

                subsystems = find_system('{safe_name}', 'BlockType', 'SubSystem');
                output = [output '- Subsystems: ' num2str(length(subsystems)) char(10)];

                inports = find_system('{safe_name}', 'BlockType', 'Inport');
                outports = find_system('{safe_name}', 'BlockType', 'Outport');
                output = [output '- Inports: ' num2str(length(inports)) char(10)];
                output = [output '- Outports: ' num2str(length(outports)) char(10)];

                modelRefs = find_system('{safe_name}', 'BlockType', 'ModelReference');
                if ~isempty(modelRefs)
                    output = [output '- Model References: ' num2str(length(modelRefs)) char(10)];
                end

                disp(output);
            catch ME
                disp(['Error: ' ME.message]);
            end
        """, capture_figures=False, timeout=20.0)

        # Capture screenshot if requested
        if include_screenshot:
            await capture_simulink_screenshot(
                ctx, model, caption=f"Model: {model}"
            )

        if not exec_result.success:
            return ToolResult.error(exec_result.error)
        return ToolResult.text(exec_result.output.strip())

    async def _list_models(self, args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
        """List all loaded models."""
        exec_result = await ctx.engine.execute("""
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
        """, capture_figures=False, timeout=10.0)

        if not exec_result.success:
            return ToolResult.error(exec_result.error)
        return ToolResult.text(exec_result.output.strip())

    async def _list_blocks(
        self, args: Dict[str, Any], ctx: ToolContext, include_screenshot: bool = False
    ) -> ToolResult:
        """List blocks in a model or subsystem."""
        model = args.get("model", "")
        subsystem = args.get("subsystem", "")
        depth = args.get("depth", 1)

        # For find_system, we need model NAME not path
        # subsystem paths should already use model name (e.g., "myModel/Subsystem")
        model_name = _extract_model_name(model) if model else ""
        target = subsystem if subsystem else model_name
        if not target:
            return ToolResult.error("Model or subsystem required")

        safe_target = target.replace("'", "''")
        # Also need full path for load_system if model path was provided
        safe_model = model.replace("'", "''") if model else safe_target

        exec_result = await ctx.engine.execute(f"""
            try
                % Ensure model is loaded (accepts full paths)
                load_system('{safe_model}');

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
        """, capture_figures=False, timeout=15.0)

        # Capture screenshot if requested
        if include_screenshot:
            # Extract model name for screenshot
            model_name = target.split('/')[0]
            await capture_simulink_screenshot(
                ctx, model_name, subsystem=target if subsystem else "",
                caption=f"Blocks in: {target}"
            )

        if not exec_result.success:
            return ToolResult.error(exec_result.error)
        return ToolResult.text(exec_result.output.strip())

    async def _show_connections(
        self, args: Dict[str, Any], ctx: ToolContext, include_screenshot: bool = False
    ) -> ToolResult:
        """Show signal connections in a model."""
        model = args.get("model", "")
        subsystem = args.get("subsystem", "")

        # For find_system, we need model NAME not path
        model_name = _extract_model_name(model) if model else ""
        target = subsystem if subsystem else model_name
        if not target:
            return ToolResult.error("Model or subsystem required")

        safe_target = target.replace("'", "''")
        # Also need full path for load_system if model path was provided
        safe_model = model.replace("'", "''") if model else safe_target

        exec_result = await ctx.engine.execute(f"""
            try
                % Ensure model is loaded (accepts full paths)
                load_system('{safe_model}');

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
        """, capture_figures=False, timeout=15.0)

        # Capture screenshot if requested
        if include_screenshot:
            # Extract model name for screenshot
            model_name = target.split('/')[0]
            await capture_simulink_screenshot(
                ctx, model_name, subsystem=target if subsystem else "",
                caption=f"Connections in: {target}"
            )

        if not exec_result.success:
            return ToolResult.error(exec_result.error)
        return ToolResult.text(exec_result.output.strip())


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
        ),
        "auto_screenshot": ParameterDef(
            name="auto_screenshot",
            description="Capture a screenshot after modification",
            type="boolean",
            required=False,
            default=False
        )
    }

    async def execute(self, args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
        """Execute modification operation."""
        operation = args.get("operation")
        auto_screenshot = args.get("auto_screenshot", False)

        if operation == "set_param":
            return await self._set_param(args, ctx, auto_screenshot)
        elif operation == "add_block":
            return await self._add_block(args, ctx, auto_screenshot)
        elif operation == "delete_block":
            return await self._delete_block(args, ctx, auto_screenshot)
        elif operation == "connect":
            return await self._connect_blocks(args, ctx, auto_screenshot)
        elif operation == "disconnect":
            return await self._disconnect_blocks(args, ctx, auto_screenshot)
        else:
            return ToolResult.error(f"Unknown operation: {operation}")

    async def _set_param(
        self, args: Dict[str, Any], ctx: ToolContext, auto_screenshot: bool = True
    ) -> ToolResult:
        """Set a block parameter."""
        block = _sanitize_block_name(args.get("block", ""))
        param = args.get("param", "")
        value = args.get("value", "")

        if not all([block, param]):
            return ToolResult.error("Block and param required")

        safe_block = block.replace("'", "''")
        safe_param = param.replace("'", "''")
        safe_value = str(value).replace("'", "''")

        exec_result = await ctx.engine.execute(f"""
            try
                set_param('{safe_block}', '{safe_param}', '{safe_value}');
                disp(['Parameter set: ' '{safe_param}' ' = ' '{safe_value}']);
            catch ME
                disp(['Error: ' ME.message]);
            end
        """, capture_figures=False, timeout=10.0)

        if not exec_result.success:
            return ToolResult.error(exec_result.error)
        result = exec_result.output

        # Capture screenshot if successful and requested
        if auto_screenshot and "Error:" not in result:
            model = block.split('/')[0]
            parent = get_parent_subsystem(block)
            subsystem = parent if parent != model else ""
            await capture_simulink_screenshot(
                ctx, model, subsystem=subsystem,
                caption=f"Set {param} on {block.split('/')[-1]}"
            )

        return ToolResult.text(result.strip())

    async def _add_block(
        self, args: Dict[str, Any], ctx: ToolContext, auto_screenshot: bool = True
    ) -> ToolResult:
        """Add a new block to the model."""
        block_type = args.get("block_type", "")
        block = _sanitize_block_name(args.get("block", ""))  # Destination path

        if not all([block_type, block]):
            return ToolResult.error("block_type and block (destination path) required")

        safe_type = block_type.replace("'", "''")
        safe_block = block.replace("'", "''")

        exec_result = await ctx.engine.execute(f"""
            try
                add_block('{safe_type}', '{safe_block}');
                disp(['Block added: ' '{safe_block}']);
            catch ME
                disp(['Error: ' ME.message]);
            end
        """, capture_figures=False, timeout=10.0)

        if not exec_result.success:
            return ToolResult.error(exec_result.error)
        result = exec_result.output

        # Capture screenshot if successful and requested
        if auto_screenshot and "Error:" not in result:
            model = block.split('/')[0]
            parent = get_parent_subsystem(block)
            subsystem = parent if parent != model else ""
            block_name = block.split('/')[-1]
            await capture_simulink_screenshot(
                ctx, model, subsystem=subsystem,
                caption=f"Added block: {block_name}"
            )

        return ToolResult.text(result.strip())

    async def _delete_block(
        self, args: Dict[str, Any], ctx: ToolContext, auto_screenshot: bool = True
    ) -> ToolResult:
        """Delete a block from the model."""
        block = _sanitize_block_name(args.get("block", ""))
        if not block:
            return ToolResult.error("Block path required")

        safe_block = block.replace("'", "''")
        block_name = block.split('/')[-1]
        model = block.split('/')[0]
        parent = get_parent_subsystem(block)
        subsystem = parent if parent != model else ""

        exec_result = await ctx.engine.execute(f"""
            try
                delete_block('{safe_block}');
                disp(['Block deleted: ' '{safe_block}']);
            catch ME
                disp(['Error: ' ME.message]);
            end
        """, capture_figures=False, timeout=10.0)

        if not exec_result.success:
            return ToolResult.error(exec_result.error)
        result = exec_result.output

        # Capture screenshot if successful and requested
        if auto_screenshot and "Error:" not in result:
            await capture_simulink_screenshot(
                ctx, model, subsystem=subsystem,
                caption=f"Deleted block: {block_name}"
            )

        return ToolResult.text(result.strip())

    async def _connect_blocks(
        self, args: Dict[str, Any], ctx: ToolContext, auto_screenshot: bool = True
    ) -> ToolResult:
        """Connect two blocks."""
        source = _sanitize_block_name(args.get("source_port", ""))
        dest = _sanitize_block_name(args.get("dest_port", ""))

        if not all([source, dest]):
            return ToolResult.error("source_port and dest_port required")

        safe_src = source.replace("'", "''")
        safe_dst = dest.replace("'", "''")

        exec_result = await ctx.engine.execute(f"""
            try
                add_line('{safe_src}', '{safe_dst}', 'autorouting', 'on');
                disp(['Connected: ' '{safe_src}' ' -> ' '{safe_dst}']);
            catch ME
                disp(['Error: ' ME.message]);
            end
        """, capture_figures=False, timeout=10.0)

        if not exec_result.success:
            return ToolResult.error(exec_result.error)
        result = exec_result.output

        # Capture screenshot if successful and requested
        if auto_screenshot and "Error:" not in result:
            # Extract model from source path (format: model/block/port or model/subsystem/block/port)
            model = source.split('/')[0]
            # Get the parent subsystem that contains both blocks
            src_parent = get_parent_subsystem(source.rsplit('/', 1)[0])  # Remove port number
            subsystem = src_parent if src_parent != model else ""

            src_name = source.split('/')[-2] if '/' in source else source
            dst_name = dest.split('/')[-2] if '/' in dest else dest
            await capture_simulink_screenshot(
                ctx, model, subsystem=subsystem,
                caption=f"Connected: {src_name} → {dst_name}"
            )

        return ToolResult.text(result.strip())

    async def _disconnect_blocks(
        self, args: Dict[str, Any], ctx: ToolContext, auto_screenshot: bool = True
    ) -> ToolResult:
        """Disconnect two blocks."""
        source = _sanitize_block_name(args.get("source_port", ""))
        dest = _sanitize_block_name(args.get("dest_port", ""))

        if not all([source, dest]):
            return ToolResult.error("source_port and dest_port required")

        safe_src = source.replace("'", "''")
        safe_dst = dest.replace("'", "''")

        exec_result = await ctx.engine.execute(f"""
            try
                delete_line('{safe_src}', '{safe_dst}');
                disp(['Disconnected: ' '{safe_src}' ' -> ' '{safe_dst}']);
            catch ME
                disp(['Error: ' ME.message]);
            end
        """, capture_figures=False, timeout=10.0)

        if not exec_result.success:
            return ToolResult.error(exec_result.error)
        result = exec_result.output

        # Capture screenshot if successful and requested
        if auto_screenshot and "Error:" not in result:
            # Extract model from source path
            model = source.split('/')[0]
            src_parent = get_parent_subsystem(source.rsplit('/', 1)[0])
            subsystem = src_parent if src_parent != model else ""

            src_name = source.split('/')[-2] if '/' in source else source
            dst_name = dest.split('/')[-2] if '/' in dest else dest
            await capture_simulink_screenshot(
                ctx, model, subsystem=subsystem,
                caption=f"Disconnected: {src_name} → {dst_name}"
            )

        return ToolResult.text(result.strip())

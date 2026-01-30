"""MATLAB code intelligence using mtree and MATLAB introspection.

MATLAB doesn't have LSP, but it has powerful introspection tools:
- mtree: Parse tree for MATLAB code (AST-like)
- mlint: Linting and style analysis
- which/exist: Function/file location
- meta.class: Class metadata

This module provides LSP-like features:
- Go to definition
- Find references
- Hover info (type, size, documentation)
- File outline (functions, classes)
- Diagnostics (mlint warnings/errors)
"""

import logging
from typing import Any, Dict, List, Optional

from ..tool.base import Tool, ToolResult, ToolCategory, ParameterDef
from ..tool.context import ToolContext
from ..engine.errors import MatlabExecutionError

logger = logging.getLogger(__name__)


class MatlabCodeIntelligenceTool(Tool):
    """Code intelligence for MATLAB files.

    Provides navigation and analysis features similar to LSP:
    - definitions: Find where a symbol is defined
    - references: Find all uses of a symbol
    - hover: Get type/documentation for a symbol
    - outline: Get file structure (functions, classes)
    - diagnostics: Get mlint warnings/errors
    """

    id = "matlab_intelligence"
    description = "MATLAB code navigation and analysis"
    category = ToolCategory.ANALYSIS
    requires_engine = True
    read_only = True

    parameters = {
        "operation": ParameterDef(
            name="operation",
            description="Intelligence operation",
            type="string",
            required=True,
            enum=["definitions", "references", "hover", "outline", "diagnostics"]
        ),
        "file": ParameterDef(
            name="file",
            description="Path to MATLAB file",
            type="string",
            required=False
        ),
        "symbol": ParameterDef(
            name="symbol",
            description="Symbol name (for definitions/references/hover)",
            type="string",
            required=False
        ),
        "line": ParameterDef(
            name="line",
            description="Line number (1-based)",
            type="integer",
            required=False
        ),
        "column": ParameterDef(
            name="column",
            description="Column number (1-based)",
            type="integer",
            required=False
        )
    }

    async def execute(self, args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
        """Execute code intelligence operation."""
        operation = args.get("operation", "outline")

        if operation == "definitions":
            return await self._find_definition(args, ctx)
        elif operation == "references":
            return await self._find_references(args, ctx)
        elif operation == "hover":
            return await self._get_hover_info(args, ctx)
        elif operation == "outline":
            return await self._get_outline(args, ctx)
        elif operation == "diagnostics":
            return await self._get_diagnostics(args, ctx)
        else:
            return ToolResult.error(f"Unknown operation: {operation}")

    async def _find_definition(self, args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
        """Find where a symbol is defined."""
        symbol = args.get("symbol", "")
        if not symbol:
            return ToolResult.error("Symbol name required")

        # Escape symbol for MATLAB string
        safe_symbol = symbol.replace("'", "''")

        result = await ctx.engine.eval(f"""
            % Find definition using which and meta.class
            location = which('{safe_symbol}');
            output = '';

            if ~isempty(location)
                output = ['Location: ' location char(10)];

                % Check if it's a class
                mc = meta.class.fromName('{safe_symbol}');
                if ~isempty(mc)
                    output = [output 'Type: Class' char(10)];
                    output = [output 'Name: ' mc.Name char(10)];
                    if ~isempty(mc.SuperclassList)
                        supers = {{}};
                        for i = 1:length(mc.SuperclassList)
                            supers{{end+1}} = mc.SuperclassList(i).Name;
                        end
                        output = [output 'Extends: ' strjoin(supers, ', ') char(10)];
                    end

                    % List methods
                    if ~isempty(mc.MethodList)
                        output = [output 'Methods:' char(10)];
                        for i = 1:min(length(mc.MethodList), 20)
                            m = mc.MethodList(i);
                            if ~m.Hidden
                                output = [output '  - ' m.Name char(10)];
                            end
                        end
                    end
                else
                    % Check if it's a function
                    [~, fname] = fileparts(location);
                    if strcmp(fname, '{safe_symbol}')
                        output = [output 'Type: Function' char(10)];
                        % Try to get help
                        helpText = help('{safe_symbol}');
                        if ~isempty(helpText)
                            lines = strsplit(helpText, char(10));
                            output = [output 'Help: ' lines{{1}} char(10)];
                        end
                    end
                end
            else
                % Check if it's a variable
                if evalin('base', 'exist(''{safe_symbol}'', ''var'')')
                    output = 'Type: Variable (in workspace)';
                else
                    output = ['Symbol ''' '{safe_symbol}' ''' not found'];
                end
            end

            disp(output);
        """, timeout=15.0)

        return ToolResult.text(f"**Definition of `{symbol}`**\n\n{result.strip()}")

    async def _find_references(self, args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
        """Find all references to a symbol using mtree."""
        symbol = args.get("symbol", "")
        file_path = args.get("file", "")

        if not symbol:
            return ToolResult.error("Symbol name required")
        if not file_path:
            return ToolResult.error("File path required for reference search")

        safe_symbol = symbol.replace("'", "''")
        safe_path = file_path.replace("'", "''")

        result = await ctx.engine.eval(f"""
            try
                t = mtree('{safe_path}', '-file');

                % Find all identifiers matching the symbol
                nodes = mtfind(t, 'Kind', 'ID', 'String', '{safe_symbol}');
                lines = lineno(nodes);
                cols = charno(nodes);

                output = ['Found ' num2str(length(lines)) ' references to ''{safe_symbol}''' char(10)];

                if length(lines) > 0
                    for i = 1:min(length(lines), 50)
                        output = [output sprintf('  Line %d, Col %d', lines(i), cols(i)) char(10)];
                    end

                    if length(lines) > 50
                        output = [output '  ... and ' num2str(length(lines)-50) ' more' char(10)];
                    end
                end

                disp(output);
            catch ME
                disp(['Error: ' ME.message]);
            end
        """, timeout=15.0)

        return ToolResult.text(f"**References to `{symbol}` in `{file_path}`**\n\n{result.strip()}")

    async def _get_hover_info(self, args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
        """Get hover information for a symbol."""
        symbol = args.get("symbol", "")
        if not symbol:
            return ToolResult.error("Symbol name required")

        safe_symbol = symbol.replace("'", "''")

        result = await ctx.engine.eval(f"""
            output = '';

            % Check if it's a workspace variable
            if evalin('base', 'exist(''{safe_symbol}'', ''var'')')
                val = evalin('base', '{safe_symbol}');
                info = evalin('base', 'whos(''{safe_symbol}'')');

                output = ['**{safe_symbol}** (workspace variable)' char(10) char(10)];
                output = [output 'Type: `' class(val) '`' char(10)];
                output = [output 'Size: `' mat2str(size(val)) '`' char(10)];
                output = [output 'Bytes: ' num2str(info.bytes) char(10)];

                % Show preview for small variables
                if info.bytes < 500 && numel(val) < 20
                    output = [output char(10) 'Value:' char(10) '```' char(10)];
                    output = [output evalc('disp(val)')];
                    output = [output '```' char(10)];
                end

            % Check if it's a function/file
            elseif exist('{safe_symbol}', 'file')
                location = which('{safe_symbol}');
                output = ['**{safe_symbol}** (function/file)' char(10) char(10)];
                output = [output 'Location: `' location '`' char(10) char(10)];

                % Get first line of help
                helpText = help('{safe_symbol}');
                if ~isempty(helpText)
                    lines = strsplit(helpText, char(10));
                    output = [output '---' char(10) lines{{1}}];
                end

            % Check if it's a class
            elseif exist('{safe_symbol}', 'class')
                mc = meta.class.fromName('{safe_symbol}');
                output = ['**{safe_symbol}** (class)' char(10) char(10)];
                output = [output 'Location: `' which('{safe_symbol}') '`' char(10)];

                if ~isempty(mc) && ~isempty(mc.Description)
                    output = [output char(10) mc.Description];
                end

            else
                output = ['Symbol `{safe_symbol}` not found in workspace or MATLAB path'];
            end

            disp(output);
        """, timeout=10.0)

        return ToolResult.text(result.strip())

    async def _get_outline(self, args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
        """Get file structure using mtree."""
        file_path = args.get("file", "")
        if not file_path:
            return ToolResult.error("File path required")

        safe_path = file_path.replace("'", "''")

        result = await ctx.engine.eval(f"""
            try
                t = mtree('{safe_path}', '-file');
                output = ['# Outline: {safe_path}' char(10) char(10)];

                % Find functions
                funcs = mtfind(t, 'Kind', 'FUNCTION');
                if count(funcs) > 0
                    output = [output '## Functions' char(10) char(10)];
                    for i = 1:count(funcs)
                        n = select(funcs, i);
                        name = tree2str(Fname(n));
                        line = lineno(n);

                        % Get input/output args
                        ins = tree2str(Ins(n));
                        outs = tree2str(Outs(n));

                        sig = name;
                        if ~isempty(ins)
                            sig = [sig '(' ins ')'];
                        end
                        if ~isempty(outs)
                            sig = [outs ' = ' sig];
                        end

                        output = [output '- `' sig '` (line ' num2str(line) ')' char(10)];
                    end
                    output = [output char(10)];
                end

                % Find classes
                classes = mtfind(t, 'Kind', 'CLASSDEF');
                if count(classes) > 0
                    output = [output '## Classes' char(10) char(10)];
                    for i = 1:count(classes)
                        n = select(classes, i);
                        name = tree2str(Cname(n));
                        line = lineno(n);
                        output = [output '- `' name '` (line ' num2str(line) ')' char(10)];
                    end
                    output = [output char(10)];
                end

                % Find properties sections
                props = mtfind(t, 'Kind', 'PROPERTIES');
                if count(props) > 0
                    output = [output '## Properties Blocks: ' num2str(count(props)) char(10) char(10)];
                end

                % Find methods sections
                meths = mtfind(t, 'Kind', 'METHODS');
                if count(meths) > 0
                    output = [output '## Methods Blocks: ' num2str(count(meths)) char(10)];
                end

                disp(output);
            catch ME
                disp(['Error parsing file: ' ME.message]);
            end
        """, timeout=15.0)

        return ToolResult.text(result.strip())

    async def _get_diagnostics(self, args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
        """Get mlint diagnostics for a file."""
        file_path = args.get("file", "")
        if not file_path:
            return ToolResult.error("File path required")

        safe_path = file_path.replace("'", "''")

        result = await ctx.engine.eval(f"""
            try
                messages = mlint('{safe_path}');
                output = ['# Diagnostics: {safe_path}' char(10) char(10)];

                if isempty(messages)
                    output = [output 'No issues found.'];
                else
                    % Group by severity
                    errors = {{}};
                    warnings = {{}};

                    for i = 1:length(messages)
                        m = messages(i);
                        line = ['Line ' num2str(m.line) ': ' m.message ' [' m.id ']'];

                        % Heuristic: certain IDs are errors
                        if contains(m.id, 'ERR') || startsWith(m.id, 'SYN')
                            errors{{end+1}} = line;
                        else
                            warnings{{end+1}} = line;
                        end
                    end

                    if ~isempty(errors)
                        output = [output '## Errors (' num2str(length(errors)) ')' char(10)];
                        for i = 1:length(errors)
                            output = [output '- ' errors{{i}} char(10)];
                        end
                        output = [output char(10)];
                    end

                    if ~isempty(warnings)
                        output = [output '## Warnings (' num2str(length(warnings)) ')' char(10)];
                        for i = 1:min(length(warnings), 30)
                            output = [output '- ' warnings{{i}} char(10)];
                        end
                        if length(warnings) > 30
                            output = [output '... and ' num2str(length(warnings)-30) ' more' char(10)];
                        end
                    end
                end

                disp(output);
            catch ME
                disp(['Error running mlint: ' ME.message]);
            end
        """, timeout=15.0)

        return ToolResult.text(result.strip())


class MatlabHelpTool(Tool):
    """Get help documentation for MATLAB functions/classes."""

    id = "matlab_help"
    description = "Get MATLAB help documentation"
    category = ToolCategory.ANALYSIS
    requires_engine = True
    read_only = True

    parameters = {
        "topic": ParameterDef(
            name="topic",
            description="Function, class, or topic to get help for",
            type="string",
            required=True
        ),
        "detailed": ParameterDef(
            name="detailed",
            description="Get detailed documentation (doc instead of help)",
            type="boolean",
            required=False,
            default=False
        )
    }

    async def execute(self, args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
        """Get help documentation."""
        topic = args.get("topic", "")
        detailed = args.get("detailed", False)

        if not topic:
            return ToolResult.error("Topic required")

        safe_topic = topic.replace("'", "''")
        cmd = "doc" if detailed else "help"

        result = await ctx.engine.eval(f"""
            try
                helpText = evalc('{cmd}(''{safe_topic}'')');
                disp(helpText);
            catch
                disp(['No documentation found for: {safe_topic}']);
            end
        """, timeout=10.0)

        # Truncate very long help
        max_len = 4000
        if len(result) > max_len:
            result = result[:max_len] + "\n\n... [documentation truncated]"

        return ToolResult.text(f"**{topic}**\n\n```\n{result.strip()}\n```")

classdef LogFormatter
    %LOGFORMATTER Utility class for formatting log entries
    %   Provides static methods for converting log data to tab-separated
    %   plain text format for human-readable logging.
    %
    %   Format: timestamp\tlevel\tlayer\tcomponent\tevent\tdata_fields
    %
    %   Example:
    %       entry = struct('level', 'INFO', 'component', 'App', 'event', 'test');
    %       plainText = derivux.logging.LogFormatter.toPlainText(entry);
    %       % Result: 2025-02-02T14:30:45.123456Z	INFO	matlab	App	test
    %
    %   See also: Logger, LogConfig

    methods (Static)
        function plainText = toPlainText(entry)
            %TOPLAINTEXT Convert log entry to tab-separated plain text
            %   Format: timestamp\tlevel\tlayer\tcomponent\tevent\tdata_fields
            %
            %   Input:
            %       entry - struct with fields: ts, level, layer, component, event, etc.
            %
            %   Output:
            %       plainText - Tab-separated string for human-readable logging

            arguments
                entry struct
            end

            try
                % Extract required fields with defaults
                ts = derivux.logging.LogFormatter.getFieldOrDefault(entry, 'ts', '');
                level = derivux.logging.LogFormatter.getFieldOrDefault(entry, 'level', 'INFO');
                layer = derivux.logging.LogFormatter.getFieldOrDefault(entry, 'layer', 'matlab');
                component = derivux.logging.LogFormatter.getFieldOrDefault(entry, 'component', 'unknown');
                event = derivux.logging.LogFormatter.getFieldOrDefault(entry, 'event', 'unknown');

                % Format data fields as key=value pairs
                dataStr = derivux.logging.LogFormatter.formatDataFields(entry);

                % Build tab-separated line (convert all to char for sprintf safety)
                plainText = sprintf('%s\t%s\t%s\t%s\t%s\t%s', ...
                    char(ts), upper(char(string(level))), char(layer), ...
                    char(component), char(event), char(dataStr));
            catch ME
                % Fallback: create minimal log line on error
                plainText = sprintf('%s\tERROR\tmatlab\tLogFormatter\tformat_error\terror="%s"', ...
                    char(datetime('now', 'TimeZone', 'UTC', 'Format', 'yyyy-MM-dd''T''HH:mm:ss.SSS''Z''')), ...
                    strrep(ME.message, '"', ''''));
            end
        end

        function jsonStr = toJson(data)
            %TOJSON Convert data structure to JSON string
            %   Handles MATLAB-specific types and ensures proper encoding.
            %   Kept for backwards compatibility and debugging.
            %
            %   Input:
            %       data - struct, cell, or scalar value
            %
            %   Output:
            %       jsonStr - JSON string representation

            arguments
                data
            end

            try
                % Use MATLAB's built-in JSON encoder
                jsonStr = jsonencode(data);
            catch ME
                % Fallback for problematic data
                jsonStr = derivux.logging.LogFormatter.manualEncode(data);
            end
        end

        function entry = createEntry(level, component, event, data, options)
            %CREATEENTRY Create a standardized log entry structure
            %
            %   Input:
            %       level     - LogLevel or string
            %       component - Source component name (e.g., 'ChatUIController')
            %       event     - Event name (e.g., 'message_received')
            %       data      - Event-specific data structure
            %       options   - Name-value pairs for additional fields
            %
            %   Options:
            %       SessionId   - Session identifier for correlation
            %       DurationMs  - Operation duration in milliseconds
            %       TraceId     - Trace identifier for related events
            %       StackTrace  - Stack trace string
            %
            %   Output:
            %       entry - Struct ready for JSON encoding

            arguments
                level
                component (1,1) string
                event (1,1) string
                data = struct()
                options.SessionId (1,1) string = ""
                options.DurationMs double = []
                options.TraceId (1,1) string = ""
                options.StackTrace (1,1) string = ""
            end

            % Convert level to string if needed
            if isa(level, 'derivux.logging.LogLevel')
                levelStr = string(level);
            else
                levelStr = upper(string(level));
            end

            % Build entry structure
            entry = struct();
            entry.ts = derivux.logging.LogFormatter.isoTimestamp();
            entry.level = levelStr;
            entry.layer = "matlab";  % Unified logging: identifies this as MATLAB layer

            if options.SessionId ~= ""
                entry.session_id = options.SessionId;
            end

            entry.component = component;
            entry.event = event;

            % Add data if not empty
            if ~isempty(data) && ~(isstruct(data) && isempty(fieldnames(data)))
                entry.data = derivux.logging.LogFormatter.sanitizeData(data);
            end

            % Add optional fields
            if ~isempty(options.DurationMs)
                entry.duration_ms = options.DurationMs;
            end

            if options.TraceId ~= ""
                entry.trace_id = options.TraceId;
            end

            if options.StackTrace ~= ""
                entry.stack_trace = options.StackTrace;
            end
        end

        function ts = isoTimestamp()
            %ISOTIMESTAMP Get current time in ISO 8601 format with microseconds
            %   Returns: '2026-01-20T15:30:45.123456Z'

            now = datetime('now', 'TimeZone', 'UTC');
            ts = char(now, 'yyyy-MM-dd''T''HH:mm:ss.SSSSSS''Z''');
        end

        function sanitized = sanitizeData(data)
            %SANITIZEDATA Clean data for JSON encoding
            %   Handles special MATLAB types that don't encode well.

            arguments
                data
            end

            if isstruct(data)
                sanitized = struct();
                fields = fieldnames(data);
                for i = 1:numel(fields)
                    fieldName = fields{i};
                    fieldValue = data.(fieldName);
                    sanitized.(fieldName) = derivux.logging.LogFormatter.sanitizeValue(fieldValue);
                end
            elseif iscell(data)
                sanitized = cellfun(@derivux.logging.LogFormatter.sanitizeValue, ...
                    data, 'UniformOutput', false);
            else
                sanitized = derivux.logging.LogFormatter.sanitizeValue(data);
            end
        end

        function val = sanitizeValue(value)
            %SANITIZEVALUE Clean individual value for JSON encoding

            if isempty(value)
                val = [];
            elseif ischar(value) || isstring(value)
                val = string(value);
            elseif isnumeric(value)
                if isnan(value)
                    val = "NaN";
                elseif isinf(value)
                    val = "Inf";
                else
                    val = value;
                end
            elseif islogical(value)
                val = value;
            elseif isdatetime(value)
                val = char(value, 'yyyy-MM-dd''T''HH:mm:ss.SSS''Z''');
            elseif isduration(value)
                val = milliseconds(value);
            elseif isstruct(value)
                val = derivux.logging.LogFormatter.sanitizeData(value);
            elseif iscell(value)
                val = cellfun(@derivux.logging.LogFormatter.sanitizeValue, ...
                    value, 'UniformOutput', false);
            elseif isa(value, 'MException')
                val = struct('identifier', value.identifier, ...
                             'message', value.message);
            elseif isobject(value)
                % Try to convert objects to struct
                try
                    val = struct(value);
                    val = derivux.logging.LogFormatter.sanitizeData(val);
                catch
                    val = class(value);
                end
            else
                % Last resort: convert to string
                try
                    val = string(value);
                catch
                    val = class(value);
                end
            end
        end

        function truncated = truncateString(str, maxLength)
            %TRUNCATESTRING Truncate string to maximum length
            %   Adds '...[truncated]' suffix if truncated.

            arguments
                str (1,1) string
                maxLength (1,1) double = 10000
            end

            if strlength(str) > maxLength
                truncated = extractBefore(str, maxLength - 14) + "...[truncated]";
            else
                truncated = str;
            end
        end
    end

    methods (Static, Access = private)
        function val = getFieldOrDefault(s, fieldName, defaultVal)
            %GETFIELDORDEFAULT Get struct field or return default
            if isfield(s, fieldName)
                val = s.(fieldName);
            else
                val = defaultVal;
            end
        end

        function dataStr = formatDataFields(entry)
            %FORMATDATAFIELDS Format entry fields as key=value pairs
            %   Extracts data, duration_ms, trace_id, session_id, stack_trace
            %   and formats them as comma-separated key=value pairs.

            parts = {};

            % Add session_id if present
            if isfield(entry, 'session_id') && ~isempty(entry.session_id)
                parts{end+1} = sprintf('session_id=%s', entry.session_id);
            end

            % Add trace_id if present
            if isfield(entry, 'trace_id') && ~isempty(entry.trace_id)
                parts{end+1} = sprintf('trace_id=%s', entry.trace_id);
            end

            % Add duration_ms if present
            if isfield(entry, 'duration_ms') && ~isempty(entry.duration_ms)
                parts{end+1} = sprintf('duration_ms=%.3f', entry.duration_ms);
            end

            % Add data fields if present
            if isfield(entry, 'data') && isstruct(entry.data)
                dataFields = fieldnames(entry.data);
                for i = 1:numel(dataFields)
                    fieldName = dataFields{i};
                    fieldValue = entry.data.(fieldName);
                    formattedValue = derivux.logging.LogFormatter.formatValue(fieldValue);
                    parts{end+1} = sprintf('%s=%s', fieldName, formattedValue);
                end
            end

            % Add stack_trace if present (at end, may be long)
            if isfield(entry, 'stack_trace') && ~isempty(entry.stack_trace)
                % Truncate stack trace for plain text and escape newlines
                stackStr = regexprep(string(entry.stack_trace), '\n', '\\n');
                if strlength(stackStr) > 200
                    stackStr = extractBefore(stackStr, 197) + "...";
                end
                parts{end+1} = sprintf('stack_trace="%s"', stackStr);
            end

            dataStr = strjoin(parts, ', ');
        end

        function str = formatValue(value)
            %FORMATVALUE Format a single value for plain text output
            if ischar(value) || isstring(value)
                strVal = string(value);
                % Quote strings with spaces or special chars
                if contains(strVal, {' ', ',', '=', '"', char(9), char(10)})
                    % Escape quotes and newlines
                    strVal = strrep(strVal, '"', '\"');
                    strVal = strrep(strVal, newline, '\n');
                    strVal = strrep(strVal, char(13), '\r');
                    str = sprintf('"%s"', strVal);
                else
                    str = char(strVal);
                end
            elseif isnumeric(value) && isscalar(value)
                if isnan(value)
                    str = 'NaN';
                elseif isinf(value)
                    str = 'Inf';
                elseif value == floor(value)
                    str = sprintf('%d', value);
                else
                    str = sprintf('%.3f', value);
                end
            elseif islogical(value) && isscalar(value)
                if value
                    str = 'true';
                else
                    str = 'false';
                end
            elseif isstruct(value)
                % Nested struct - use JSON for compactness
                try
                    str = jsonencode(value);
                catch
                    str = '<struct>';
                end
            elseif iscell(value)
                str = sprintf('[%d items]', numel(value));
            elseif isnumeric(value)
                str = sprintf('[%s]', strjoin(string(size(value)), 'x'));
            else
                try
                    str = string(value);
                catch
                    str = sprintf('<%s>', class(value));
                end
            end
        end

        function jsonStr = manualEncode(data)
            %MANUALENCODE Fallback JSON encoder for problematic data

            if ischar(data) || isstring(data)
                % Escape special characters
                str = char(data);
                str = strrep(str, '\', '\\');
                str = strrep(str, '"', '\"');
                str = strrep(str, newline, '\n');
                str = strrep(str, char(13), '\r');
                str = strrep(str, char(9), '\t');
                jsonStr = sprintf('"%s"', str);
            elseif isnumeric(data) && isscalar(data)
                if isnan(data)
                    jsonStr = '"NaN"';
                elseif isinf(data)
                    jsonStr = '"Inf"';
                else
                    jsonStr = num2str(data);
                end
            elseif islogical(data) && isscalar(data)
                if data
                    jsonStr = 'true';
                else
                    jsonStr = 'false';
                end
            elseif isstruct(data) && isscalar(data)
                fields = fieldnames(data);
                parts = cell(1, numel(fields));
                for i = 1:numel(fields)
                    key = fields{i};
                    val = derivux.logging.LogFormatter.manualEncode(data.(key));
                    parts{i} = sprintf('"%s":%s', key, val);
                end
                jsonStr = sprintf('{%s}', strjoin(parts, ','));
            elseif iscell(data)
                parts = cellfun(@derivux.logging.LogFormatter.manualEncode, ...
                    data, 'UniformOutput', false);
                jsonStr = sprintf('[%s]', strjoin(parts, ','));
            elseif isempty(data)
                jsonStr = 'null';
            else
                % Fallback to type name
                jsonStr = sprintf('"%s"', class(data));
            end
        end
    end
end

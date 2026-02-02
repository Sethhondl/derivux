/**
 * Logger - Structured logging service for JavaScript layer
 *
 * Provides tab-separated plain text logging that matches Python/MATLAB format.
 * Logs are batched and sent to MATLAB for writing to the unified log file.
 * No level filtering is applied - all logs are written.
 *
 * Format: timestamp\tlevel\tlayer\tcomponent\tevent\tdata_fields
 *
 * Example output:
 *   2025-02-02T14:30:45.123Z	DEBUG	javascript	Messages	stream_start	trace_id=js_abc123
 *
 * Log levels (for labeling only, no filtering):
 *   TRACE (5)  - Fine-grained debug info (stream chunks, polling iterations)
 *   DEBUG (10) - Debug info (event handling, state changes)
 *   INFO (20)  - General info (user actions, initialization)
 *   WARN (30)  - Warning conditions
 *   ERROR (40) - Error conditions
 */
var Logger = (function() {
    'use strict';

    // Log levels matching MATLAB/Python
    var LogLevel = {
        TRACE: 5,
        DEBUG: 10,
        INFO: 20,
        WARN: 30,
        ERROR: 40
    };

    // Level name to number mapping
    var LEVEL_MAP = {
        'TRACE': LogLevel.TRACE,
        'DEBUG': LogLevel.DEBUG,
        'INFO': LogLevel.INFO,
        'WARN': LogLevel.WARN,
        'WARNING': LogLevel.WARN,
        'ERROR': LogLevel.ERROR
    };

    // Configuration
    var config = {
        enabled: true,       // Enabled by default for debugging
        level: LogLevel.TRACE,  // Default to TRACE for full visibility
        logSensitiveData: true,
        sessionId: '',
        batchSize: 10,       // Number of logs before auto-flush
        flushIntervalMs: 5000  // Max time between flushes
    };

    // Log buffer
    var buffer = [];
    var flushTimer = null;

    // Current trace ID (set per operation)
    var currentTraceId = null;

    // Start flush timer immediately (don't wait for configure)
    function startFlushTimer() {
        if (!flushTimer) {
            flushTimer = setInterval(flush, config.flushIntervalMs);
        }
    }

    // Initialize flush timer on load
    startFlushTimer();

    /**
     * Configure the logger from settings
     * @param {Object} settings - Logger settings
     */
    function configure(settings) {
        if (settings.enabled !== undefined) {
            config.enabled = settings.enabled;
        }
        if (settings.level !== undefined) {
            config.level = parseLevelString(settings.level);
        }
        if (settings.logSensitiveData !== undefined) {
            config.logSensitiveData = settings.logSensitiveData;
        }
        if (settings.sessionId !== undefined) {
            config.sessionId = settings.sessionId;
        }

        // Ensure flush timer is running if enabled
        if (config.enabled) {
            startFlushTimer();
        } else if (flushTimer) {
            clearInterval(flushTimer);
            flushTimer = null;
        }
    }

    /**
     * Parse level string to number
     * @param {string|number} level - Level string or number
     * @returns {number} Level number
     */
    function parseLevelString(level) {
        if (typeof level === 'number') {
            return level;
        }
        var upperLevel = (level || 'INFO').toUpperCase();
        return LEVEL_MAP[upperLevel] || LogLevel.INFO;
    }

    /**
     * Generate ISO timestamp
     * @returns {string} ISO 8601 timestamp
     */
    function isoTimestamp() {
        return new Date().toISOString();
    }

    /**
     * Generate a unique trace ID
     * @param {string} prefix - Prefix for the trace ID (msg, code, int, etc.)
     * @returns {string} Trace ID
     */
    function generateTraceId(prefix) {
        var timestamp = Date.now().toString(36);
        var random = Math.random().toString(36).substring(2, 8);
        return (prefix || 'js') + '_' + timestamp + '_' + random;
    }

    /**
     * Set the current trace ID for subsequent log entries
     * @param {string} traceId - Trace ID to use
     */
    function setTraceId(traceId) {
        currentTraceId = traceId;
    }

    /**
     * Clear the current trace ID
     */
    function clearTraceId() {
        currentTraceId = null;
    }

    /**
     * Get the current trace ID
     * @returns {string|null} Current trace ID
     */
    function getTraceId() {
        return currentTraceId;
    }

    /**
     * Sanitize data for logging (redact sensitive fields if configured)
     * @param {Object} data - Data to sanitize
     * @returns {Object} Sanitized data
     */
    function sanitizeData(data) {
        if (!data || typeof data !== 'object') {
            return data;
        }

        if (!config.logSensitiveData) {
            var sensitiveKeys = ['message', 'content', 'code', 'password', 'token', 'key', 'secret'];
            var sanitized = {};
            for (var key in data) {
                if (data.hasOwnProperty(key)) {
                    var lowerKey = key.toLowerCase();
                    if (sensitiveKeys.indexOf(lowerKey) !== -1) {
                        var val = data[key];
                        if (typeof val === 'string') {
                            sanitized[key] = '<redacted:' + val.length + ' chars>';
                        } else {
                            sanitized[key] = '<redacted>';
                        }
                    } else if (typeof data[key] === 'object' && data[key] !== null) {
                        sanitized[key] = sanitizeData(data[key]);
                    } else {
                        sanitized[key] = data[key];
                    }
                }
            }
            return sanitized;
        }

        return data;
    }

    /**
     * Format a value for plain text output
     * @param {*} value - Value to format
     * @returns {string} Formatted value
     */
    function formatValue(value) {
        if (typeof value === 'string') {
            // Quote strings with spaces or special chars
            if (/[ ,="\t\n]/.test(value)) {
                var escaped = value.replace(/"/g, '\\"').replace(/\n/g, '\\n').replace(/\r/g, '\\r');
                return '"' + escaped + '"';
            }
            return value;
        } else if (typeof value === 'boolean') {
            return value ? 'true' : 'false';
        } else if (typeof value === 'number') {
            if (Number.isInteger(value)) {
                return String(value);
            }
            return value.toFixed(3);
        } else if (typeof value === 'object' && value !== null) {
            if (Array.isArray(value)) {
                return '[' + value.length + ' items]';
            }
            try {
                return JSON.stringify(value);
            } catch (e) {
                return '<object>';
            }
        }
        return String(value);
    }

    /**
     * Create a plain text log entry (tab-separated)
     * @param {number} level - Log level
     * @param {string} component - Component name
     * @param {string} event - Event name
     * @param {Object} data - Event data
     * @param {Object} options - Additional options (durationMs, traceId)
     * @returns {string} Tab-separated log line
     */
    function createEntry(level, component, event, data, options) {
        options = options || {};

        var levelName = 'INFO';
        for (var name in LogLevel) {
            if (LogLevel[name] === level) {
                levelName = name;
                break;
            }
        }

        var ts = isoTimestamp();

        // Build data fields as key=value pairs
        var dataParts = [];

        // Add session_id
        if (config.sessionId) {
            dataParts.push('session_id=' + config.sessionId);
        }

        // Add trace_id
        var traceId = options.traceId || currentTraceId;
        if (traceId) {
            dataParts.push('trace_id=' + traceId);
        }

        // Add duration_ms
        if (options.durationMs !== undefined) {
            dataParts.push('duration_ms=' + (Math.round(options.durationMs * 1000) / 1000));
        }

        // Add data fields
        if (data && typeof data === 'object') {
            var sanitized = sanitizeData(data);
            for (var key in sanitized) {
                if (sanitized.hasOwnProperty(key)) {
                    dataParts.push(key + '=' + formatValue(sanitized[key]));
                }
            }
        }

        var dataStr = dataParts.join(', ');

        // Build tab-separated line
        return ts + '\t' + levelName + '\tjavascript\t' + component + '\t' + event + '\t' + dataStr;
    }

    /**
     * Core logging function
     * No level filtering - all logs are written.
     * @param {number} level - Log level
     * @param {string} component - Component name
     * @param {string} event - Event name
     * @param {Object} data - Event data
     * @param {Object} options - Additional options
     */
    function log(level, component, event, data, options) {
        // Skip only if disabled (no level filtering)
        if (!config.enabled) {
            return;
        }

        var plainTextLine = createEntry(level, component, event, data, options);
        buffer.push(plainTextLine);

        // Auto-flush if buffer is full
        if (buffer.length >= config.batchSize) {
            flush();
        }
    }

    /**
     * Flush buffered logs to MATLAB
     */
    function flush() {
        if (buffer.length === 0) {
            return;
        }

        // Check if Bridge is available and initialized
        if (typeof Bridge === 'undefined' || !Bridge.isInitialized()) {
            // Can't send yet, keep in buffer
            return;
        }

        var logsToSend = buffer.slice();
        buffer = [];

        try {
            Bridge.send('jsLogs', { logs: logsToSend });
        } catch (err) {
            // Logging failed, restore buffer (but cap size to prevent memory issues)
            buffer = logsToSend.concat(buffer).slice(-100);
            console.error('Logger: Failed to send logs to MATLAB:', err);
        }
    }

    // Level-specific logging methods

    function error(component, event, data, options) {
        log(LogLevel.ERROR, component, event, data, options);
    }

    function warn(component, event, data, options) {
        log(LogLevel.WARN, component, event, data, options);
    }

    function info(component, event, data, options) {
        log(LogLevel.INFO, component, event, data, options);
    }

    function debug(component, event, data, options) {
        log(LogLevel.DEBUG, component, event, data, options);
    }

    function trace(component, event, data, options) {
        log(LogLevel.TRACE, component, event, data, options);
    }

    // Timed logging methods

    function errorTimed(component, event, data, durationMs, options) {
        options = options || {};
        options.durationMs = durationMs;
        log(LogLevel.ERROR, component, event, data, options);
    }

    function warnTimed(component, event, data, durationMs, options) {
        options = options || {};
        options.durationMs = durationMs;
        log(LogLevel.WARN, component, event, data, options);
    }

    function infoTimed(component, event, data, durationMs, options) {
        options = options || {};
        options.durationMs = durationMs;
        log(LogLevel.INFO, component, event, data, options);
    }

    function debugTimed(component, event, data, durationMs, options) {
        options = options || {};
        options.durationMs = durationMs;
        log(LogLevel.DEBUG, component, event, data, options);
    }

    function traceTimed(component, event, data, durationMs, options) {
        options = options || {};
        options.durationMs = durationMs;
        log(LogLevel.TRACE, component, event, data, options);
    }

    /**
     * Create a timing context for an operation
     * @param {string} component - Component name
     * @param {string} event - Event name
     * @param {Object} data - Event data
     * @param {number} level - Log level (default INFO)
     * @returns {Object} Span object with end() method
     */
    function span(component, event, data, level) {
        level = level || LogLevel.INFO;
        var startTime = performance.now();
        var spanData = data || {};

        return {
            setData: function(additionalData) {
                for (var key in additionalData) {
                    if (additionalData.hasOwnProperty(key)) {
                        spanData[key] = additionalData[key];
                    }
                }
            },
            end: function(finalData) {
                if (finalData) {
                    for (var key in finalData) {
                        if (finalData.hasOwnProperty(key)) {
                            spanData[key] = finalData[key];
                        }
                    }
                }
                var durationMs = performance.now() - startTime;
                log(level, component, event + '_complete', spanData, { durationMs: durationMs });
            },
            error: function(errorInfo) {
                var durationMs = performance.now() - startTime;
                spanData.error = errorInfo;
                log(LogLevel.ERROR, component, event + '_error', spanData, { durationMs: durationMs });
            }
        };
    }

    /**
     * Check if logging is enabled
     * @returns {boolean}
     */
    function isEnabled() {
        return config.enabled;
    }

    /**
     * Get current log level
     * @returns {number}
     */
    function getLevel() {
        return config.level;
    }

    /**
     * Check if a level would be logged
     * @param {number} level - Level to check
     * @returns {boolean}
     */
    function wouldLog(level) {
        return config.enabled && level >= config.level;
    }

    // Public API
    return {
        // Configuration
        configure: configure,
        LogLevel: LogLevel,
        isEnabled: isEnabled,
        getLevel: getLevel,
        wouldLog: wouldLog,

        // Trace ID management
        generateTraceId: generateTraceId,
        setTraceId: setTraceId,
        clearTraceId: clearTraceId,
        getTraceId: getTraceId,

        // Level-specific methods
        error: error,
        warn: warn,
        info: info,
        debug: debug,
        trace: trace,

        // Timed methods
        errorTimed: errorTimed,
        warnTimed: warnTimed,
        infoTimed: infoTimed,
        debugTimed: debugTimed,
        traceTimed: traceTimed,

        // Span for timing operations
        span: span,

        // Manual flush
        flush: flush
    };
})();

// Export for testing environments
if (typeof module !== 'undefined' && module.exports) {
    module.exports = Logger;
}

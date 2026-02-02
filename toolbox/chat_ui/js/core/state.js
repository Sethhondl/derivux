/**
 * State - Centralized state management with change notifications
 *
 * Single source of truth for all UI state. Changes automatically emit
 * events through EventBus for reactive updates.
 *
 * State structure:
 * - chat: { messages, isStreaming, streamContent, streamImages }
 * - session: { tabs, activeTabId, messageQueue, nextTabNumber }
 * - agent: { current, autoExecute, bypass, pending, pendingMessage }
 * - ui: { theme, settingsOpen, authTab }
 */
var State = (function() {
    'use strict';

    // Default state structure
    // NOTE: Session state (tabs, messages) is owned by Python - not stored here.
    // JavaScript only stores UI-specific state needed for rendering.
    var defaultState = {
        chat: {
            messages: [],
            isStreaming: false,
            streamContent: '',
            streamImages: [],
            initiatingTabId: null
        },
        session: {
            // REMOVED: tabs - Python is the single source of truth for tab state
            // Local state only tracks what's needed for UI highlighting
            activeTabId: null,
            nextTabNumber: 1   // Kept for UI display purposes only
        },
        agent: {
            current: 'build',   // 'build' or 'plan'
            autoExecute: false,
            bypass: false,
            pending: false,
            pendingMessage: ''
        },
        ui: {
            theme: 'dark',
            settingsOpen: false,
            settingsTab: 'general'
        },
        status: {
            text: 'Ready',
            state: 'ready'      // 'ready', 'loading', 'streaming', 'error'
        },
        auth: {
            method: 'api_key',  // 'api_key' or 'subscription'
            hasApiKey: false,
            cliAuthenticated: false
        }
    };

    // Current state (deep copy of default)
    var state = JSON.parse(JSON.stringify(defaultState));

    /**
     * Generate a unique message ID
     * @returns {string} Unique ID
     */
    function generateMessageId() {
        return 'msg_' + Date.now() + '_' + Math.random().toString(36).substr(2, 9);
    }

    /**
     * Get a value from state using dot notation path
     * @param {string} path - Path like 'agent.current' or 'chat.messages'
     * @param {*} [defaultValue] - Value to return if path not found
     * @returns {*} The value at path
     */
    function get(path, defaultValue) {
        if (!path) return state;

        var parts = path.split('.');
        var current = state;

        for (var i = 0; i < parts.length; i++) {
            if (current === undefined || current === null) {
                return defaultValue;
            }
            current = current[parts[i]];
        }

        return current !== undefined ? current : defaultValue;
    }

    /**
     * Set a value in state using dot notation path
     * Emits 'state:{path}' event via EventBus
     * @param {string} path - Path like 'agent.current'
     * @param {*} value - New value
     */
    function set(path, value) {
        var parts = path.split('.');
        var current = state;

        // Navigate to parent
        for (var i = 0; i < parts.length - 1; i++) {
            if (current[parts[i]] === undefined) {
                current[parts[i]] = {};
            }
            current = current[parts[i]];
        }

        var lastPart = parts[parts.length - 1];
        var oldValue = current[lastPart];

        // Only update and emit if value changed
        if (oldValue !== value) {
            current[lastPart] = value;

            // Emit specific path event
            EventBus.emit('state:' + path, {
                path: path,
                value: value,
                oldValue: oldValue
            });

            // Emit general state change event
            EventBus.emit('state:changed', {
                path: path,
                value: value
            });
        }
    }

    /**
     * Batch set multiple values atomically
     * Emits single 'state:batch' event after all updates
     * @param {string} prefix - Path prefix (e.g., 'agent')
     * @param {Object} values - Object with keys to set
     */
    function batchSet(prefix, values) {
        var changes = [];

        for (var key in values) {
            if (values.hasOwnProperty(key)) {
                var fullPath = prefix ? prefix + '.' + key : key;
                var oldValue = get(fullPath);
                var newValue = values[key];

                if (oldValue !== newValue) {
                    set(fullPath, newValue);
                    changes.push({
                        path: fullPath,
                        value: newValue,
                        oldValue: oldValue
                    });
                }
            }
        }

        if (changes.length > 0) {
            EventBus.emit('state:batch', {
                prefix: prefix,
                changes: changes
            });
        }
    }

    /**
     * Reset state to defaults (or specific section)
     * @param {string} [section] - Section to reset (e.g., 'chat')
     */
    function reset(section) {
        if (section && defaultState[section]) {
            state[section] = JSON.parse(JSON.stringify(defaultState[section]));
            EventBus.emit('state:reset', { section: section });
        } else {
            state = JSON.parse(JSON.stringify(defaultState));
            EventBus.emit('state:reset', { section: null });
        }
    }

    /**
     * Get the entire state (for debugging/serialization)
     * @returns {Object} Deep copy of state
     */
    function getAll() {
        return JSON.parse(JSON.stringify(state));
    }

    /**
     * Replace entire state (for restoration)
     * @param {Object} newState - New state object
     */
    function replaceAll(newState) {
        state = JSON.parse(JSON.stringify(newState));
        EventBus.emit('state:replaced', { state: state });
    }

    // Utility functions for common operations

    /**
     * Add a message to the current chat (UI display only)
     *
     * NOTE: Messages are persisted in Python (source of truth).
     * This function only updates the local UI state for display.
     *
     * @param {string} role - 'user' or 'assistant'
     * @param {string} content - Message content
     * @param {Object} [options] - Additional options (images, inlineOptions, etc.)
     * @returns {Object} The created message
     */
    function addMessage(role, content, options) {
        options = options || {};

        var message = {
            id: generateMessageId(),
            role: role,
            content: content,
            timestamp: Date.now(),
            images: options.images || [],
            inlineOptions: options.inlineOptions || null,
            doomLoopOptions: options.doomLoopOptions || null
        };

        var messages = get('chat.messages').slice();
        messages.push(message);
        set('chat.messages', messages);

        // REMOVED: No longer storing messages in session.tabs
        // Python is the single source of truth for tab/session state

        EventBus.emit('message:added', message);

        return message;
    }

    /**
     * Get a tab by ID - REMOVED
     * Tab state is now managed by Python (single source of truth).
     * Use SessionManager.getTab() which reads from _tabsCache.
     */
    function getTab(tabId) {
        return null;
    }

    /**
     * Set tab state - REMOVED (no-op)
     * Tab state is managed by Python (single source of truth).
     */
    function setTab(tabId, tabState) {
        // No-op: Tab state is in Python
    }

    // Public API
    return {
        get: get,
        set: set,
        batchSet: batchSet,
        reset: reset,
        getAll: getAll,
        replaceAll: replaceAll,
        addMessage: addMessage,
        getTab: getTab,
        setTab: setTab,
        generateMessageId: generateMessageId
    };
})();

// Export for testing environments
if (typeof module !== 'undefined' && module.exports) {
    module.exports = State;
}

/**
 * Storage - localStorage persistence with deduplication
 *
 * Handles instant state recovery when MATLAB's uihtml regenerates JS context
 * (e.g., on window resize). Uses message count comparison instead of timestamps
 * to determine staleness (fixes the 30-second timeout bug).
 */
var Storage = (function() {
    'use strict';

    // localStorage keys
    var KEYS = {
        TAB_STATE: 'derivux_tab_state',
        ACTIVE_TAB: 'derivux_active_tab',
        NEXT_TAB_NUMBER: 'derivux_next_tab_number',
        AGENT_STATE: 'derivux_agent_state',
        LAST_SAVE_TIME: 'derivux_last_save_time'
    };

    // Maximum size for background streaming content (1MB)
    var MAX_STREAM_SIZE = 1024 * 1024;

    /**
     * Save tab state to localStorage
     * @param {Object} tabs - Map of tabId -> TabState
     * @param {string} activeTabId - Active tab ID
     * @param {number} nextTabNumber - Next tab number
     */
    function saveTabState(tabs, activeTabId, nextTabNumber) {
        try {
            var tabsArray = [];

            // Convert tabs map to array for storage
            for (var tabId in tabs) {
                if (tabs.hasOwnProperty(tabId)) {
                    var tab = tabs[tabId];

                    // Truncate large streaming content to prevent quota issues
                    var streamContent = tab.currentStreamMessage || '';
                    if (streamContent.length > MAX_STREAM_SIZE) {
                        streamContent = streamContent.substring(0, MAX_STREAM_SIZE);
                        console.warn('Storage: Truncated large stream content for tab', tabId);
                    }

                    tabsArray.push({
                        id: tab.id,
                        label: tab.label,
                        messages: tab.messages || [],
                        isStreaming: tab.isStreaming || false,
                        currentStreamMessage: streamContent,
                        streamImages: tab.streamImages || [],
                        sessionId: tab.sessionId || null,
                        status: tab.status || 'ready',
                        scrollPosition: tab.scrollPosition || 0
                    });
                }
            }

            localStorage.setItem(KEYS.TAB_STATE, JSON.stringify(tabsArray));
            localStorage.setItem(KEYS.ACTIVE_TAB, activeTabId || '');
            localStorage.setItem(KEYS.NEXT_TAB_NUMBER, String(nextTabNumber || 1));
            localStorage.setItem(KEYS.LAST_SAVE_TIME, String(Date.now()));
        } catch (err) {
            console.error('Storage: Error saving tab state:', err);
        }
    }

    /**
     * Load tab state from localStorage
     * @returns {Object|null} { tabs: Array, activeTabId: string, nextTabNumber: number } or null
     */
    function loadTabState() {
        try {
            var tabsJson = localStorage.getItem(KEYS.TAB_STATE);
            var activeTabId = localStorage.getItem(KEYS.ACTIVE_TAB);
            var nextTabNumber = localStorage.getItem(KEYS.NEXT_TAB_NUMBER);

            if (!tabsJson) {
                return null;
            }

            var tabs = JSON.parse(tabsJson);
            if (!Array.isArray(tabs) || tabs.length === 0) {
                return null;
            }

            return {
                tabs: tabs,
                activeTabId: activeTabId || tabs[0].id,
                nextTabNumber: parseInt(nextTabNumber, 10) || 1
            };
        } catch (err) {
            console.error('Storage: Error loading tab state:', err);
            return null;
        }
    }

    /**
     * Compare local and Python state to determine which is authoritative
     * Uses message count instead of timestamp (fixes 30-second staleness bug)
     * @param {Object} localData - Data from localStorage
     * @param {Object} pythonData - Data from Python
     * @returns {boolean} True if localStorage is stale (Python should be used)
     */
    function isLocalStorageStale(localData, pythonData) {
        // If no local data, Python is authoritative
        if (!localData || !localData.tabs) {
            return true;
        }

        // If no Python data, use local
        if (!pythonData || !pythonData.tabs) {
            return false;
        }

        // Count total messages in each
        var localMsgCount = countTotalMessages(localData.tabs);
        var pythonMsgCount = countTotalMessages(pythonData.tabs);

        // Python is authoritative if it has more messages
        // (indicates messages were added in a different context)
        return pythonMsgCount > localMsgCount;
    }

    /**
     * Count total messages across all tabs
     * @param {Array} tabs - Array of tab states
     * @returns {number} Total message count
     */
    function countTotalMessages(tabs) {
        var count = 0;
        for (var i = 0; i < tabs.length; i++) {
            if (tabs[i].messages && Array.isArray(tabs[i].messages)) {
                count += tabs[i].messages.length;
            }
        }
        return count;
    }

    /**
     * Save agent state to localStorage
     * Includes pending state (fixes pending state not persisted bug)
     * @param {Object} agentState - Agent state object
     */
    function saveAgentState(agentState) {
        try {
            localStorage.setItem(KEYS.AGENT_STATE, JSON.stringify({
                agent: agentState.current || 'build',
                autoExecute: agentState.autoExecute || false,
                bypassMode: agentState.bypass || false,
                pending: agentState.pending || false,
                pendingMessage: agentState.pendingMessage || ''
            }));
        } catch (err) {
            console.error('Storage: Error saving agent state:', err);
        }
    }

    /**
     * Load agent state from localStorage
     * @returns {Object|null} Agent state or null
     */
    function loadAgentState() {
        try {
            var json = localStorage.getItem(KEYS.AGENT_STATE);
            if (!json) return null;
            return JSON.parse(json);
        } catch (err) {
            console.error('Storage: Error loading agent state:', err);
            return null;
        }
    }

    /**
     * Clear all Derivux localStorage data
     */
    function clear() {
        try {
            for (var key in KEYS) {
                if (KEYS.hasOwnProperty(key)) {
                    localStorage.removeItem(KEYS[key]);
                }
            }
        } catch (err) {
            console.error('Storage: Error clearing storage:', err);
        }
    }

    /**
     * Deduplicate messages by ID
     * @param {Array} messages - Array of messages
     * @returns {Array} Deduplicated messages
     */
    function deduplicateMessages(messages) {
        if (!messages || !Array.isArray(messages)) {
            return [];
        }

        var seen = {};
        var result = [];

        for (var i = 0; i < messages.length; i++) {
            var msg = messages[i];
            var id = msg.id;

            // Generate ID if missing (backwards compatibility)
            if (!id) {
                id = 'msg_' + msg.timestamp + '_' + i;
                msg.id = id;
            }

            // Skip duplicates
            if (seen[id]) {
                continue;
            }

            seen[id] = true;
            result.push(msg);
        }

        return result;
    }

    /**
     * Merge two message arrays, deduplicating by ID
     * Preserves order from first array, adds new from second
     * @param {Array} existing - Existing messages
     * @param {Array} incoming - Incoming messages
     * @returns {Array} Merged messages
     */
    function mergeMessages(existing, incoming) {
        var existingIds = {};
        var result = [];

        // First pass: add all existing
        for (var i = 0; i < existing.length; i++) {
            var msg = existing[i];
            if (msg.id) {
                existingIds[msg.id] = true;
            }
            result.push(msg);
        }

        // Second pass: add new from incoming
        for (var j = 0; j < incoming.length; j++) {
            var incMsg = incoming[j];
            if (incMsg.id && !existingIds[incMsg.id]) {
                result.push(incMsg);
            }
        }

        // Sort by timestamp
        result.sort(function(a, b) {
            return (a.timestamp || 0) - (b.timestamp || 0);
        });

        return result;
    }

    /**
     * Get last save time
     * @returns {number} Timestamp or 0
     */
    function getLastSaveTime() {
        try {
            var time = localStorage.getItem(KEYS.LAST_SAVE_TIME);
            return time ? parseInt(time, 10) : 0;
        } catch (err) {
            return 0;
        }
    }

    // Public API
    return {
        saveTabState: saveTabState,
        loadTabState: loadTabState,
        isLocalStorageStale: isLocalStorageStale,
        saveAgentState: saveAgentState,
        loadAgentState: loadAgentState,
        clear: clear,
        deduplicateMessages: deduplicateMessages,
        mergeMessages: mergeMessages,
        getLastSaveTime: getLastSaveTime,
        KEYS: KEYS
    };
})();

// Export for testing environments
if (typeof module !== 'undefined' && module.exports) {
    module.exports = Storage;
}

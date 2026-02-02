/**
 * Storage - localStorage for recovery hints only
 *
 * This module stores only session IDs and tab metadata for recovery hints.
 * Messages are stored in Python (single source of truth).
 *
 * Architecture:
 * - Session map: sessionId -> tabId (for recovery)
 * - Active tab: Last active tab ID
 * - Agent state: Current agent settings
 */
var Storage = (function() {
    'use strict';

    // localStorage keys
    var KEYS = {
        SESSION_MAP: 'derivux_session_map',
        ACTIVE_TAB: 'derivux_active_tab',
        AGENT_STATE: 'derivux_agent_state'
    };

    /**
     * Save agent state to localStorage
     * @param {Object} agentState - Agent state object
     */
    function saveAgentState(agentState) {
        try {
            localStorage.setItem(KEYS.AGENT_STATE, JSON.stringify({
                agent: agentState.current || 'build',
                autoExecute: agentState.autoExecute || false,
                bypassMode: agentState.bypass || false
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
     * Get session map from localStorage
     * @returns {Object} Map of sessionId -> tabId
     */
    function getSessionMap() {
        try {
            var json = localStorage.getItem(KEYS.SESSION_MAP);
            if (!json) return {};
            return JSON.parse(json);
        } catch (err) {
            console.error('Storage: Error loading session map:', err);
            return {};
        }
    }

    /**
     * Save session map to localStorage
     * @param {Object} sessionMap - Map of sessionId -> tabId
     */
    function saveSessionMap(sessionMap) {
        try {
            localStorage.setItem(KEYS.SESSION_MAP, JSON.stringify(sessionMap));
        } catch (err) {
            console.error('Storage: Error saving session map:', err);
        }
    }

    /**
     * Get last active tab ID
     * @returns {string} Active tab ID or empty string
     */
    function getActiveTab() {
        try {
            return localStorage.getItem(KEYS.ACTIVE_TAB) || '';
        } catch (err) {
            return '';
        }
    }

    /**
     * Save active tab ID
     * @param {string} tabId - Tab ID
     */
    function saveActiveTab(tabId) {
        try {
            localStorage.setItem(KEYS.ACTIVE_TAB, tabId || '');
        } catch (err) {
            console.error('Storage: Error saving active tab:', err);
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
            // Also clear legacy keys
            localStorage.removeItem('derivux_tab_state');
            localStorage.removeItem('derivux_next_tab_number');
            localStorage.removeItem('derivux_last_save_time');
        } catch (err) {
            console.error('Storage: Error clearing storage:', err);
        }
    }

    // Public API
    return {
        saveAgentState: saveAgentState,
        loadAgentState: loadAgentState,
        getSessionMap: getSessionMap,
        saveSessionMap: saveSessionMap,
        getActiveTab: getActiveTab,
        saveActiveTab: saveActiveTab,
        clear: clear,
        KEYS: KEYS
    };
})();

// Export for testing environments
if (typeof module !== 'undefined' && module.exports) {
    module.exports = Storage;
}

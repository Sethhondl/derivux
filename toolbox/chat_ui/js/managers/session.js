/**
 * SessionManager - Multi-tab session state management
 *
 * SIMPLIFIED ARCHITECTURE (Post-Refactor):
 * - Python is the SINGLE source of truth for ALL session/tab state
 * - JavaScript does NOT store tab state - it receives it from Python and renders
 * - This manager is event-driven: sends events to Python, receives state, renders UI
 *
 * Data flow:
 * 1. User action (click tab, create tab, etc.) -> Bridge.send() to MATLAB/Python
 * 2. Python processes action, updates state, returns JS-compatible data
 * 3. MATLAB sends event to JS (sessionLoaded, fullStateResponse, etc.)
 * 4. JS renders the received data (no local storage needed)
 *
 * localStorage is only used for session recovery hints (session ID -> tab ID mapping)
 */
var SessionManager = (function() {
    'use strict';

    // Flag for state recovery
    var waitingForState = false;
    var initTimeoutId = null;

    // Local cache of tabs for UI rendering (populated from Python on each update)
    // This is NOT the source of truth - it's just a render cache
    var _tabsCache = {};

    /**
     * Initialize the session manager
     */
    function init() {
        // Request full state from Python (source of truth)
        waitingForState = true;
        Bridge.send('requestFullState', {});

        // Fallback timeout if Python doesn't respond
        initTimeoutId = setTimeout(function() {
            if (waitingForState) {
                waitingForState = false;
                var tabs = _tabsCache;
                if (Object.keys(tabs).length === 0) {
                    console.log('SessionManager: Python timeout, creating initial tab');
                    createTab(true);
                }
            }
        }, 2000);

        // Subscribe to events
        EventBus.on('session:state', handleFullStateResponse);
        EventBus.on('session:loaded', handleSessionLoaded);
        EventBus.on('session:error', handleSessionError);  // New error handler
        EventBus.on('tab:status', handleTabStatusUpdate);
        EventBus.on('tab:create', function() { createTab(false); });
        EventBus.on('tab:close', function(data) { closeTab(data.tabId); });
        EventBus.on('tab:switch', function(data) { switchTab(data.tabId); });

        // Session recovery events
        EventBus.on('session:recovered', handleSessionRecovered);
        EventBus.on('session:recovery:failed', handleSessionRecoveryFailed);

        console.log('SessionManager: Initialized');
    }

    /**
     * Handle full state response from Python
     * @param {Object} data - State data from Python
     */
    function handleFullStateResponse(data) {
        if (initTimeoutId) {
            clearTimeout(initTimeoutId);
            initTimeoutId = null;
        }
        waitingForState = false;

        var pythonTabs = data.tabs || [];
        var pythonActiveTabId = data.activeTabId || '';
        var nextTabNumber = data.nextTabNumber || 1;

        console.log('SessionManager: Received state from Python, tabs:', pythonTabs.length);

        // Store session IDs in localStorage for recovery hints
        updateSessionMap(pythonTabs);

        if (pythonTabs.length === 0) {
            // No state - create initial tab
            createTab(true);
            return;
        }

        // Apply Python state
        applyPythonState(pythonTabs, pythonActiveTabId, nextTabNumber);
    }

    /**
     * Apply state from Python
     * @param {Array} tabs - Tab array from Python (guaranteed to be an array)
     * @param {string} activeTabId - Active tab ID
     * @param {number} nextTabNumber - Next tab number
     */
    function applyPythonState(tabs, activeTabId, nextTabNumber) {
        // Update local render cache (NOT stored in State.session.tabs anymore)
        _tabsCache = {};
        for (var i = 0; i < tabs.length; i++) {
            var tab = tabs[i];
            var tabId = tab.id || tab.tabId;
            _tabsCache[tabId] = {
                id: tabId,
                sessionId: tab.sessionId,
                label: tab.label,
                status: tab.status || 'ready',
                scrollPosition: tab.scrollPosition || 0,
                isStreaming: tab.isStreaming || false,
                unreadCount: tab.unreadCount || 0
            };
        }

        // Update State with minimal data needed for UI
        State.set('session.nextTabNumber', nextTabNumber);

        // Determine active tab
        var finalActiveTabId = activeTabId;
        if (!finalActiveTabId || !_tabsCache[finalActiveTabId]) {
            var tabIds = Object.keys(_tabsCache);
            finalActiveTabId = tabIds.length > 0 ? tabIds[0] : null;
        }

        if (finalActiveTabId) {
            State.set('session.activeTabId', finalActiveTabId);

            // Render tabs from cache
            renderAllTabs();

            // Find the active tab in the original data (has messages)
            var activeTabData = null;
            for (var j = 0; j < tabs.length; j++) {
                if ((tabs[j].id || tabs[j].tabId) === finalActiveTabId) {
                    activeTabData = tabs[j];
                    break;
                }
            }

            // Render messages from the active tab
            if (activeTabData && activeTabData.messages && activeTabData.messages.length > 0) {
                Messages.rebuildFromSession(activeTabData);
            } else {
                Messages.showWelcome();
            }

            // Recover streaming state if needed
            if (activeTabData && activeTabData.isStreaming) {
                Messages.recoverStreamingState(activeTabData);
            }
        } else {
            createTab(true);
        }
    }

    /**
     * Handle session loaded event from MATLAB
     * This is called when switching tabs - Python returns full session data
     * including question groups (options) which are stored in Python.
     * @param {Object} data - Session data with messages and questionGroups
     */
    function handleSessionLoaded(data) {
        if (!data || !data.tabId) {
            console.error('SessionManager: Invalid session loaded data');
            return;
        }

        // === SESSION LOADED DEBUG ===
        console.log('=== SESSION LOADED DEBUG ===');
        console.log('Tab ID:', data.tabId);
        console.log('Session ID:', data.sessionId || 'N/A');
        console.log('Message count:', data.messages ? data.messages.length : 0);
        console.log('Is streaming:', data.isStreaming || false);

        if (data.messages && data.messages.length > 0) {
            data.messages.forEach(function(msg, idx) {
                var hasQG = !!(msg.questionGroups && (Array.isArray(msg.questionGroups) ? msg.questionGroups.length > 0 : Object.keys(msg.questionGroups).length > 0));
                console.log('Message ' + idx + ':', {
                    id: msg.id,
                    role: msg.role,
                    contentLength: msg.content ? msg.content.length : 0,
                    hasQuestionGroups: hasQG,
                    questionGroups: msg.questionGroups || []
                });
            });
        } else {
            console.log('No messages in session data');
        }

        console.log('Full session data keys:', Object.keys(data));
        console.log('=== END SESSION LOADED DEBUG ===');
        // === END DEBUG ===

        console.log('SessionManager: Session loaded for tab:', data.tabId,
            'messages:', data.messages ? data.messages.length : 0);

        // Update local tab metadata
        var tabs = _tabsCache;
        if (tabs[data.tabId]) {
            tabs[data.tabId].status = data.status || 'ready';
            tabs[data.tabId].isStreaming = data.isStreaming || false;
            tabs[data.tabId].scrollPosition = data.scrollPosition || 0;
            // Tabs now stored in _tabsCache (not in State)
        }

        // Rebuild messages from Python data
        // Python now stores question groups (options), so no merge needed
        Messages.rebuildFromSession(data);

        // Recover streaming if needed
        if (data.isStreaming && data.currentStreamMessage) {
            var streamState = {
                isStreaming: true,
                currentStreamMessage: data.currentStreamMessage
            };
            Messages.recoverStreamingState(streamState);
        }
    }

    /**
     * Handle session error from MATLAB/Python
     *
     * This is called when Python raises a SessionError or MATLAB catches an exception
     * during session operations. Instead of silently failing, errors are now visible
     * to the user.
     *
     * @param {Object} data - Error data with 'error' and optionally 'tabId'
     */
    function handleSessionError(data) {
        var errorMessage = data && data.error ? data.error : 'Unknown session error';
        var tabId = data && data.tabId ? data.tabId : '';

        console.error('SessionManager: Session error:', errorMessage, 'tab:', tabId);

        // Show error to user via Messages component
        if (typeof Messages !== 'undefined' && typeof Messages.showError === 'function') {
            Messages.showError('Session error: ' + errorMessage);
        }

        // Update status bar
        EventBus.emit('status:update', {
            state: 'error',
            text: 'Error: ' + errorMessage.substring(0, 50)
        });

        // Log for debugging
        if (typeof Logger !== 'undefined') {
            Logger.error('SessionManager', 'session_error', {
                error: errorMessage,
                tabId: tabId
            });
        }
    }

    /**
     * Create a new tab
     * @param {boolean} isInitial - Is this the initial tab
     * @returns {string} New tab ID
     */
    function createTab(isInitial) {
        var nextNum = State.get('session.nextTabNumber', 1);
        var tabId = 'tab_' + Date.now() + '_' + nextNum;

        var tab = {
            id: tabId,
            label: 'Chat ' + nextNum,
            sessionId: null,
            status: 'ready',
            isStreaming: false,
            scrollPosition: 0,
            unreadCount: 0
        };

        // Update state
        var tabs = _tabsCache;
        tabs[tabId] = tab;
        // Tabs now stored in _tabsCache (not in State)
        State.set('session.nextTabNumber', nextNum + 1);
        State.set('session.activeTabId', tabId);

        // Clear messages and show welcome
        Messages.clear();
        Messages.showWelcome();

        // Render tabs
        renderAllTabs();

        // Notify MATLAB (will create session in Python)
        // ALWAYS notify, even for initial tab - Python is the source of truth
        Bridge.send('createSession', { tabId: tabId, label: tab.label });

        // Save session map to localStorage
        saveSessionMap();

        return tabId;
    }

    /**
     * Close a tab
     * @param {string} tabId - Tab ID to close
     */
    function closeTab(tabId) {
        var tabs = _tabsCache;
        var tabIds = Object.keys(tabs);

        // Don't close the last tab
        if (tabIds.length <= 1) {
            return;
        }

        var activeTabId = State.get('session.activeTabId');
        var wasActive = tabId === activeTabId;

        // Remove tab
        delete tabs[tabId];
        // Tabs now stored in _tabsCache (not in State)

        // If closing active tab, switch to another
        if (wasActive) {
            var remainingIds = Object.keys(tabs);
            if (remainingIds.length > 0) {
                switchTab(remainingIds[0]);
            }
        } else {
            renderAllTabs();
        }

        // Notify MATLAB
        Bridge.send('closeSession', { tabId: tabId });

        saveSessionMap();
    }

    /**
     * Switch to a tab
     * @param {string} tabId - Tab ID to switch to
     */
    function switchTab(tabId) {
        var tabs = _tabsCache;
        var tab = tabs[tabId];
        if (!tab) return;

        var currentTabId = State.get('session.activeTabId');
        if (currentTabId === tabId) return;

        // Log tab switch
        if (typeof Logger !== 'undefined') {
            Logger.info('Session', 'tab_switch_request', {
                fromTab: currentTabId,
                toTab: tabId
            });
        }

        // Get current scroll position to save
        var scrollPos = Messages.getScrollPosition();

        // Update active tab immediately for UI responsiveness
        State.set('session.activeTabId', tabId);

        // Clear unread on the tab we're switching to
        tab.unreadCount = 0;
        if (tab.status === 'unread') {
            tab.status = 'ready';
        }
        tabs[tabId] = tab;
        // Tabs now stored in _tabsCache (not in State)

        // Render tabs
        renderAllTabs();

        // Clear current messages (will be replaced by sessionLoaded event)
        Messages.clear();

        // Show loading indicator
        Messages.showLoading();

        // Request session data from Python via MATLAB
        // MATLAB will respond with 'sessionLoaded' event containing full session
        Bridge.send('switchSession', {
            tabId: tabId,
            scrollPos: scrollPos
        });
    }

    /**
     * Handle tab status update from MATLAB
     * @param {Object} data - { tabId, status }
     */
    function handleTabStatusUpdate(data) {
        if (!data || !data.tabId) return;
        updateTabStatus(data.tabId, data.status);
    }

    /**
     * Update a tab's status
     * @param {string} tabId - Tab ID
     * @param {string} status - New status
     */
    function updateTabStatus(tabId, status) {
        var tabs = _tabsCache;
        var tab = tabs[tabId];
        if (!tab) return;

        tab.status = status;
        tabs[tabId] = tab;
        // Tabs now stored in _tabsCache (not in State)

        Tabs.updateTabStatus(tabId, status);
    }

    /**
     * Update tab label
     * @param {string} tabId - Tab ID
     * @param {string} label - New label
     */
    function updateTabLabel(tabId, label) {
        var tabs = _tabsCache;
        var tab = tabs[tabId];
        if (!tab) return;

        tab.label = label;
        tabs[tabId] = tab;
        // Tabs now stored in _tabsCache (not in State)

        Tabs.updateTabLabel(tabId, label);
        saveSessionMap();
    }

    /**
     * Get active tab ID
     * @returns {string|null}
     */
    function getActiveTabId() {
        return State.get('session.activeTabId');
    }

    /**
     * Get a tab by ID
     * @param {string} tabId - Tab ID
     * @returns {Object|null}
     */
    function getTab(tabId) {
        var tabs = _tabsCache;
        return tabs[tabId] || null;
    }

    /**
     * Render all tabs
     */
    function renderAllTabs() {
        EventBus.emit('session:tabs:changed', {
            tabs: _tabsCache,
            activeTabId: State.get('session.activeTabId')
        });
    }

    /**
     * Request recovery of a session by its session ID
     * @param {string} sessionId - The session ID to recover
     */
    function recoverSession(sessionId) {
        if (!sessionId) {
            console.warn('SessionManager: Cannot recover session - no session ID provided');
            return;
        }
        console.log('SessionManager: Requesting recovery for session:', sessionId);
        Bridge.send('recoverSession', { sessionId: sessionId });
    }

    /**
     * Handle successful session recovery from Python
     * @param {Object} data - Recovered session data
     */
    function handleSessionRecovered(data) {
        if (!data || !data.tabId) {
            console.warn('SessionManager: Recovered session missing tabId');
            return;
        }

        console.log('SessionManager: Session recovered:', data.sessionId, '-> tab:', data.tabId);

        // Add tab metadata (no messages stored locally)
        var tab = {
            id: data.tabId,
            sessionId: data.sessionId,
            label: data.label || 'Recovered Chat',
            status: data.status || 'ready',
            isStreaming: data.isStreaming || false,
            scrollPosition: data.scrollPosition || 0,
            unreadCount: 0
        };

        // Add to state
        var tabs = _tabsCache;
        tabs[tab.id] = tab;
        // Tabs now stored in _tabsCache (not in State)

        // Render tabs and switch to recovered tab
        renderAllTabs();

        // Rebuild messages from recovered data
        Messages.rebuildFromSession(data);

        // Update session map
        saveSessionMap();

        console.log('SessionManager: Session recovery complete');
    }

    /**
     * Handle session recovery failure
     * @param {Object} data - Failure data with sessionId and error
     */
    function handleSessionRecoveryFailed(data) {
        var sessionId = data ? data.sessionId : 'unknown';
        var error = data ? data.error : 'Unknown error';
        console.error('SessionManager: Session recovery failed for', sessionId, '-', error);

        // Remove from session map if it exists
        try {
            var sessionMap = JSON.parse(localStorage.getItem('derivux_session_map') || '{}');
            if (sessionId && sessionMap[sessionId]) {
                delete sessionMap[sessionId];
                localStorage.setItem('derivux_session_map', JSON.stringify(sessionMap));
            }
        } catch (e) {
            // Ignore localStorage errors
        }
    }

    /**
     * Update session map in localStorage (recovery hints only)
     * @param {Array} tabs - Tab array from Python
     */
    function updateSessionMap(tabs) {
        var sessionMap = {};
        for (var i = 0; i < tabs.length; i++) {
            var tab = tabs[i];
            if (tab.sessionId) {
                sessionMap[tab.sessionId] = tab.id || tab.tabId;
            }
        }
        try {
            localStorage.setItem('derivux_session_map', JSON.stringify(sessionMap));
        } catch (e) {
            // Ignore localStorage errors
        }
    }

    /**
     * Save session map to localStorage
     */
    function saveSessionMap() {
        var tabs = _tabsCache;
        var sessionMap = {};
        for (var tabId in tabs) {
            if (tabs.hasOwnProperty(tabId)) {
                var tab = tabs[tabId];
                if (tab.sessionId) {
                    sessionMap[tab.sessionId] = tabId;
                }
            }
        }
        try {
            localStorage.setItem('derivux_session_map', JSON.stringify(sessionMap));
            localStorage.setItem('derivux_active_tab', State.get('session.activeTabId') || '');
        } catch (e) {
            // Ignore localStorage errors
        }
    }

    /**
     * Get the session ID for a given tab ID
     * @param {string} tabId - The tab ID
     * @returns {string|null} The session ID or null
     */
    function getSessionIdForTab(tabId) {
        var tabs = _tabsCache;
        var tab = tabs[tabId];
        return tab ? (tab.sessionId || null) : null;
    }

    /**
     * Get all known session IDs from localStorage
     * @returns {Object} Map of sessionId -> tabId
     */
    function getSessionMap() {
        try {
            return JSON.parse(localStorage.getItem('derivux_session_map') || '{}');
        } catch (e) {
            return {};
        }
    }

    // Public API
    return {
        init: init,
        createTab: createTab,
        closeTab: closeTab,
        switchTab: switchTab,
        getActiveTabId: getActiveTabId,
        getTab: getTab,
        updateTabStatus: updateTabStatus,
        updateTabLabel: updateTabLabel,
        recoverSession: recoverSession,
        getSessionIdForTab: getSessionIdForTab,
        getSessionMap: getSessionMap
    };
})();

// Export for testing environments
if (typeof module !== 'undefined' && module.exports) {
    module.exports = SessionManager;
}

/**
 * SessionManager - Multi-tab session state management
 *
 * Manages tab state, session switching, and state persistence.
 * Uses a message queue instead of single initiatingTabId to fix
 * the concurrent corruption bug.
 */
var SessionManager = (function() {
    'use strict';

    // Message queue for tracking which tab initiated requests
    var pendingMessages = [];

    // Flag for state recovery
    var waitingForState = false;
    var initTimeoutId = null;

    // Save interval ID
    var saveIntervalId = null;

    /**
     * Initialize the session manager
     */
    function init() {
        // Try instant recovery from localStorage
        var localState = Storage.loadTabState();
        var restoredFromLocal = false;

        if (localState && localState.tabs && localState.tabs.length > 0) {
            console.log('SessionManager: Instant recovery from localStorage');
            restoreFromLocalState(localState);
            restoredFromLocal = true;
        }

        // Set up periodic saving
        saveIntervalId = setInterval(function() {
            if (State.get('session.activeTabId') && !document.hidden) {
                saveState();
            }
        }, 2000);

        // Save on visibility change
        document.addEventListener('visibilitychange', function() {
            if (document.hidden && State.get('session.activeTabId')) {
                saveCurrentTabState();
                saveState();
            }
        });

        // Request full state from Python
        waitingForState = true;
        Bridge.send('requestFullState', {});

        // Fallback timeout
        var timeoutMs = restoredFromLocal ? 1000 : 2000;
        initTimeoutId = setTimeout(function() {
            if (waitingForState) {
                waitingForState = false;
                var tabs = State.get('session.tabs', {});
                if (Object.keys(tabs).length === 0) {
                    console.log('SessionManager: Python timeout, creating initial tab');
                    createTab(true);
                }
            }
        }, timeoutMs);

        // Subscribe to events
        EventBus.on('session:state', handleFullStateResponse);
        EventBus.on('tab:status', handleTabStatusUpdate);
        EventBus.on('tab:create', function() { createTab(false); });
        EventBus.on('tab:close', function(data) { closeTab(data.tabId); });
        EventBus.on('tab:switch', function(data) { switchTab(data.tabId); });

        console.log('SessionManager: Initialized');
    }

    /**
     * Restore state from localStorage
     * @param {Object} localState - State from localStorage
     */
    function restoreFromLocalState(localState) {
        var tabsMap = {};
        for (var i = 0; i < localState.tabs.length; i++) {
            var tab = localState.tabs[i];
            tabsMap[tab.id] = tab;
        }

        State.set('session.tabs', tabsMap);
        State.set('session.activeTabId', localState.activeTabId);
        State.set('session.nextTabNumber', localState.nextTabNumber);

        // Render tabs
        renderAllTabs();

        // Restore active tab content
        var activeTab = tabsMap[localState.activeTabId];
        if (activeTab) {
            Messages.rebuildFromMessages(activeTab.messages || []);
            if (activeTab.isStreaming) {
                Messages.recoverStreamingState(activeTab);
            }
        } else {
            Messages.showWelcome();
        }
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

        // Convert to localStorage format for comparison
        var pythonState = { tabs: pythonTabs };
        var localState = Storage.loadTabState();

        // Check if local is stale
        if (Storage.isLocalStorageStale(localState, pythonState)) {
            console.log('SessionManager: Using Python state (more messages)');
            applyPythonState(pythonTabs, pythonActiveTabId, nextTabNumber);
        } else if (pythonTabs.length === 0 && Object.keys(State.get('session.tabs', {})).length === 0) {
            // No state anywhere - create initial tab
            createTab(true);
        } else {
            console.log('SessionManager: Keeping localStorage state');
        }
    }

    /**
     * Apply state from Python
     * @param {Array} tabs - Tab array
     * @param {string} activeTabId - Active tab ID
     * @param {number} nextTabNumber - Next tab number
     */
    function applyPythonState(tabs, activeTabId, nextTabNumber) {
        var tabsMap = {};
        for (var i = 0; i < tabs.length; i++) {
            var tab = tabs[i];
            tabsMap[tab.id] = tab;
        }

        State.set('session.tabs', tabsMap);
        State.set('session.nextTabNumber', nextTabNumber);

        // Determine active tab
        var finalActiveTabId = activeTabId;
        if (!finalActiveTabId || !tabsMap[finalActiveTabId]) {
            var tabIds = Object.keys(tabsMap);
            finalActiveTabId = tabIds.length > 0 ? tabIds[0] : null;
        }

        if (finalActiveTabId) {
            State.set('session.activeTabId', finalActiveTabId);
            var activeTab = tabsMap[finalActiveTabId];

            // Render UI
            renderAllTabs();
            Messages.rebuildFromMessages(activeTab.messages || []);

            if (activeTab.isStreaming) {
                Messages.recoverStreamingState(activeTab);
            }

            if (activeTab.scrollPosition) {
                Messages.scrollTo(activeTab.scrollPosition);
            }
        } else {
            createTab(true);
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
            messages: [],
            isStreaming: false,
            currentStreamMessage: '',
            streamImages: [],
            sessionId: null,
            status: 'ready',
            scrollPosition: 0
        };

        // Update state
        var tabs = State.get('session.tabs', {});
        tabs[tabId] = tab;
        State.set('session.tabs', tabs);
        State.set('session.nextTabNumber', nextNum + 1);
        State.set('session.activeTabId', tabId);

        // Clear messages and show welcome
        Messages.clear();
        Messages.showWelcome();

        // Render tabs
        renderAllTabs();

        // Notify MATLAB
        if (!isInitial) {
            Bridge.send('createSession', { tabId: tabId, label: tab.label });
        }

        saveState();

        return tabId;
    }

    /**
     * Close a tab
     * @param {string} tabId - Tab ID to close
     */
    function closeTab(tabId) {
        var tabs = State.get('session.tabs', {});
        var tabIds = Object.keys(tabs);

        // Don't close the last tab
        if (tabIds.length <= 1) {
            return;
        }

        var activeTabId = State.get('session.activeTabId');
        var wasActive = tabId === activeTabId;

        // Remove tab
        delete tabs[tabId];
        State.set('session.tabs', tabs);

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

        saveState();
    }

    /**
     * Switch to a tab
     * @param {string} tabId - Tab ID to switch to
     */
    function switchTab(tabId) {
        var tabs = State.get('session.tabs', {});
        var tab = tabs[tabId];
        if (!tab) return;

        var currentTabId = State.get('session.activeTabId');
        if (currentTabId === tabId) return;

        // Save current tab state
        if (currentTabId && tabs[currentTabId]) {
            saveCurrentTabState();
        }

        // Switch to new tab
        State.set('session.activeTabId', tabId);

        // Restore tab content
        Messages.clear();
        Messages.rebuildFromMessages(tab.messages || []);

        if (tab.isStreaming) {
            Messages.recoverStreamingState(tab);
        }

        if (tab.scrollPosition) {
            requestAnimationFrame(function() {
                Messages.scrollTo(tab.scrollPosition);
            });
        } else if (tab.messages.length === 0) {
            Messages.showWelcome();
        }

        // Clear unread
        tab.unreadCount = 0;
        tabs[tabId] = tab;
        State.set('session.tabs', tabs);

        // Update UI
        renderAllTabs();

        // Notify MATLAB
        Bridge.send('switchSession', { tabId: tabId });

        saveState();
    }

    /**
     * Save current tab state
     */
    function saveCurrentTabState() {
        var tabId = State.get('session.activeTabId');
        if (!tabId) return;

        var tabs = State.get('session.tabs', {});
        var tab = tabs[tabId];
        if (!tab) return;

        // Save scroll position
        tab.scrollPosition = Messages.getScrollPosition();

        // Save streaming state
        if (State.get('chat.isStreaming')) {
            tab.isStreaming = true;
            tab.currentStreamMessage = State.get('chat.streamContent', '');
            tab.streamImages = State.get('chat.streamImages', []);
        }

        tabs[tabId] = tab;
        State.set('session.tabs', tabs);
    }

    /**
     * Track a pending message
     * @param {string} tabId - Tab ID
     * @param {string} messageId - Message ID
     */
    function trackMessage(tabId, messageId) {
        pendingMessages.push({ tabId: tabId, messageId: messageId });
    }

    /**
     * Get the initiating tab for current request
     * @returns {string|null} Tab ID
     */
    function getInitiatingTab() {
        if (pendingMessages.length > 0) {
            return pendingMessages[0].tabId;
        }
        return State.get('session.activeTabId');
    }

    /**
     * Complete a pending message
     * @param {string} messageId - Message ID
     */
    function completeMessage(messageId) {
        pendingMessages = pendingMessages.filter(function(m) {
            return m.messageId !== messageId;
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
        var tabs = State.get('session.tabs', {});
        var tab = tabs[tabId];
        if (!tab) return;

        tab.status = status;
        tabs[tabId] = tab;
        State.set('session.tabs', tabs);

        Tabs.updateTabStatus(tabId, status);
    }

    /**
     * Update tab label
     * @param {string} tabId - Tab ID
     * @param {string} label - New label
     */
    function updateTabLabel(tabId, label) {
        var tabs = State.get('session.tabs', {});
        var tab = tabs[tabId];
        if (!tab) return;

        tab.label = label;
        tabs[tabId] = tab;
        State.set('session.tabs', tabs);

        Tabs.updateTabLabel(tabId, label);
        saveState();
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
        var tabs = State.get('session.tabs', {});
        return tabs[tabId] || null;
    }

    /**
     * Render all tabs
     */
    function renderAllTabs() {
        EventBus.emit('session:tabs:changed', {
            tabs: State.get('session.tabs', {}),
            activeTabId: State.get('session.activeTabId')
        });
    }

    /**
     * Save state to localStorage
     */
    function saveState() {
        var tabs = State.get('session.tabs', {});
        var activeTabId = State.get('session.activeTabId');
        var nextTabNumber = State.get('session.nextTabNumber', 1);

        Storage.saveTabState(tabs, activeTabId, nextTabNumber);
    }

    /**
     * Add message to active tab state
     * @param {Object} message - Message object
     */
    function addMessageToActiveTab(message) {
        var tabId = State.get('session.activeTabId');
        if (!tabId) return;

        var tabs = State.get('session.tabs', {});
        var tab = tabs[tabId];
        if (!tab) return;

        // Deduplicate
        var messages = Storage.deduplicateMessages(tab.messages || []);
        messages.push(message);
        tab.messages = messages;
        tabs[tabId] = tab;
        State.set('session.tabs', tabs);

        saveState();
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
        trackMessage: trackMessage,
        getInitiatingTab: getInitiatingTab,
        completeMessage: completeMessage,
        saveCurrentTabState: saveCurrentTabState,
        addMessageToActiveTab: addMessageToActiveTab,
        saveState: saveState
    };
})();

// Export for testing environments
if (typeof module !== 'undefined' && module.exports) {
    module.exports = SessionManager;
}

/**
 * Tabs - Session tab UI component
 *
 * Handles tab rendering and user interactions.
 * Works with SessionManager for state management.
 */
var Tabs = (function() {
    'use strict';

    // DOM element cache
    var containerEl = null;
    var newTabBtn = null;

    /**
     * Initialize the tabs component
     */
    function init() {
        containerEl = document.getElementById('tab-container');
        newTabBtn = document.getElementById('new-tab-btn');

        if (newTabBtn) {
            newTabBtn.addEventListener('click', function() {
                EventBus.emit('tab:create', {});
            });
        }

        // Subscribe to state changes
        EventBus.on('session:tabs:changed', renderTabs);
        EventBus.on('session:active:changed', updateActiveTab);

        console.log('Tabs: Initialized');
    }

    /**
     * Render all tabs
     * @param {Object} data - { tabs: Map, activeTabId: string }
     */
    function renderTabs(data) {
        if (!containerEl) return;

        containerEl.innerHTML = '';

        var tabs = data.tabs || {};
        var activeTabId = data.activeTabId;

        for (var tabId in tabs) {
            if (tabs.hasOwnProperty(tabId)) {
                var tab = tabs[tabId];
                renderTab(tab, tabId === activeTabId);
            }
        }
    }

    /**
     * Render a single tab
     * @param {Object} tab - Tab state
     * @param {boolean} isActive - Whether tab is active
     */
    function renderTab(tab, isActive) {
        var tabEl = document.createElement('div');
        tabEl.className = 'session-tab' + (isActive ? ' active' : '');
        tabEl.dataset.tabId = tab.id;

        // Status icon
        var iconClass = getStatusIconClass(tab.status);
        var iconEl = document.createElement('span');
        iconEl.className = 'tab-icon ' + iconClass;
        tabEl.appendChild(iconEl);

        // Label
        var labelEl = document.createElement('span');
        labelEl.className = 'tab-label';
        labelEl.textContent = tab.label || 'Chat';
        tabEl.appendChild(labelEl);

        // Close button
        var closeBtn = document.createElement('button');
        closeBtn.className = 'tab-close';
        closeBtn.textContent = '\u00D7';
        closeBtn.title = 'Close tab';
        closeBtn.addEventListener('click', function(e) {
            e.stopPropagation();
            EventBus.emit('tab:close', { tabId: tab.id });
        });
        tabEl.appendChild(closeBtn);

        // Unread badge
        if (tab.unreadCount && tab.unreadCount > 0 && !isActive) {
            var badge = document.createElement('span');
            badge.className = 'tab-badge';
            badge.textContent = tab.unreadCount > 9 ? '9+' : String(tab.unreadCount);
            tabEl.appendChild(badge);
        }

        // Click handler
        tabEl.addEventListener('click', function() {
            EventBus.emit('tab:switch', { tabId: tab.id });
        });

        containerEl.appendChild(tabEl);
    }

    /**
     * Get status icon CSS class
     * @param {string} status - Tab status
     * @returns {string} CSS class
     */
    function getStatusIconClass(status) {
        switch (status) {
            case 'working':
                return 'tab-icon-working';
            case 'attention':
                return 'tab-icon-attention';
            case 'unread':
                return 'tab-icon-unread';
            default:
                return 'tab-icon-ready';
        }
    }

    /**
     * Update active tab indicator
     * @param {Object} data - { tabId: string }
     */
    function updateActiveTab(data) {
        if (!containerEl) return;

        var tabs = containerEl.querySelectorAll('.session-tab');
        for (var i = 0; i < tabs.length; i++) {
            var tab = tabs[i];
            if (tab.dataset.tabId === data.tabId) {
                tab.classList.add('active');
            } else {
                tab.classList.remove('active');
            }
        }
    }

    /**
     * Update a specific tab's status
     * @param {string} tabId - Tab ID
     * @param {string} status - New status
     */
    function updateTabStatus(tabId, status) {
        var tabEl = containerEl.querySelector('[data-tab-id="' + tabId + '"]');
        if (!tabEl) return;

        var iconEl = tabEl.querySelector('.tab-icon');
        if (iconEl) {
            iconEl.className = 'tab-icon ' + getStatusIconClass(status);
        }
    }

    /**
     * Update tab label
     * @param {string} tabId - Tab ID
     * @param {string} label - New label
     */
    function updateTabLabel(tabId, label) {
        var tabEl = containerEl.querySelector('[data-tab-id="' + tabId + '"]');
        if (!tabEl) return;

        var labelEl = tabEl.querySelector('.tab-label');
        if (labelEl) {
            labelEl.textContent = label;
        }
    }

    /**
     * Scroll tabs to show a specific tab
     * @param {string} tabId - Tab ID to show
     */
    function scrollToTab(tabId) {
        if (!containerEl) return;

        var tabEl = containerEl.querySelector('[data-tab-id="' + tabId + '"]');
        if (tabEl) {
            tabEl.scrollIntoView({ behavior: 'smooth', block: 'nearest', inline: 'nearest' });
        }
    }

    // Public API
    return {
        init: init,
        renderTabs: renderTabs,
        updateActiveTab: updateActiveTab,
        updateTabStatus: updateTabStatus,
        updateTabLabel: updateTabLabel,
        scrollToTab: scrollToTab
    };
})();

// Export for testing environments
if (typeof module !== 'undefined' && module.exports) {
    module.exports = Tabs;
}

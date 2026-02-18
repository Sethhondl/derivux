/**
 * App - Application orchestration
 *
 * Initializes all components and managers in the correct order.
 * This is the central wiring layer that connects all modules.
 */
var App = (function() {
    'use strict';

    // Initialization state
    var initialized = false;

    /**
     * Initialize the application
     * @param {Object} htmlComponent - MATLAB uihtml component (optional)
     */
    function init(htmlComponent) {
        if (initialized) {
            console.warn('App: Already initialized');
            return;
        }

        try {
            console.log('App: Starting initialization...');

            // 1. Initialize Bridge (MATLAB communication)
            if (htmlComponent) {
                Bridge.init(htmlComponent);
            }

            // 2. Initialize UI components (order matters for DOM dependencies)
            Messages.init();
            CodeBlocks.init();
            Tabs.init();
            Input.init();
            Status.init();
            Settings.init();
            Auth.init();
            Options.init();

            // 3. Initialize managers (after components they depend on)
            SessionManager.init();
            AgentManager.init();
            InterruptManager.init();

            // 4. Set up global error handling
            setupErrorHandling();

            // 5. Wire up cross-component coordination
            setupCoordination();

            // 6. Notify MATLAB that UI is ready
            if (htmlComponent) {
                Bridge.ready();
            }

            initialized = true;
            console.log('App: Initialization complete');

            // Log app initialization complete
            if (typeof Logger !== 'undefined') {
                Logger.info('App', 'app_init_complete', {
                    version: getVersion()
                });
            }

        } catch (err) {
            console.error('App: Initialization error:', err);
            if (typeof Logger !== 'undefined') {
                Logger.error('App', 'app_init_error', {
                    error: err.message
                });
            }
            throw err;
        }
    }

    /**
     * Set up global error handling
     */
    function setupErrorHandling() {
        window.onerror = function(message, source, lineno, colno, error) {
            console.error('App: Global error:', message, 'at', source, lineno);
            // Don't show user-facing errors for minor issues
            return false;
        };

        window.onunhandledrejection = function(event) {
            console.error('App: Unhandled promise rejection:', event.reason);
        };
    }

    /**
     * Set up cross-component coordination
     */
    function setupCoordination() {
        // When a message is sent, track it
        EventBus.on('message:sent', function(data) {
            SessionManager.trackMessage(data.tabId, data.content);
        });

        // When a message is added to state, save to tab
        EventBus.on('message:added', function(message) {
            SessionManager.addMessageToActiveTab(message);
        });

        // When settings are loaded, also load auth settings
        EventBus.on('settings:load', function(settings) {
            Auth.loadAuthSettings(settings);
            AgentManager.loadState(settings);
        });

        // When theme changes, apply it
        EventBus.on('theme:set', function(data) {
            if (data && data.theme) {
                Settings.setTheme(data.theme);
            }
        });

        // Coordinate streaming with tab state
        EventBus.on('stream:start', function() {
            var tabId = SessionManager.getInitiatingTab();
            SessionManager.updateTabStatus(tabId, 'working');
        });

        EventBus.on('stream:end', function() {
            var tabId = SessionManager.getInitiatingTab();
            SessionManager.updateTabStatus(tabId, 'ready');
            SessionManager.saveState();
        });

        // Clear code block tracking when chat is cleared
        EventBus.on('chat:cleared', function() {
            CodeBlocks.clearExecutedBlocks();
            CodeBlocks.clearResults();
        });

        // Handle status updates
        EventBus.on('state:status.state', function(data) {
            Status.setStatus(data.value, State.get('status.text'));
        });

        EventBus.on('state:status.text', function(data) {
            Status.setStatus(State.get('status.state'), data.value);
        });

        // Export functionality
        var exportBtn = document.getElementById('export-btn');
        if (exportBtn) {
            exportBtn.addEventListener('click', function() {
                var tabId = SessionManager.getActiveTabId();
                if (tabId) {
                    Status.setStatus('working', 'Exporting...');
                    Bridge.send('exportSession', { tabId: tabId });
                }
            });
        }

        // Handle export response
        EventBus.on('export:response', function(data) {
            if (data.success) {
                Status.setStatus('ready', 'Exported to ' + data.folderPath);
                // Show success message in status area for 5 seconds
                setTimeout(function() {
                    Status.setStatus('ready', 'Ready');
                }, 5000);
            } else {
                Status.setStatus('ready', 'Export failed: ' + (data.error || 'Unknown error'));
                setTimeout(function() {
                    Status.setStatus('ready', 'Ready');
                }, 5000);
            }
        });
    }

    /**
     * Check if app is initialized
     * @returns {boolean}
     */
    function isInitialized() {
        return initialized;
    }

    /**
     * Get application version
     * @returns {string}
     */
    function getVersion() {
        return '2.0.0';
    }

    // Public API
    return {
        init: init,
        isInitialized: isInitialized,
        getVersion: getVersion
    };
})();

// Export for testing environments
if (typeof module !== 'undefined' && module.exports) {
    module.exports = App;
}

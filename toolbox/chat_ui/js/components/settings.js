/**
 * Settings - Settings modal component
 *
 * Manages the settings modal UI and communicates changes to MATLAB.
 */
var Settings = (function() {
    'use strict';

    // DOM element cache
    var modalEl = null;
    var isOpen = false;

    /**
     * Initialize the settings component
     */
    function init() {
        modalEl = document.getElementById('settings-modal');
        if (!modalEl) {
            console.error('Settings: Modal element not found');
            return;
        }

        // Settings button
        var settingsBtn = document.getElementById('settings-btn');
        if (settingsBtn) {
            settingsBtn.addEventListener('click', open);
        }

        // Close button
        var closeBtn = document.getElementById('modal-close-btn');
        if (closeBtn) {
            closeBtn.addEventListener('click', close);
        }

        // Overlay click
        modalEl.addEventListener('click', function(e) {
            if (e.target === modalEl) {
                close();
            }
        });

        // ESC key (handled by InterruptManager when not in settings)
        document.addEventListener('keydown', function(e) {
            if (e.key === 'Escape' && isOpen) {
                close();
                e.stopPropagation();
            }
        });

        // Bind setting change handlers
        bindChangeHandlers();

        // Subscribe to events
        EventBus.on('settings:load', loadSettings);

        console.log('Settings: Initialized');
    }

    /**
     * Bind change handlers for all settings inputs
     */
    function bindChangeHandlers() {
        // Model select
        bindChange('model-select');
        bindChange('theme-select');
        bindChange('headless-mode-checkbox');
        bindChange('logging-enabled-checkbox');
        bindChange('log-level-select');
        bindChange('log-sensitive-checkbox');

        // Auto-execute (special handler)
        var autoExecEl = document.getElementById('auto-execute-checkbox');
        if (autoExecEl) {
            autoExecEl.addEventListener('change', function() {
                var enabled = autoExecEl.checked;
                State.set('agent.autoExecute', enabled);
                Bridge.send('setAutoExecute', { enabled: enabled });
                applySettings();
            });
        }

        // Bypass mode (special handler with confirmation)
        var bypassEl = document.getElementById('bypass-mode-checkbox');
        if (bypassEl) {
            bypassEl.addEventListener('change', function() {
                if (bypassEl.checked) {
                    var confirmed = confirm(
                        '\u26A0\uFE0F WARNING: Enable Bypass Mode\n\n' +
                        'Bypass mode removes ALL safety restrictions:\n' +
                        '\u2022 Blocked functions (eval, delete, system) are ALLOWED\n' +
                        '\u2022 Destructive operations are permitted\n\n' +
                        'This is DANGEROUS and should only be used when you\n' +
                        'fully trust all code being executed.\n\n' +
                        'Are you sure you want to enable bypass mode?'
                    );
                    if (!confirmed) {
                        bypassEl.checked = false;
                        return;
                    }
                }

                State.set('agent.bypass', bypassEl.checked);
                updateBypassBanner();
                Bridge.send('setBypassMode', { enabled: bypassEl.checked });
                applySettings();
            });
        }
    }

    /**
     * Bind change handler for an element
     * @param {string} elementId - Element ID
     */
    function bindChange(elementId) {
        var el = document.getElementById(elementId);
        if (el) {
            el.addEventListener('change', applySettings);
        }
    }

    /**
     * Open the settings modal
     */
    function open() {
        if (isOpen || !modalEl) return;

        modalEl.style.display = 'flex';
        isOpen = true;
        State.set('ui.settingsOpen', true);

        // Request current settings
        Bridge.send('requestSettings', {});
    }

    /**
     * Close the settings modal
     */
    function close() {
        if (!modalEl) return;

        modalEl.style.display = 'none';
        isOpen = false;
        State.set('ui.settingsOpen', false);
    }

    /**
     * Check if settings modal is open
     * @returns {boolean}
     */
    function getIsOpen() {
        return isOpen;
    }

    /**
     * Load settings into form
     * @param {Object} settings - Settings object
     */
    function loadSettings(settings) {
        if (!settings) return;

        // Model
        var modelEl = document.getElementById('model-select');
        if (modelEl && settings.model) {
            modelEl.value = settings.model;
        }

        // Theme
        var themeEl = document.getElementById('theme-select');
        if (themeEl && settings.theme) {
            themeEl.value = settings.theme;
        }

        // Headless mode
        var headlessEl = document.getElementById('headless-mode-checkbox');
        if (headlessEl) {
            headlessEl.checked = settings.headlessMode !== false;
        }

        // Logging
        var loggingEl = document.getElementById('logging-enabled-checkbox');
        if (loggingEl) {
            loggingEl.checked = settings.loggingEnabled !== false;
        }

        var logLevelEl = document.getElementById('log-level-select');
        if (logLevelEl && settings.logLevel) {
            logLevelEl.value = settings.logLevel;
        }

        var logSensitiveEl = document.getElementById('log-sensitive-checkbox');
        if (logSensitiveEl) {
            logSensitiveEl.checked = settings.logSensitiveData !== false;
        }

        // Configure JavaScript logger (unified logging)
        if (typeof Logger !== 'undefined') {
            Logger.configure({
                enabled: settings.loggingEnabled !== false,
                level: settings.logLevel || 'INFO',
                logSensitiveData: settings.logSensitiveData !== false,
                sessionId: settings.sessionId || ''
            });
        }

        // Auto-execute
        var autoExecEl = document.getElementById('auto-execute-checkbox');
        if (autoExecEl) {
            autoExecEl.checked = settings.autoExecute === true;
        }

        // Bypass mode
        var bypassEl = document.getElementById('bypass-mode-checkbox');
        if (bypassEl) {
            bypassEl.checked = settings.bypassMode === true;
        }

        // Update state
        State.batchSet('agent', {
            current: settings.agent || 'build',
            autoExecute: settings.autoExecute === true,
            bypass: settings.bypassMode === true
        });

        // Update bypass banner
        updateBypassBanner();
    }

    /**
     * Apply settings immediately
     */
    function applySettings() {
        var modelEl = document.getElementById('model-select');
        var themeEl = document.getElementById('theme-select');
        var headlessEl = document.getElementById('headless-mode-checkbox');
        var loggingEl = document.getElementById('logging-enabled-checkbox');
        var logLevelEl = document.getElementById('log-level-select');
        var logSensitiveEl = document.getElementById('log-sensitive-checkbox');
        var autoExecEl = document.getElementById('auto-execute-checkbox');
        var bypassEl = document.getElementById('bypass-mode-checkbox');

        var settings = {
            model: modelEl ? modelEl.value : 'claude-sonnet-4-5-20250514',
            theme: themeEl ? themeEl.value : 'dark',
            headlessMode: headlessEl ? headlessEl.checked : true,
            loggingEnabled: loggingEl ? loggingEl.checked : true,
            logLevel: logLevelEl ? logLevelEl.value : 'INFO',
            logSensitiveData: logSensitiveEl ? logSensitiveEl.checked : true,
            agent: State.get('agent.current', 'build'),
            autoExecute: autoExecEl ? autoExecEl.checked : false,
            bypassMode: bypassEl ? bypassEl.checked : false
        };

        // Apply theme immediately
        setTheme(settings.theme);

        // Send to MATLAB
        Bridge.saveSettings(settings);
    }

    /**
     * Set the UI theme
     * @param {string} theme - 'light' or 'dark'
     */
    function setTheme(theme) {
        if (theme === 'dark') {
            document.documentElement.setAttribute('data-theme', 'dark');
        } else {
            document.documentElement.removeAttribute('data-theme');
        }
        State.set('ui.theme', theme);
    }

    /**
     * Update bypass warning banner
     */
    function updateBypassBanner() {
        var banner = document.getElementById('bypass-warning');
        if (banner) {
            banner.style.display = State.get('agent.bypass') ? 'block' : 'none';
        }
    }

    // Public API
    return {
        init: init,
        open: open,
        close: close,
        isOpen: getIsOpen,
        loadSettings: loadSettings,
        applySettings: applySettings,
        setTheme: setTheme
    };
})();

// Export for testing environments
if (typeof module !== 'undefined' && module.exports) {
    module.exports = Settings;
}

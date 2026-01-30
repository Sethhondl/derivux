/**
 * Auth - Authentication tab component
 *
 * Handles authentication method selection, API key management,
 * and Claude CLI subscription login.
 */
var Auth = (function() {
    'use strict';

    // Current auth method
    var currentMethod = 'api_key';

    /**
     * Initialize the auth component
     */
    function init() {
        // Tab switching
        initTabs();

        // Auth method selection
        initAuthMethodSelection();

        // API key controls
        initApiKeyControls();

        // Subscription controls
        initSubscriptionControls();

        // Subscribe to events
        EventBus.on('auth:status', handleAuthStatusUpdate);
        EventBus.on('auth:apikey:result', handleApiKeyValidationResult);
        EventBus.on('auth:cli:result', handleCliLoginResult);

        console.log('Auth: Initialized');
    }

    /**
     * Initialize settings tab switching
     */
    function initTabs() {
        var tabs = document.querySelectorAll('.settings-tab');
        for (var i = 0; i < tabs.length; i++) {
            tabs[i].addEventListener('click', function(e) {
                var tabName = e.target.getAttribute('data-tab');
                switchTab(tabName);
            });
        }
    }

    /**
     * Switch to a specific settings tab
     * @param {string} tabName - Tab name
     */
    function switchTab(tabName) {
        // Update tab buttons
        var tabs = document.querySelectorAll('.settings-tab');
        for (var i = 0; i < tabs.length; i++) {
            if (tabs[i].getAttribute('data-tab') === tabName) {
                tabs[i].classList.add('active');
            } else {
                tabs[i].classList.remove('active');
            }
        }

        // Update tab content
        var contents = document.querySelectorAll('.settings-tab-content');
        for (var j = 0; j < contents.length; j++) {
            if (contents[j].id === 'tab-' + tabName) {
                contents[j].classList.add('active');
            } else {
                contents[j].classList.remove('active');
            }
        }

        // Refresh auth status when switching to auth tab
        if (tabName === 'authentication') {
            refreshAuthStatus();
        }

        State.set('ui.settingsTab', tabName);
    }

    /**
     * Initialize auth method radio buttons
     */
    function initAuthMethodSelection() {
        var radios = document.querySelectorAll('input[name="auth-method"]');
        for (var i = 0; i < radios.length; i++) {
            radios[i].addEventListener('change', function(e) {
                onAuthMethodChange(e.target.value);
            });
        }
    }

    /**
     * Handle auth method change
     * @param {string} method - 'api_key' or 'subscription'
     */
    function onAuthMethodChange(method) {
        currentMethod = method;

        var subSection = document.getElementById('auth-subscription-section');
        var apiSection = document.getElementById('auth-apikey-section');

        if (method === 'subscription') {
            if (subSection) subSection.style.display = 'block';
            if (apiSection) apiSection.style.display = 'none';
        } else {
            if (subSection) subSection.style.display = 'none';
            if (apiSection) apiSection.style.display = 'block';
        }

        // Save to MATLAB
        Bridge.send('setAuthMethod', { method: method });
        State.set('auth.method', method);
    }

    /**
     * Initialize API key controls
     */
    function initApiKeyControls() {
        // Toggle visibility
        var toggleBtn = document.getElementById('toggle-key-visibility');
        if (toggleBtn) {
            toggleBtn.addEventListener('click', function() {
                var input = document.getElementById('api-key-input');
                if (input) {
                    input.type = input.type === 'password' ? 'text' : 'password';
                }
            });
        }

        // Validate button
        var validateBtn = document.getElementById('validate-key-btn');
        if (validateBtn) {
            validateBtn.addEventListener('click', validateApiKey);
        }

        // Clear button
        var clearBtn = document.getElementById('clear-key-btn');
        if (clearBtn) {
            clearBtn.addEventListener('click', clearApiKey);
        }
    }

    /**
     * Initialize subscription controls
     */
    function initSubscriptionControls() {
        var loginBtn = document.getElementById('cli-login-btn');
        if (loginBtn) {
            loginBtn.addEventListener('click', startCliLogin);
        }

        var checkBtn = document.getElementById('check-status-btn');
        if (checkBtn) {
            checkBtn.addEventListener('click', refreshAuthStatus);
        }
    }

    /**
     * Validate API key
     */
    function validateApiKey() {
        var input = document.getElementById('api-key-input');
        if (!input || !input.value.trim()) {
            updateApiKeyStatus('error', 'Please enter an API key');
            return;
        }

        updateApiKeyStatus('loading', 'Validating...');

        Bridge.send('validateApiKey', {
            apiKey: input.value.trim()
        });
    }

    /**
     * Clear API key
     */
    function clearApiKey() {
        var input = document.getElementById('api-key-input');
        if (input) {
            input.value = '';
        }

        Bridge.send('clearApiKey', {});
        updateApiKeyStatus('none', 'No API key configured');
        State.set('auth.hasApiKey', false);
    }

    /**
     * Start CLI login process
     */
    function startCliLogin() {
        updateSubscriptionStatus('loading', 'Checking Claude CLI...');
        Bridge.send('cliLogin', {});
    }

    /**
     * Refresh auth status
     */
    function refreshAuthStatus() {
        Bridge.send('requestAuthStatus', {});
    }

    /**
     * Handle auth status update
     * @param {Object} data - Status data
     */
    function handleAuthStatusUpdate(data) {
        if (!data) return;

        // Update subscription status
        if (data.cliAuthenticated !== undefined) {
            if (data.cliAuthenticated) {
                var email = data.cliEmail || '';
                var statusText = email ? 'Authenticated as ' + email : 'Authenticated via Claude CLI';
                updateSubscriptionStatus('success', statusText);
            } else {
                var message = data.cliMessage || 'Not logged in';
                updateSubscriptionStatus('none', message);
            }
            State.set('auth.cliAuthenticated', data.cliAuthenticated);
        }

        // Update API key status
        if (data.hasApiKey !== undefined) {
            if (data.hasApiKey) {
                var masked = data.apiKeyMasked || '****';
                updateApiKeyStatus('success', 'API key configured: ' + masked);
            } else {
                updateApiKeyStatus('none', 'No API key configured');
            }
            State.set('auth.hasApiKey', data.hasApiKey);
        }

        // Update status bar
        if (data.authMethod) {
            Status.updateAuthMethod(data.authMethod);
            State.set('auth.method', data.authMethod);
        }
    }

    /**
     * Handle API key validation result
     * @param {Object} data - Validation result
     */
    function handleApiKeyValidationResult(data) {
        if (!data) return;

        if (data.valid) {
            updateApiKeyStatus('success', data.message || 'API key validated');
            State.set('auth.hasApiKey', true);
        } else {
            updateApiKeyStatus('error', data.message || 'Invalid API key');
        }
    }

    /**
     * Handle CLI login result
     * @param {Object} data - Login result
     */
    function handleCliLoginResult(data) {
        if (!data) return;

        if (data.started) {
            if (data.installing) {
                updateSubscriptionStatus('success', data.message || 'Claude CLI installed!');
            } else {
                updateSubscriptionStatus('loading', data.message || 'Complete authentication in browser...');
            }
        } else if (data.installing && !data.started) {
            updateSubscriptionStatus('loading', data.message || 'Installing Claude CLI...');
        } else {
            updateSubscriptionStatus('error', data.message || 'Login failed');
        }
    }

    /**
     * Update subscription status display
     * @param {string} status - 'success', 'error', 'loading', 'none'
     * @param {string} message - Status message
     */
    function updateSubscriptionStatus(status, message) {
        var icon = document.getElementById('subscription-status-icon');
        var text = document.getElementById('subscription-status-text');

        if (icon) {
            icon.className = 'auth-status-icon';
            switch (status) {
                case 'success':
                    icon.textContent = '\u2713';
                    icon.classList.add('auth-status-success');
                    break;
                case 'error':
                    icon.textContent = '\u2717';
                    icon.classList.add('auth-status-error');
                    break;
                case 'loading':
                    icon.textContent = '\u21BB';
                    icon.classList.add('auth-status-loading');
                    break;
                default:
                    icon.textContent = '-';
                    icon.classList.add('auth-status-none');
            }
        }

        if (text) {
            text.textContent = message;
        }
    }

    /**
     * Update API key status display
     * @param {string} status - 'success', 'error', 'loading', 'none'
     * @param {string} message - Status message
     */
    function updateApiKeyStatus(status, message) {
        var icon = document.getElementById('apikey-status-icon');
        var text = document.getElementById('apikey-status-text');

        if (icon) {
            icon.className = 'auth-status-icon';
            switch (status) {
                case 'success':
                    icon.textContent = '\u2713';
                    icon.classList.add('auth-status-success');
                    break;
                case 'error':
                    icon.textContent = '\u2717';
                    icon.classList.add('auth-status-error');
                    break;
                case 'loading':
                    icon.textContent = '\u21BB';
                    icon.classList.add('auth-status-loading');
                    break;
                default:
                    icon.textContent = '-';
                    icon.classList.add('auth-status-none');
            }
        }

        if (text) {
            text.textContent = message;
        }
    }

    /**
     * Load auth settings from settings object
     * @param {Object} settings - Settings object
     */
    function loadAuthSettings(settings) {
        if (!settings) return;

        if (settings.authMethod) {
            currentMethod = settings.authMethod;

            var radios = document.querySelectorAll('input[name="auth-method"]');
            for (var i = 0; i < radios.length; i++) {
                radios[i].checked = radios[i].value === settings.authMethod;
            }

            onAuthMethodChange(settings.authMethod);
        }

        if (settings.hasApiKey !== undefined) {
            if (settings.hasApiKey) {
                var maskedKey = settings.apiKeyMasked || '****';
                updateApiKeyStatus('success', 'API key configured: ' + maskedKey);

                var input = document.getElementById('api-key-input');
                if (input && settings.apiKeyMasked) {
                    input.value = settings.apiKeyMasked;
                }
            } else {
                updateApiKeyStatus('none', 'No API key configured');
            }
        }

        if (settings.cliAuthenticated !== undefined) {
            if (settings.cliAuthenticated) {
                var email = settings.cliEmail || '';
                var statusText = email ? 'Authenticated as ' + email : 'Authenticated via Claude CLI';
                updateSubscriptionStatus('success', statusText);
            } else {
                updateSubscriptionStatus('none', 'Not logged in. Click "Login with Claude" to authenticate.');
            }
        }
    }

    // Public API
    return {
        init: init,
        switchTab: switchTab,
        loadAuthSettings: loadAuthSettings,
        refreshAuthStatus: refreshAuthStatus
    };
})();

// Export for testing environments
if (typeof module !== 'undefined' && module.exports) {
    module.exports = Auth;
}

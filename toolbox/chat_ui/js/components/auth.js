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
        EventBus.on('auth:switch:result', handleAuthSwitchResult);
        EventBus.on('auth:test:result', handleAuthTestResult);

        // Test connection button
        initTestConnectionButton();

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
     * Handle auth method change - triggers hot-switch
     * @param {string} method - 'api_key' or 'subscription'
     */
    function onAuthMethodChange(method) {
        var previousMethod = currentMethod;
        currentMethod = method;

        // Log auth switch initiation
        if (typeof Logger !== 'undefined') {
            Logger.info('Auth', 'auth_switch_initiated', {
                targetMethod: method,
                previousMethod: previousMethod
            });
        }

        var subSection = document.getElementById('auth-subscription-section');
        var apiSection = document.getElementById('auth-apikey-section');

        if (method === 'subscription') {
            if (subSection) subSection.style.display = 'block';
            if (apiSection) apiSection.style.display = 'none';
        } else {
            if (subSection) subSection.style.display = 'none';
            if (apiSection) apiSection.style.display = 'block';
        }

        // Show loading state while switching
        updateAuthSwitchStatus('loading', 'Switching authentication method...');

        // Build request with credentials
        var switchData = { method: method };

        // For API key mode, include the API key from the input
        if (method === 'api_key') {
            var input = document.getElementById('api-key-input');
            if (input && input.value.trim()) {
                switchData.apiKey = input.value.trim();
                if (typeof Logger !== 'undefined') {
                    Logger.debug('Auth', 'auth_switch_with_api_key', {
                        method: method,
                        keyLength: input.value.trim().length
                    });
                }
            } else {
                if (typeof Logger !== 'undefined') {
                    Logger.debug('Auth', 'auth_switch_no_api_key_in_request', {
                        method: method,
                        note: 'Will use stored key if available'
                    });
                }
            }
        } else {
            if (typeof Logger !== 'undefined') {
                Logger.debug('Auth', 'auth_switch_subscription_mode', {
                    method: method,
                    note: 'Will use CLI auth or stored OAuth token'
                });
            }
        }

        // Trigger hot-switch (reinitializes Python SessionProcessor)
        Bridge.send('switchAuthMethod', switchData);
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

        // Log the full status update for debugging
        if (typeof Logger !== 'undefined') {
            Logger.info('Auth', 'auth_status_received', {
                authMethod: data.authMethod,
                hasApiKey: data.hasApiKey,
                cliAuthenticated: data.cliAuthenticated,
                cliEmail: data.cliEmail || '',
                hasOAuthToken: data.hasOAuthToken
            });
        }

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
            currentMethod = data.authMethod;  // Keep internal state in sync
        }
    }

    /**
     * Handle API key validation result
     * @param {Object} data - Validation result
     */
    function handleApiKeyValidationResult(data) {
        if (!data) return;

        if (data.valid) {
            if (typeof Logger !== 'undefined') {
                Logger.info('Auth', 'api_key_validation_success', {
                    message: data.message
                });
            }
            updateApiKeyStatus('success', data.message || 'API key validated');
            State.set('auth.hasApiKey', true);
        } else {
            if (typeof Logger !== 'undefined') {
                Logger.warn('Auth', 'api_key_validation_failed', {
                    message: data.message
                });
            }
            updateApiKeyStatus('error', data.message || 'Invalid API key');
        }
    }

    /**
     * Handle CLI login result
     * @param {Object} data - Login result
     */
    function handleCliLoginResult(data) {
        if (!data) return;

        // Log the CLI login result
        if (typeof Logger !== 'undefined') {
            Logger.info('Auth', 'cli_login_result', {
                started: data.started,
                installing: data.installing,
                message: data.message
            });
        }

        if (data.started) {
            if (data.installing) {
                updateSubscriptionStatus('success', data.message || 'Claude CLI installed!');
            } else {
                updateSubscriptionStatus('loading', data.message || 'Complete authentication in browser...');
            }
        } else if (data.installing && !data.started) {
            updateSubscriptionStatus('loading', data.message || 'Installing Claude CLI...');
        } else {
            if (typeof Logger !== 'undefined') {
                Logger.warn('Auth', 'cli_login_failed', {
                    message: data.message
                });
            }
            updateSubscriptionStatus('error', data.message || 'Login failed');
        }
    }

    /**
     * Handle auth method switch result (hot-switch)
     * @param {Object} data - Switch result
     */
    function handleAuthSwitchResult(data) {
        if (!data) {
            if (typeof Logger !== 'undefined') {
                Logger.warn('Auth', 'auth_switch_result_empty', {
                    note: 'Received empty result from auth switch'
                });
            }
            return;
        }

        if (data.success) {
            // Log successful switch with details
            if (typeof Logger !== 'undefined') {
                Logger.info('Auth', 'auth_switch_success', {
                    method: currentMethod,
                    message: data.message,
                    authInfo: data.authInfo ? {
                        hasApiKey: data.authInfo.has_api_key || data.authInfo.hasApiKey,
                        hasOAuthToken: data.authInfo.has_oauth_token || data.authInfo.hasOAuthToken,
                        cliAuthenticated: data.authInfo.cli_authenticated || data.authInfo.cliAuthenticated
                    } : null
                });
            }

            updateAuthSwitchStatus('success', data.message || 'Authentication method switched');
            // Refresh full status to update all displays
            refreshAuthStatus();
            State.set('auth.switched', true);
        } else {
            // Log failed switch with error details
            if (typeof Logger !== 'undefined') {
                Logger.warn('Auth', 'auth_switch_failed', {
                    method: currentMethod,
                    errorMessage: data.message
                });
            }

            updateAuthSwitchStatus('error', data.message || 'Failed to switch authentication');
        }
    }

    /**
     * Update the auth switch status indicator
     * Shows feedback during hot-switch operations
     * @param {string} status - 'success', 'error', 'loading'
     * @param {string} message - Status message
     */
    function updateAuthSwitchStatus(status, message) {
        // Update the appropriate section based on current method
        if (currentMethod === 'subscription') {
            updateSubscriptionStatus(status, message);
        } else {
            updateApiKeyStatus(status, message);
        }

        // Log status update for debugging
        if (typeof Logger !== 'undefined') {
            var logLevel = status === 'error' ? 'warn' : 'debug';
            Logger[logLevel]('Auth', 'auth_switch_status_update', {
                status: status,
                message: message,
                currentMethod: currentMethod
            });
        }
    }

    /**
     * Initialize test connection button
     */
    function initTestConnectionButton() {
        var testBtn = document.getElementById('test-auth-btn');
        if (testBtn) {
            testBtn.addEventListener('click', testAuthConnection);
        }
    }

    /**
     * Test the current authentication connection
     */
    function testAuthConnection() {
        if (typeof Logger !== 'undefined') {
            Logger.info('Auth', 'auth_test_initiated', {
                currentMethod: currentMethod
            });
        }

        // Show loading state
        showTestResult('loading', 'Testing authentication...', []);

        // Request test from backend
        Bridge.send('testAuthConnection', {
            makeApiCall: true
        });
    }

    /**
     * Handle auth test result
     * @param {Object} data - Test result data
     */
    function handleAuthTestResult(data) {
        if (!data) {
            showTestResult('error', 'No test result received', []);
            return;
        }

        if (typeof Logger !== 'undefined') {
            Logger.info('Auth', 'auth_test_result', {
                success: data.success,
                authMethod: data.auth_method || data.authMethod,
                diagnosis: data.diagnosis
            });
        }

        var status = data.success ? 'success' : 'error';
        var message = data.diagnosis || 'Test completed';
        var recommendations = data.recommendations || [];

        // Add API test details if available
        var apiTest = data.api_test || data.apiTest;
        if (apiTest && apiTest.performed) {
            if (apiTest.success) {
                message += '\n✓ API call successful (' + apiTest.response_time_ms + 'ms)';
            } else {
                message += '\n✗ API call failed: ' + (apiTest.error || 'Unknown error');
            }
        }

        showTestResult(status, message, recommendations);
    }

    /**
     * Show test result in UI
     * @param {string} status - 'success', 'error', 'loading'
     * @param {string} message - Result message
     * @param {Array} recommendations - List of recommendations
     */
    function showTestResult(status, message, recommendations) {
        var resultDiv = document.getElementById('auth-test-result');
        if (!resultDiv) {
            // Create result div if it doesn't exist
            var authSection = document.querySelector('.auth-section');
            if (authSection) {
                resultDiv = document.createElement('div');
                resultDiv.id = 'auth-test-result';
                resultDiv.className = 'auth-test-result';
                authSection.appendChild(resultDiv);
            } else {
                console.warn('Auth: Could not find auth section for test results');
                return;
            }
        }

        // Build result HTML
        var html = '<div class="auth-test-status auth-test-' + status + '">';

        // Status icon
        var icon = status === 'success' ? '✓' : (status === 'error' ? '✗' : '⟳');
        html += '<span class="auth-test-icon">' + icon + '</span>';

        // Message (preserve newlines)
        html += '<div class="auth-test-message">' + message.replace(/\n/g, '<br>') + '</div>';

        html += '</div>';

        // Recommendations
        if (recommendations && recommendations.length > 0) {
            html += '<div class="auth-test-recommendations">';
            html += '<strong>Recommendations:</strong><ul>';
            for (var i = 0; i < recommendations.length; i++) {
                html += '<li>' + recommendations[i] + '</li>';
            }
            html += '</ul></div>';
        }

        resultDiv.innerHTML = html;
        resultDiv.style.display = 'block';

        // Auto-hide after 30 seconds for success
        if (status === 'success') {
            setTimeout(function() {
                if (resultDiv) {
                    resultDiv.style.display = 'none';
                }
            }, 30000);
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

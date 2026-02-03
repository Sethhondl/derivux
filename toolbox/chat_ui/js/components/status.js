/**
 * Status - Status bar and status indicator component
 *
 * Manages the status dot, status text, and the rich status bar
 * with model, project, branch, diff, auth, agent, tokens, and time.
 */
var Status = (function() {
    'use strict';

    // DOM element cache
    var statusDot = null;
    var statusText = null;
    var sessionStartTime = null;

    // Status bar elements
    var sbElements = {
        model: null,
        project: null,
        branch: null,
        additions: null,
        deletions: null,
        auth: null,
        agent: null,
        tokens: null,
        time: null
    };

    // Session timer interval
    var timerInterval = null;

    /**
     * Initialize the status component
     */
    function init() {
        // Status indicator
        statusDot = document.getElementById('status-dot');
        statusText = document.getElementById('status-text');

        // Status bar elements
        sbElements.model = document.getElementById('sb-model');
        sbElements.project = document.getElementById('sb-project');
        sbElements.branch = document.getElementById('sb-branch');
        sbElements.additions = document.querySelector('#sb-diff .sb-additions');
        sbElements.deletions = document.querySelector('#sb-diff .sb-deletions');
        sbElements.auth = document.getElementById('sb-auth');
        sbElements.agent = document.getElementById('sb-agent');
        sbElements.tokens = document.getElementById('sb-tokens');
        sbElements.time = document.getElementById('sb-time');

        // Subscribe to events
        EventBus.on('status:update', handleStatusUpdate);
        EventBus.on('statusbar:update', handleStatusBarUpdate);
        EventBus.on('state:status.state', updateStatusIndicator);
        EventBus.on('state:status.text', updateStatusText);

        // Initialize session timer
        initSessionTimer();

        console.log('Status: Initialized');
    }

    /**
     * Initialize the session timer
     */
    function initSessionTimer() {
        sessionStartTime = Date.now();
        updateSessionTime();

        // Update every minute
        timerInterval = setInterval(updateSessionTime, 60000);
    }

    /**
     * Update session time display
     */
    function updateSessionTime() {
        if (!sbElements.time || !sessionStartTime) return;

        var elapsedMs = Date.now() - sessionStartTime;
        var elapsedMinutes = Math.floor(elapsedMs / 60000);

        if (elapsedMinutes < 60) {
            sbElements.time.textContent = elapsedMinutes + 'm';
        } else {
            var hours = Math.floor(elapsedMinutes / 60);
            var mins = elapsedMinutes % 60;
            sbElements.time.textContent = hours + 'h ' + mins + 'm';
        }
    }

    /**
     * Handle status update event
     * @param {Object} data - { status: string, message: string }
     */
    function handleStatusUpdate(data) {
        if (!data) return;
        setStatus(data.status, data.message);
    }

    /**
     * Handle status bar update event
     * @param {Object} data - Status bar data
     */
    function handleStatusBarUpdate(data) {
        if (!data) return;

        // Update model
        if (data.model !== undefined && sbElements.model) {
            sbElements.model.textContent = data.model;
        }

        // Update project
        if (data.project !== undefined && sbElements.project) {
            sbElements.project.textContent = data.project;
        }

        // Update branch
        if (data.branch !== undefined && sbElements.branch) {
            sbElements.branch.textContent = data.branch;
        }

        // Update diff stats
        if (data.additions !== undefined && sbElements.additions) {
            sbElements.additions.textContent = '+' + data.additions;
        }
        if (data.deletions !== undefined && sbElements.deletions) {
            sbElements.deletions.textContent = '-' + data.deletions;
        }

        // Update token count
        if (data.tokens !== undefined && sbElements.tokens) {
            var count = data.tokens;
            if (count >= 1000) {
                sbElements.tokens.textContent = (count / 1000).toFixed(1) + 'k tokens';
            } else {
                sbElements.tokens.textContent = count + ' tokens';
            }
        }

        // Update auth method
        if (data.authMethod !== undefined) {
            updateAuthMethod(data.authMethod);
        }

        // Update agent state (syncs MATLAB Settings to JavaScript)
        // Use AgentManager.loadState for proper state management and localStorage sync
        if (data.agent !== undefined) {
            AgentManager.loadState({
                agent: data.agent,
                autoExecute: data.autoExecute,
                bypassMode: data.bypassMode
            });
        }
    }

    /**
     * Set status indicator state
     * @param {string} status - 'ready', 'loading', 'streaming', 'error'
     * @param {string} message - Status message
     */
    function setStatus(status, message) {
        if (statusDot) {
            statusDot.classList.remove('loading', 'error');

            if (status === 'loading' || status === 'streaming') {
                statusDot.classList.add('loading');
            } else if (status === 'error') {
                statusDot.classList.add('error');
            }
        }

        if (statusText && message) {
            statusText.textContent = message;
        }
    }

    /**
     * Update status indicator from state change
     * @param {Object} data - State change data
     */
    function updateStatusIndicator(data) {
        setStatus(data.value, State.get('status.text', 'Ready'));
    }

    /**
     * Update status text from state change
     * @param {Object} data - State change data
     */
    function updateStatusText(data) {
        if (statusText && data.value) {
            statusText.textContent = data.value;
        }
    }

    /**
     * Update auth method display
     * @param {string} method - 'api_key' or 'subscription'
     */
    function updateAuthMethod(method) {
        if (!sbElements.auth) return;

        sbElements.auth.classList.remove('sb-auth-sub', 'sb-auth-api');

        if (method === 'api_key') {
            sbElements.auth.textContent = 'API';
            sbElements.auth.classList.add('sb-auth-api');
        } else {
            sbElements.auth.textContent = 'Sub';
            sbElements.auth.classList.add('sb-auth-sub');
        }
    }

    /**
     * Update agent display
     * @param {string} agent - 'build' or 'plan'
     * @param {boolean} bypass - Bypass mode active
     * @param {boolean} pending - Pending mode change
     * @param {string} pendingMessage - Pending message
     */
    function updateAgent(agent, bypass, pending, pendingMessage) {
        if (!sbElements.agent) return;

        sbElements.agent.classList.remove('sb-agent-build', 'sb-agent-plan', 'sb-agent-bypass', 'sb-agent-pending');

        var label = agent === 'plan' ? 'Plan' : 'Build';
        sbElements.agent.classList.add(agent === 'plan' ? 'sb-agent-plan' : 'sb-agent-build');

        if (bypass) {
            sbElements.agent.classList.add('sb-agent-bypass');
            sbElements.agent.textContent = label + ' \u26A0';
            sbElements.agent.title = 'BYPASS MODE ACTIVE';
        } else if (pending) {
            sbElements.agent.classList.add('sb-agent-pending');
            sbElements.agent.textContent = label + ' \u23F3';
            sbElements.agent.title = pendingMessage || 'Mode change pending';
        } else {
            sbElements.agent.textContent = label;
            sbElements.agent.title = agent === 'plan' ?
                'Plan agent - read-only mode' :
                'Build agent - full tool access';
        }
    }

    /**
     * Update token count
     * @param {number} count - Token count
     */
    function updateTokens(count) {
        if (!sbElements.tokens) return;

        if (count >= 1000) {
            sbElements.tokens.textContent = (count / 1000).toFixed(1) + 'k tokens';
        } else {
            sbElements.tokens.textContent = count + ' tokens';
        }
    }

    /**
     * Reset session timer
     */
    function resetTimer() {
        sessionStartTime = Date.now();
        updateSessionTime();
    }

    // Public API
    return {
        init: init,
        setStatus: setStatus,
        updateAuthMethod: updateAuthMethod,
        updateAgent: updateAgent,
        updateTokens: updateTokens,
        resetTimer: resetTimer
    };
})();

// Export for testing environments
if (typeof module !== 'undefined' && module.exports) {
    module.exports = Status;
}

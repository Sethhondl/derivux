/**
 * AgentManager - Build/Plan agent toggle management
 *
 * Manages the agent indicator in the status bar and handles
 * agent switching with proper pending state management.
 *
 * Fixes:
 * - Pending state cleared in handleStreamEnd (not handleStreamStart)
 * - Pending state persisted to localStorage
 */
var AgentManager = (function() {
    'use strict';

    // Agent configuration
    var AGENTS = {
        build: {
            label: 'Build',
            cssClass: 'sb-agent-build',
            tooltip: 'Build agent - full tool access for implementation'
        },
        plan: {
            label: 'Plan',
            cssClass: 'sb-agent-plan',
            tooltip: 'Plan agent - read-only mode for planning and analysis'
        }
    };

    /**
     * Initialize the agent manager
     */
    function init() {
        // Bind click handler to status bar agent element
        var agentEl = document.getElementById('sb-agent');
        if (agentEl) {
            agentEl.addEventListener('click', toggleAgent);
        }

        // Global Tab key shortcut
        document.addEventListener('keydown', function(event) {
            if (event.key !== 'Tab') return;

            var activeTag = document.activeElement.tagName.toLowerCase();
            if (activeTag === 'input' || activeTag === 'textarea') return;
            if (Settings.isOpen()) return;

            event.preventDefault();
            toggleAgent();
        });

        // Subscribe to events
        EventBus.on('agent:update', handleAgentUpdate);
        EventBus.on('agent:pending', handleAgentPending);
        EventBus.on('settings:global', handleGlobalSettingsUpdate);
        EventBus.on('stream:end', handleStreamEnd);

        // Load saved state from localStorage
        loadSavedState();

        console.log('AgentManager: Initialized');
    }

    /**
     * Load saved state from localStorage
     */
    function loadSavedState() {
        var saved = Storage.loadAgentState();
        if (saved) {
            State.batchSet('agent', {
                current: saved.agent || 'build',
                autoExecute: saved.autoExecute || false,
                bypass: saved.bypassMode || false,
                pending: saved.pending || false,
                pendingMessage: saved.pendingMessage || ''
            });

            updateStatusBar();
            updateBypassBanner();
        }
    }

    /**
     * Save state to localStorage
     */
    function saveState() {
        Storage.saveAgentState({
            current: State.get('agent.current', 'build'),
            autoExecute: State.get('agent.autoExecute', false),
            bypass: State.get('agent.bypass', false),
            pending: State.get('agent.pending', false),
            pendingMessage: State.get('agent.pendingMessage', '')
        });
    }

    /**
     * Toggle between build and plan agents
     */
    function toggleAgent() {
        var current = State.get('agent.current', 'build');
        var newAgent = current === 'build' ? 'plan' : 'build';

        setAgent(newAgent);

        // Notify MATLAB
        Bridge.toggleAgent(newAgent);
    }

    /**
     * Set the current agent
     * @param {string} agentName - 'build' or 'plan'
     */
    function setAgent(agentName) {
        if (!AGENTS[agentName]) {
            console.warn('AgentManager: Unknown agent:', agentName);
            return;
        }

        State.set('agent.current', agentName);

        // Clear pending state when agent is actively set
        State.set('agent.pending', false);
        State.set('agent.pendingMessage', '');

        updateStatusBar();
        saveState();
    }

    /**
     * Set pending state (mode change waiting for next message)
     * @param {boolean} isPending - Whether mode change is pending
     * @param {string} message - Message to display
     */
    function setPending(isPending, message) {
        State.set('agent.pending', isPending);
        State.set('agent.pendingMessage', message || '');

        updateStatusBar();
        saveState();
    }

    /**
     * Handle agent update event from MATLAB
     * @param {Object} data - { agent: 'build'|'plan' }
     */
    function handleAgentUpdate(data) {
        if (data && data.agent) {
            setAgent(data.agent);
        }
    }

    /**
     * Handle agent pending event from MATLAB
     * @param {Object} data - { message: string }
     */
    function handleAgentPending(data) {
        setPending(true, data ? data.message : 'Mode change pending');
    }

    /**
     * Handle stream end - clear pending state
     * (FIXED: was being cleared in handleStreamStart which was too early)
     */
    function handleStreamEnd() {
        // Clear pending state after message completes
        if (State.get('agent.pending')) {
            setPending(false, '');
        }
    }

    /**
     * Handle global settings update from MATLAB
     * @param {Object} data - { autoExecute, bypassMode }
     */
    function handleGlobalSettingsUpdate(data) {
        if (!data) return;

        if (typeof data.autoExecute !== 'undefined') {
            setAutoExecute(data.autoExecute);
            var autoExecCheckbox = document.getElementById('auto-execute-checkbox');
            if (autoExecCheckbox) {
                autoExecCheckbox.checked = data.autoExecute === true;
            }
        }

        if (typeof data.bypassMode !== 'undefined') {
            setBypassMode(data.bypassMode, true); // Skip confirmation
            var bypassCheckbox = document.getElementById('bypass-mode-checkbox');
            if (bypassCheckbox) {
                bypassCheckbox.checked = data.bypassMode === true;
            }
        }
    }

    /**
     * Set auto-execute mode
     * @param {boolean} enabled - Enable auto-execute
     */
    function setAutoExecute(enabled) {
        State.set('agent.autoExecute', enabled === true);
        saveState();
    }

    /**
     * Set bypass mode
     * @param {boolean} enabled - Enable bypass mode
     * @param {boolean} skipConfirmation - Skip confirmation dialog
     * @returns {boolean} Whether mode was changed
     */
    function setBypassMode(enabled, skipConfirmation) {
        if (enabled && !skipConfirmation) {
            var confirmed = confirm(
                '\u26A0\uFE0F WARNING: Bypass Mode\n\n' +
                'This mode removes ALL safety restrictions:\n' +
                '\u2022 Blocked functions (eval, delete, system) are ALLOWED\n' +
                '\u2022 Destructive operations are permitted\n\n' +
                'This is DANGEROUS and should only be used when you fully trust the code.\n\n' +
                'Are you sure you want to enable Bypass mode?'
            );
            if (!confirmed) {
                return false;
            }
        }

        State.set('agent.bypass', enabled === true);
        updateStatusBar();
        updateBypassBanner();
        saveState();

        // Notify MATLAB
        Bridge.send('setBypassMode', { enabled: enabled === true });

        return true;
    }

    /**
     * Update status bar display
     */
    function updateStatusBar() {
        var agentName = State.get('agent.current', 'build');
        var bypass = State.get('agent.bypass', false);
        var pending = State.get('agent.pending', false);
        var pendingMessage = State.get('agent.pendingMessage', '');

        Status.updateAgent(agentName, bypass, pending, pendingMessage);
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

    /**
     * Load state from settings object
     * @param {Object} settings - Settings with agent, autoExecute, bypassMode
     */
    function loadState(settings) {
        if (!settings) return;

        if (settings.agent && AGENTS[settings.agent]) {
            State.set('agent.current', settings.agent);
        }
        if (typeof settings.autoExecute !== 'undefined') {
            State.set('agent.autoExecute', settings.autoExecute === true);
        }
        if (typeof settings.bypassMode !== 'undefined') {
            State.set('agent.bypass', settings.bypassMode === true);
        }

        updateStatusBar();
        updateBypassBanner();
        saveState();
    }

    /**
     * Get current agent name
     * @returns {string} 'build' or 'plan'
     */
    function getCurrentAgent() {
        return State.get('agent.current', 'build');
    }

    /**
     * Check if auto-execute is enabled
     * @returns {boolean}
     */
    function isAutoExecute() {
        return State.get('agent.autoExecute', false);
    }

    /**
     * Check if bypass mode is enabled
     * @returns {boolean}
     */
    function isBypassMode() {
        return State.get('agent.bypass', false);
    }

    // Public API
    return {
        init: init,
        toggleAgent: toggleAgent,
        setAgent: setAgent,
        setPending: setPending,
        setAutoExecute: setAutoExecute,
        setBypassMode: setBypassMode,
        loadState: loadState,
        getCurrentAgent: getCurrentAgent,
        isAutoExecute: isAutoExecute,
        isBypassMode: isBypassMode
    };
})();

// Export for testing environments
if (typeof module !== 'undefined' && module.exports) {
    module.exports = AgentManager;
}

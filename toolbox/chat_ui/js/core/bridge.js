/**
 * Bridge - MATLAB communication adapter
 *
 * Abstracts all communication with MATLAB's uihtml component.
 * Maps MATLAB events to internal EventBus events and provides
 * a clean API for sending events back to MATLAB.
 */
var Bridge = (function() {
    'use strict';

    // Reference to MATLAB HTML component
    var component = null;

    // Flag to track initialization
    var initialized = false;

    // MATLAB event to internal EventBus event mapping
    var INBOUND_EVENTS = {
        // Streaming events
        'startStreaming': 'stream:start',
        'streamChunk': 'stream:chunk',
        'endStreaming': 'stream:end',

        // Message events
        'showMessage': 'message:show',
        'showError': 'message:error',
        'showImage': 'message:image',
        'codeResult': 'code:result',

        // Settings/theme events
        'loadSettings': 'settings:load',
        'setTheme': 'theme:set',
        'updateStatus': 'status:update',
        'statusBarUpdate': 'statusbar:update',

        // Auth events
        'authStatusUpdate': 'auth:status',
        'apiKeyValidationResult': 'auth:apikey:result',
        'cliLoginResult': 'auth:cli:result',

        // Tab/session events
        'fullStateResponse': 'session:state',
        'tabStatusUpdate': 'tab:status',

        // Agent events
        'agentUpdate': 'agent:update',
        'agentPending': 'agent:pending',
        'globalSettingsUpdate': 'settings:global',

        // Interrupt events
        'interruptComplete': 'interrupt:complete',

        // Intervention/options events
        'executionIntentPrompt': 'intervention:prompt',
        'showInlineOptions': 'options:inline',
        'showDoomLoopOptions': 'options:doomloop'
    };

    // All outbound event names (for documentation)
    var OUTBOUND_EVENTS = [
        'uiReady',
        'userMessage',
        'clearChat',
        'runCode',
        'copyCode',
        'insertCode',
        'saveSettings',
        'requestSettings',
        'requestAuthStatus',
        'validateApiKey',
        'clearApiKey',
        'cliLogin',
        'setAuthMethod',
        'createSession',
        'closeSession',
        'switchSession',
        'interruptRequest',
        'requestFullState',
        'saveScrollPosition',
        'addMessageToState',
        'updateStreamingState',
        'finalizeStream',
        'toggleAgent',
        'setAutoExecute',
        'setBypassMode',
        'optionSelected',
        'doomLoopAction',
        'dismissIntervention'
    ];

    /**
     * Initialize the bridge with MATLAB component
     * @param {Object} htmlComponent - MATLAB uihtml component
     */
    function init(htmlComponent) {
        if (initialized) {
            console.warn('Bridge: Already initialized');
            return;
        }

        component = htmlComponent;

        // Register all inbound event listeners
        for (var matlabEvent in INBOUND_EVENTS) {
            if (INBOUND_EVENTS.hasOwnProperty(matlabEvent)) {
                registerMatlabEvent(matlabEvent, INBOUND_EVENTS[matlabEvent]);
            }
        }

        initialized = true;
        console.log('Bridge: Initialized with ' + Object.keys(INBOUND_EVENTS).length + ' event mappings');
    }

    /**
     * Register a single MATLAB event listener
     * @param {string} matlabEvent - MATLAB event name
     * @param {string} busEvent - EventBus event name
     */
    function registerMatlabEvent(matlabEvent, busEvent) {
        component.addEventListener(matlabEvent, function(event) {
            var data = event && event.Data ? event.Data : {};
            EventBus.emit(busEvent, data);
        });
    }

    /**
     * Send an event to MATLAB
     * @param {string} event - Event name
     * @param {Object} [data] - Event data (timestamp added automatically)
     */
    function send(event, data) {
        if (!component) {
            console.warn('Bridge: Cannot send "' + event + '" - not initialized');
            return;
        }

        data = data || {};
        data.timestamp = Date.now();

        try {
            component.sendEventToMATLAB(event, data);
        } catch (err) {
            console.error('Bridge: Error sending "' + event + '":', err);
        }
    }

    /**
     * Send UI ready signal to MATLAB
     */
    function ready() {
        send('uiReady', {});
    }

    /**
     * Check if bridge is initialized
     * @returns {boolean}
     */
    function isInitialized() {
        return initialized && component !== null;
    }

    /**
     * Get list of supported outbound events
     * @returns {Array} Event names
     */
    function getOutboundEvents() {
        return OUTBOUND_EVENTS.slice();
    }

    /**
     * Get inbound event mapping
     * @returns {Object} Mapping of MATLAB events to EventBus events
     */
    function getInboundMapping() {
        var copy = {};
        for (var key in INBOUND_EVENTS) {
            if (INBOUND_EVENTS.hasOwnProperty(key)) {
                copy[key] = INBOUND_EVENTS[key];
            }
        }
        return copy;
    }

    // Convenience methods for common operations

    /**
     * Send user message
     * @param {string} content - Message content
     * @param {string} tabId - Tab ID
     */
    function sendMessage(content, tabId) {
        send('userMessage', {
            content: content,
            tabId: tabId
        });
    }

    /**
     * Request code execution
     * @param {string} blockId - Code block ID
     * @param {string} code - Code to execute
     */
    function runCode(blockId, code) {
        send('runCode', {
            blockId: blockId,
            code: code
        });
    }

    /**
     * Request code insertion
     * @param {string} blockId - Code block ID
     * @param {string} code - Code to insert
     */
    function insertCode(blockId, code) {
        send('insertCode', {
            blockId: blockId,
            code: code
        });
    }

    /**
     * Save settings
     * @param {Object} settings - Settings object
     */
    function saveSettings(settings) {
        send('saveSettings', settings);
    }

    /**
     * Toggle agent (build <-> plan)
     * @param {string} agent - Agent name
     */
    function toggleAgent(agent) {
        send('toggleAgent', {
            agent: agent
        });
    }

    /**
     * Request interrupt
     */
    function interrupt() {
        send('interruptRequest', {});
    }

    /**
     * Finalize stream atomically (send content and clear streaming state)
     * @param {string} tabId - Tab ID
     * @param {string} content - Final content
     * @param {Array} images - Images array
     */
    function finalizeStream(tabId, content, images) {
        send('finalizeStream', {
            tabId: tabId,
            content: content,
            images: images || []
        });
    }

    /**
     * Send option selection
     * @param {Object} option - Selected option
     * @param {string} tabId - Tab ID
     */
    function selectOption(option, tabId) {
        send('optionSelected', {
            optionId: option.id,
            optionLabel: option.label,
            tabId: tabId
        });
    }

    /**
     * Send doom loop action
     * @param {Object} option - Selected option
     * @param {string} tabId - Tab ID
     */
    function doomLoopAction(option, tabId) {
        send('doomLoopAction', {
            actionId: option.id,
            actionLabel: option.label,
            tabId: tabId
        });
    }

    // Public API
    return {
        init: init,
        send: send,
        ready: ready,
        isInitialized: isInitialized,
        getOutboundEvents: getOutboundEvents,
        getInboundMapping: getInboundMapping,

        // Convenience methods
        sendMessage: sendMessage,
        runCode: runCode,
        insertCode: insertCode,
        saveSettings: saveSettings,
        toggleAgent: toggleAgent,
        interrupt: interrupt,
        finalizeStream: finalizeStream,
        selectOption: selectOption,
        doomLoopAction: doomLoopAction
    };
})();

// Export for testing environments
if (typeof module !== 'undefined' && module.exports) {
    module.exports = Bridge;
}

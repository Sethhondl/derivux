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
        'authSwitchResult': 'auth:switch:result',
        'authTestResult': 'auth:test:result',

        // Tab/session events
        'fullStateResponse': 'session:state',
        'sessionLoaded': 'session:loaded',
        'sessionError': 'session:error',  // Error handling from MATLAB/Python
        'tabStatusUpdate': 'tab:status',
        'sessionRecovered': 'session:recovered',
        'sessionRecoveryFailed': 'session:recovery:failed',
        'messageAdded': 'session:message:added',

        // Agent events
        'agentUpdate': 'agent:update',
        'agentPending': 'agent:pending',
        'globalSettingsUpdate': 'settings:global',

        // Interrupt events
        'interruptComplete': 'interrupt:complete',

        // Intervention/options events
        'executionIntentPrompt': 'intervention:prompt',
        'showInlineOptions': 'options:inline',
        'showDoomLoopOptions': 'options:doomloop',

        // Image events
        'imageDataResponse': 'image:data',

        // Export events
        'exportSessionResponse': 'export:response'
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
        'switchAuthMethod',
        'testAuthConnection',
        'createSession',
        'closeSession',
        'switchSession',
        'recoverSession',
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
        'dismissIntervention',
        'getImageById',
        'exportSession'
    ];

    // Pending image callbacks (for async image loading)
    var _pendingImageCallbacks = {};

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

        // Subscribe to image responses after event listeners are set up
        subscribeToImageResponses();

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

            // Log inbound events from MATLAB
            if (typeof Logger !== 'undefined') {
                Logger.trace('Bridge', 'bridge_receive', {
                    matlabEvent: matlabEvent,
                    busEvent: busEvent,
                    hasData: Object.keys(data).length > 0
                });
            }

            EventBus.emit(busEvent, data);
        });
    }

    /**
     * Send an event to MATLAB
     * @param {string} event - Event name
     * @param {Object} [data] - Event data (timestamp added automatically)
     * @param {Object} [options] - Options (traceId for logging correlation)
     */
    function send(event, data, options) {
        if (!component) {
            console.warn('Bridge: Cannot send "' + event + '" - not initialized');
            return;
        }

        data = data || {};
        data.timestamp = Date.now();

        // Add trace ID if provided (for cross-layer correlation)
        options = options || {};
        if (options.traceId) {
            data.traceId = options.traceId;
        }

        // Log the bridge send event
        if (typeof Logger !== 'undefined') {
            Logger.trace('Bridge', 'bridge_send', {
                event: event,
                hasTraceId: !!data.traceId
            });
        }

        try {
            component.sendEventToMATLAB(event, data);
        } catch (err) {
            console.error('Bridge: Error sending "' + event + '":', err);
            if (typeof Logger !== 'undefined') {
                Logger.error('Bridge', 'bridge_send_error', {
                    event: event,
                    error: err.message
                });
            }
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
     * @returns {string} Trace ID for this message
     */
    function sendMessage(content, tabId) {
        // Generate trace ID for cross-layer correlation
        var traceId = '';
        if (typeof Logger !== 'undefined') {
            traceId = Logger.generateTraceId('msg');
            Logger.setTraceId(traceId);
            Logger.info('Bridge', 'message_send', {
                tabId: tabId,
                contentLength: content.length
            });
        }

        send('userMessage', {
            content: content,
            tabId: tabId
        }, { traceId: traceId });

        return traceId;
    }

    /**
     * Request code execution
     * @param {string} blockId - Code block ID
     * @param {string} code - Code to execute
     * @returns {string} Trace ID for this code execution
     */
    function runCode(blockId, code) {
        // Generate trace ID for cross-layer correlation
        var traceId = '';
        if (typeof Logger !== 'undefined') {
            traceId = Logger.generateTraceId('code');
            Logger.setTraceId(traceId);
            Logger.info('Bridge', 'code_run_request', {
                blockId: blockId,
                codeLength: code.length
            });
        }

        send('runCode', {
            blockId: blockId,
            code: code
        }, { traceId: traceId });

        return traceId;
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
     * @returns {string} Trace ID for this interrupt
     */
    function interrupt() {
        // Generate trace ID for cross-layer correlation
        var traceId = '';
        if (typeof Logger !== 'undefined') {
            traceId = Logger.generateTraceId('int');
            Logger.setTraceId(traceId);
            Logger.info('Bridge', 'interrupt_request', {});
        }

        send('interruptRequest', {}, { traceId: traceId });

        return traceId;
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

    /**
     * Request image data from Python's ImageStore
     * @param {string} imageId - Image ID in the store
     * @param {Function} callback - Callback with image data or null
     */
    function getImageById(imageId, callback) {
        if (!imageId || typeof callback !== 'function') {
            if (callback) callback(null);
            return;
        }

        // Store callback for async response
        _pendingImageCallbacks[imageId] = callback;

        // Set timeout to clean up if no response
        setTimeout(function() {
            if (_pendingImageCallbacks[imageId]) {
                console.warn('Image load timeout:', imageId);
                _pendingImageCallbacks[imageId](null);
                delete _pendingImageCallbacks[imageId];
            }
        }, 10000);  // 10 second timeout

        send('getImageById', { imageId: imageId });
    }

    /**
     * Handle image data response from MATLAB/Python
     * Called via EventBus when imageDataResponse event arrives
     */
    function handleImageDataResponse(data) {
        if (!data || !data.imageId) return;

        var callback = _pendingImageCallbacks[data.imageId];
        if (callback) {
            delete _pendingImageCallbacks[data.imageId];
            callback(data.success ? data : null);
        }
    }

    // Subscribe to image data responses
    // This is called after EventBus is available
    function subscribeToImageResponses() {
        if (typeof EventBus !== 'undefined') {
            EventBus.on('image:data', handleImageDataResponse);
        }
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
        doomLoopAction: doomLoopAction,
        getImageById: getImageById
    };
})();

// Export for testing environments
if (typeof module !== 'undefined' && module.exports) {
    module.exports = Bridge;
}

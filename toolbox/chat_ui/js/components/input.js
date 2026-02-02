/**
 * Input - User input handling component
 *
 * Manages the textarea input, send button, and keyboard shortcuts.
 */
var Input = (function() {
    'use strict';

    // DOM element cache
    var inputEl = null;
    var sendBtn = null;

    /**
     * Initialize the input component
     */
    function init() {
        inputEl = document.getElementById('user-input');
        sendBtn = document.getElementById('send-btn');

        if (!inputEl || !sendBtn) {
            console.error('Input: Required elements not found');
            return;
        }

        // Send button click
        sendBtn.addEventListener('click', handleSend);

        // Keyboard shortcuts
        inputEl.addEventListener('keydown', handleKeyDown);

        // Auto-resize textarea
        inputEl.addEventListener('input', autoResize);

        // Subscribe to state changes
        EventBus.on('state:chat.isStreaming', updateSendButton);

        console.log('Input: Initialized');
    }

    /**
     * Handle send button click
     */
    function handleSend() {
        var message = getValue().trim();

        if (!message) return;
        if (State.get('chat.isStreaming')) return;

        // Log message submit
        if (typeof Logger !== 'undefined') {
            Logger.info('Input', 'message_submit', {
                messageLength: message.length
            });
        }

        // Clear input
        clear();

        // Get active tab for session tracking
        var activeTabId = State.get('session.activeTabId');

        // Track initiating tab
        State.set('chat.initiatingTabId', activeTabId);

        // Add user message to UI immediately
        Messages.addUserMessage(message);

        // Add to state
        State.addMessage('user', message);

        // Update status
        State.set('status.state', 'loading');
        State.set('status.text', 'Thinking...');

        // Send to MATLAB (returns trace ID for logging correlation)
        var traceId = Bridge.sendMessage(message, activeTabId);

        // Emit event for tracking
        EventBus.emit('message:sent', {
            content: message,
            tabId: activeTabId,
            traceId: traceId
        });
    }

    /**
     * Handle keyboard events
     * @param {KeyboardEvent} event
     */
    function handleKeyDown(event) {
        // Enter to send, Shift+Enter for newline
        if (event.key === 'Enter' && !event.shiftKey) {
            event.preventDefault();
            handleSend();
        }
    }

    /**
     * Auto-resize textarea based on content
     */
    function autoResize() {
        if (!inputEl) return;

        inputEl.style.height = 'auto';
        inputEl.style.height = Math.min(inputEl.scrollHeight, 200) + 'px';
    }

    /**
     * Update send button state based on streaming
     * @param {Object} data - State change data
     */
    function updateSendButton(data) {
        if (!sendBtn) return;
        sendBtn.disabled = data.value === true;
    }

    /**
     * Get current input value
     * @returns {string} Input value
     */
    function getValue() {
        return inputEl ? inputEl.value : '';
    }

    /**
     * Set input value
     * @param {string} value - Value to set
     */
    function setValue(value) {
        if (!inputEl) return;
        inputEl.value = value;
        autoResize();
    }

    /**
     * Clear the input
     */
    function clear() {
        if (!inputEl) return;
        inputEl.value = '';
        inputEl.style.height = 'auto';
    }

    /**
     * Focus the input
     */
    function focus() {
        if (inputEl) {
            inputEl.focus();
        }
    }

    /**
     * Disable the input
     */
    function disable() {
        if (inputEl) inputEl.disabled = true;
        if (sendBtn) sendBtn.disabled = true;
    }

    /**
     * Enable the input
     */
    function enable() {
        if (inputEl) inputEl.disabled = false;
        if (sendBtn) sendBtn.disabled = State.get('chat.isStreaming', false);
    }

    // Public API
    return {
        init: init,
        getValue: getValue,
        setValue: setValue,
        clear: clear,
        focus: focus,
        disable: disable,
        enable: enable
    };
})();

// Export for testing environments
if (typeof module !== 'undefined' && module.exports) {
    module.exports = Input;
}

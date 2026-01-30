/**
 * InterruptManager - Double-ESC to interrupt handling
 *
 * Detects double-ESC keyboard pattern to interrupt streaming requests.
 * Similar to Claude Code behavior - press ESC twice within 1 second.
 */
var InterruptManager = (function() {
    'use strict';

    // Configuration
    var THRESHOLD_MS = 1000;

    // State
    var lastEscTime = 0;
    var hintTimeout = null;

    /**
     * Initialize the interrupt manager
     */
    function init() {
        document.addEventListener('keydown', handleKeyDown);

        // Subscribe to events
        EventBus.on('interrupt:complete', handleInterruptComplete);

        console.log('InterruptManager: Initialized');
    }

    /**
     * Handle keydown events
     * @param {KeyboardEvent} event
     */
    function handleKeyDown(event) {
        if (event.key === 'Escape') {
            handleEscPress();
        }
    }

    /**
     * Handle ESC key press
     */
    function handleEscPress() {
        // Only handle if streaming
        if (!State.get('chat.isStreaming')) {
            return;
        }

        // Don't interfere with settings modal
        if (Settings.isOpen()) {
            return;
        }

        var now = Date.now();
        var timeSinceLastEsc = now - lastEscTime;

        if (timeSinceLastEsc <= THRESHOLD_MS && lastEscTime > 0) {
            // Double-ESC detected
            clearHint();
            triggerInterrupt();
            lastEscTime = 0;
        } else {
            // First ESC - show hint
            lastEscTime = now;
            showHint();
        }
    }

    /**
     * Show interrupt hint
     */
    function showHint() {
        clearHint();

        var hint = document.getElementById('interrupt-hint');
        if (!hint) {
            hint = document.createElement('div');
            hint.id = 'interrupt-hint';
            hint.className = 'interrupt-hint';
            hint.textContent = 'Press ESC again to interrupt...';
            document.body.appendChild(hint);
        }

        hint.style.display = 'block';
        hint.style.opacity = '1';

        // Auto-hide after threshold
        hintTimeout = setTimeout(function() {
            clearHint();
            lastEscTime = 0;
        }, THRESHOLD_MS);
    }

    /**
     * Clear interrupt hint
     */
    function clearHint() {
        if (hintTimeout) {
            clearTimeout(hintTimeout);
            hintTimeout = null;
        }

        var hint = document.getElementById('interrupt-hint');
        if (hint) {
            hint.style.display = 'none';
        }
    }

    /**
     * Trigger interrupt request
     */
    function triggerInterrupt() {
        if (!Bridge.isInitialized()) {
            console.warn('InterruptManager: Bridge not initialized');
            return;
        }

        // Update status
        State.set('status.state', 'loading');
        State.set('status.text', 'Interrupting...');

        // Send to MATLAB
        Bridge.interrupt();
    }

    /**
     * Handle interrupt complete event
     */
    function handleInterruptComplete() {
        // Finalize streaming
        Messages.finalizeStreaming();

        // Show interrupted message
        Messages.showInterrupted();

        // Reset streaming state
        State.set('chat.isStreaming', false);
        State.set('chat.streamContent', '');
        State.set('chat.streamImages', []);

        // Reset status
        State.set('status.state', 'ready');
        State.set('status.text', 'Ready');

        // Clear initiating tab
        State.set('chat.initiatingTabId', null);

        // Reset interrupt state
        reset();
    }

    /**
     * Reset interrupt state
     */
    function reset() {
        clearHint();
        lastEscTime = 0;
    }

    // Public API
    return {
        init: init,
        reset: reset
    };
})();

// Export for testing environments
if (typeof module !== 'undefined' && module.exports) {
    module.exports = InterruptManager;
}

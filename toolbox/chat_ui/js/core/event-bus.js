/**
 * EventBus - Centralized pub/sub system for decoupled component communication
 *
 * Provides a clean way for components to communicate without direct references.
 * All events flow through this single bus, making debugging and tracing easier.
 */
var EventBus = (function() {
    'use strict';

    // Event listeners storage: { eventName: [handler1, handler2, ...] }
    var listeners = {};

    // Event history for debugging (limited to last 100 events)
    var history = [];
    var MAX_HISTORY = 100;

    /**
     * Subscribe to an event
     * @param {string} event - Event name (supports namespaced events like 'stream:start')
     * @param {Function} handler - Callback function receiving event data
     * @returns {Function} Unsubscribe function
     */
    function on(event, handler) {
        if (typeof handler !== 'function') {
            console.error('EventBus.on: handler must be a function');
            return function() {};
        }

        if (!listeners[event]) {
            listeners[event] = [];
        }

        listeners[event].push(handler);

        // Return unsubscribe function
        return function unsubscribe() {
            var idx = listeners[event].indexOf(handler);
            if (idx > -1) {
                listeners[event].splice(idx, 1);
            }
        };
    }

    /**
     * Subscribe to an event (one-time only)
     * Handler is automatically removed after first invocation
     * @param {string} event - Event name
     * @param {Function} handler - Callback function
     * @returns {Function} Unsubscribe function
     */
    function once(event, handler) {
        var unsubscribe = on(event, function onceHandler(data) {
            unsubscribe();
            handler(data);
        });
        return unsubscribe;
    }

    /**
     * Emit an event to all subscribers
     * @param {string} event - Event name
     * @param {*} data - Data to pass to handlers
     */
    function emit(event, data) {
        // Record in history (for debugging)
        history.push({
            event: event,
            data: data,
            timestamp: Date.now()
        });
        if (history.length > MAX_HISTORY) {
            history.shift();
        }

        // Call all handlers
        var handlers = listeners[event];
        if (!handlers || handlers.length === 0) {
            return;
        }

        // Copy array to prevent issues if handler unsubscribes during iteration
        var handlersCopy = handlers.slice();
        for (var i = 0; i < handlersCopy.length; i++) {
            try {
                handlersCopy[i](data);
            } catch (err) {
                console.error('EventBus: Error in handler for "' + event + '":', err);
            }
        }
    }

    /**
     * Remove all handlers for an event (or all events)
     * @param {string} [event] - Event name (omit to clear all)
     */
    function off(event) {
        if (event) {
            delete listeners[event];
        } else {
            listeners = {};
        }
    }

    /**
     * Get event history (for debugging)
     * @returns {Array} Recent events
     */
    function getHistory() {
        return history.slice();
    }

    /**
     * Get all registered event names
     * @returns {Array} Event names
     */
    function getEvents() {
        return Object.keys(listeners);
    }

    // Public API
    return {
        on: on,
        once: once,
        emit: emit,
        off: off,
        getHistory: getHistory,
        getEvents: getEvents
    };
})();

// Export for testing environments
if (typeof module !== 'undefined' && module.exports) {
    module.exports = EventBus;
}

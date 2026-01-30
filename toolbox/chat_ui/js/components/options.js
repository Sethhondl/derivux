/**
 * Options - Inline options and doom loop warning component
 *
 * Handles clickable option buttons at the end of AI responses
 * and doom loop warning UI when tool calls fail repeatedly.
 */
var Options = (function() {
    'use strict';

    /**
     * Initialize the options component
     */
    function init() {
        // Subscribe to events
        EventBus.on('options:inline', handleShowInlineOptions);
        EventBus.on('options:doomloop', handleShowDoomLoopOptions);
        EventBus.on('intervention:prompt', handleExecutionIntentPrompt);

        console.log('Options: Initialized');
    }

    /**
     * Handle show inline options event
     * @param {Object} data - Options data
     */
    function handleShowInlineOptions(data) {
        if (data && data.options) {
            appendOptions(data, null);
        }
    }

    /**
     * Handle show doom loop options event
     * @param {Object} data - Options data
     */
    function handleShowDoomLoopOptions(data) {
        if (data && data.options) {
            appendDoomLoopOptions(data, null);
        }
    }

    /**
     * Append inline options to the last assistant message
     * @param {Object} optionsData - Options data with options array and style
     * @param {string|null} selectedId - Pre-selected option ID (for recovery)
     */
    function appendOptions(optionsData, selectedId) {
        var messages = document.querySelectorAll('.message.assistant');
        var lastMessage = messages[messages.length - 1];
        if (!lastMessage) return;

        var contentDiv = lastMessage.querySelector('.message-content');
        if (!contentDiv) return;

        // Create container
        var container = document.createElement('div');
        container.className = 'inline-options-container';

        // Create buttons
        if (optionsData.options && Array.isArray(optionsData.options)) {
            for (var i = 0; i < optionsData.options.length; i++) {
                var opt = optionsData.options[i];
                var btn = createOptionButton(opt, container, selectedId);
                container.appendChild(btn);
            }
        }

        contentDiv.appendChild(container);
        Messages.scrollToBottom();
    }

    /**
     * Create an option button
     * @param {Object} option - Option object with id, label, description
     * @param {HTMLElement} container - Container element
     * @param {string|null} selectedId - Pre-selected option ID
     * @returns {HTMLElement} Button element
     */
    function createOptionButton(option, container, selectedId) {
        var btn = document.createElement('button');
        btn.className = 'inline-option-btn';

        var labelSpan = document.createElement('span');
        labelSpan.className = 'inline-option-label';
        labelSpan.textContent = option.label;
        btn.appendChild(labelSpan);

        if (option.description) {
            var descSpan = document.createElement('span');
            descSpan.className = 'inline-option-desc';
            descSpan.textContent = option.description;
            btn.appendChild(descSpan);
        }

        // Pre-selected state (recovery)
        if (selectedId) {
            btn.disabled = true;
            btn.classList.add('disabled');
            if (option.id === selectedId) {
                btn.classList.add('selected');
            }
        } else {
            btn.addEventListener('click', function() {
                handleOptionClick(option, container);
            });
        }

        return btn;
    }

    /**
     * Handle option button click
     * @param {Object} option - Selected option
     * @param {HTMLElement} container - Container element
     */
    function handleOptionClick(option, container) {
        // Disable all buttons
        var buttons = container.querySelectorAll('.inline-option-btn');
        for (var i = 0; i < buttons.length; i++) {
            buttons[i].disabled = true;
            buttons[i].classList.add('disabled');
        }

        // Highlight selected
        event.target.closest('.inline-option-btn').classList.add('selected');

        // Send to MATLAB
        var tabId = State.get('session.activeTabId');
        Bridge.selectOption(option, tabId);
    }

    /**
     * Append doom loop warning options
     * @param {Object} optionsData - Options with message and options array
     * @param {string|null} selectedId - Pre-selected option ID
     */
    function appendDoomLoopOptions(optionsData, selectedId) {
        var messages = document.querySelectorAll('.message.assistant');
        var lastMessage = messages[messages.length - 1];
        if (!lastMessage) return;

        var contentDiv = lastMessage.querySelector('.message-content');
        if (!contentDiv) return;

        // Create warning container
        var container = document.createElement('div');
        container.className = 'doom-loop-warning';

        // Add warning message
        if (optionsData.message) {
            var msgDiv = document.createElement('div');
            msgDiv.className = 'doom-loop-message';
            msgDiv.textContent = optionsData.message;
            container.appendChild(msgDiv);
        }

        // Create buttons container
        var buttonsDiv = document.createElement('div');
        buttonsDiv.className = 'doom-loop-buttons';

        // Create buttons
        if (optionsData.options && Array.isArray(optionsData.options)) {
            for (var i = 0; i < optionsData.options.length; i++) {
                var opt = optionsData.options[i];
                var btn = createDoomLoopButton(opt, container, selectedId);
                buttonsDiv.appendChild(btn);
            }
        }

        container.appendChild(buttonsDiv);
        contentDiv.appendChild(container);
        Messages.scrollToBottom();
    }

    /**
     * Create a doom loop option button
     * @param {Object} option - Option object
     * @param {HTMLElement} container - Container element
     * @param {string|null} selectedId - Pre-selected option ID
     * @returns {HTMLElement} Button element
     */
    function createDoomLoopButton(option, container, selectedId) {
        var btn = document.createElement('button');

        // Special styling for stop/abort
        if (option.id === 'stop' || option.id === 'abort') {
            btn.className = 'doom-loop-btn doom-loop-stop-btn';
        } else {
            btn.className = 'doom-loop-btn';
        }

        var labelSpan = document.createElement('span');
        labelSpan.className = 'doom-loop-btn-label';
        labelSpan.textContent = option.label;
        btn.appendChild(labelSpan);

        if (option.description) {
            var descSpan = document.createElement('span');
            descSpan.className = 'doom-loop-btn-desc';
            descSpan.textContent = option.description;
            btn.appendChild(descSpan);
        }

        // Pre-selected state
        if (selectedId) {
            btn.disabled = true;
            btn.classList.add('disabled');
            if (option.id === selectedId) {
                btn.classList.add('selected');
            }
        } else {
            btn.addEventListener('click', function() {
                handleDoomLoopClick(option, container);
            });
        }

        return btn;
    }

    /**
     * Handle doom loop button click
     * @param {Object} option - Selected option
     * @param {HTMLElement} container - Container element
     */
    function handleDoomLoopClick(option, container) {
        // Disable all buttons
        var buttons = container.querySelectorAll('.doom-loop-btn');
        for (var i = 0; i < buttons.length; i++) {
            buttons[i].disabled = true;
            buttons[i].classList.add('disabled');
        }

        // Highlight selected
        event.target.closest('.doom-loop-btn').classList.add('selected');

        // Send to MATLAB
        var tabId = State.get('session.activeTabId');
        Bridge.doomLoopAction(option, tabId);
    }

    /**
     * Handle execution intent prompt (Plan mode -> Build suggestion)
     * @param {Object} intervention - Intervention data
     */
    function handleExecutionIntentPrompt(intervention) {
        if (State.get('chat.isStreaming')) return;
        if (document.getElementById('execution-intent-modal')) return;

        showExecutionIntentModal(intervention);
    }

    /**
     * Show execution intent modal
     * @param {Object} intervention - Intervention data
     */
    function showExecutionIntentModal(intervention) {
        var modal = document.createElement('div');
        modal.id = 'execution-intent-modal';
        modal.className = 'exec-intent-modal';

        var message = intervention.message || 'You\'re in Plan mode. Switch to Build to execute code?';

        modal.innerHTML = '<div class="exec-intent-content">' +
            '<div class="exec-intent-header">' +
            '<span class="exec-intent-title">Switch to Build Agent?</span>' +
            '</div>' +
            '<p class="exec-intent-message">' + Markdown.escapeHtml(message) + '</p>' +
            '<div class="exec-intent-buttons">' +
            '<button class="exec-intent-btn exec-intent-prompt" data-action="switch-build">' +
            '<span class="exec-intent-icon">\uD83D\uDD27</span>' +
            '<span class="exec-intent-label">Switch to Build</span>' +
            '<span class="exec-intent-desc">Full tool access for implementation</span>' +
            '</button>' +
            '<button class="exec-intent-btn exec-intent-auto" data-action="switch-build-auto">' +
            '<span class="exec-intent-icon">\u26A1</span>' +
            '<span class="exec-intent-label">Build + Auto-Execute</span>' +
            '<span class="exec-intent-desc">Switch to Build with auto-execute enabled</span>' +
            '</button>' +
            '</div>' +
            '<button class="exec-intent-cancel" data-action="cancel">Stay in Plan Mode</button>' +
            '</div>';

        // Button handlers
        var buttons = modal.querySelectorAll('[data-action]');
        for (var i = 0; i < buttons.length; i++) {
            buttons[i].addEventListener('click', function(e) {
                var action = e.currentTarget.getAttribute('data-action');
                handleIntentAction(action);
                modal.remove();
            });
        }

        // Click outside to close
        modal.addEventListener('click', function(e) {
            if (e.target === modal) {
                dismissIntervention();
                modal.remove();
            }
        });

        // ESC to close
        var escHandler = function(e) {
            if (e.key === 'Escape') {
                dismissIntervention();
                modal.remove();
                document.removeEventListener('keydown', escHandler);
            }
        };
        document.addEventListener('keydown', escHandler);

        document.body.appendChild(modal);
    }

    /**
     * Handle intent modal action
     * @param {string} action - Action name
     */
    function handleIntentAction(action) {
        if (action === 'switch-build') {
            State.set('agent.current', 'build');
            Bridge.toggleAgent('build');
            Status.updateAgent('build', false, false, '');
        } else if (action === 'switch-build-auto') {
            State.set('agent.current', 'build');
            State.set('agent.autoExecute', true);
            Bridge.toggleAgent('build');
            Bridge.send('setAutoExecute', { enabled: true });
            Status.updateAgent('build', false, false, '');

            var autoExecCheckbox = document.getElementById('auto-execute-checkbox');
            if (autoExecCheckbox) {
                autoExecCheckbox.checked = true;
            }
        }

        dismissIntervention();
    }

    /**
     * Dismiss pending intervention
     */
    function dismissIntervention() {
        Bridge.send('dismissIntervention', {});
    }

    // Public API
    return {
        init: init,
        appendOptions: appendOptions,
        appendDoomLoopOptions: appendDoomLoopOptions
    };
})();

// Export for testing environments
if (typeof module !== 'undefined' && module.exports) {
    module.exports = Options;
}

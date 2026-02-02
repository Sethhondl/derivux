/**
 * Options - Inline question groups and options component
 *
 * Handles clickable option buttons at the end of AI responses.
 * Options are stored in Python (source of truth) and persist across tab switches.
 *
 * Key features:
 * - Multi-question support: Multiple questions per message
 * - "Do something different..." custom input option
 * - Selection state persisted in Python
 * - Auto-prompt agent when all questions answered
 */
var Options = (function() {
    'use strict';

    /**
     * Initialize the options component
     */
    function init() {
        // Subscribe to events
        EventBus.on('options:inline', handleShowInlineOptions);
        EventBus.on('options:questionGroup', handleShowQuestionGroup);
        EventBus.on('options:doomloop', handleShowDoomLoopOptions);
        EventBus.on('intervention:prompt', handleExecutionIntentPrompt);

        console.log('Options: Initialized');
    }

    /**
     * Handle show inline options event from MATLAB
     * @param {Object} data - Options data with tabId, questionId, and options array
     *
     * MATLAB now stores options in Python BEFORE sending to JS, so if
     * questionId is present, we just render (no need to store again).
     */
    function handleShowInlineOptions(data) {
        if (data && data.options) {
            // If MATLAB already stored (has questionId), just render
            if (data.questionId) {
                var questionGroup = {
                    questionId: data.questionId,
                    question: data.question || '',
                    header: data.header || 'Options',
                    options: data.options
                };
                renderQuestionGroup(questionGroup, null);
            } else {
                // Fallback: Store in Python then render (legacy path)
                storeAndRenderOptions(data);
            }
        }
    }

    /**
     * Handle show question group event
     * @param {Object} data - Question group data from Python
     */
    function handleShowQuestionGroup(data) {
        if (data && data.questionId) {
            renderQuestionGroup(data, null);
        }
    }

    /**
     * Store options in Python and render them
     * Called when assistant sends options that need to be persisted.
     * @param {Object} optionsData - Options data
     */
    function storeAndRenderOptions(optionsData) {
        var tabId = optionsData.tabId || State.get('session.activeTabId');
        if (!tabId) return;

        // Generate question ID if not provided
        var questionId = optionsData.questionId || 'q_' + Date.now();

        // Convert legacy format to question group format
        var questionGroup = {
            questionId: questionId,
            question: optionsData.question || '',
            header: optionsData.header || 'Options',
            options: optionsData.options || []
        };

        // Send to Python to store
        Bridge.send('addQuestionGroup', {
            tabId: tabId,
            questionId: questionGroup.questionId,
            question: questionGroup.question,
            header: questionGroup.header,
            options: questionGroup.options
        });

        // Render immediately
        renderQuestionGroup(questionGroup, null);
    }

    /**
     * Render a question group with options
     * @param {Object} questionGroup - Question group data
     * @param {string|null} selectedId - Pre-selected option ID (for recovery)
     */
    function renderQuestionGroup(questionGroup, selectedId) {
        var messages = document.querySelectorAll('.message.assistant');
        var lastMessage = messages[messages.length - 1];
        if (!lastMessage) return;

        var contentDiv = lastMessage.querySelector('.message-content');
        if (!contentDiv) return;

        // Check if this question group already exists
        var existingGroup = contentDiv.querySelector('[data-question-id="' + questionGroup.questionId + '"]');
        if (existingGroup) {
            // Already rendered, skip
            return;
        }

        // Create container
        var container = document.createElement('div');
        container.className = 'question-group-container';
        container.setAttribute('data-question-id', questionGroup.questionId);

        // Add question text if provided
        if (questionGroup.question) {
            var questionDiv = document.createElement('div');
            questionDiv.className = 'question-group-question';
            questionDiv.textContent = questionGroup.question;
            container.appendChild(questionDiv);
        }

        // Add header/label
        if (questionGroup.header) {
            var headerDiv = document.createElement('div');
            headerDiv.className = 'question-group-header';
            headerDiv.textContent = questionGroup.header;
            container.appendChild(headerDiv);
        }

        // Create buttons container
        var buttonsDiv = document.createElement('div');
        buttonsDiv.className = 'question-group-buttons';

        // Create option buttons
        var options = questionGroup.options || [];
        for (var i = 0; i < options.length; i++) {
            var opt = options[i];
            var btn = createOptionButton(opt, questionGroup, container, selectedId);
            buttonsDiv.appendChild(btn);
        }

        // Add "Do something different..." button
        var customBtn = createCustomInputButton(questionGroup, container, selectedId);
        buttonsDiv.appendChild(customBtn);

        container.appendChild(buttonsDiv);

        // Add custom input field (hidden by default)
        var customInputDiv = createCustomInputField(questionGroup, container);
        container.appendChild(customInputDiv);

        contentDiv.appendChild(container);
        Messages.scrollToBottom();
    }

    /**
     * Create an option button
     * @param {Object} option - Option object with id, label, description
     * @param {Object} questionGroup - Parent question group
     * @param {HTMLElement} container - Container element
     * @param {string|null} selectedId - Pre-selected option ID
     * @returns {HTMLElement} Button element
     */
    function createOptionButton(option, questionGroup, container, selectedId) {
        var btn = document.createElement('button');
        btn.className = 'question-option-btn';
        btn.setAttribute('data-option-id', option.id);

        var labelSpan = document.createElement('span');
        labelSpan.className = 'question-option-label';
        labelSpan.textContent = option.label;
        btn.appendChild(labelSpan);

        if (option.description) {
            var descSpan = document.createElement('span');
            descSpan.className = 'question-option-desc';
            descSpan.textContent = option.description;
            btn.appendChild(descSpan);
        }

        // Pre-selected state (recovery from Python)
        if (selectedId) {
            btn.disabled = true;
            btn.classList.add('disabled');
            if (option.id === selectedId) {
                btn.classList.add('selected');
            }
        } else {
            btn.addEventListener('click', function() {
                handleOptionClick(option, questionGroup, container);
            });
        }

        return btn;
    }

    /**
     * Create the "Do something different..." button
     * @param {Object} questionGroup - Parent question group
     * @param {HTMLElement} container - Container element
     * @param {string|null} selectedId - Pre-selected option ID
     * @returns {HTMLElement} Button element
     */
    function createCustomInputButton(questionGroup, container, selectedId) {
        var btn = document.createElement('button');
        btn.className = 'question-option-btn question-option-custom';
        btn.setAttribute('data-option-id', 'custom');

        var labelSpan = document.createElement('span');
        labelSpan.className = 'question-option-label';
        labelSpan.textContent = 'Do something different...';
        btn.appendChild(labelSpan);

        // Pre-selected state
        if (selectedId === 'custom') {
            btn.disabled = true;
            btn.classList.add('disabled');
            btn.classList.add('selected');
        } else if (selectedId) {
            // Another option was selected
            btn.disabled = true;
            btn.classList.add('disabled');
        } else {
            btn.addEventListener('click', function() {
                showCustomInput(questionGroup, container);
            });
        }

        return btn;
    }

    /**
     * Create the custom input field (hidden by default)
     * @param {Object} questionGroup - Parent question group
     * @param {HTMLElement} container - Container element
     * @returns {HTMLElement} Input container element
     */
    function createCustomInputField(questionGroup, container) {
        var inputDiv = document.createElement('div');
        inputDiv.className = 'question-custom-input hidden';

        var input = document.createElement('input');
        input.type = 'text';
        input.className = 'question-custom-text';
        input.placeholder = 'Tell Claude what you want instead...';

        var submitBtn = document.createElement('button');
        submitBtn.className = 'question-custom-submit';
        submitBtn.textContent = 'Send';

        // Handle submit
        var handleSubmit = function() {
            var text = input.value.trim();
            if (text) {
                handleCustomSubmit(text, questionGroup, container);
            }
        };

        submitBtn.addEventListener('click', handleSubmit);
        input.addEventListener('keypress', function(e) {
            if (e.key === 'Enter') {
                e.preventDefault();
                handleSubmit();
            }
        });

        inputDiv.appendChild(input);
        inputDiv.appendChild(submitBtn);

        return inputDiv;
    }

    /**
     * Show the custom input field
     * @param {Object} questionGroup - Parent question group
     * @param {HTMLElement} container - Container element
     */
    function showCustomInput(questionGroup, container) {
        // Hide buttons, show input
        var buttonsDiv = container.querySelector('.question-group-buttons');
        var inputDiv = container.querySelector('.question-custom-input');

        if (buttonsDiv) buttonsDiv.classList.add('hidden');
        if (inputDiv) {
            inputDiv.classList.remove('hidden');
            var textInput = inputDiv.querySelector('.question-custom-text');
            if (textInput) textInput.focus();
        }
    }

    /**
     * Handle option button click
     * @param {Object} option - Selected option
     * @param {Object} questionGroup - Parent question group
     * @param {HTMLElement} container - Container element
     */
    function handleOptionClick(option, questionGroup, container) {
        // Disable all buttons and highlight selected
        disableButtons(container, option.id);

        // Send selection to Python
        var tabId = State.get('session.activeTabId');
        Bridge.send('optionSelected', {
            tabId: tabId,
            questionId: questionGroup.questionId,
            optionId: option.id,
            optionLabel: option.label
        });
    }

    /**
     * Handle custom input submission
     * @param {string} text - Custom text
     * @param {Object} questionGroup - Parent question group
     * @param {HTMLElement} container - Container element
     */
    function handleCustomSubmit(text, questionGroup, container) {
        // Disable all buttons
        disableButtons(container, 'custom');

        // Replace input with summary
        var inputDiv = container.querySelector('.question-custom-input');
        if (inputDiv) {
            inputDiv.innerHTML = '<div class="question-custom-selected">Custom: ' +
                escapeHtml(truncate(text, 50)) + '</div>';
            inputDiv.classList.remove('hidden');
        }

        // Send to Python
        var tabId = State.get('session.activeTabId');
        Bridge.send('optionSelected', {
            tabId: tabId,
            questionId: questionGroup.questionId,
            optionId: 'custom',
            customText: text
        });
    }

    /**
     * Disable all buttons in a question group
     * @param {HTMLElement} container - Container element
     * @param {string} selectedId - ID of selected option
     */
    function disableButtons(container, selectedId) {
        var buttons = container.querySelectorAll('.question-option-btn');
        for (var i = 0; i < buttons.length; i++) {
            var btn = buttons[i];
            btn.disabled = true;
            btn.classList.add('disabled');

            if (btn.getAttribute('data-option-id') === selectedId) {
                btn.classList.add('selected');
            }
        }
    }

    /**
     * Append options from session data (for tab switch recovery)
     * This is called from Messages.rebuildFromSession when restoring options.
     * @param {Object} optionsData - Options data with questionGroups array or legacy format
     * @param {string|null} selectedId - Pre-selected option ID (legacy)
     */
    function appendOptions(optionsData, selectedId) {
        // Handle question groups format (new)
        if (optionsData.questionGroups && Array.isArray(optionsData.questionGroups)) {
            for (var i = 0; i < optionsData.questionGroups.length; i++) {
                var qg = optionsData.questionGroups[i];
                renderQuestionGroup(qg, qg.selectedId);
            }
            return;
        }

        // Handle single question group (direct)
        if (optionsData.questionId) {
            renderQuestionGroup(optionsData, optionsData.selectedId || selectedId);
            return;
        }

        // Handle legacy format (inline options without question structure)
        if (optionsData.options && Array.isArray(optionsData.options)) {
            var legacyGroup = {
                questionId: optionsData.questionId || 'legacy_' + Date.now(),
                question: optionsData.question || '',
                header: optionsData.header || '',
                options: optionsData.options
            };
            renderQuestionGroup(legacyGroup, optionsData.selectedOptionId || selectedId);
        }
    }

    /**
     * Handle show doom loop options event
     * @param {Object} data - Options data with tabId
     */
    function handleShowDoomLoopOptions(data) {
        if (data && data.options) {
            appendDoomLoopOptions(data, null);
        }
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
            '<p class="exec-intent-message">' + escapeHtml(message) + '</p>' +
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

    /**
     * Escape HTML for safe display
     * @param {string} text - Text to escape
     * @returns {string} Escaped text
     */
    function escapeHtml(text) {
        var div = document.createElement('div');
        div.textContent = text;
        return div.innerHTML;
    }

    /**
     * Truncate text to max length
     * @param {string} text - Text to truncate
     * @param {number} maxLength - Maximum length
     * @returns {string} Truncated text
     */
    function truncate(text, maxLength) {
        if (text.length <= maxLength) return text;
        return text.substring(0, maxLength - 3) + '...';
    }

    // Public API
    return {
        init: init,
        appendOptions: appendOptions,
        appendDoomLoopOptions: appendDoomLoopOptions,
        renderQuestionGroup: renderQuestionGroup
    };
})();

// Export for testing environments
if (typeof module !== 'undefined' && module.exports) {
    module.exports = Options;
}

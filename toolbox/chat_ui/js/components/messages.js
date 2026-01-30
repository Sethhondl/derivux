/**
 * Messages - Chat message display and streaming component
 *
 * Handles rendering of user/assistant messages, streaming updates,
 * and message history management. Fixes the streaming recovery bug
 * by using a recovery flag to prevent double-append on resize.
 */
var Messages = (function() {
    'use strict';

    // DOM element cache
    var historyEl = null;

    // Streaming recovery flag (prevents double-append on resize)
    var _streamingRecoveryInProgress = false;

    /**
     * Initialize the messages component
     */
    function init() {
        historyEl = document.getElementById('message-history');

        // Subscribe to events
        EventBus.on('stream:start', handleStreamStart);
        EventBus.on('stream:chunk', handleStreamChunk);
        EventBus.on('stream:end', handleStreamEnd);
        EventBus.on('message:show', handleShowMessage);
        EventBus.on('message:error', handleShowError);
        EventBus.on('message:image', handleShowImage);

        console.log('Messages: Initialized');
    }

    /**
     * Handle stream start event
     * @param {Object} data - Event data
     */
    function handleStreamStart(data) {
        State.set('chat.isStreaming', true);
        State.set('chat.streamContent', '');
        State.set('chat.streamImages', []);

        startStreaming();
    }

    /**
     * Handle stream chunk event
     * @param {Object} data - Event data with text property
     */
    function handleStreamChunk(data) {
        if (!data || !data.text) return;

        var currentContent = State.get('chat.streamContent', '');
        var newContent = currentContent + data.text;
        State.set('chat.streamContent', newContent);

        appendToStreaming(data.text, newContent);
    }

    /**
     * Handle stream end event
     */
    function handleStreamEnd() {
        finalizeStreaming();

        State.set('chat.isStreaming', false);
        State.set('chat.streamContent', '');
        State.set('chat.streamImages', []);
    }

    /**
     * Handle show message event
     * @param {Object} data - Message data with role and content
     */
    function handleShowMessage(data) {
        if (!data) return;

        if (data.role === 'user') {
            addUserMessage(data.content);
        } else if (data.role === 'assistant') {
            addAssistantMessage(data.content);
        } else if (data.role === 'error') {
            showError(data.content);
        }
    }

    /**
     * Handle show error event
     * @param {Object} data - Error data with message
     */
    function handleShowError(data) {
        if (!data) return;
        showError(data.message);
        State.set('chat.isStreaming', false);
    }

    /**
     * Handle show image event
     * @param {Object} data - Image data
     */
    function handleShowImage(data) {
        if (!data) return;
        appendImageToStreaming(data);

        var images = State.get('chat.streamImages', []).slice();
        images.push(data);
        State.set('chat.streamImages', images);
    }

    /**
     * Add a user message to the chat
     * @param {string} content - Message content
     */
    function addUserMessage(content) {
        if (!historyEl) return;

        // Remove welcome message if present
        var welcome = historyEl.querySelector('.welcome-message');
        if (welcome) {
            welcome.remove();
        }

        var messageDiv = document.createElement('div');
        messageDiv.className = 'message user';

        var contentDiv = document.createElement('div');
        contentDiv.className = 'message-content';
        contentDiv.textContent = content;

        messageDiv.appendChild(contentDiv);
        historyEl.appendChild(messageDiv);

        scrollToBottom();
    }

    /**
     * Add an assistant message to the chat
     * @param {string} content - Message content (markdown)
     */
    function addAssistantMessage(content) {
        if (!historyEl) return;

        var messageDiv = document.createElement('div');
        messageDiv.className = 'message assistant';

        var contentDiv = document.createElement('div');
        contentDiv.className = 'message-content';
        contentDiv.innerHTML = Markdown.parse(content);

        messageDiv.appendChild(contentDiv);
        historyEl.appendChild(messageDiv);

        // Process code blocks for syntax highlighting and auto-execute
        CodeBlocks.processCodeBlocks(messageDiv);

        scrollToBottom();
    }

    /**
     * Start a new streaming message
     */
    function startStreaming() {
        if (!historyEl) return;

        // ALWAYS clear existing streaming message first (fixes multiple streaming divs bug)
        var existing = document.getElementById('streaming-message');
        if (existing) {
            existing.remove();
        }

        var messageDiv = document.createElement('div');
        messageDiv.className = 'message assistant';
        messageDiv.id = 'streaming-message';

        var contentDiv = document.createElement('div');
        contentDiv.className = 'message-content';
        contentDiv.id = 'streaming-content';

        var textDiv = document.createElement('div');
        textDiv.className = 'streaming-text';
        textDiv.id = 'streaming-text';

        // Add streaming cursor
        var cursor = document.createElement('span');
        cursor.className = 'streaming-cursor';
        cursor.id = 'streaming-cursor';
        textDiv.appendChild(cursor);

        contentDiv.appendChild(textDiv);
        messageDiv.appendChild(contentDiv);
        historyEl.appendChild(messageDiv);

        scrollToBottom();
    }

    /**
     * Append text to the streaming message (O(n) optimized)
     * @param {string} chunk - New text chunk
     * @param {string} fullText - Complete accumulated text
     */
    function appendToStreaming(chunk, fullText) {
        var textDiv = document.getElementById('streaming-text');
        if (!textDiv) {
            startStreaming();
            textDiv = document.getElementById('streaming-text');
        }

        if (!textDiv) return;

        // Use incremental markdown parsing
        var currentHtml = textDiv.innerHTML.replace(/<span class="streaming-cursor"><\/span>$/, '');
        var result = Markdown.append(currentHtml, chunk, fullText);

        if (result.mode === 'replace') {
            // Structural change - replace content
            textDiv.innerHTML = result.html + '<span class="streaming-cursor"></span>';
        } else {
            // Plain text - append directly
            textDiv.innerHTML = result.html + '<span class="streaming-cursor"></span>';
        }

        scrollToBottom();
    }

    /**
     * Finalize the streaming message
     */
    function finalizeStreaming() {
        var messageDiv = document.getElementById('streaming-message');
        var contentDiv = document.getElementById('streaming-content');
        var textDiv = document.getElementById('streaming-text');

        if (!messageDiv) return;

        // Remove streaming identifiers
        messageDiv.removeAttribute('id');
        if (contentDiv) contentDiv.removeAttribute('id');

        if (textDiv) {
            textDiv.removeAttribute('id');

            // Remove cursor
            var cursor = textDiv.querySelector('.streaming-cursor');
            if (cursor) cursor.remove();
        }

        // Process code blocks
        CodeBlocks.processCodeBlocks(messageDiv);

        scrollToBottom();
    }

    /**
     * Append image to streaming message
     * @param {Object} imageData - Image data with type, media_type, data
     */
    function appendImageToStreaming(imageData) {
        var contentDiv = document.getElementById('streaming-content');
        var textDiv = document.getElementById('streaming-text');

        if (!contentDiv) return;

        var mediaType = imageData.media_type || 'image/png';
        var base64Data = imageData.data || '';
        var src = 'data:' + mediaType + ';base64,' + base64Data;

        var imageId = 'img-' + Date.now() + '-' + Math.random().toString(36).substr(2, 9);

        var imageContainer = document.createElement('div');
        imageContainer.className = 'message-image-container';
        imageContainer.innerHTML = createImageHTML(imageId, src);

        // Insert before text div
        if (textDiv) {
            contentDiv.insertBefore(imageContainer, textDiv);
        } else {
            contentDiv.appendChild(imageContainer);
        }

        scrollToBottom();
    }

    /**
     * Create HTML for an image with actions
     * @param {string} imageId - Unique image ID
     * @param {string} src - Image source URL
     * @returns {string} HTML string
     */
    function createImageHTML(imageId, src) {
        return '<div class="image-wrapper">' +
            '<img id="' + imageId + '" class="message-image" src="' + src + '" ' +
            'alt="MATLAB Plot" data-action="expand-image" data-image-id="' + imageId + '" />' +
            '<div class="image-actions">' +
            '<button class="image-btn" data-action="expand-image" data-image-id="' + imageId + '" title="Expand">' +
            '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">' +
            '<path d="M15 3h6v6M9 21H3v-6M21 3l-7 7M3 21l7-7"/></svg></button>' +
            '<button class="image-btn" data-action="download-image" data-image-id="' + imageId + '" title="Download">' +
            '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">' +
            '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M7 10l5 5 5-5M12 15V3"/></svg></button>' +
            '</div></div>';
    }

    /**
     * Recover streaming state after window resize
     * @param {Object} tabState - Tab state with streaming info
     */
    function recoverStreamingState(tabState) {
        // Prevent double-append during recovery
        if (_streamingRecoveryInProgress) return;
        _streamingRecoveryInProgress = true;

        try {
            // Clear existing streaming div
            var existing = document.getElementById('streaming-message');
            if (existing) existing.remove();

            if (tabState.isStreaming && tabState.currentStreamMessage) {
                startStreaming();
                var textDiv = document.getElementById('streaming-text');
                if (textDiv) {
                    textDiv.innerHTML = Markdown.parse(tabState.currentStreamMessage) +
                        '<span class="streaming-cursor"></span>';
                }

                // Recover images
                if (tabState.streamImages && tabState.streamImages.length > 0) {
                    for (var i = 0; i < tabState.streamImages.length; i++) {
                        appendImageToStreaming(tabState.streamImages[i]);
                    }
                }
            }
        } finally {
            _streamingRecoveryInProgress = false;
        }
    }

    /**
     * Show error message
     * @param {string} message - Error message
     */
    function showError(message) {
        if (!historyEl) return;

        var errorDiv = document.createElement('div');
        errorDiv.className = 'error-message';
        errorDiv.textContent = message;
        historyEl.appendChild(errorDiv);

        scrollToBottom();
    }

    /**
     * Show welcome message
     */
    function showWelcome() {
        if (!historyEl) return;

        var welcome = document.createElement('div');
        welcome.className = 'welcome-message';
        welcome.innerHTML = '<h2>Welcome to Derivux</h2>' +
            '<p>Ask questions about your MATLAB code, get help with Simulink models, ' +
            'or request code changes.</p>';

        historyEl.appendChild(welcome);
    }

    /**
     * Show interrupted message
     */
    function showInterrupted() {
        if (!historyEl) return;

        var msgDiv = document.createElement('div');
        msgDiv.className = 'system-message interrupted';
        msgDiv.textContent = 'Thought interrupted by user';
        historyEl.appendChild(msgDiv);

        scrollToBottom();
    }

    /**
     * Clear all messages
     */
    function clear() {
        if (!historyEl) return;
        historyEl.innerHTML = '';
    }

    /**
     * Rebuild messages from array
     * @param {Array} messages - Message array
     */
    function rebuildFromMessages(messages) {
        if (!historyEl) return;

        // Deduplicate messages by ID
        var deduped = Storage.deduplicateMessages(messages);

        // Clear and rebuild
        clear();

        for (var i = 0; i < deduped.length; i++) {
            var msg = deduped[i];
            if (msg.role === 'user') {
                addUserMessage(msg.content);
            } else if (msg.role === 'assistant') {
                addAssistantMessage(msg.content);

                // Restore inline options if present
                if (msg.inlineOptions) {
                    Options.appendOptions(msg.inlineOptions, msg.inlineOptions.selectedOptionId);
                }

                // Restore doom loop options if present
                if (msg.doomLoopOptions) {
                    Options.appendDoomLoopOptions(msg.doomLoopOptions, msg.doomLoopOptions.selectedOptionId);
                }
            }
        }
    }

    /**
     * Scroll to bottom of message history
     */
    function scrollToBottom() {
        if (!historyEl) return;
        historyEl.scrollTop = historyEl.scrollHeight;
    }

    /**
     * Scroll to specific position
     * @param {number} position - Scroll position
     */
    function scrollTo(position) {
        if (!historyEl) return;
        historyEl.scrollTop = position;
    }

    /**
     * Get current scroll position
     * @returns {number} Scroll position
     */
    function getScrollPosition() {
        return historyEl ? historyEl.scrollTop : 0;
    }

    // Public API
    return {
        init: init,
        addUserMessage: addUserMessage,
        addAssistantMessage: addAssistantMessage,
        startStreaming: startStreaming,
        appendToStreaming: appendToStreaming,
        finalizeStreaming: finalizeStreaming,
        appendImageToStreaming: appendImageToStreaming,
        recoverStreamingState: recoverStreamingState,
        showError: showError,
        showWelcome: showWelcome,
        showInterrupted: showInterrupted,
        clear: clear,
        rebuildFromMessages: rebuildFromMessages,
        scrollToBottom: scrollToBottom,
        scrollTo: scrollTo,
        getScrollPosition: getScrollPosition
    };
})();

// Export for testing environments
if (typeof module !== 'undefined' && module.exports) {
    module.exports = Messages;
}

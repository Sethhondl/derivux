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

        // Initialize image click handlers via event delegation
        initImageClickHandlers();

        console.log('Messages: Initialized');
    }

    /**
     * Initialize click handlers for image expand/download via event delegation
     */
    function initImageClickHandlers() {
        if (!historyEl) return;

        historyEl.addEventListener('click', function(e) {
            var target = e.target.closest('[data-action]');
            if (!target) return;

            var action = target.dataset.action;
            var imageId = target.dataset.imageId;

            if (action === 'expand-image' && imageId) {
                e.preventDefault();
                expandImage(imageId);
            } else if (action === 'download-image' && imageId) {
                e.preventDefault();
                downloadImage(imageId);
            }
        });

        // Close modal on Escape key
        document.addEventListener('keydown', function(e) {
            if (e.key === 'Escape') {
                closeImageModal();
            }
        });
    }

    /**
     * Expand image in a modal overlay
     * @param {string} imageId - ID of the image to expand
     */
    function expandImage(imageId) {
        var img = document.getElementById(imageId);
        if (!img) return;

        // Get caption from parent figure if present
        var figure = img.closest('.message-figure');
        var caption = '';
        if (figure) {
            var figcaption = figure.querySelector('.image-caption');
            if (figcaption) {
                caption = figcaption.textContent;
            }
        }

        // Create modal
        var modal = document.createElement('div');
        modal.className = 'image-modal';
        modal.id = 'image-modal';

        var modalContent = document.createElement('div');
        modalContent.className = 'image-modal-content';

        var modalImg = document.createElement('img');
        modalImg.src = img.src;
        modalImg.alt = img.alt;

        modalContent.appendChild(modalImg);

        // Add caption if present
        if (caption) {
            var captionDiv = document.createElement('div');
            captionDiv.className = 'image-modal-caption';
            captionDiv.textContent = caption;
            modalContent.appendChild(captionDiv);
        }

        // Add action buttons
        var actions = document.createElement('div');
        actions.className = 'image-modal-actions';
        actions.innerHTML =
            '<button class="modal-btn" data-action="download-modal" data-image-id="' + imageId + '">' +
            '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">' +
            '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M7 10l5 5 5-5M12 15V3"/></svg>' +
            'Download</button>' +
            '<button class="modal-btn" data-action="close-modal">Close</button>';

        modalContent.appendChild(actions);
        modal.appendChild(modalContent);

        // Close on background click
        modal.addEventListener('click', function(e) {
            if (e.target === modal) {
                closeImageModal();
            }
        });

        // Handle modal button clicks
        actions.addEventListener('click', function(e) {
            var btn = e.target.closest('[data-action]');
            if (!btn) return;

            if (btn.dataset.action === 'close-modal') {
                closeImageModal();
            } else if (btn.dataset.action === 'download-modal') {
                downloadImage(btn.dataset.imageId);
            }
        });

        document.body.appendChild(modal);
    }

    /**
     * Close the image modal if open
     */
    function closeImageModal() {
        var modal = document.getElementById('image-modal');
        if (modal) {
            modal.remove();
        }
    }

    /**
     * Download an image
     * @param {string} imageId - ID of the image to download
     */
    function downloadImage(imageId) {
        var img = document.getElementById(imageId);
        if (!img) return;

        // Get caption for filename
        var figure = img.closest('.message-figure');
        var filename = 'figure';
        if (figure) {
            var figcaption = figure.querySelector('.image-caption');
            if (figcaption && figcaption.textContent) {
                // Sanitize caption for filename
                filename = figcaption.textContent
                    .toLowerCase()
                    .replace(/[^a-z0-9]+/g, '_')
                    .replace(/^_|_$/g, '')
                    .substring(0, 50);
            }
        }

        // Create download link
        var link = document.createElement('a');
        link.href = img.src;
        link.download = filename + '.png';
        document.body.appendChild(link);
        link.click();
        document.body.removeChild(link);
    }

    /**
     * Handle stream start event
     * @param {Object} data - Event data
     */
    function handleStreamStart(data) {
        if (typeof Logger !== 'undefined') {
            Logger.debug('Messages', 'stream_start', {
                tabId: SessionManager ? SessionManager.getActiveTabId() : null
            });
        }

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

        // Log at TRACE level (very verbose)
        if (typeof Logger !== 'undefined') {
            Logger.trace('Messages', 'stream_chunk', {
                chunkLength: data.text.length,
                totalLength: newContent.length
            });
        }

        appendToStreaming(data.text, newContent);
    }

    /**
     * Handle stream end event
     */
    function handleStreamEnd() {
        var finalContent = State.get('chat.streamContent', '');

        if (typeof Logger !== 'undefined') {
            Logger.debug('Messages', 'stream_end', {
                finalLength: finalContent.length
            });
            Logger.clearTraceId();  // Clear trace ID when stream ends
        }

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
     * Strip [OPTIONS]...[/OPTIONS] block from content
     * This markup is redundant since options are rendered as buttons separately
     * @param {string} content - Raw content
     * @returns {string} Content with OPTIONS block removed
     */
    function stripOptionsMarkup(content) {
        if (!content) return content;
        return content.replace(/\[OPTIONS\][\s\S]*?\[\/OPTIONS\]/g, '').trim();
    }

    /**
     * Add an assistant message to the chat
     * @param {string} content - Message content (markdown)
     */
    function addAssistantMessage(content) {
        if (!historyEl) return;

        // Strip [OPTIONS] markup - buttons are rendered separately
        var cleanContent = stripOptionsMarkup(content);

        var messageDiv = document.createElement('div');
        messageDiv.className = 'message assistant';

        var contentDiv = document.createElement('div');
        contentDiv.className = 'message-content';
        contentDiv.innerHTML = Markdown.parseHybrid(cleanContent);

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

        // Reset markdown streaming state for new message
        Markdown.resetStreamingState();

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
     * Append text to the streaming message with real-time markdown
     * Uses line-by-line parsing for progressive rendering
     * @param {string} chunk - New text chunk
     * @param {string} fullText - Complete accumulated text
     */
    function appendToStreaming(chunk, fullText) {
        var textDiv = document.getElementById('streaming-text');
        if (!textDiv) {
            // No streaming div exists - this is a new stream
            // Reset content state in case stream:start wasn't received
            State.set('chat.streamContent', chunk);
            State.set('chat.streamImages', []);
            fullText = chunk;  // Use only the new chunk, not accumulated stale content

            startStreaming();
            textDiv = document.getElementById('streaming-text');
        }

        if (!textDiv) return;

        // Use streaming-aware markdown with line-by-line parsing
        var result = Markdown.appendStreaming(fullText);

        // Always replace content (streaming uses full text approach)
        textDiv.innerHTML = result.html + '<span class="streaming-cursor"></span>';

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

            // Use raw accumulated text from State (preserves markdown structure)
            // textContent loses markdown syntax that was already converted to HTML during streaming
            // Fallback to textContent if state is unavailable
            var currentText = State.get('chat.streamContent', '') || textDiv.textContent || '';
            var cleanText = stripOptionsMarkup(currentText);
            // Tool markers get simple styling, prose gets full markdown
            textDiv.innerHTML = Markdown.parseHybrid(cleanText);
        }

        // Process code blocks
        CodeBlocks.processCodeBlocks(messageDiv);

        scrollToBottom();
    }

    /**
     * Append image to streaming message
     * @param {Object} imageData - Image data with type, media_type, data, caption, alt_text, source_tool
     */
    function appendImageToStreaming(imageData) {
        var contentDiv = document.getElementById('streaming-content');
        var textDiv = document.getElementById('streaming-text');

        if (!contentDiv) return;

        var mediaType = imageData.media_type || 'image/png';
        var base64Data = imageData.data || '';
        var src = 'data:' + mediaType + ';base64,' + base64Data;

        var imageId = 'img-' + Date.now() + '-' + Math.random().toString(36).substr(2, 9);

        // Pass metadata to createImageHTML
        var options = {
            caption: imageData.caption || '',
            altText: imageData.alt_text || '',
            sourceTool: imageData.source_tool || ''
        };

        var imageContainer = document.createElement('div');
        imageContainer.className = 'message-image-container';
        imageContainer.innerHTML = createImageHTML(imageId, src, options);

        // Insert before text div
        if (textDiv) {
            contentDiv.insertBefore(imageContainer, textDiv);
        } else {
            contentDiv.appendChild(imageContainer);
        }

        scrollToBottom();
    }

    /**
     * Create HTML for an image with actions and optional figure/caption
     * @param {string} imageId - Unique image ID
     * @param {string} src - Image source URL
     * @param {Object} [options] - Optional metadata
     * @param {string} [options.caption] - Figure caption text
     * @param {string} [options.altText] - Alt text for accessibility
     * @param {string} [options.sourceTool] - Source tool ('matlab_execute' or 'simulink_capture')
     * @returns {string} HTML string
     */
    function createImageHTML(imageId, src, options) {
        options = options || {};
        var altText = options.altText || 'MATLAB Plot';
        var caption = options.caption || '';
        var sourceTool = options.sourceTool || '';

        // Determine figure class based on source tool
        var figureClass = 'message-figure';
        if (sourceTool === 'matlab_execute') {
            figureClass += ' matlab-image';
        } else if (sourceTool === 'simulink_capture') {
            figureClass += ' simulink-image';
        }

        // Build image HTML
        var imageHtml = '<div class="image-wrapper">' +
            '<img id="' + imageId + '" class="message-image" src="' + src + '" ' +
            'alt="' + altText.replace(/"/g, '&quot;') + '" data-action="expand-image" data-image-id="' + imageId + '" />' +
            '<div class="image-actions">' +
            '<button class="image-btn" data-action="expand-image" data-image-id="' + imageId + '" title="Expand">' +
            '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">' +
            '<path d="M15 3h6v6M9 21H3v-6M21 3l-7 7M3 21l7-7"/></svg></button>' +
            '<button class="image-btn" data-action="download-image" data-image-id="' + imageId + '" title="Download">' +
            '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">' +
            '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M7 10l5 5 5-5M12 15V3"/></svg></button>' +
            '</div></div>';

        // If caption is present, wrap in figure element with figcaption
        if (caption) {
            return '<figure class="' + figureClass + '">' +
                imageHtml +
                '<figcaption class="image-caption">' + escapeHtml(caption) + '</figcaption>' +
                '</figure>';
        }

        // No caption - return image with figure wrapper for consistent styling
        return '<figure class="' + figureClass + '">' + imageHtml + '</figure>';
    }

    /**
     * Escape HTML special characters
     * @param {string} text - Text to escape
     * @returns {string} Escaped text
     */
    function escapeHtml(text) {
        var div = document.createElement('div');
        div.textContent = text;
        return div.innerHTML;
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
     * Rebuild messages from session data
     * This is the primary method for rendering messages from Python.
     * Python now stores question groups (options) in messages, so they persist across tab switches.
     * @param {Object} sessionData - Session data with messages array
     */
    function rebuildFromSession(sessionData) {
        if (!historyEl) return;

        var messages = sessionData.messages || [];

        // Clear and rebuild
        clear();

        if (messages.length === 0) {
            showWelcome();
            return;
        }

        for (var i = 0; i < messages.length; i++) {
            var msg = messages[i];
            if (msg.role === 'user') {
                addUserMessage(msg.content);
            } else if (msg.role === 'assistant') {
                addAssistantMessage(msg.content);

                // Render images if present
                if (msg.images && msg.images.length > 0) {
                    for (var j = 0; j < msg.images.length; j++) {
                        renderImage(msg.images[j]);
                    }
                }

                // Render question groups (from Python)
                var qg = msg.questionGroups;
                if (qg && typeof Options !== 'undefined') {
                    // Handle both array and single object (MATLAB 1x1 struct becomes object)
                    var qgArray;
                    if (Array.isArray(qg)) {
                        qgArray = qg;
                    } else if (typeof qg === 'object' && qg !== null && qg.questionId) {
                        // Single question group came as object, wrap in array
                        qgArray = [qg];
                    } else if (typeof qg === 'object' && qg !== null) {
                        // Might be object with numeric keys from cell array serialization
                        qgArray = Object.values(qg);
                    } else {
                        qgArray = [];
                    }

                    for (var k = 0; k < qgArray.length; k++) {
                        var qgItem = qgArray[k];
                        if (qgItem && qgItem.questionId) {
                            Options.renderQuestionGroup(qgItem, qgItem.selectedId);
                        }
                    }
                }

                // Legacy support: Restore inline options if present (old format)
                // This handles messages created before the Python storage migration
                if (msg.inlineOptions && typeof Options !== 'undefined') {
                    Options.appendOptions(msg.inlineOptions, msg.inlineOptions.selectedOptionId);
                }

                // Legacy support: Restore doom loop options if present
                if (msg.doomLoopOptions && typeof Options !== 'undefined') {
                    Options.appendDoomLoopOptions(msg.doomLoopOptions, msg.doomLoopOptions.selectedOptionId);
                }
            }
        }

        // Scroll to saved position or bottom
        if (sessionData.scrollPosition) {
            scrollTo(sessionData.scrollPosition);
        } else {
            scrollToBottom();
        }
    }

    /**
     * Rebuild messages from array (legacy support)
     * @param {Array} messages - Message array
     */
    function rebuildFromMessages(messages) {
        rebuildFromSession({ messages: messages });
    }

    /**
     * Render an image in the message history
     * @param {Object} imageData - Image data with media_type, data/file_path, caption, alt_text, source_tool
     */
    function renderImage(imageData) {
        if (!historyEl) return;

        var lastMessage = historyEl.querySelector('.message.assistant:last-child .message-content');
        if (!lastMessage) return;

        var mediaType = imageData.media_type || 'image/png';
        var src;

        if (imageData.data) {
            // Base64 encoded data
            src = 'data:' + mediaType + ';base64,' + imageData.data;
        } else if (imageData.file_path) {
            // File path (would need to be served)
            src = imageData.file_path;
        } else {
            return;
        }

        var imageId = 'img-' + Date.now() + '-' + Math.random().toString(36).substr(2, 9);

        // Pass metadata to createImageHTML for caption/styling support
        var options = {
            caption: imageData.caption || '',
            altText: imageData.alt_text || '',
            sourceTool: imageData.source_tool || ''
        };

        var imageContainer = document.createElement('div');
        imageContainer.className = 'message-image-container';
        imageContainer.innerHTML = createImageHTML(imageId, src, options);

        lastMessage.appendChild(imageContainer);
    }

    /**
     * Show loading indicator while fetching session data
     */
    function showLoading() {
        if (!historyEl) return;

        clear();

        var loading = document.createElement('div');
        loading.className = 'loading-message';
        loading.innerHTML = '<div class="loading-spinner"></div><span>Loading conversation...</span>';
        historyEl.appendChild(loading);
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
        showLoading: showLoading,
        clear: clear,
        rebuildFromSession: rebuildFromSession,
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

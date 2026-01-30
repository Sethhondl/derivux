/**
 * CodeBlocks - Code block handling with auto-execute support
 *
 * Processes code blocks for syntax highlighting and handles auto-execute
 * functionality. Fixes the auto-execute bug by using State.get('agent.autoExecute')
 * instead of the non-existent ExecutionModeManager.
 */
var CodeBlocks = (function() {
    'use strict';

    // Track auto-executed block IDs to prevent re-execution
    var executedBlocks = new Set();

    /**
     * Initialize the code blocks component
     */
    function init() {
        // Event delegation for code block buttons
        document.addEventListener('click', handleCodeAction);

        // Subscribe to code result events
        EventBus.on('code:result', handleCodeResult);

        console.log('CodeBlocks: Initialized');
    }

    /**
     * Handle click on code block action buttons
     * @param {Event} event - Click event
     */
    function handleCodeAction(event) {
        var button = event.target.closest('[data-action]');
        if (!button) return;

        var action = button.dataset.action;
        var blockId = button.dataset.block;
        var imageId = button.dataset.imageId;

        // Handle image actions
        if (action === 'expand-image' && imageId) {
            expandImage(imageId);
            return;
        }
        if (action === 'download-image' && imageId) {
            downloadImage(imageId);
            return;
        }

        // Handle code block actions
        if (!blockId) return;

        switch (action) {
            case 'copy':
                copyCode(blockId);
                break;
            case 'run':
                runCode(blockId);
                break;
            case 'insert':
                insertCode(blockId);
                break;
        }
    }

    /**
     * Process code blocks in a message element
     * Applies syntax highlighting and triggers auto-execute
     * @param {HTMLElement} messageElement - Message container
     */
    function processCodeBlocks(messageElement) {
        if (!messageElement) return;

        // Apply MATLAB syntax highlighting
        Syntax.highlightAll(messageElement);

        // Auto-execute: check AgentManager state (FIXED - was using ExecutionModeManager)
        if (State.get('agent.autoExecute')) {
            var codeContainers = messageElement.querySelectorAll('.code-block-container[data-lang="matlab"], .code-block-container[data-lang="m"]');

            for (var i = 0; i < codeContainers.length; i++) {
                var container = codeContainers[i];
                var blockId = container.dataset.blockId;

                if (!blockId) continue;

                // Skip if already auto-executed
                if (executedBlocks.has(blockId)) continue;

                // Mark as executed
                executedBlocks.add(blockId);

                // Delay execution to allow UI to settle
                scheduleAutoExecute(blockId, container);
            }
        }
    }

    /**
     * Schedule auto-execution of a code block
     * @param {string} blockId - Block ID
     * @param {HTMLElement} container - Code block container
     */
    function scheduleAutoExecute(blockId, container) {
        setTimeout(function() {
            // Re-check state (user may have toggled)
            if (!State.get('agent.autoExecute')) return;

            var codeElement = document.getElementById(blockId);
            if (!codeElement) return;

            console.log('Auto-executing code block:', blockId);

            var code = codeElement.textContent;
            showLoading(blockId);

            Bridge.runCode(blockId, code);
        }, 500);
    }

    /**
     * Copy code to clipboard
     * @param {string} blockId - Block ID
     */
    function copyCode(blockId) {
        var codeElement = document.getElementById(blockId);
        if (!codeElement) return;

        var code = codeElement.textContent;

        if (navigator.clipboard && navigator.clipboard.writeText) {
            navigator.clipboard.writeText(code).then(function() {
                showCopyFeedback(blockId, true);
            }).catch(function() {
                fallbackCopy(code, blockId);
            });
        } else {
            fallbackCopy(code, blockId);
        }
    }

    /**
     * Fallback copy using textarea
     * @param {string} code - Code to copy
     * @param {string} blockId - Block ID for feedback
     */
    function fallbackCopy(code, blockId) {
        var textarea = document.createElement('textarea');
        textarea.value = code;
        textarea.style.position = 'fixed';
        textarea.style.left = '-9999px';
        document.body.appendChild(textarea);
        textarea.select();

        try {
            document.execCommand('copy');
            showCopyFeedback(blockId, true);
        } catch (err) {
            showCopyFeedback(blockId, false);
        }

        document.body.removeChild(textarea);
    }

    /**
     * Show copy feedback on button
     * @param {string} blockId - Block ID
     * @param {boolean} success - Whether copy succeeded
     */
    function showCopyFeedback(blockId, success) {
        var container = document.querySelector('[data-block-id="' + blockId + '"]');
        if (!container) return;

        var copyBtn = container.querySelector('.copy-btn');
        if (!copyBtn) return;

        var originalText = copyBtn.textContent;
        copyBtn.textContent = success ? 'Copied!' : 'Failed';
        copyBtn.disabled = true;

        setTimeout(function() {
            copyBtn.textContent = originalText;
            copyBtn.disabled = false;
        }, 1500);
    }

    /**
     * Run MATLAB code
     * @param {string} blockId - Block ID
     */
    function runCode(blockId) {
        var codeElement = document.getElementById(blockId);
        if (!codeElement) return;

        var code = codeElement.textContent;

        showLoading(blockId);
        disableRunButton(blockId);

        Bridge.runCode(blockId, code);
    }

    /**
     * Insert code into MATLAB editor
     * @param {string} blockId - Block ID
     */
    function insertCode(blockId) {
        var codeElement = document.getElementById(blockId);
        if (!codeElement) return;

        var code = codeElement.textContent;

        Bridge.insertCode(blockId, code);

        // Show feedback
        var container = document.querySelector('[data-block-id="' + blockId + '"]');
        if (!container) return;

        var insertBtn = container.querySelector('.insert-btn');
        if (!insertBtn) return;

        var originalText = insertBtn.textContent;
        insertBtn.textContent = 'Inserted!';
        insertBtn.disabled = true;

        setTimeout(function() {
            insertBtn.textContent = originalText;
            insertBtn.disabled = false;
        }, 1500);
    }

    /**
     * Show loading indicator for code execution
     * @param {string} blockId - Block ID
     */
    function showLoading(blockId) {
        var container = document.querySelector('[data-block-id="' + blockId + '"]');
        if (!container) return;

        // Remove existing result
        var existingResult = container.querySelector('.code-result');
        if (existingResult) existingResult.remove();

        var loadingDiv = document.createElement('div');
        loadingDiv.className = 'code-loading';
        loadingDiv.id = 'loading-' + blockId;
        loadingDiv.innerHTML = '<div class="code-loading-spinner"></div><span>Executing code...</span>';

        container.appendChild(loadingDiv);
    }

    /**
     * Disable run button during execution
     * @param {string} blockId - Block ID
     */
    function disableRunButton(blockId) {
        var container = document.querySelector('[data-block-id="' + blockId + '"]');
        if (!container) return;

        var runBtn = container.querySelector('.run-btn');
        if (runBtn) {
            runBtn.disabled = true;
            runBtn.textContent = 'Running...';
        }
    }

    /**
     * Handle code execution result
     * @param {Object} data - Result data with blockId, output, success
     */
    function handleCodeResult(data) {
        if (!data || !data.blockId) return;
        showResult(data.blockId, data.output, !data.success);
    }

    /**
     * Show code execution result
     * @param {string} blockId - Block ID
     * @param {string} result - Result or error message
     * @param {boolean} isError - Whether this is an error
     */
    function showResult(blockId, result, isError) {
        var container = document.querySelector('[data-block-id="' + blockId + '"]');
        if (!container) return;

        // Remove loading indicator
        var loading = document.getElementById('loading-' + blockId);
        if (loading) loading.remove();

        // Remove existing result
        var existingResult = container.querySelector('.code-result');
        if (existingResult) existingResult.remove();

        // Reset run button
        var runBtn = container.querySelector('.run-btn');
        if (runBtn) {
            runBtn.disabled = false;
            runBtn.textContent = 'Run';
        }

        // Create result display
        var resultDiv = document.createElement('div');
        resultDiv.className = 'code-result';

        var headerClass = isError ? 'error' : 'success';
        var headerText = isError ? 'Error' : 'Output';
        var icon = isError ? '&#x2717;' : '&#x2713;';

        // Escape HTML in result
        var escapedResult = Markdown.escapeHtml(result) || '(no output)';

        resultDiv.innerHTML = '<div class="code-result-header ' + headerClass + '">' +
            icon + ' ' + headerText + '</div>' +
            '<div class="code-result-content' + (isError ? ' error' : '') + '">' +
            escapedResult + '</div>';

        container.appendChild(resultDiv);
        Messages.scrollToBottom();
    }

    /**
     * Expand image in modal
     * @param {string} imageId - Image element ID
     */
    function expandImage(imageId) {
        var img = document.getElementById(imageId);
        if (!img) return;

        var modal = document.createElement('div');
        modal.className = 'image-modal';

        modal.innerHTML = '<div class="image-modal-content">' +
            '<img src="' + img.src + '" alt="MATLAB Plot (Expanded)" />' +
            '<div class="image-modal-actions">' +
            '<button class="modal-btn" data-action="download-modal-image" data-image-id="' + imageId + '">' +
            '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">' +
            '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M7 10l5 5 5-5M12 15V3"/></svg> Download</button>' +
            '<button class="modal-btn" data-action="close-modal">' +
            '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">' +
            '<line x1="18" y1="6" x2="6" y2="18"></line><line x1="6" y1="6" x2="18" y2="18"></line></svg> Close</button>' +
            '</div></div>';

        // Click handlers
        modal.addEventListener('click', function(e) {
            if (e.target === modal || e.target.closest('[data-action="close-modal"]')) {
                modal.remove();
            }
            if (e.target.closest('[data-action="download-modal-image"]')) {
                downloadImage(imageId);
            }
        });

        // ESC to close
        var escHandler = function(e) {
            if (e.key === 'Escape') {
                modal.remove();
                document.removeEventListener('keydown', escHandler);
            }
        };
        document.addEventListener('keydown', escHandler);

        document.body.appendChild(modal);
    }

    /**
     * Download an image
     * @param {string} imageId - Image element ID
     */
    function downloadImage(imageId) {
        var img = document.getElementById(imageId);
        if (!img) return;

        var link = document.createElement('a');
        link.href = img.src;
        link.download = 'matlab_plot.png';
        document.body.appendChild(link);
        link.click();
        document.body.removeChild(link);
    }

    /**
     * Clear all results and loading indicators
     */
    function clearResults() {
        var results = document.querySelectorAll('.code-result');
        for (var i = 0; i < results.length; i++) {
            results[i].remove();
        }

        var loadings = document.querySelectorAll('.code-loading');
        for (var j = 0; j < loadings.length; j++) {
            loadings[j].remove();
        }
    }

    /**
     * Clear the executed blocks tracking
     */
    function clearExecutedBlocks() {
        executedBlocks.clear();
    }

    // Public API
    return {
        init: init,
        processCodeBlocks: processCodeBlocks,
        copyCode: copyCode,
        runCode: runCode,
        insertCode: insertCode,
        showResult: showResult,
        expandImage: expandImage,
        downloadImage: downloadImage,
        clearResults: clearResults,
        clearExecutedBlocks: clearExecutedBlocks
    };
})();

// Export for testing environments
if (typeof module !== 'undefined' && module.exports) {
    module.exports = CodeBlocks;
}

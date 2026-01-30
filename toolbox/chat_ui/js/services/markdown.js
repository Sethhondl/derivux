/**
 * Markdown - Incremental markdown parser with O(n) streaming optimization
 *
 * Provides full parsing and incremental append mode for efficient streaming.
 * During streaming, plain text chunks are appended directly (O(1)), while
 * structural changes trigger a full reparse (O(n)).
 */
var Markdown = (function() {
    'use strict';

    // Block ID counter for code blocks
    var blockIdCounter = 0;

    /**
     * Reset block ID counter (call when starting new message)
     */
    function resetBlockIds() {
        blockIdCounter = 0;
    }

    /**
     * Generate unique block ID
     * @returns {string} Block ID
     */
    function generateBlockId() {
        blockIdCounter++;
        return 'code-block-' + blockIdCounter;
    }

    /**
     * Escape HTML characters
     * @param {string} text - Raw text
     * @returns {string} Escaped text
     */
    function escapeHtml(text) {
        if (!text) return '';
        return text
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;');
    }

    /**
     * Create HTML for a code block with action buttons
     * @param {string} code - Code content (unescaped)
     * @param {string} language - Language identifier
     * @param {string} blockId - Unique block ID
     * @returns {string} HTML string
     */
    function createCodeBlockHTML(code, language, blockId) {
        var lang = (language || 'plaintext').toLowerCase();
        var isMatlab = lang === 'matlab' || lang === 'm';

        // Build action buttons
        var actions;
        if (isMatlab) {
            actions =
                '<button class="copy-btn" data-action="copy" data-block="' + blockId + '">Copy</button>' +
                '<button class="run-btn" data-action="run" data-block="' + blockId + '">Run</button>' +
                '<button class="insert-btn" data-action="insert" data-block="' + blockId + '">Insert</button>';
        } else {
            actions = '<button class="copy-btn" data-action="copy" data-block="' + blockId + '">Copy</button>';
        }

        // Escape code for display
        var escapedCode = escapeHtml(code);

        return '<div class="code-block-container" data-block-id="' + blockId + '" data-lang="' + lang + '">' +
            '<div class="code-header">' +
            '<span class="language-label">' + escapeHtml(language || 'plaintext') + '</span>' +
            '<div class="code-actions">' + actions + '</div>' +
            '</div>' +
            '<pre><code id="' + blockId + '" class="language-' + lang + '">' + escapedCode + '</code></pre>' +
            '</div>';
    }

    /**
     * Parse markdown to HTML
     * Handles code blocks, inline formatting, headers, lists
     * @param {string} text - Markdown text
     * @returns {string} HTML
     */
    function parse(text) {
        if (!text) return '';

        // Reset block IDs for this parse
        resetBlockIds();

        // 1. Extract code blocks FIRST (before HTML escaping)
        var codeBlocks = [];
        var processedText = text.replace(/```(\w*)\n([\s\S]*?)```/g, function(match, lang, code) {
            var blockId = generateBlockId();
            var placeholder = '__CODEBLOCK_' + codeBlocks.length + '__';
            codeBlocks.push({
                placeholder: placeholder,
                html: createCodeBlockHTML(code.trim(), lang || 'plaintext', blockId)
            });
            return placeholder;
        });

        // 2. Escape HTML in remaining text
        var html = escapeHtml(processedText);

        // 3. Inline code (`code`)
        html = html.replace(/`([^`]+)`/g, '<code>$1</code>');

        // 4. Bold (**text**)
        html = html.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');

        // 5. Italic (*text*)
        html = html.replace(/\*([^*]+)\*/g, '<em>$1</em>');

        // 6. Headers
        html = html.replace(/^### (.+)$/gm, '<h3>$1</h3>');
        html = html.replace(/^## (.+)$/gm, '<h2>$1</h2>');
        html = html.replace(/^# (.+)$/gm, '<h1>$1</h1>');

        // 7. Bullet lists
        html = html.replace(/^- (.+)$/gm, '<li>$1</li>');
        html = html.replace(/(<li>.*<\/li>\n?)+/g, '<ul>$&</ul>');

        // 8. Paragraphs
        html = html.replace(/\n\n/g, '</p><p>');
        html = '<p>' + html + '</p>';

        // 9. Clean up empty/nested paragraphs
        html = html.replace(/<p><\/p>/g, '');
        html = html.replace(/<p>(<h[123]>)/g, '$1');
        html = html.replace(/(<\/h[123]>)<\/p>/g, '$1');
        html = html.replace(/<p>(<ul>)/g, '$1');
        html = html.replace(/(<\/ul>)<\/p>/g, '$1');
        html = html.replace(/<p>(<div)/g, '$1');
        html = html.replace(/(\/div>)<\/p>/g, '$1');
        html = html.replace(/<p>(__CODEBLOCK)/g, '$1');
        html = html.replace(/(__)<\/p>/g, '$1');

        // 10. Restore code blocks
        for (var i = 0; i < codeBlocks.length; i++) {
            html = html.replace(codeBlocks[i].placeholder, codeBlocks[i].html);
        }

        return html;
    }

    /**
     * Check if chunk contains structural markdown
     * @param {string} chunk - Text chunk
     * @returns {boolean} True if structural
     */
    function isStructural(chunk) {
        // Code fence
        if (/```/.test(chunk)) return true;
        // Header
        if (/^#{1,3}\s/.test(chunk)) return true;
        // List item
        if (/^[-*]\s/.test(chunk)) return true;
        // Double newline (paragraph break)
        if (/\n\n/.test(chunk)) return true;
        return false;
    }

    /**
     * Incremental append for streaming
     * Returns either an append operation (O(1)) or replace (O(n))
     * @param {string} existingHtml - Current HTML content
     * @param {string} chunk - New text chunk
     * @param {string} fullText - Complete accumulated text
     * @returns {Object} { html: string, mode: 'append'|'replace' }
     */
    function append(existingHtml, chunk, fullText) {
        // If chunk contains structural elements, do full reparse
        if (isStructural(chunk)) {
            return {
                html: parse(fullText),
                mode: 'replace'
            };
        }

        // Plain text: escape and append (O(1))
        return {
            html: existingHtml + escapeHtml(chunk),
            mode: 'append'
        };
    }

    /**
     * Extract plain text from markdown (for search, etc.)
     * @param {string} markdown - Markdown text
     * @returns {string} Plain text
     */
    function toPlainText(markdown) {
        if (!markdown) return '';

        return markdown
            // Remove code blocks
            .replace(/```[\s\S]*?```/g, '')
            // Remove inline code
            .replace(/`[^`]+`/g, '')
            // Remove bold/italic
            .replace(/\*\*([^*]+)\*\*/g, '$1')
            .replace(/\*([^*]+)\*/g, '$1')
            // Remove headers
            .replace(/^#{1,3}\s/gm, '')
            // Remove list markers
            .replace(/^[-*]\s/gm, '')
            // Collapse whitespace
            .replace(/\s+/g, ' ')
            .trim();
    }

    // Public API
    return {
        parse: parse,
        append: append,
        escapeHtml: escapeHtml,
        createCodeBlockHTML: createCodeBlockHTML,
        toPlainText: toPlainText,
        resetBlockIds: resetBlockIds
    };
})();

// Export for testing environments
if (typeof module !== 'undefined' && module.exports) {
    module.exports = Markdown;
}

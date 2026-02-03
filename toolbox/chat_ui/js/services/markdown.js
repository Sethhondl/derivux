/**
 * Markdown - Incremental markdown parser with real-time streaming
 *
 * Provides full parsing and line-by-line streaming for progressive rendering.
 * During streaming, complete lines are parsed with full markdown while the
 * pending (incomplete) line is escaped to avoid broken formatting.
 */
var Markdown = (function() {
    'use strict';

    // Block ID counter for code blocks
    var blockIdCounter = 0;

    // Track if we're inside an unclosed code block during streaming
    var _inCodeBlock = false;

    // Incremental streaming state
    var _streamState = {
        processedLength: 0,      // How much text we've fully processed
        lastCompleteLineEnd: 0,  // Index of last complete line boundary
        pendingHtml: ''          // HTML for the pending (incomplete) line
    };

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
     * Incremental append for streaming (legacy - kept for compatibility)
     * Returns either an append operation (O(1)) or replace (O(n))
     * @param {string} existingHtml - Current HTML content
     * @param {string} chunk - New text chunk
     * @param {string} fullText - Complete accumulated text
     * @returns {Object} { html: string, mode: 'append'|'replace' }
     * @deprecated Use appendStreaming() for real-time markdown rendering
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
     * Update code block state by counting fence markers
     * Odd count means we're inside an unclosed code block
     * @param {string} text - Full accumulated text
     */
    function updateCodeBlockState(text) {
        var fences = (text.match(/```/g) || []).length;
        _inCodeBlock = (fences % 2 === 1);
    }

    /**
     * Reset streaming state (call when starting new message)
     */
    function resetStreamingState() {
        _inCodeBlock = false;
        _streamState = {
            processedLength: 0,
            lastCompleteLineEnd: 0,
            pendingHtml: ''
        };
    }

    /**
     * Parse only inline markdown (bold, italic, inline code)
     * Used for pending lines where we don't want block-level formatting
     * @param {string} text - Text to parse
     * @returns {string} HTML with inline formatting
     */
    function parseInline(text) {
        if (!text) return '';

        var html = escapeHtml(text);

        // Inline code (`code`)
        html = html.replace(/`([^`]+)`/g, '<code>$1</code>');

        // Bold (**text**)
        html = html.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');

        // Italic (*text*)
        html = html.replace(/\*([^*]+)\*/g, '<em>$1</em>');

        return html;
    }

    /**
     * Parse a text section with streaming logic (line-by-line)
     * @param {string} text - Text section to parse
     * @returns {string} HTML
     */
    function parseStreamingSection(text) {
        if (!text) return '';

        updateCodeBlockState(text);

        // Inside unclosed code block - escape only, wait for close
        if (_inCodeBlock) {
            var codeHtml = escapeHtml(text);
            codeHtml = codeHtml.replace(/^```(\w*)\n/gm, function(match, lang) {
                return '<div class="code-block-streaming"><span class="language-label-streaming">' +
                    escapeHtml(lang || 'code') + '</span>\n';
            });
            return codeHtml;
        }

        // Find the last newline to split complete vs pending lines
        var lastNewline = text.lastIndexOf('\n');

        if (lastNewline === -1) {
            // No complete lines yet - apply inline markdown only
            return parseInline(text);
        }

        // Split into complete lines and pending line
        var completeLines = text.substring(0, lastNewline + 1);
        var pendingLine = text.substring(lastNewline + 1);

        // Parse complete lines with full markdown
        var parsedHtml = parse(completeLines);

        // Append pending line with inline markdown only (no block-level)
        if (pendingLine) {
            parsedHtml += '<span class="pending-line">' + parseInline(pendingLine) + '</span>';
        }

        return parsedHtml;
    }

    /**
     * Streaming-aware markdown append with line-by-line parsing
     * Parses complete lines with full markdown, keeps pending line as plain text
     * Also handles tool markers with immediate styling
     * @param {string} fullText - Complete accumulated text
     * @returns {Object} { html: string, mode: 'replace' }
     */
    function appendStreaming(fullText) {
        if (!fullText) {
            return { html: '', mode: 'replace' };
        }

        // Handle tool markers with immediate styling (same as parseHybrid)
        if (hasToolMarkers(fullText)) {
            var parts = splitByToolMarkers(fullText);
            var html = '';

            for (var i = 0; i < parts.length; i++) {
                var part = parts[i];
                if (part.type === 'tool') {
                    // Style tool markers immediately
                    html += '<div class="tool-indicator">' + escapeHtml(part.text) + '</div>';
                } else {
                    // Parse prose with streaming logic
                    html += parseStreamingSection(part.text);
                }
            }

            return { html: html, mode: 'replace' };
        }

        // No tool markers - use regular streaming parse
        return { html: parseStreamingSection(fullText), mode: 'replace' };
    }

    /**
     * Incremental streaming append - only parses NEW content
     * Much more efficient than re-parsing full text on every chunk
     * @param {string} fullText - Complete accumulated text
     * @param {string} newChunk - Just the new chunk (optional, for optimization)
     * @returns {Object} { html: string, newHtml: string, mode: 'append'|'replace' }
     */
    function appendStreamingIncremental(fullText, newChunk) {
        if (!fullText) {
            return { html: '', newHtml: '', mode: 'replace' };
        }

        // If text contains tool markers or code blocks, fall back to full re-parse
        // These require context-aware parsing that's hard to do incrementally
        if (hasToolMarkers(fullText) || /```/.test(fullText)) {
            var result = appendStreaming(fullText);
            return {
                html: result.html,
                newHtml: result.html,
                mode: 'replace'
            };
        }

        // Find the last complete line boundary
        var lastNewline = fullText.lastIndexOf('\n');

        if (lastNewline === -1) {
            // No complete lines - just inline parse the whole thing
            var inlineHtml = parseInline(fullText);
            return {
                html: '<span class="pending-line">' + inlineHtml + '</span>',
                newHtml: inlineHtml,
                mode: 'replace'  // Must replace since it's all pending
            };
        }

        // Check if we have new complete lines since last parse
        if (lastNewline > _streamState.lastCompleteLineEnd) {
            // New complete lines available
            var completeLines = fullText.substring(0, lastNewline + 1);
            var pendingLine = fullText.substring(lastNewline + 1);

            // Parse only the NEW complete lines (optimization)
            var newCompleteLines = fullText.substring(_streamState.lastCompleteLineEnd, lastNewline + 1);
            var newCompleteParsed = '';

            if (newCompleteLines.trim()) {
                newCompleteParsed = parse(newCompleteLines);
            }

            // Update state
            _streamState.lastCompleteLineEnd = lastNewline + 1;

            // Build pending line HTML
            var pendingHtml = '';
            if (pendingLine) {
                pendingHtml = '<span class="pending-line">' + parseInline(pendingLine) + '</span>';
            }

            // For complete lines, we return the parsed HTML plus pending
            var fullHtml = parse(completeLines) + pendingHtml;

            return {
                html: fullHtml,
                newHtml: newCompleteParsed,
                mode: newCompleteParsed ? 'append' : 'replace'
            };
        } else {
            // Only pending line changed - just update that part
            var pendingText = fullText.substring(lastNewline + 1);
            var pendingParsed = parseInline(pendingText);

            return {
                html: parse(fullText.substring(0, lastNewline + 1)) +
                    '<span class="pending-line">' + pendingParsed + '</span>',
                newHtml: pendingParsed,
                mode: 'pending-only'  // Special mode: only pending line changed
            };
        }
    }

    // Pattern for tool call markers
    var TOOL_MARKER_PATTERN = /\[Using tool: [^\]]+\]/;

    /**
     * Check if text contains tool call markers
     * @param {string} text - Text to check
     * @returns {boolean} True if contains tool markers
     */
    function hasToolMarkers(text) {
        return TOOL_MARKER_PATTERN.test(text);
    }

    /**
     * Split text into tool markers and prose sections
     * Returns array of {type: 'tool'|'prose', text: string}
     * @param {string} text - Text to split
     * @returns {Array} Array of parts with type and text
     */
    function splitByToolMarkers(text) {
        var parts = [];
        var pattern = /(\[Using tool: [^\]]+\])/g;
        var lastIndex = 0;
        var match;

        while ((match = pattern.exec(text)) !== null) {
            // Add prose before this marker
            if (match.index > lastIndex) {
                var prose = text.slice(lastIndex, match.index);
                if (prose.trim()) {
                    parts.push({ type: 'prose', text: prose });
                }
            }
            // Add the tool marker
            parts.push({ type: 'tool', text: match[1] });
            lastIndex = pattern.lastIndex;
        }

        // Add remaining prose
        if (lastIndex < text.length) {
            var remaining = text.slice(lastIndex);
            if (remaining.trim()) {
                parts.push({ type: 'prose', text: remaining });
            }
        }

        return parts;
    }

    /**
     * Parse with tool marker awareness
     * Tool markers get simple styling, prose gets full markdown
     * @param {string} text - Markdown text with possible tool markers
     * @returns {string} HTML with tool indicators styled differently
     */
    function parseHybrid(text) {
        if (!text) return '';

        // If no tool markers, use regular parse
        if (!hasToolMarkers(text)) {
            return parse(text);
        }

        var parts = splitByToolMarkers(text);
        var html = '';

        for (var i = 0; i < parts.length; i++) {
            var part = parts[i];
            if (part.type === 'tool') {
                // Simple styling for tool markers - no markdown parsing
                html += '<div class="tool-indicator">' + escapeHtml(part.text) + '</div>';
            } else {
                // Full markdown for prose
                html += parse(part.text);
            }
        }

        return html;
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
        parseHybrid: parseHybrid,
        parseInline: parseInline,
        splitByToolMarkers: splitByToolMarkers,
        append: append,
        appendStreaming: appendStreaming,
        appendStreamingIncremental: appendStreamingIncremental,
        escapeHtml: escapeHtml,
        createCodeBlockHTML: createCodeBlockHTML,
        toPlainText: toPlainText,
        resetBlockIds: resetBlockIds,
        resetStreamingState: resetStreamingState
    };
})();

// Export for testing environments
if (typeof module !== 'undefined' && module.exports) {
    module.exports = Markdown;
}

/**
 * Syntax - MATLAB syntax highlighting service
 *
 * Provides syntax highlighting for MATLAB code blocks.
 * Extracted into its own service for maintainability and potential
 * future support for additional languages.
 */
var Syntax = (function() {
    'use strict';

    // MATLAB keywords
    var KEYWORDS = [
        'function', 'end', 'if', 'else', 'elseif', 'for', 'while',
        'switch', 'case', 'otherwise', 'try', 'catch', 'return',
        'break', 'continue', 'global', 'persistent', 'classdef',
        'properties', 'methods', 'events', 'enumeration', 'arguments'
    ];

    // Common MATLAB built-in functions
    var BUILTINS = [
        // Plotting
        'plot', 'figure', 'hold', 'xlabel', 'ylabel', 'title', 'legend',
        'subplot', 'scatter', 'bar', 'histogram', 'surf', 'mesh', 'contour',
        'imagesc', 'colorbar', 'axis', 'grid', 'xlim', 'ylim', 'zlim',
        // I/O
        'disp', 'fprintf', 'sprintf', 'input', 'load', 'save', 'fopen',
        'fclose', 'fread', 'fwrite', 'fscanf', 'textscan',
        // Arrays
        'length', 'size', 'numel', 'zeros', 'ones', 'eye', 'linspace',
        'logspace', 'reshape', 'transpose', 'repmat', 'cat', 'find',
        // Math
        'mean', 'std', 'var', 'max', 'min', 'sum', 'prod', 'cumsum',
        'diff', 'sqrt', 'abs', 'sin', 'cos', 'tan', 'asin', 'acos',
        'atan', 'atan2', 'exp', 'log', 'log10', 'log2', 'power', 'mod',
        'floor', 'ceil', 'round', 'fix', 'sign', 'real', 'imag', 'conj',
        // Linear algebra
        'inv', 'det', 'eig', 'svd', 'norm', 'rank', 'trace', 'lu', 'qr',
        'chol', 'pinv', 'null', 'orth', 'dot', 'cross',
        // Control flow helpers
        'error', 'warning', 'assert', 'exist', 'isa', 'class', 'isnumeric',
        'ischar', 'isstring', 'iscell', 'isstruct', 'islogical', 'isempty',
        'isnan', 'isinf', 'isfinite', 'isreal',
        // Simulink (common)
        'sim', 'simout', 'get_param', 'set_param', 'add_block', 'add_line',
        'open_system', 'close_system', 'save_system', 'new_system'
    ];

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
     * Highlight MATLAB code
     * @param {string} code - Raw MATLAB code (not HTML escaped)
     * @returns {string} HTML with syntax highlighting spans
     */
    function highlightMatlab(code) {
        if (!code) return '';

        // Escape HTML first
        var html = escapeHtml(code);

        // Comments (% to end of line)
        // Use unquoted class to prevent string regex from matching
        html = html.replace(/(%.*)$/gm, '<span class=hljs-comment>$1</span>');

        // Strings (single and double quoted)
        html = html.replace(/'([^']*?)'/g, '<span class=hljs-string>\'$1\'</span>');
        html = html.replace(/"([^"]*?)"/g, '<span class=hljs-string>"$1"</span>');

        // Numbers (including scientific notation)
        html = html.replace(/\b(\d+\.?\d*([eE][+-]?\d+)?)\b/g, '<span class=hljs-number>$1</span>');

        // Keywords
        for (var i = 0; i < KEYWORDS.length; i++) {
            var kw = KEYWORDS[i];
            var regex = new RegExp('\\b(' + kw + ')\\b', 'g');
            html = html.replace(regex, '<span class=hljs-keyword>$1</span>');
        }

        // Built-in functions
        for (var j = 0; j < BUILTINS.length; j++) {
            var fn = BUILTINS[j];
            var fnRegex = new RegExp('\\b(' + fn + ')\\b', 'g');
            html = html.replace(fnRegex, '<span class=hljs-built_in>$1</span>');
        }

        return html;
    }

    /**
     * Apply syntax highlighting to a code element
     * @param {HTMLElement} codeElement - Code element to highlight
     */
    function highlightElement(codeElement) {
        if (!codeElement) return;

        // Get raw text (textContent decodes HTML entities)
        var code = codeElement.textContent;

        // Apply highlighting
        codeElement.innerHTML = highlightMatlab(code);
    }

    /**
     * Apply syntax highlighting to all MATLAB code blocks in an element
     * @param {HTMLElement} container - Container element
     */
    function highlightAll(container) {
        if (!container) return;

        var codeBlocks = container.querySelectorAll('code.language-matlab, code.language-m');
        for (var i = 0; i < codeBlocks.length; i++) {
            highlightElement(codeBlocks[i]);
        }
    }

    /**
     * Get supported languages
     * @returns {Array} Language identifiers
     */
    function getSupportedLanguages() {
        return ['matlab', 'm'];
    }

    /**
     * Check if a language is supported for highlighting
     * @param {string} language - Language identifier
     * @returns {boolean}
     */
    function isSupported(language) {
        if (!language) return false;
        var lang = language.toLowerCase();
        return lang === 'matlab' || lang === 'm';
    }

    // Public API
    return {
        highlightMatlab: highlightMatlab,
        highlightElement: highlightElement,
        highlightAll: highlightAll,
        getSupportedLanguages: getSupportedLanguages,
        isSupported: isSupported,
        KEYWORDS: KEYWORDS,
        BUILTINS: BUILTINS
    };
})();

// Export for testing environments
if (typeof module !== 'undefined' && module.exports) {
    module.exports = Syntax;
}

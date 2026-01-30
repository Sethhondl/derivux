/**
 * Derivux MATLAB Integration - Main JavaScript Entry Point
 *
 * This file implements the required setup() function for MATLAB's uihtml component.
 * It serves as a minimal bootstrap that delegates to App for actual initialization.
 */

/**
 * Required setup function called by MATLAB's uihtml component
 * @param {Object} htmlComponent - The MATLAB HTML component interface
 */
function setup(htmlComponent) {
    try {
        // Store global reference for debugging
        window.matlabBridge = htmlComponent;

        // Initialize the application
        App.init(htmlComponent);

    } catch (err) {
        // Log any setup errors - helps debug MATLAB uihtml warnings
        console.error('setup() error:', err.message, err.stack);
    }
}

function success = restartEngine()
    %RESTARTENGINE Restart just the MATLAB execution subprocess
    %
    %   success = derivux.restartEngine()
    %
    %   Use this when the agent can't execute MATLAB code (shows "connection
    %   isn't working" message). This kills and restarts the background
    %   Python subprocess that communicates with MATLAB, without restarting
    %   the entire Derivux application.
    %
    %   This is faster than derivux.restart() and preserves your chat history.
    %
    %   Returns:
    %       success - true if the subprocess was successfully restarted
    %
    %   Example:
    %       % When agent shows "MATLAB connection isn't working":
    %       derivux.restartEngine()
    %       % Then try your command again
    %
    %   See also: derivux.restart, derivux.launch

    % Get the global DerivuxApp instance
    app = derivux.DerivuxApp.getInstance();

    if isempty(app) || ~isvalid(app)
        error('derivux:restartEngine:notRunning', ...
            'Derivux is not running. Call derivux.launch() first.');
    end

    % Get the Python bridge
    bridge = app.getPythonBridge();

    if isempty(bridge)
        error('derivux:restartEngine:noBridge', ...
            'Python bridge not initialized.');
    end

    % Call the restart method
    fprintf('Restarting MATLAB execution subprocess...\n');
    success = bridge.restart_engine();

    if success
        fprintf('✓ Subprocess restarted successfully. Try your command again.\n');
    else
        fprintf('✗ Failed to restart subprocess. Try derivux.restart() or restart MATLAB.\n');
    end
end

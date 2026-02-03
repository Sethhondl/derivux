function restart()
%RESTART Restart Derivux without restarting MATLAB
%
%   DERIVUX.RESTART() closes the current Derivux session, reloads
%   Python modules, and launches a fresh instance.
%
%   This is useful when:
%   - Python code has been modified and needs reloading
%   - The session state needs to be completely reset
%   - You encounter module import errors after clear classes
%
%   Example:
%       derivux.restart()
%
%   See also: derivux.launch, derivux.DerivuxApp

    % Step 1: Close existing Derivux window if open
    fig = findall(0, 'Type', 'figure', 'Name', 'Derivux');
    if ~isempty(fig)
        delete(fig);
    end

    % Step 2: Clear the singleton instance (force recreation on next launch)
    clear derivux.DerivuxApp

    % Step 3: Reload Python derivux module to clear cached state
    try
        py.importlib.invalidate_caches();
        mod = py.importlib.import_module('derivux');
        py.importlib.reload(mod);
    catch ME
        warning('derivux:restart:pythonReload', ...
            'Could not reload Python module: %s', ME.message);
    end

    % Step 4: Relaunch
    derivux.launch();
end

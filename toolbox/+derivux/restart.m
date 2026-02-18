function restart()
%RESTART Nuclear restart of Derivux without restarting MATLAB
%
%   DERIVUX.RESTART() performs a complete reset:
%   - Closes the Derivux window
%   - Purges ALL derivux.* Python modules from sys.modules
%   - Clears all MATLAB class definitions in the derivux package
%   - Refreshes the MATLAB path cache
%   - Launches a fresh instance
%
%   This guarantees that any code changes (Python or MATLAB) will
%   take effect without needing to restart MATLAB.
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

    % Step 2: Nuclear purge of ALL derivux Python modules from sys.modules
    % This forces a completely fresh import on next use
    try
        py.importlib.invalidate_caches();

        % Get all loaded module names
        sysModules = py.sys.modules;
        moduleNames = cell(py.list(sysModules.keys()));

        % Find and remove all derivux.* modules
        for i = 1:numel(moduleNames)
            modName = string(moduleNames{i});
            if startsWith(modName, "derivux")
                try
                    sysModules.__delitem__(moduleNames{i});
                catch
                    % Module may have already been removed as a side effect
                end
            end
        end

        % Also invalidate any cached .pyc files
        py.importlib.invalidate_caches();
    catch ME
        warning('derivux:restart:pythonPurge', ...
            'Could not purge Python modules: %s', ME.message);
    end

    % Step 3: Clear ALL MATLAB class definitions in the derivux package
    % This ensures MATLAB reloads class definitions from disk
    clear classes %#ok<CLCLS>

    % Step 4: Refresh MATLAB path cache to pick up any new/moved files
    rehash toolboxcache

    % Step 5: Small pause to let filesystem and caches settle
    pause(0.1);

    % Step 6: Relaunch with fresh imports
    derivux.launch();
end

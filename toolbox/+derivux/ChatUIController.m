classdef ChatUIController < handle
    %CHATUICONTROLLER Manages the chat UI and bridges JavaScript/MATLAB communication
    %
    %   This class creates and manages the chat interface using an embedded
    %   HTML webview, handling bidirectional communication between the UI and MATLAB.
    %   Core logic (Claude communication, agents) is handled by Python.
    %
    %   Example:
    %       controller = derivux.ChatUIController(parentFigure, bridge);

    properties (Access = public)
        SimulinkBridge      % Reference to SimulinkBridge for model context
        GitProvider         % Reference to GitContextProvider
    end

    properties (Access = private)
        ParentFigure        % uifigure containing the UI
        PythonBridge        % Python MatlabBridge instance
        CodeExecutor        % Reference to CodeExecutor (MATLAB-side)
        WorkspaceProvider   % Reference to WorkspaceContextProvider
        HTMLComponent       % uihtml component
        IsReady = false     % Whether UI has initialized
        PollingTimer        % Timer for polling async responses
        Logger              % Logging instance

        % State (Note: Messages are stored in Python, not MATLAB)
        IsStreaming = false % Whether currently streaming
        CurrentStreamText = '' % Accumulated text during streaming (for JS display)
        CurrentTraceId = '' % Trace ID for correlating streaming events
        StreamChunkCount = 0 % Count of stream chunks for current message
        InitiatingTabId = '' % Tab that initiated current async request (for session routing)

        % Polling timeout
        PollingStartTime        % Time when polling started (for max ceiling)
        LastActivityTime        % Time of last content received (for activity timeout)
        MaxPollingDuration = 86400    % Max total polling duration (24 hours) - no timeout
        ActivityTimeout = 86400       % Timeout after no activity (24 hours) - no timeout

        % Interrupt state
        IsInterrupting = false  % Whether an interrupt is in progress
    end

    events
        MessageSent         % Fired when user sends a message
        CodeExecuted        % Fired when code is executed
    end

    methods
        function obj = ChatUIController(parent, pythonBridge)
            %CHATUICONTROLLER Constructor
            %
            %   controller = ChatUIController(parent, pythonBridge)
            %
            %   parent: uifigure to contain the chat UI
            %   pythonBridge: Python MatlabBridge instance

            obj.ParentFigure = parent;
            obj.PythonBridge = pythonBridge;
            obj.CodeExecutor = derivux.CodeExecutor();

            % Apply headless mode from settings
            try
                settings = derivux.config.Settings.load();
                obj.CodeExecutor.HeadlessMode = logical(settings.headlessMode);
            catch
                obj.CodeExecutor.HeadlessMode = true;  % Default to headless
            end

            obj.WorkspaceProvider = derivux.WorkspaceContextProvider();
            obj.Logger = derivux.logging.Logger.getInstance();

            obj.createUI();

            obj.Logger.info('ChatUIController', 'controller_initialized');
        end

        function delete(obj)
            %DELETE Destructor

            obj.stopPolling();
        end

        function stopPolling(obj)
            %STOPPOLLING Stop the polling timer safely
            %
            %   This method can be called externally before shutdown to prevent
            %   race conditions between polling callbacks and cleanup.

            if ~isempty(obj.PollingTimer) && isvalid(obj.PollingTimer)
                try
                    stop(obj.PollingTimer);
                    delete(obj.PollingTimer);
                catch
                    % Ignore errors during cleanup
                end
                obj.PollingTimer = [];
            end
            obj.IsStreaming = false;
        end

        function sendAssistantMessage(obj, content)
            %SENDASSISTANTMESSAGE Display a complete assistant message

            obj.addMessage('assistant', content);
            obj.IsStreaming = false;
            obj.updateStatus('ready', 'Ready');
        end

        function startStreaming(obj)
            %STARTSTREAMING Signal start of streaming response

            obj.IsStreaming = true;
            obj.CurrentStreamText = '';
            obj.StreamChunkCount = 0;
            obj.updateStatus('streaming', 'Claude is thinking...');
            obj.sendToJS('startStreaming', struct());

            % Update streaming state in Python (source of truth)
            if ~isempty(obj.PythonBridge) && ~isempty(obj.InitiatingTabId)
                try
                    obj.PythonBridge.update_streaming_state(obj.InitiatingTabId, true, '');
                catch ME
                    obj.Logger.warn('ChatUIController', 'update_streaming_state_error', struct(...
                        'error', ME.message));
                end
            end

            obj.Logger.info('ChatUIController', 'stream_started', struct(), ...
                'TraceId', obj.CurrentTraceId);
        end

        function sendStreamChunk(obj, chunk)
            %SENDSTREAMCHUNK Append a streaming text chunk

            obj.CurrentStreamText = [obj.CurrentStreamText, chunk];
            obj.StreamChunkCount = obj.StreamChunkCount + 1;
            obj.sendToJS('streamChunk', struct('text', chunk));

            % Periodically sync stream text to Python (every 10 chunks)
            % This allows recovery if JS context is lost mid-stream
            if mod(obj.StreamChunkCount, 10) == 0
                if ~isempty(obj.PythonBridge) && ~isempty(obj.InitiatingTabId)
                    try
                        obj.PythonBridge.update_streaming_state(...
                            obj.InitiatingTabId, true, obj.CurrentStreamText);
                    catch
                        % Ignore sync errors - not critical
                    end
                end
            end

            % Log at TRACE level to avoid log bloat
            obj.Logger.trace('ChatUIController', 'stream_chunk', struct(...
                'chunk_size', strlength(chunk), ...
                'chunk_number', obj.StreamChunkCount), ...
                'TraceId', obj.CurrentTraceId);
        end

        function endStreaming(obj)
            %ENDSTREAMING Signal end of streaming response

            responseLength = strlength(obj.CurrentStreamText);
            tabIdForPersist = obj.InitiatingTabId;  % Capture before clearing

            if ~isempty(obj.CurrentStreamText)
                % Finalize streaming in Python - this creates the assistant message
                % with any pending question groups attached
                % Note: We use update_streaming_state(false) instead of add_message()
                % because finalize_stream() handles both message creation AND
                % attaching pending question groups in one atomic operation
                if ~isempty(obj.PythonBridge) && ~isempty(tabIdForPersist)
                    try
                        % Pass the final streaming text - finalize_stream() will
                        % create the message with this content + pending question groups
                        obj.PythonBridge.update_streaming_state(tabIdForPersist, false, obj.CurrentStreamText);

                        % Notify JavaScript that assistant message was persisted
                        % This fixes the tab switch sync bug where JS state was stale
                        messageData = struct(...
                            'tabId', tabIdForPersist, ...
                            'role', 'assistant', ...
                            'content', obj.CurrentStreamText, ...
                            'timestamp', posixtime(datetime('now')) * 1000);
                        obj.sendToJS('messageAdded', messageData);
                    catch ME
                        obj.Logger.warn('ChatUIController', 'persist_assistant_message_error', struct(...
                            'error', ME.message));
                    end
                end
            end
            obj.IsStreaming = false;
            obj.CurrentStreamText = '';
            obj.updateStatus('ready', 'Ready');
            obj.sendToJS('endStreaming', struct());

            obj.Logger.info('ChatUIController', 'stream_complete', struct(...
                'response_length', responseLength, ...
                'total_chunks', obj.StreamChunkCount, ...
                'initiating_tab', obj.InitiatingTabId), ...
                'TraceId', obj.CurrentTraceId);

            % Clear initiating tab ID after completion
            obj.InitiatingTabId = '';

            % Check for pending interventions (e.g., execution intent in Plan mode)
            obj.checkForPendingIntervention();
        end

        function sendError(obj, message)
            %SENDERROR Display an error message

            obj.addMessage('error', message);
            obj.IsStreaming = false;
            obj.InitiatingTabId = '';  % Clear initiating tab on error
            obj.updateStatus('error', 'Error occurred');
            obj.sendToJS('showError', struct('message', message));
        end

        function updateStatus(obj, status, message)
            %UPDATESTATUS Update the status indicator

            obj.sendToJS('updateStatus', struct('status', status, 'message', message));
        end
    end

    methods (Access = private)
        function createUI(obj)
            %CREATEUI Create the uihtml component

            % Get path to HTML file
            thisFile = mfilename('fullpath');
            toolboxDir = fileparts(fileparts(thisFile));
            htmlPath = fullfile(toolboxDir, 'chat_ui', 'index.html');

            % Use a grid layout to handle auto-resizing (uihtml doesn't support Units)
            grid = uigridlayout(obj.ParentFigure, [1 1], ...
                'Padding', [0 0 0 0], ...
                'RowHeight', {'1x'}, ...
                'ColumnWidth', {'1x'});

            % Create uihtml component inside the grid - it will auto-fill
            obj.HTMLComponent = uihtml(grid, ...
                'HTMLSource', htmlPath, ...
                'HTMLEventReceivedFcn', @(src, evt) obj.handleJSEvent(evt));

            % Set IsReady immediately - the HTML component can receive events
            % even before JS calls setup(). This avoids race conditions.
            obj.IsReady = true;
        end

        function onFigureResize(obj)
            %ONFIGURERESIZE Handle figure resize

            if ~isempty(obj.HTMLComponent) && isvalid(obj.HTMLComponent)
                obj.HTMLComponent.Position = [0 0 obj.ParentFigure.Position(3) obj.ParentFigure.Position(4)];
            end
        end

        function handleJSEvent(obj, evt)
            %HANDLEJSEVENT Handle events from JavaScript

            try
                eventName = evt.HTMLEventName;
                eventData = evt.HTMLEventData;

                switch eventName
                    case 'userMessage'
                        obj.onUserMessage(eventData);

                    case 'runCode'
                        obj.onRunCode(eventData);

                    case 'copyCode'
                        obj.onCopyCode(eventData);

                    case 'insertCode'
                        obj.onInsertCode(eventData);

                    case 'uiReady'
                        obj.onUIReady();

                    case 'clearChat'
                        obj.onClearChat(eventData);

                    case 'requestSettings'
                        obj.sendCurrentSettings();

                    case 'saveSettings'
                        obj.handleSaveSettings(eventData);

                    case 'setAuthMethod'
                        obj.handleSetAuthMethod(eventData);

                    case 'switchAuthMethod'
                        obj.handleSwitchAuthMethod(eventData);

                    case 'validateApiKey'
                        obj.handleValidateApiKey(eventData);

                    case 'clearApiKey'
                        obj.handleClearApiKey();

                    case 'cliLogin'
                        obj.handleCliLogin();

                    case 'requestAuthStatus'
                        obj.sendAuthStatus();

                    case 'testAuthConnection'
                        obj.handleTestAuthConnection(eventData);

                    case 'setExecutionMode'
                        obj.handleSetExecutionMode(eventData);

                    % Multi-session tab events
                    case 'createSession'
                        obj.handleCreateSession(eventData);

                    case 'closeSession'
                        obj.handleCloseSession(eventData);

                    case 'switchSession'
                        obj.handleSwitchSession(eventData);

                    case 'recoverSession'
                        obj.handleRecoverSession(eventData);

                    case 'interruptRequest'
                        obj.handleInterruptRequest(eventData);

                    % Tab state persistence events (Python as source of truth)
                    case 'requestFullState'
                        obj.handleRequestFullState(eventData);

                    case 'saveScrollPosition'
                        obj.handleSaveScrollPosition(eventData);

                    case 'addMessageToState'
                        obj.handleAddMessageToState(eventData);

                    case 'updateStreamingState'
                        obj.handleUpdateStreamingState(eventData);

                    case 'dismissIntervention'
                        obj.handleDismissIntervention(eventData);

                    % New agent-based architecture events
                    case 'toggleAgent'
                        obj.handleToggleAgent(eventData);

                    case 'setAutoExecute'
                        obj.handleSetAutoExecute(eventData);

                    case 'setBypassMode'
                        obj.handleSetBypassMode(eventData);

                    % Inline options selection
                    case 'optionSelected'
                        obj.handleOptionSelected(eventData);

                    % Add question group (from JS fallback path)
                    case 'addQuestionGroup'
                        obj.handleAddQuestionGroup(eventData);

                    % Doom loop action selection
                    case 'doomLoopAction'
                        obj.handleDoomLoopAction(eventData);

                    % JavaScript logs (unified logging)
                    case 'jsLogs'
                        obj.handleJSLogs(eventData);

                    % Lazy image loading from ImageStore
                    case 'getImageById'
                        obj.handleGetImageById(eventData);

                    % Export conversation to markdown
                    case 'exportSession'
                        obj.handleExportSession(eventData);

                    otherwise
                        warning('ChatUIController:UnknownEvent', ...
                            'Unknown JS event: %s', eventName);
                end

            catch ME
                warning('ChatUIController:EventError', ...
                    'Error handling JS event: %s', ME.message);
            end
        end

        function onUserMessage(obj, data)
            %ONUSERMESSAGE Handle user message from UI

            if obj.IsStreaming
                obj.Logger.debug('ChatUIController', 'message_ignored_streaming');
                return;
            end

            message = data.content;
            if isempty(strtrim(message))
                return;
            end

            % Capture initiating tab ID for session isolation
            % This ensures streaming responses go to the correct tab even if user switches
            if isfield(data, 'tabId')
                obj.InitiatingTabId = char(data.tabId);
            else
                obj.InitiatingTabId = '';
            end

            % Use JavaScript trace ID if provided, otherwise generate one
            % This enables cross-layer correlation in unified logging
            if isfield(data, 'traceId') && ~isempty(data.traceId)
                obj.CurrentTraceId = char(data.traceId);
            else
                obj.CurrentTraceId = sprintf('msg_%s', datestr(now, 'HHMMSS_FFF'));
            end

            % Log message received with initiating tab for session tracing
            obj.Logger.info('ChatUIController', 'message_received', struct(...
                'message_length', strlength(message), ...
                'initiating_tab', obj.InitiatingTabId), ...
                'TraceId', obj.CurrentTraceId);

            % Check for /context command
            [processedMessage, hasContext] = obj.processContextCommand(message);
            message = processedMessage;

            % NOTE: User message display is handled by JavaScript (Input.js)
            % before sending to MATLAB. We only persist to Python state here.

            % Persist user message to Python state (source of truth)
            if ~isempty(obj.PythonBridge) && ~isempty(obj.InitiatingTabId)
                try
                    obj.PythonBridge.add_message(obj.InitiatingTabId, 'user', message, py.list({}));
                catch ME
                    obj.Logger.warn('ChatUIController', 'add_message_to_state_error', struct(...
                        'error', ME.message));
                end
            end

            % Notify via event
            notify(obj, 'MessageSent');

            % Build context for agents (empty - Claude will fetch on-demand)
            context = py.dict();

            % Check if any Python agent can handle this message
            agentResult = obj.PythonBridge.dispatch_to_agent(message, context);
            agentResult = obj.pyDictToStruct(agentResult);

            if agentResult.handled
                % Agent handled it - show response directly
                obj.Logger.info('ChatUIController', 'agent_handled', struct(...
                    'agent_name', char(agentResult.agent_name)), ...
                    'TraceId', obj.CurrentTraceId);
                obj.sendAssistantMessage(char(agentResult.response));
                return;
            end

            % No agent handled it - send to Claude via Python
            % Always include directory and editor context
            contextStr = obj.WorkspaceProvider.getCurrentDirectoryContext();
            contextStr = [contextStr, newline, newline, obj.WorkspaceProvider.getEditorContext()];

            % If /context command was used, prepend workspace and Simulink context
            if hasContext
                contextStr = [contextStr, newline, newline, obj.buildFullContext()];
            end

            obj.startStreaming();

            % Start async message via Python (include trace ID and initiating tab ID for correlation)
            obj.PythonBridge.start_async_message(message, contextStr, ...
                py.None, true, obj.CurrentTraceId, obj.InitiatingTabId);

            % Start polling for responses
            obj.startPolling();
        end

        function startPolling(obj)
            %STARTPOLLING Start polling for async response chunks

            % Load timeout setting (allows mid-session changes)
            try
                settings = derivux.config.Settings.load();
                obj.MaxPollingDuration = settings.maxPollingDuration;
            catch
                % Keep default if settings fail to load
            end

            % Record start time for timeout detection
            obj.PollingStartTime = tic;
            obj.LastActivityTime = tic;  % Initialize activity timer

            obj.PollingTimer = timer(...
                'ExecutionMode', 'fixedSpacing', ...
                'Period', 0.05, ...  % 50ms polling
                'TimerFcn', @(~,~) obj.pollAsyncResponse());
            start(obj.PollingTimer);
        end

        function pollAsyncResponse(obj)
            %POLLASYNCRESPONSE Poll Python for async response content

            try
                % Check for activity-based timeout (no content received recently)
                % Both times must be valid uint64 tic values
                if ~isempty(obj.LastActivityTime) && isa(obj.LastActivityTime, 'uint64') && ...
                   ~isempty(obj.PollingStartTime) && isa(obj.PollingStartTime, 'uint64')
                    inactiveTime = toc(obj.LastActivityTime);
                    totalTime = toc(obj.PollingStartTime);

                    % Timeout if no activity for ActivityTimeout seconds
                    % Also enforce MaxPollingDuration as an absolute safety ceiling
                    if inactiveTime > obj.ActivityTimeout || totalTime > obj.MaxPollingDuration
                        % Timeout occurred - stop polling and show error
                        timeoutReason = 'inactivity';
                        if totalTime > obj.MaxPollingDuration
                            timeoutReason = 'max_duration';
                        end

                        obj.Logger.warn('ChatUIController', 'polling_timeout', struct(...
                            'inactive_seconds', inactiveTime, ...
                            'total_seconds', totalTime, ...
                            'timeout_reason', timeoutReason, ...
                            'activity_timeout', obj.ActivityTimeout, ...
                            'max_duration', obj.MaxPollingDuration), ...
                            'TraceId', obj.CurrentTraceId);

                        if ~isempty(obj.PollingTimer) && isvalid(obj.PollingTimer)
                            stop(obj.PollingTimer);
                            delete(obj.PollingTimer);
                            obj.PollingTimer = [];
                        end
                        obj.endStreaming();

                        if strcmp(timeoutReason, 'inactivity')
                            obj.sendError(sprintf(...
                                'Request timed out after %.0f seconds of inactivity. The AI may be unavailable. Please try again.', ...
                                inactiveTime));
                        else
                            obj.sendError(sprintf(...
                                'Request exceeded maximum duration of %.0f seconds. Please try a simpler request.', ...
                                totalTime));
                        end
                        return;
                    end
                end

                % Get any new content (text, images, tool use)
                content = obj.PythonBridge.poll_async_content();
                contentList = cell(content);

                % Log polling iteration at TRACE level (very verbose)
                if ~isempty(contentList)
                    obj.Logger.trace('ChatUIController', 'polling_iteration', struct(...
                        'content_count', length(contentList)), ...
                        'TraceId', obj.CurrentTraceId);
                end

                for i = 1:length(contentList)
                    item = contentList{i};
                    if isa(item, 'py.dict')
                        item = obj.pyDictToStruct(item);
                    end

                    if isfield(item, 'type')
                        itemType = char(item.type);
                        switch itemType
                            case 'text'
                                text = char(item.text);
                                if ~isempty(text)
                                    obj.sendStreamChunk(text);
                                end
                            case 'image'
                                obj.sendImage(item.source);
                            case 'tool_use'
                                % Show tool use indicator
                                toolName = char(item.name);
                                obj.sendStreamChunk(sprintf('\n[Using tool: %s]\n', toolName));
                            case 'options'
                                % Inline options - send to JavaScript to render buttons
                                obj.sendInlineOptions(item);
                            case 'doom_loop'
                                % Doom loop detected - show warning to user
                                obj.handleDoomLoop(item);
                        end

                        % Reset activity timeout on any content received
                        obj.LastActivityTime = tic;
                    end
                end

                % Check if complete
                if obj.PythonBridge.is_async_complete()
                    % Poll one more time to ensure we get any final content (like options)
                    % that was added just before the complete flag was set
                    finalContent = obj.PythonBridge.poll_async_content();
                    finalContentList = cell(finalContent);

                    for j = 1:length(finalContentList)
                        finalItem = finalContentList{j};
                        if isa(finalItem, 'py.dict')
                            finalItem = obj.pyDictToStruct(finalItem);
                        end

                        if isfield(finalItem, 'type')
                            finalItemType = char(finalItem.type);
                            switch finalItemType
                                case 'text'
                                    finalText = char(finalItem.text);
                                    if ~isempty(finalText)
                                        obj.sendStreamChunk(finalText);
                                    end
                                case 'image'
                                    obj.sendImage(finalItem.source);
                                case 'options'
                                    % Inline options - send to JavaScript to render buttons
                                    obj.sendInlineOptions(finalItem);
                            end
                        end
                    end

                    % Stop polling
                    stop(obj.PollingTimer);
                    delete(obj.PollingTimer);
                    obj.PollingTimer = [];

                    % Get final response
                    response = obj.PythonBridge.get_async_response();
                    if ~isempty(response)
                        response = obj.pyDictToStruct(response);
                        obj.endStreaming();

                        if ~response.success && ~isempty(response.error)
                            obj.sendError(char(response.error));
                        end
                    else
                        obj.endStreaming();
                    end
                end

            catch ME
                % Stop polling on error
                if ~isempty(obj.PollingTimer) && isvalid(obj.PollingTimer)
                    stop(obj.PollingTimer);
                    delete(obj.PollingTimer);
                    obj.PollingTimer = [];
                end
                obj.endStreaming();
                obj.sendError(ME.message);
            end
        end

        function sendImage(obj, source)
            %SENDIMAGE Send an image to the UI
            %
            %   source: struct with 'type', 'media_type', 'data' fields
            %   Optional: 'caption', 'alt_text', 'source_tool' for metadata
            %
            %   Images are persisted to Python session state for tab switches.

            if isa(source, 'py.dict')
                source = obj.pyDictToStruct(source);
            end

            % Extract image data
            imageData = struct();
            if isfield(source, 'type')
                imageData.type = char(source.type);
            else
                imageData.type = 'base64';
            end
            if isfield(source, 'media_type')
                imageData.media_type = char(source.media_type);
            else
                imageData.media_type = 'image/png';
            end
            if isfield(source, 'data')
                imageData.data = char(source.data);
            else
                return;  % No image data, skip
            end

            % Extract optional metadata
            caption = '';
            altText = '';
            sourceTool = '';
            if isfield(source, 'caption')
                caption = char(source.caption);
                imageData.caption = caption;
            end
            if isfield(source, 'alt_text')
                altText = char(source.alt_text);
                imageData.alt_text = altText;
            end
            if isfield(source, 'source_tool')
                sourceTool = char(source.source_tool);
                imageData.source_tool = sourceTool;
            end

            % Persist image to Python session state for tab switch/refresh survival
            if ~isempty(obj.PythonBridge) && ~isempty(obj.InitiatingTabId) && obj.IsStreaming
                try
                    obj.PythonBridge.add_streaming_image(...
                        obj.InitiatingTabId, ...
                        imageData.data, ...
                        imageData.media_type, ...
                        caption, ...
                        altText, ...
                        sourceTool);
                catch ME
                    obj.Logger.warn('ChatUIController', 'image_persist_failed', struct('error', ME.message));
                end
            end

            obj.sendToJS('showImage', imageData);
        end

        function sendInlineOptions(obj, item)
            %SENDINLINEOPTIONS Send inline options to JavaScript for rendering
            %
            %   Options are stored in Python (source of truth) BEFORE being
            %   sent to JavaScript. This ensures they persist across tab switches.
            %
            %   item: struct with 'options' array and optional 'style' field
            %
            %   Each option in the array has: id, label, description

            optionsData = struct();

            % Generate unique question ID
            questionId = sprintf('q_%d', round(posixtime(datetime('now')) * 1000));
            optionsData.questionId = questionId;

            % Extract question and header if provided
            if isfield(item, 'question')
                optionsData.question = char(item.question);
            else
                optionsData.question = '';
            end

            if isfield(item, 'header')
                optionsData.header = char(item.header);
            else
                optionsData.header = 'Options';
            end

            % Convert Python list to MATLAB cell array
            matlabOptions = {};
            if isfield(item, 'options')
                pyOptions = item.options;
                if isa(pyOptions, 'py.list')
                    optionsList = cell(pyOptions);
                    for i = 1:length(optionsList)
                        opt = optionsList{i};
                        if isa(opt, 'py.dict')
                            opt = obj.pyDictToStruct(opt);
                        end
                        matlabOptions{end+1} = struct(...
                            'id', char(opt.id), ...
                            'label', char(opt.label), ...
                            'description', char(opt.description));
                    end
                end
            end
            optionsData.options = matlabOptions;

            % Copy style if present
            if isfield(item, 'style')
                optionsData.style = char(item.style);
            else
                optionsData.style = 'buttons';
            end

            % Include tabId
            optionsData.tabId = obj.InitiatingTabId;

            % Store options in Python (source of truth) BEFORE sending to JS
            % This ensures options persist across tab switches
            try
                pyOptions = py.list();
                for i = 1:length(matlabOptions)
                    opt = matlabOptions{i};
                    pyOpt = py.dict(pyargs(...
                        'id', opt.id, ...
                        'label', opt.label, ...
                        'description', opt.description));
                    pyOptions.append(pyOpt);
                end

                obj.PythonBridge.add_question_group(...
                    obj.InitiatingTabId, ...
                    questionId, ...
                    optionsData.question, ...
                    optionsData.header, ...
                    pyOptions);

                obj.Logger.info('ChatUIController', 'options_stored_in_python', struct(...
                    'questionId', questionId, ...
                    'option_count', length(matlabOptions), ...
                    'tabId', obj.InitiatingTabId));
            catch ME
                obj.Logger.warn('ChatUIController', 'options_store_failed', struct(...
                    'error', ME.message, ...
                    'tabId', obj.InitiatingTabId));
            end

            obj.Logger.info('ChatUIController', 'sending_inline_options', struct(...
                'option_count', length(optionsData.options), ...
                'tabId', obj.InitiatingTabId));

            obj.sendToJS('showInlineOptions', optionsData);
        end

        function handleDoomLoop(obj, item)
            %HANDLEDOOMLOOP Handle doom loop detection from Python
            %
            %   When Claude is stuck repeating the same tool call, this
            %   pauses the stream and prompts the user for action.
            %
            %   item: struct with 'tool_name', 'args', 'count', 'message'

            % Extract doom loop info
            toolName = '';
            count = 0;
            message = 'Claude appears to be stuck in a loop.';

            if isfield(item, 'tool_name')
                toolName = char(item.tool_name);
            end
            if isfield(item, 'count')
                count = double(item.count);
            end
            if isfield(item, 'message')
                message = char(item.message);
            end

            obj.Logger.warn('ChatUIController', 'doom_loop_detected', struct(...
                'tool_name', toolName, ...
                'count', count));

            % Add warning message to stream
            warningText = sprintf('\n\n⚠️ **Loop Detected**\n%s\n\n', message);
            obj.sendStreamChunk(warningText);

            % Create options for the user
            doomOptions = {
                struct('id', 'retry', 'label', 'Retry', 'description', 'Clear loop state and try again'), ...
                struct('id', 'skip', 'label', 'Skip', 'description', 'Skip this tool and continue'), ...
                struct('id', 'stop', 'label', 'Stop', 'description', 'Stop the conversation')
            };

            optionsData = struct(...
                'options', {doomOptions}, ...
                'style', 'buttons', ...
                'isDoomLoop', true, ...
                'toolName', toolName, ...
                'tabId', obj.InitiatingTabId);

            obj.sendToJS('showDoomLoopOptions', optionsData);
        end

        function handleOptionSelected(obj, eventData)
            %HANDLEOPTIONSELECTED Handle inline option selection from JavaScript
            %
            %   When user clicks an inline option button:
            %   1. Store the selection in Python (source of truth)
            %   2. Check if all questions in the message are answered
            %   3. If all answered, auto-prompt the agent (NOT as user message)
            %
            %   The button click does NOT send a visible user message to chat.

            try
                questionId = '';
                optionId = '';
                optionLabel = '';
                customText = '';
                tabId = '';

                if isfield(eventData, 'questionId')
                    questionId = char(eventData.questionId);
                end
                if isfield(eventData, 'optionId')
                    optionId = char(eventData.optionId);
                end
                if isfield(eventData, 'optionLabel')
                    optionLabel = char(eventData.optionLabel);
                end
                if isfield(eventData, 'customText')
                    customText = char(eventData.customText);
                end
                if isfield(eventData, 'tabId')
                    tabId = char(eventData.tabId);
                end

                % Use InitiatingTabId if tabId not provided
                if isempty(tabId)
                    tabId = obj.InitiatingTabId;
                end

                obj.Logger.info('ChatUIController', 'option_selected', struct(...
                    'question_id', questionId, ...
                    'option_id', optionId, ...
                    'option_label', optionLabel, ...
                    'tab_id', tabId));

                % Store selection in Python and check if all questions answered
                result = obj.PythonBridge.handle_option_selected(...
                    tabId, questionId, optionId, customText);

                % Convert Python result to MATLAB struct
                pyResult = struct(result);
                success = logical(pyResult.success);
                allAnswered = logical(pyResult.all_answered);
                autoPrompt = char(pyResult.auto_prompt);

                obj.Logger.info('ChatUIController', 'option_selection_result', struct(...
                    'success', success, ...
                    'all_answered', allAnswered, ...
                    'auto_prompt_length', strlength(autoPrompt)));

                % If all questions answered, auto-prompt the agent
                % This does NOT create a visible user message in the chat
                if success && allAnswered && ~isempty(autoPrompt)
                    obj.Logger.info('ChatUIController', 'auto_prompting_agent', struct(...
                        'prompt', autoPrompt, ...
                        'tab_id', tabId));

                    % Start async message to agent (no user message in chat)
                    obj.InitiatingTabId = tabId;
                    obj.IsStreaming = true;

                    % Send stream start to JS
                    obj.sendToJS('streamStart', struct('tabId', tabId));

                    % Start the async message with auto-prompt
                    obj.PythonBridge.start_async_message(autoPrompt, '', ...
                        py.None, true, '', tabId);

                    % Start polling timer
                    if ~isempty(obj.PollingTimer) && isvalid(obj.PollingTimer)
                        stop(obj.PollingTimer);
                        delete(obj.PollingTimer);
                    end
                    obj.PollingTimer = timer(...
                        'ExecutionMode', 'fixedSpacing', ...
                        'Period', 0.05, ...  % 50ms polling
                        'TimerFcn', @(~,~) obj.pollAsyncResponse());
                    start(obj.PollingTimer);
                end

            catch ME
                obj.Logger.warn('ChatUIController', 'option_selected_error', struct(...
                    'error', ME.message));
            end
        end

        function handleAddQuestionGroup(obj, eventData)
            %HANDLEADDQUESTIONGROUP Handle add question group from JavaScript
            %
            %   This is a fallback path for when JS receives options and needs
            %   to store them in Python. The primary path stores options in
            %   sendInlineOptions before sending to JS.

            try
                tabId = '';
                questionId = '';
                question = '';
                header = '';

                if isfield(eventData, 'tabId')
                    tabId = char(eventData.tabId);
                end
                if isfield(eventData, 'questionId')
                    questionId = char(eventData.questionId);
                end
                if isfield(eventData, 'question')
                    question = char(eventData.question);
                end
                if isfield(eventData, 'header')
                    header = char(eventData.header);
                end

                % Use InitiatingTabId if tabId not provided
                if isempty(tabId)
                    tabId = obj.InitiatingTabId;
                end

                % Convert options array
                pyOptions = py.list();
                if isfield(eventData, 'options')
                    options = eventData.options;
                    if iscell(options)
                        for i = 1:length(options)
                            opt = options{i};
                            pyOpt = py.dict(pyargs(...
                                'id', char(opt.id), ...
                                'label', char(opt.label), ...
                                'description', char(opt.description)));
                            pyOptions.append(pyOpt);
                        end
                    end
                end

                % Store in Python
                obj.PythonBridge.add_question_group(tabId, questionId, question, header, pyOptions);

                obj.Logger.info('ChatUIController', 'question_group_added_from_js', struct(...
                    'tabId', tabId, ...
                    'questionId', questionId, ...
                    'optionCount', int32(py.len(pyOptions))));

            catch ME
                obj.Logger.warn('ChatUIController', 'add_question_group_error', struct(...
                    'error', ME.message));
            end
        end

        function handleDoomLoopAction(obj, eventData)
            %HANDLEDOOMLOOPACTION Handle user's response to doom loop detection
            %
            %   When user selects an action for the doom loop (retry, skip, stop),
            %   this notifies Python and handles the response accordingly.

            try
                action = 'retry';  % Default to retry
                if isfield(eventData, 'action')
                    action = char(eventData.action);
                end

                obj.Logger.info('ChatUIController', 'doom_loop_action', struct(...
                    'action', action));

                % Handle the action
                switch action
                    case 'retry'
                        % Clear doom loop state and continue
                        obj.sendStreamChunk(newline + '_[Retrying...]_' + newline);
                        % Python will handle clearing the loop state

                    case 'skip'
                        % Skip this tool call
                        obj.sendStreamChunk(newline + '_[Skipping tool call...]_' + newline);

                    case 'stop'
                        % Stop the conversation
                        obj.sendStreamChunk(newline + '_[Conversation stopped by user]_' + newline);

                        % Stop polling and end streaming
                        obj.stopPolling();
                        obj.endStreaming();

                        % Interrupt the Python process
                        if ~isempty(obj.PythonBridge)
                            try
                                obj.PythonBridge.interrupt_process();
                            catch ME
                                obj.Logger.warn('ChatUIController', 'doom_loop_stop_error', struct(...
                                    'error', ME.message));
                            end
                        end
                        return;
                end

                % For retry and skip, notify Python but continue
                % The processor will handle the action based on the callback

            catch ME
                obj.Logger.warn('ChatUIController', 'doom_loop_action_error', struct(...
                    'error', ME.message));
            end
        end

        function handleJSLogs(obj, data)
            %HANDLEJSLOGS Write JavaScript log entries to unified log file
            %
            %   JavaScript logs are batched and sent here for writing to the
            %   same log file as MATLAB/Python entries (unified logging).
            %   Logs are pre-formatted as plain text strings.

            if ~isfield(data, 'logs') || isempty(data.logs)
                return;
            end

            logs = data.logs;
            if iscell(logs)
                for i = 1:numel(logs)
                    entry = logs{i};
                    % Handle both plain text strings and legacy struct format
                    if ischar(entry) || isstring(entry)
                        obj.Logger.writeRawEntry(entry);
                    elseif isstruct(entry)
                        obj.Logger.writeRawEntry(entry);
                    end
                end
            end
        end

        function handleGetImageById(obj, eventData)
            %HANDLEGETIMAGEBYID Retrieve image from Python's ImageStore
            %
            %   Called when JavaScript requests an image by ID for lazy loading.
            %   Calls Python's bridge.get_image_by_id() and sends response back to JS.

            if ~isfield(eventData, 'imageId') || isempty(eventData.imageId)
                obj.Logger.warn('ChatUIController', 'get_image_missing_id', struct());
                return;
            end

            imageId = char(eventData.imageId);

            try
                % Get image data from Python's ImageStore
                if ~isempty(obj.PythonBridge)
                    imageData = obj.PythonBridge.get_image_by_id(imageId);

                    if ~isempty(imageData) && isstruct(imageData)
                        % Send image data back to JavaScript
                        obj.sendToJS('imageDataResponse', struct(...
                            'imageId', imageId, ...
                            'success', true, ...
                            'data', char(imageData.data), ...
                            'media_type', char(imageData.media_type), ...
                            'caption', char(imageData.caption), ...
                            'alt_text', char(imageData.alt_text)));

                        obj.Logger.debug('ChatUIController', 'image_retrieved', struct(...
                            'imageId', imageId));
                    else
                        % Image not found
                        obj.sendToJS('imageDataResponse', struct(...
                            'imageId', imageId, ...
                            'success', false, ...
                            'error', 'Image not found'));

                        obj.Logger.warn('ChatUIController', 'image_not_found', struct(...
                            'imageId', imageId));
                    end
                else
                    obj.sendToJS('imageDataResponse', struct(...
                        'imageId', imageId, ...
                        'success', false, ...
                        'error', 'Python bridge not available'));
                end
            catch ME
                obj.Logger.error('ChatUIController', 'get_image_error', struct(...
                    'imageId', imageId, ...
                    'error', ME.message));

                obj.sendToJS('imageDataResponse', struct(...
                    'imageId', imageId, ...
                    'success', false, ...
                    'error', ME.message));
            end
        end

        function handleExportSession(obj, eventData)
            %HANDLEEXPORTSESSION Export conversation as markdown
            %
            %   Called when user clicks the export button. Routes to Python
            %   to generate markdown and save images to logs/exports/.

            if ~isfield(eventData, 'tabId') || isempty(eventData.tabId)
                obj.sendToJS('exportSessionResponse', struct(...
                    'success', false, ...
                    'error', 'No tab ID provided'));
                return;
            end

            tabId = char(eventData.tabId);

            try
                if ~isempty(obj.PythonBridge)
                    % Call Python to export the session
                    result = obj.PythonBridge.export_session_to_folder(tabId);

                    if isstruct(result) && isfield(result, 'success')
                        if result.success
                            obj.sendToJS('exportSessionResponse', struct(...
                                'success', true, ...
                                'folderPath', char(result.folder_path)));

                            obj.Logger.info('ChatUIController', 'session_exported', struct(...
                                'tabId', tabId, ...
                                'folderPath', char(result.folder_path)));
                        else
                            obj.sendToJS('exportSessionResponse', struct(...
                                'success', false, ...
                                'error', char(result.error)));
                        end
                    else
                        obj.sendToJS('exportSessionResponse', struct(...
                            'success', false, ...
                            'error', 'Invalid response from Python'));
                    end
                else
                    obj.sendToJS('exportSessionResponse', struct(...
                        'success', false, ...
                        'error', 'Python bridge not available'));
                end
            catch ME
                obj.Logger.error('ChatUIController', 'export_session_error', struct(...
                    'tabId', tabId, ...
                    'error', ME.message));

                obj.sendToJS('exportSessionResponse', struct(...
                    'success', false, ...
                    'error', ME.message));
            end
        end

        function onRunCode(obj, data)
            %ONRUNCODE Handle code execution request
            %
            %   Execution behavior depends on agent and global settings:
            %   - Plan agent: No execution (blocked)
            %   - Build agent: Execution allowed
            %   - autoExecute: If true, skip approval prompts
            %   - bypassMode: If true, disable all security blocks

            code = data.code;
            startTime = tic;

            obj.Logger.info('ChatUIController', 'code_execution_requested', struct(...
                'code_length', strlength(code), ...
                'block_id', data.blockId));

            % Load current settings
            try
                settings = derivux.config.Settings.load();
                agent = char(settings.agent);
                autoExecute = logical(settings.autoExecute);
                bypassMode = logical(settings.bypassMode);
            catch
                agent = 'build';
                autoExecute = false;
                bypassMode = false;
            end

            % Check agent - Plan agent cannot execute code
            if strcmp(agent, 'plan')
                obj.Logger.warn('ChatUIController', 'code_execution_blocked_plan_agent');
                obj.sendToJS('codeResult', struct(...
                    'success', false, ...
                    'output', 'Code execution is disabled in Plan mode. Press Tab to switch to Build agent.', ...
                    'blockId', data.blockId));
                return;
            end

            % Configure CodeExecutor based on settings
            if bypassMode
                % Bypass mode: DANGEROUS - no restrictions
                obj.CodeExecutor.RequireApproval = false;
                obj.CodeExecutor.BypassMode = true;
                obj.CodeExecutor.AllowSystemCommands = true;
                obj.CodeExecutor.AllowDestructiveOps = true;

                obj.Logger.warn('ChatUIController', 'bypass_mode_execution', struct(...
                    'block_id', data.blockId, ...
                    'code_length', strlength(code)));

            elseif autoExecute
                % Auto-execute: skip approval for safe code, prompt for dangerous
                isDangerous = obj.CodeExecutor.preValidateCode(code);
                obj.CodeExecutor.RequireApproval = isDangerous;
                obj.CodeExecutor.BypassMode = false;
                obj.CodeExecutor.AllowSystemCommands = false;
                obj.CodeExecutor.AllowDestructiveOps = false;

                if isDangerous
                    obj.Logger.info('ChatUIController', 'auto_execute_dangerous_code', struct(...
                        'block_id', data.blockId, ...
                        'prompting', true));
                end
            else
                % Normal mode: always require approval
                obj.CodeExecutor.RequireApproval = true;
                obj.CodeExecutor.BypassMode = false;
                obj.CodeExecutor.AllowSystemCommands = false;
                obj.CodeExecutor.AllowDestructiveOps = false;
            end

            % Execute the code (stays in MATLAB)
            [result, isError] = obj.CodeExecutor.execute(code);

            elapsedMs = toc(startTime) * 1000;

            % Log result
            if isError
                obj.Logger.warnTimed('ChatUIController', 'code_execution_error', struct(...
                    'block_id', data.blockId, ...
                    'error_message', result), ...
                    elapsedMs);
            else
                obj.Logger.infoTimed('ChatUIController', 'code_execution_complete', struct(...
                    'block_id', data.blockId, ...
                    'result_length', strlength(result)), ...
                    elapsedMs);
            end

            % Send result back to UI
            obj.sendToJS('codeResult', struct(...
                'success', ~isError, ...
                'output', result, ...
                'blockId', data.blockId));

            % Notify
            notify(obj, 'CodeExecuted');
        end

        function onCopyCode(~, data)
            %ONCOPYCODE Handle code copy request

            clipboard('copy', data.code);
        end

        function onInsertCode(~, data)
            %ONINSERTCODE Handle code insert to editor

            % Insert code at cursor in MATLAB editor
            try
                editorObj = matlab.desktop.editor.getActive();
                if ~isempty(editorObj)
                    editorObj.insertTextAtPositionInLine(data.code, ...
                        editorObj.Selection(1), editorObj.Selection(2));
                end
            catch
                % Editor may not be available
            end
        end

        function onClearChat(obj, eventData)
            %ONCLEARCHAT Handle clear chat request
            %
            %   eventData may contain tabId for session-specific clearing

            % Get tabId if provided
            tabId = '';
            if nargin > 1 && isstruct(eventData) && isfield(eventData, 'tabId')
                tabId = char(eventData.tabId);
            end

            % Clear local streaming state (messages are stored in Python)
            obj.CurrentStreamText = '';
            obj.IsStreaming = false;

            % Clear Python conversation state (this resets the agent)
            if ~isempty(obj.PythonBridge)
                try
                    obj.PythonBridge.clear_conversation();

                    % Also clear tab state in Python (source of truth)
                    if ~isempty(tabId)
                        obj.PythonBridge.clear_tab(tabId);
                    end
                catch ME
                    warning('ChatUIController:ClearError', ...
                        'Error clearing Python conversation: %s', ME.message);
                end
            end

            % Update status
            obj.updateStatus('ready', 'Ready');

            % Log with tabId if available
            if ~isempty(tabId)
                obj.Logger.debug('ChatUIController', 'chat_cleared', struct('tabId', tabId));
            end
        end

        function sendCurrentSettings(obj)
            %SENDCURRENTSETTINGS Send current settings to JavaScript

            try
                settings = derivux.config.Settings.load();

                % Get auth info from CredentialStore
                authInfo = derivux.config.CredentialStore.getAuthInfo();

                % Get available models from Python registry
                availableModels = {};
                if ~isempty(obj.PythonBridge)
                    try
                        pyModels = obj.PythonBridge.get_available_models();
                        availableModels = obj.pyToJS(pyModels);
                    catch
                        % Fall back to empty - JS will use hardcoded defaults
                    end
                end

                % Ensure all values are the correct type for JavaScript
                settingsStruct = struct(...
                    'model', char(settings.model), ...
                    'theme', char(settings.theme), ...
                    'codeExecutionMode', char(settings.codeExecutionMode), ...
                    'loggingEnabled', logical(settings.loggingEnabled), ...
                    'logLevel', char(settings.logLevel), ...
                    'logSensitiveData', logical(settings.logSensitiveData), ...
                    'headlessMode', logical(settings.headlessMode), ...
                    'maxPollingDuration', double(settings.maxPollingDuration), ...
                    'allowBypassModeCycling', logical(settings.allowBypassModeCycling), ...
                    'authMethod', authInfo.authMethod, ...
                    'hasApiKey', authInfo.hasApiKey, ...
                    'apiKeyMasked', authInfo.apiKeyMasked, ...
                    'agent', char(settings.agent), ...
                    'autoExecute', logical(settings.autoExecute), ...
                    'bypassMode', logical(settings.bypassMode), ...
                    'extendedContext', logical(settings.extendedContext), ...
                    'availableModels', availableModels);
                obj.sendToJS('loadSettings', settingsStruct);
            catch ME
                % Send default settings if loading fails
                obj.Logger.warn('ChatUIController', 'settings_load_failed', struct(...
                    'error', ME.message));
                defaultSettings = struct(...
                    'model', 'claude-opus-4-6', ...
                    'theme', 'dark', ...
                    'codeExecutionMode', 'prompt', ...
                    'loggingEnabled', true, ...
                    'logLevel', 'INFO', ...
                    'logSensitiveData', true, ...
                    'headlessMode', true, ...
                    'maxPollingDuration', 86400, ...
                    'allowBypassModeCycling', false, ...
                    'authMethod', 'subscription', ...
                    'hasApiKey', false, ...
                    'apiKeyMasked', '', ...
                    'agent', 'build', ...
                    'autoExecute', false, ...
                    'bypassMode', false, ...
                    'extendedContext', false, ...
                    'availableModels', {});
                obj.sendToJS('loadSettings', defaultSettings);
            end
        end

        function handleSaveSettings(obj, data)
            %HANDLESAVESETTINGS Save settings from JavaScript

            try
                settings = derivux.config.Settings.load();

                % Update settings from data
                if isfield(data, 'model')
                    settings.model = data.model;
                end
                if isfield(data, 'theme')
                    settings.theme = data.theme;
                end
                if isfield(data, 'codeExecutionMode')
                    settings.codeExecutionMode = data.codeExecutionMode;
                end
                if isfield(data, 'loggingEnabled')
                    settings.loggingEnabled = data.loggingEnabled;
                end
                if isfield(data, 'logLevel')
                    settings.logLevel = data.logLevel;
                end
                if isfield(data, 'logSensitiveData')
                    settings.logSensitiveData = data.logSensitiveData;
                end
                if isfield(data, 'headlessMode')
                    settings.headlessMode = data.headlessMode;
                end
                if isfield(data, 'maxPollingDuration')
                    settings.maxPollingDuration = data.maxPollingDuration;
                end
                if isfield(data, 'allowBypassModeCycling')
                    settings.allowBypassModeCycling = data.allowBypassModeCycling;
                end

                % New agent-based architecture settings
                if isfield(data, 'agent')
                    settings.agent = data.agent;
                end
                if isfield(data, 'autoExecute')
                    settings.autoExecute = data.autoExecute;
                end
                if isfield(data, 'bypassMode')
                    settings.bypassMode = data.bypassMode;
                end

                % Extended context setting
                if isfield(data, 'extendedContext')
                    settings.extendedContext = logical(data.extendedContext);
                end

                settings.save();

                % Update Python bridge with extended context
                if ~isempty(obj.PythonBridge) && isfield(data, 'extendedContext')
                    try
                        obj.PythonBridge.update_extended_context(logical(data.extendedContext));
                    catch ME
                        warning('ChatUIController:ExtendedContextError', ...
                            'Error updating extended context in Python: %s', ME.message);
                    end
                end

                % Update Python bridge with new model
                if ~isempty(obj.PythonBridge) && isfield(data, 'model')
                    try
                        obj.PythonBridge.update_model(data.model);
                    catch ME
                        warning('ChatUIController:ModelUpdateError', ...
                            'Error updating model in Python: %s', ME.message);
                    end
                end

                % Update status bar to reflect new model (independent of Python bridge)
                if isfield(data, 'model')
                    obj.updateStatusBar();
                end

                % Update Logger with new settings
                if isfield(data, 'loggingEnabled') || isfield(data, 'logLevel') || isfield(data, 'logSensitiveData')
                    try
                        logger = derivux.logging.Logger.getInstance();
                        config = logger.getConfig();
                        if isfield(data, 'loggingEnabled')
                            config.Enabled = data.loggingEnabled;
                        end
                        if isfield(data, 'logLevel')
                            config.Level = derivux.logging.LogLevel.fromString(data.logLevel);
                        end
                        if isfield(data, 'logSensitiveData')
                            config.LogSensitiveData = data.logSensitiveData;
                        end
                    catch ME
                        warning('ChatUIController:LoggerUpdateError', ...
                            'Error updating logger settings: %s', ME.message);
                    end

                    % Update Python bridge logging settings (unified logging)
                    if ~isempty(obj.PythonBridge)
                        try
                            loggingConfig = py.dict(pyargs( ...
                                'enabled', settings.loggingEnabled, ...
                                'level', settings.logLevel, ...
                                'log_sensitive_data', settings.logSensitiveData, ...
                                'session_id', char(logger.getSessionId())));
                            obj.PythonBridge.configure_logging(loggingConfig);
                        catch ME
                            warning('ChatUIController:PythonLoggingError', ...
                                'Error updating Python logging: %s', ME.message);
                        end
                    end
                end

                % Update Python bridge with headless mode setting
                if ~isempty(obj.PythonBridge) && isfield(data, 'headlessMode')
                    try
                        obj.PythonBridge.set_headless_mode(data.headlessMode);
                    catch ME
                        warning('ChatUIController:HeadlessModeError', ...
                            'Error updating headless mode in Python: %s', ME.message);
                    end
                end

                % Update CodeExecutor headless mode
                if isfield(data, 'headlessMode')
                    obj.CodeExecutor.HeadlessMode = logical(data.headlessMode);
                end

            catch ME
                warning('ChatUIController:SettingsSaveError', ...
                    'Error saving settings: %s', ME.message);
            end
        end

        function handleSetAuthMethod(obj, data)
            %HANDLESETAUTHMETHOD Save authentication method preference

            try
                if isfield(data, 'method')
                    method = char(data.method);

                    % Save to settings
                    settings = derivux.config.Settings.load();
                    settings.authMethod = method;
                    settings.save();

                    % Also save to CredentialStore for persistence
                    derivux.config.CredentialStore.setAuthMethod(method);

                    % Update Python bridge
                    if ~isempty(obj.PythonBridge)
                        try
                            obj.PythonBridge.set_auth_method(method);
                        catch ME
                            warning('ChatUIController:AuthMethodError', ...
                                'Error updating auth method in Python: %s', ME.message);
                        end
                    end

                    % Update status bar
                    obj.updateStatusBar();

                    obj.Logger.info('ChatUIController', 'auth_method_changed', struct(...
                        'method', method));
                end
            catch ME
                warning('ChatUIController:SetAuthMethodError', ...
                    'Error setting auth method: %s', ME.message);
            end
        end

        function handleSwitchAuthMethod(obj, data)
            %HANDLESWITCHAUTHMETHOD Hot-switch authentication method
            %
            %   This method performs a hot-switch between authentication methods,
            %   reinitializing the Python SessionProcessor to use new credentials.
            %   Unlike handleSetAuthMethod which only saves the preference, this
            %   actually switches the active authentication.

            try
                % Get previous state for logging
                previousAuthInfo = derivux.config.CredentialStore.getAuthInfo();

                if ~isfield(data, 'method')
                    obj.Logger.warn('ChatUIController', 'auth_switch_no_method', struct(...
                        'error', 'No auth method specified in request'));
                    obj.sendToJS('authSwitchResult', struct(...
                        'success', false, ...
                        'message', 'No auth method specified'));
                    return;
                end

                method = char(data.method);

                % Log the start of auth switch with context
                obj.Logger.info('ChatUIController', 'auth_switch_started', struct(...
                    'target_method', method, ...
                    'previous_method', previousAuthInfo.authMethod, ...
                    'previous_has_api_key', previousAuthInfo.hasApiKey, ...
                    'previous_has_oauth', previousAuthInfo.hasOAuthToken, ...
                    'api_key_in_request', isfield(data, 'apiKey') && ~isempty(data.apiKey)));

                % Build credentials dict for Python
                credentials = py.dict();
                credentialSource = '';

                if strcmp(method, 'api_key')
                    % For API key mode, get key from request or storage
                    if isfield(data, 'apiKey') && ~isempty(data.apiKey)
                        apiKey = char(data.apiKey);
                        credentialSource = 'request';
                    else
                        % Try to get from CredentialStore
                        apiKey = derivux.config.CredentialStore.getApiKey();
                        credentialSource = 'stored';
                    end

                    if isempty(apiKey)
                        obj.Logger.warn('ChatUIController', 'auth_switch_missing_api_key', struct(...
                            'method', method, ...
                            'checked_request', true, ...
                            'checked_store', true));
                        obj.sendToJS('authSwitchResult', struct(...
                            'success', false, ...
                            'message', 'No API key available. Please enter an API key.'));
                        return;
                    end

                    obj.Logger.debug('ChatUIController', 'auth_switch_credentials', struct(...
                        'method', method, ...
                        'credential_source', credentialSource, ...
                        'key_length', length(apiKey)));

                    credentials{'api_key'} = apiKey;

                    % Store the key if it was provided in the request
                    if isfield(data, 'apiKey') && ~isempty(data.apiKey)
                        derivux.config.CredentialStore.setApiKey(apiKey);
                        obj.Logger.debug('ChatUIController', 'auth_api_key_stored', struct(...
                            'source', 'request'));
                    end

                elseif strcmp(method, 'subscription')
                    % For subscription mode, OAuth token is optional
                    % If stored, include it; otherwise SDK uses CLI auth
                    oauthToken = derivux.config.CredentialStore.getOAuthToken();
                    if ~isempty(oauthToken)
                        credentials{'oauth_token'} = oauthToken;
                        credentialSource = 'oauth_token';
                        obj.Logger.debug('ChatUIController', 'auth_switch_credentials', struct(...
                            'method', method, ...
                            'credential_source', 'stored_oauth_token'));
                    else
                        credentialSource = 'cli_auth';
                        obj.Logger.debug('ChatUIController', 'auth_switch_credentials', struct(...
                            'method', method, ...
                            'credential_source', 'cli_auth', ...
                            'note', 'Using CLI-stored credentials'));
                    end
                end

                % Call Python to perform the hot-switch
                if ~isempty(obj.PythonBridge)
                    obj.Logger.debug('ChatUIController', 'auth_switch_calling_python', struct(...
                        'method', method));

                    result = obj.PythonBridge.switch_auth_method(method, credentials);
                    result = obj.pyDictToStruct(result);

                    if result.success
                        % Update MATLAB-side settings
                        settings = derivux.config.Settings.load();
                        settings.authMethod = method;
                        settings.save();

                        derivux.config.CredentialStore.setAuthMethod(method);

                        % Update status bar
                        obj.updateStatusBar();

                        % Send success to UI
                        obj.sendToJS('authSwitchResult', struct(...
                            'success', true, ...
                            'message', char(result.message), ...
                            'authInfo', obj.pyDictToStruct(result.auth_info)));

                        % Also refresh full auth status
                        obj.sendAuthStatus();

                        % Log success with final state
                        finalAuthInfo = derivux.config.CredentialStore.getAuthInfo();
                        obj.Logger.info('ChatUIController', 'auth_switch_success', struct(...
                            'method', method, ...
                            'previous_method', previousAuthInfo.authMethod, ...
                            'credential_source', credentialSource, ...
                            'final_has_api_key', finalAuthInfo.hasApiKey, ...
                            'final_has_oauth', finalAuthInfo.hasOAuthToken));
                    else
                        obj.sendToJS('authSwitchResult', struct(...
                            'success', false, ...
                            'message', char(result.message)));

                        obj.Logger.warn('ChatUIController', 'auth_switch_failed', struct(...
                            'method', method, ...
                            'previous_method', previousAuthInfo.authMethod, ...
                            'error_message', char(result.message), ...
                            'credential_source', credentialSource));
                    end
                else
                    obj.Logger.error('ChatUIController', 'auth_switch_no_bridge', struct(...
                        'method', method, ...
                        'error', 'Python bridge not available'));
                    obj.sendToJS('authSwitchResult', struct(...
                        'success', false, ...
                        'message', 'Python bridge not available'));
                end

            catch ME
                % Format stack for logging
                stackInfo = '';
                if ~isempty(ME.stack)
                    stackInfo = sprintf('%s (line %d)', ME.stack(1).name, ME.stack(1).line);
                end

                obj.Logger.error('ChatUIController', 'auth_switch_exception', struct(...
                    'error', ME.message, ...
                    'identifier', ME.identifier, ...
                    'location', stackInfo));

                obj.sendToJS('authSwitchResult', struct(...
                    'success', false, ...
                    'message', ['Auth switch error: ', ME.message]));

                warning('ChatUIController:SwitchAuthMethodError', ...
                    'Error switching auth method: %s', ME.message);
            end
        end

        function handleTestAuthConnection(obj, data)
            %HANDLETESTAUTCONNECTION Test the current authentication setup
            %
            %   This diagnostic method tests whether authentication is properly
            %   configured and optionally makes a test API call to verify it works.

            try
                % Determine if we should make an actual API call
                makeApiCall = true;
                if isfield(data, 'makeApiCall')
                    makeApiCall = logical(data.makeApiCall);
                end

                obj.Logger.info('ChatUIController', 'auth_test_requested', struct(...
                    'make_api_call', makeApiCall));

                if ~isempty(obj.PythonBridge)
                    % Call Python to perform the test
                    result = obj.PythonBridge.test_auth_connection(makeApiCall);
                    result = obj.pyDictToStruct(result);

                    % Convert nested structs
                    if isfield(result, 'env_state')
                        result.envState = obj.pyDictToStruct(result.env_state);
                    end
                    if isfield(result, 'cli_status')
                        result.cliStatus = obj.pyDictToStruct(result.cli_status);
                    end
                    if isfield(result, 'api_test')
                        result.apiTest = obj.pyDictToStruct(result.api_test);
                    end

                    % Convert recommendations from Python list to cell array
                    if isfield(result, 'recommendations')
                        recs = result.recommendations;
                        if isa(recs, 'py.list')
                            result.recommendations = cell(recs);
                        end
                    end

                    obj.Logger.info('ChatUIController', 'auth_test_complete', struct(...
                        'success', result.success, ...
                        'auth_method', char(result.auth_method), ...
                        'diagnosis', char(result.diagnosis)));

                    % Send result to UI
                    obj.sendToJS('authTestResult', result);
                else
                    obj.Logger.error('ChatUIController', 'auth_test_no_bridge', struct(...
                        'error', 'Python bridge not available'));

                    obj.sendToJS('authTestResult', struct(...
                        'success', false, ...
                        'diagnosis', 'Python bridge not available', ...
                        'recommendations', {{'Restart the application'}}));
                end

            catch ME
                stackInfo = '';
                if ~isempty(ME.stack)
                    stackInfo = sprintf('%s (line %d)', ME.stack(1).name, ME.stack(1).line);
                end

                obj.Logger.error('ChatUIController', 'auth_test_exception', struct(...
                    'error', ME.message, ...
                    'identifier', ME.identifier, ...
                    'location', stackInfo));

                obj.sendToJS('authTestResult', struct(...
                    'success', false, ...
                    'diagnosis', ['Test error: ', ME.message], ...
                    'recommendations', {{'Check the logs for details'}}));
            end
        end

        function handleValidateApiKey(obj, data)
            %HANDLEVALIDATEAPIKEY Validate API key and store if valid

            try
                if ~isfield(data, 'apiKey')
                    obj.sendToJS('apiKeyValidationResult', struct(...
                        'valid', false, ...
                        'message', 'No API key provided'));
                    return;
                end

                apiKey = char(data.apiKey);

                % Use CredentialStore to validate format
                isValid = derivux.config.CredentialStore.validateApiKey(apiKey);

                if isValid
                    % Store the API key
                    derivux.config.CredentialStore.setApiKey(apiKey);

                    % Set in Python bridge environment
                    if ~isempty(obj.PythonBridge)
                        try
                            obj.PythonBridge.set_api_key(apiKey);
                        catch ME
                            warning('ChatUIController:ApiKeyEnvError', ...
                                'Error setting API key in Python: %s', ME.message);
                        end
                    end

                    % Get masked version for display
                    authInfo = derivux.config.CredentialStore.getAuthInfo();

                    obj.sendToJS('apiKeyValidationResult', struct(...
                        'valid', true, ...
                        'message', ['API key validated and stored: ', authInfo.apiKeyMasked]));

                    obj.Logger.info('ChatUIController', 'api_key_validated_and_stored');
                else
                    obj.sendToJS('apiKeyValidationResult', struct(...
                        'valid', false, ...
                        'message', 'Invalid API key format. Keys should start with "sk-ant-" and be 100+ characters.'));
                end
            catch ME
                obj.sendToJS('apiKeyValidationResult', struct(...
                    'valid', false, ...
                    'message', ['Validation error: ', ME.message]));
                warning('ChatUIController:ValidateApiKeyError', ...
                    'Error validating API key: %s', ME.message);
            end
        end

        function handleClearApiKey(obj)
            %HANDLECLEARAPIKEY Clear stored API key

            try
                % Clear from CredentialStore
                derivux.config.CredentialStore.clearApiKey();

                % Clear from Python bridge environment
                if ~isempty(obj.PythonBridge)
                    try
                        obj.PythonBridge.clear_api_key();
                    catch ME
                        warning('ChatUIController:ClearApiKeyEnvError', ...
                            'Error clearing API key in Python: %s', ME.message);
                    end
                end

                % Send updated status to UI
                obj.sendAuthStatus();

                obj.Logger.info('ChatUIController', 'api_key_cleared');
            catch ME
                warning('ChatUIController:ClearApiKeyError', ...
                    'Error clearing API key: %s', ME.message);
            end
        end

        function handleCliLogin(obj)
            %HANDLECLILOGIN Start Claude CLI login process
            %
            %   This will automatically install the Claude CLI if it's not
            %   already installed, then open the browser for authentication.

            try
                if ~isempty(obj.PythonBridge)
                    % Update status to show we're working
                    obj.sendToJS('cliLoginResult', struct(...
                        'started', false, ...
                        'installing', true, ...
                        'message', 'Checking Claude CLI installation...'));

                    result = obj.PythonBridge.start_cli_login();
                    result = obj.pyDictToStruct(result);

                    % Check for installing flag (CLI was just installed)
                    installing = false;
                    if isfield(result, 'installing')
                        installing = logical(result.installing);
                    end

                    obj.sendToJS('cliLoginResult', struct(...
                        'started', logical(result.started), ...
                        'installing', installing, ...
                        'message', char(result.message)));

                    obj.Logger.info('ChatUIController', 'cli_login_started', struct(...
                        'started', result.started, ...
                        'installing', installing));
                else
                    obj.sendToJS('cliLoginResult', struct(...
                        'started', false, ...
                        'installing', false, ...
                        'message', 'Python bridge not available'));
                end
            catch ME
                obj.sendToJS('cliLoginResult', struct(...
                    'started', false, ...
                    'installing', false, ...
                    'message', ['Login error: ', ME.message]));
                warning('ChatUIController:CliLoginError', ...
                    'Error starting CLI login: %s', ME.message);
            end
        end

        function sendAuthStatus(obj)
            %SENDAUTHSTATUS Send current authentication status to UI

            try
                % Get auth info from CredentialStore
                authInfo = derivux.config.CredentialStore.getAuthInfo();

                statusData = struct();
                statusData.authMethod = authInfo.authMethod;
                statusData.hasApiKey = authInfo.hasApiKey;
                statusData.apiKeyMasked = authInfo.apiKeyMasked;

                % Get CLI auth status from Python
                if ~isempty(obj.PythonBridge)
                    try
                        cliStatus = obj.PythonBridge.check_cli_auth_status();
                        cliStatus = obj.pyDictToStruct(cliStatus);
                        statusData.cliAuthenticated = logical(cliStatus.authenticated);
                        statusData.cliEmail = char(cliStatus.email);
                        statusData.cliMessage = char(cliStatus.message);
                    catch ME
                        statusData.cliAuthenticated = false;
                        statusData.cliEmail = '';
                        statusData.cliMessage = ['Error checking CLI status: ', ME.message];
                    end
                else
                    statusData.cliAuthenticated = false;
                    statusData.cliEmail = '';
                    statusData.cliMessage = 'Python bridge not available';
                end

                obj.sendToJS('authStatusUpdate', statusData);

            catch ME
                warning('ChatUIController:SendAuthStatusError', ...
                    'Error sending auth status: %s', ME.message);
            end
        end

        function handleSetExecutionMode(obj, data)
            %HANDLESETEXECUTIONMODE DEPRECATED - Handle legacy execution mode change
            %
            %   This method is kept for backward compatibility. New code should
            %   use the agent-based architecture with toggleAgent, setAutoExecute,
            %   and setBypassMode events instead.

            try
                if ~isfield(data, 'mode')
                    return;
                end

                mode = char(data.mode);
                settings = derivux.config.Settings.load();

                % Map old modes to new architecture
                if strcmp(mode, 'plan')
                    settings.agent = 'plan';
                    settings.autoExecute = false;
                    settings.bypassMode = false;
                elseif strcmp(mode, 'prompt')
                    settings.agent = 'build';
                    settings.autoExecute = false;
                    settings.bypassMode = false;
                elseif strcmp(mode, 'auto')
                    settings.agent = 'build';
                    settings.autoExecute = true;
                    settings.bypassMode = false;
                elseif strcmp(mode, 'bypass')
                    settings.agent = 'build';
                    settings.autoExecute = true;
                    settings.bypassMode = true;

                    obj.Logger.warn('ChatUIController', 'bypass_mode_enabled', struct(...
                        'warning', 'ALL SAFETY RESTRICTIONS DISABLED'));
                end

                settings.save();

                % Update Python bridge with new settings
                if ~isempty(obj.PythonBridge)
                    try
                        if strcmp(mode, 'plan')
                            obj.PythonBridge.toggle_primary_agent();
                        end
                        obj.PythonBridge.set_auto_execute(settings.autoExecute);
                        obj.PythonBridge.set_bypass_mode(settings.bypassMode);
                    catch
                        % Methods may not exist yet - that's OK
                    end
                end

                obj.Logger.info('ChatUIController', 'legacy_execution_mode_mapped', struct(...
                    'mode', mode, ...
                    'agent', settings.agent, ...
                    'autoExecute', settings.autoExecute, ...
                    'bypassMode', settings.bypassMode));

                % Update status bar
                obj.updateStatusBar();

            catch ME
                warning('ChatUIController:SetExecutionModeError', ...
                    'Error setting execution mode: %s', ME.message);
            end
        end

        function handleToggleAgent(obj, eventData)
            %HANDLETOGGLEAGENT Handle agent toggle from UI (new architecture)
            %
            %   The JavaScript UI toggles locally and sends the NEW agent name.
            %   We need to SWITCH to that agent (not toggle again, which would
            %   cause a double-toggle).

            try
                agentName = 'build';  % Default
                if isfield(eventData, 'agent')
                    agentName = char(eventData.agent);
                end

                % Switch Python to the specified agent (not toggle!)
                % The UI already toggled, so we sync Python to match
                isPending = false;
                if ~isempty(obj.PythonBridge)
                    try
                        % Use switch_agent to set the specific agent
                        % Returns struct with 'success' and 'pending' fields
                        result = obj.PythonBridge.switch_agent(agentName);
                        if isstruct(result) && isfield(result, 'pending')
                            isPending = logical(result.pending);
                        end
                    catch ME
                        obj.Logger.warn('ChatUIController', 'switch_agent_python_error', struct(...
                            'error', ME.message));
                    end
                end

                % Save agent to settings
                settings = derivux.config.Settings.load();
                settings.agent = agentName;
                settings.save();

                obj.Logger.info('ChatUIController', 'agent_switched', struct(...
                    'agent', agentName, ...
                    'pending', isPending));

                % Notify UI if mode change is pending
                if isPending
                    obj.sendToJS('agentPending', struct(...
                        'agent', agentName, ...
                        'message', 'Mode change will take effect on next message'));
                end

                % Update status bar
                obj.updateStatusBar();

            catch ME
                warning('ChatUIController:ToggleAgentError', ...
                    'Error toggling agent: %s', ME.message);
            end
        end

        function handleSetAutoExecute(obj, eventData)
            %HANDLESETAUTOEXECUTE Handle auto-execute toggle from UI
            %
            %   When enabled, tools that require ASK permission are
            %   automatically approved.

            try
                enabled = false;
                if isfield(eventData, 'enabled')
                    enabled = logical(eventData.enabled);
                end

                % Update Python bridge
                if ~isempty(obj.PythonBridge)
                    try
                        obj.PythonBridge.set_auto_execute(enabled);
                    catch ME
                        obj.Logger.warn('ChatUIController', 'set_auto_execute_python_error', struct(...
                            'error', ME.message));
                    end
                end

                % Save to settings
                settings = derivux.config.Settings.load();
                settings.autoExecute = enabled;
                settings.save();

                obj.Logger.info('ChatUIController', 'auto_execute_changed', struct(...
                    'enabled', enabled));

            catch ME
                warning('ChatUIController:SetAutoExecuteError', ...
                    'Error setting auto-execute: %s', ME.message);
            end
        end

        function handleSetBypassMode(obj, eventData)
            %HANDLESETBYPASSMODE Handle bypass mode toggle from UI
            %
            %   When enabled, CodeExecutor security blocks are disabled.
            %   This is DANGEROUS and should only be used when explicitly needed.

            try
                enabled = false;
                if isfield(eventData, 'enabled')
                    enabled = logical(eventData.enabled);
                end

                % Log warning for dangerous mode
                if enabled
                    obj.Logger.warn('ChatUIController', 'bypass_mode_enabled', struct(...
                        'warning', 'ALL SAFETY RESTRICTIONS DISABLED'));
                else
                    obj.Logger.info('ChatUIController', 'bypass_mode_disabled');
                end

                % Update Python bridge
                if ~isempty(obj.PythonBridge)
                    try
                        obj.PythonBridge.set_bypass_mode(enabled);
                    catch ME
                        obj.Logger.warn('ChatUIController', 'set_bypass_mode_python_error', struct(...
                            'error', ME.message));
                    end
                end

                % Save to settings
                settings = derivux.config.Settings.load();
                settings.bypassMode = enabled;
                settings.save();

            catch ME
                warning('ChatUIController:SetBypassModeError', ...
                    'Error setting bypass mode: %s', ME.message);
            end
        end

        function handleCreateSession(obj, eventData)
            %HANDLECREATESESSION Handle create session event from JavaScript
            %
            %   Called when user creates a new tab in the UI.
            %   Creates tab in Python (source of truth for tab state).

            try
                if ~isfield(eventData, 'tabId')
                    return;
                end

                tabId = char(eventData.tabId);
                label = '';
                if isfield(eventData, 'label')
                    label = char(eventData.label);
                end

                % Create in Python (source of truth)
                if ~isempty(obj.PythonBridge)
                    obj.PythonBridge.create_tab(tabId, label);

                    % Redirect MATLAB logger to conversation directory
                    try
                        convDir = char(obj.PythonBridge.get_conversation_dir(tabId));
                        if ~isempty(convDir)
                            obj.Logger.setConversationDir(convDir);
                        end
                    catch
                        % Non-fatal: MATLAB log stays in bootstrap location
                    end
                end

                obj.Logger.info('ChatUIController', 'session_created', struct(...
                    'tabId', tabId, 'label', label));
            catch ME
                obj.Logger.warn('ChatUIController', 'create_session_error', struct(...
                    'error', ME.message));
            end
        end

        function handleCloseSession(obj, eventData)
            %HANDLECLOSESESSION Handle close session event from JavaScript
            %
            %   Called when user closes a tab in the UI.
            %   Closes tab in Python (source of truth for tab state).

            try
                if ~isfield(eventData, 'tabId')
                    return;
                end

                tabId = char(eventData.tabId);

                % Close in Python (source of truth)
                if ~isempty(obj.PythonBridge)
                    obj.PythonBridge.close_tab(tabId);
                end

                obj.Logger.info('ChatUIController', 'session_closed', struct(...
                    'tabId', tabId));
            catch ME
                obj.Logger.warn('ChatUIController', 'close_session_error', struct(...
                    'error', ME.message));
            end
        end

        function handleSwitchSession(obj, eventData)
            %HANDLESWITCHSESSION Handle switch session event from JavaScript
            %
            %   SIMPLIFIED: Python's to_js() now guarantees JavaScript-compatible output.
            %   This handler is just a pass-through - switch in Python and send to JS.

            try
                if ~isfield(eventData, 'tabId')
                    return;
                end

                tabId = char(eventData.tabId);
                scrollPos = 0;

                if isfield(eventData, 'scrollPos')
                    scrollPos = double(eventData.scrollPos);
                elseif isfield(eventData, 'scrollPosition')
                    scrollPos = double(eventData.scrollPosition);
                end

                % Switch in Python and get JS-ready session data
                if ~isempty(obj.PythonBridge)
                    % Get current active tab ID before switching
                    currentState = obj.PythonBridge.get_all_tab_state();
                    fromTabId = char(currentState{'activeTabId'});

                    % Switch tab in Python - returns JavaScript-compatible dict
                    pySessionData = obj.PythonBridge.switch_tab(fromTabId, tabId, scrollPos);

                    % Redirect MATLAB logger to the new conversation directory
                    try
                        convDir = char(obj.PythonBridge.get_conversation_dir(tabId));
                        if ~isempty(convDir)
                            obj.Logger.setConversationDir(convDir);
                        end
                    catch
                        % Non-fatal: MATLAB log stays in previous location
                    end

                    % Convert using unified pyToJS() function
                    if ~isempty(pySessionData)
                        jsData = obj.pyToJS(pySessionData);

                        % Log session switch with message count
                        msgCount = 0;
                        if isfield(jsData, 'messages')
                            msgCount = numel(jsData.messages);
                        end

                        obj.Logger.info('ChatUIController', 'session_switched', struct(...
                            'tabId', tabId, ...
                            'fromTabId', fromTabId, ...
                            'messageCount', msgCount));

                        obj.sendToJS('sessionLoaded', jsData);
                    end
                end
            catch ME
                obj.Logger.warn('ChatUIController', 'switch_session_error', struct(...
                    'error', ME.message, ...
                    'tabId', tabId));
                % Send error to JS so user sees the problem
                obj.sendToJS('sessionError', struct(...
                    'error', ME.message, ...
                    'tabId', tabId));
            end
        end

        function handleInterruptRequest(obj, ~)
            %HANDLEINTERRUPTREQUEST Handle interrupt request from JavaScript
            %
            %   Called when user presses ESC twice (double-ESC) to interrupt
            %   the current Claude request. Similar to Claude Code's behavior.

            try
                % Check if we're actually streaming
                if ~obj.IsStreaming
                    obj.Logger.debug('ChatUIController', 'interrupt_ignored_not_streaming');
                    return;
                end

                % Prevent multiple interrupts
                if obj.IsInterrupting
                    obj.Logger.debug('ChatUIController', 'interrupt_ignored_already_interrupting');
                    return;
                end

                obj.IsInterrupting = true;

                obj.Logger.info('ChatUIController', 'interrupt_requested', struct(...
                    'trace_id', obj.CurrentTraceId, ...
                    'initiating_tab', obj.InitiatingTabId));

                % Stop polling immediately
                obj.stopPolling();

                % Interrupt the Python process
                if ~isempty(obj.PythonBridge)
                    try
                        obj.PythonBridge.interrupt_process();
                    catch ME
                        obj.Logger.warn('ChatUIController', 'interrupt_python_error', struct(...
                            'error', ME.message));
                    end
                end

                % Append interrupted message to stream
                if ~isempty(obj.CurrentStreamText)
                    obj.sendStreamChunk(newline + newline + '_[Response interrupted by user]_');
                end

                % End streaming
                obj.endStreaming();

                % Send interrupt complete event to JavaScript
                obj.sendToJS('interruptComplete', struct('timestamp', now));

                % Reset interrupt state
                obj.IsInterrupting = false;

                obj.Logger.info('ChatUIController', 'interrupt_complete', struct(...
                    'trace_id', obj.CurrentTraceId));

            catch ME
                obj.IsInterrupting = false;
                obj.Logger.error('ChatUIController', 'interrupt_error', struct(...
                    'error', ME.message));
                warning('ChatUIController:InterruptError', ...
                    'Error handling interrupt: %s', ME.message);
            end
        end

        function handleRequestFullState(obj, ~)
            %HANDLEREQUESTFULLSTATE Return complete tab state to JavaScript
            %
            %   SIMPLIFIED: Python's to_js() now guarantees JavaScript-compatible output.
            %   This handler is just a pass-through - get state from Python and send to JS.

            try
                if isempty(obj.PythonBridge)
                    obj.sendToJS('fullStateResponse', struct('tabs', {{}}, ...
                        'activeTabId', '', 'nextTabNumber', 1));
                    return;
                end

                % Get complete state from Python (to_js() output)
                pyState = obj.PythonBridge.get_all_tab_state();

                % Convert using unified pyToJS() function
                jsData = obj.pyToJS(pyState);

                obj.sendToJS('fullStateResponse', jsData);

                % Log with tab count
                tabCount = 0;
                if isfield(jsData, 'tabs')
                    if iscell(jsData.tabs)
                        tabCount = numel(jsData.tabs);
                    elseif isstruct(jsData.tabs)
                        tabCount = numel(jsData.tabs);
                    end
                end

                obj.Logger.info('ChatUIController', 'full_state_sent', struct(...
                    'tab_count', tabCount));

            catch ME
                obj.Logger.error('ChatUIController', 'request_full_state_error', struct(...
                    'error', ME.message));
                % Send empty state on error (JS will create initial tab)
                obj.sendToJS('fullStateResponse', struct('tabs', {{}}, ...
                    'activeTabId', '', 'nextTabNumber', 1));
            end
        end

        function handleRecoverSession(obj, eventData)
            %HANDLERECOVERSESSION Recover a session by its session ID
            %
            %   SIMPLIFIED: Python's to_js() now guarantees JavaScript-compatible output.

            try
                if ~isfield(eventData, 'sessionId')
                    obj.sendToJS('sessionRecoveryFailed', struct('sessionId', '', ...
                        'error', 'No session ID provided'));
                    return;
                end

                sessionId = char(eventData.sessionId);

                if isempty(obj.PythonBridge)
                    obj.sendToJS('sessionRecoveryFailed', struct('sessionId', sessionId, ...
                        'error', 'Python bridge not available'));
                    return;
                end

                % Try to recover the session from Python (returns to_js() output)
                pySessionData = obj.PythonBridge.recover_session(sessionId);

                if isempty(pySessionData) || isa(pySessionData, 'py.NoneType')
                    obj.sendToJS('sessionRecoveryFailed', struct('sessionId', sessionId, ...
                        'error', 'Session not found'));
                    obj.Logger.warn('ChatUIController', 'session_recovery_failed', struct(...
                        'session_id', sessionId));
                    return;
                end

                % Convert using unified pyToJS() function
                sessionData = obj.pyToJS(pySessionData);

                % Send recovered session to JavaScript
                obj.sendToJS('sessionRecovered', sessionData);

                tabId = '';
                if isfield(sessionData, 'tabId')
                    tabId = sessionData.tabId;
                end

                obj.Logger.info('ChatUIController', 'session_recovered', struct(...
                    'session_id', sessionId, ...
                    'tab_id', tabId));

            catch ME
                obj.Logger.error('ChatUIController', 'recover_session_error', struct(...
                    'error', ME.message));
                sessionId = '';
                if isfield(eventData, 'sessionId')
                    sessionId = char(eventData.sessionId);
                end
                obj.sendToJS('sessionRecoveryFailed', struct('sessionId', sessionId, ...
                    'error', ME.message));
            end
        end

        function handleSaveScrollPosition(obj, eventData)
            %HANDLESAVESCROLLPOSITION Save scroll position for a tab
            %
            %   Called by JavaScript when user scrolls or switches tabs

            try
                if ~isfield(eventData, 'tabId') || ~isfield(eventData, 'scrollPosition')
                    return;
                end

                tabId = char(eventData.tabId);
                scrollPos = double(eventData.scrollPosition);

                if ~isempty(obj.PythonBridge)
                    obj.PythonBridge.save_scroll_position(tabId, scrollPos);
                end
            catch ME
                obj.Logger.warn('ChatUIController', 'save_scroll_error', struct(...
                    'error', ME.message));
            end
        end

        function handleAddMessageToState(obj, eventData)
            %HANDLEADDMESSAGETOSTATE Add a message to tab state in Python
            %
            %   Called by JavaScript when user sends a message or assistant responds

            try
                if ~isfield(eventData, 'tabId') || ~isfield(eventData, 'role') || ~isfield(eventData, 'content')
                    return;
                end

                tabId = char(eventData.tabId);
                role = char(eventData.role);
                content = char(eventData.content);

                % Get images if present
                images = {};
                if isfield(eventData, 'images')
                    images = eventData.images;
                end

                if ~isempty(obj.PythonBridge)
                    obj.PythonBridge.add_message(tabId, role, content, py.list(images));
                end

                obj.Logger.debug('ChatUIController', 'message_added_to_state', struct(...
                    'tabId', tabId, 'role', role));

            catch ME
                obj.Logger.warn('ChatUIController', 'add_message_error', struct(...
                    'error', ME.message));
            end
        end

        function handleUpdateStreamingState(obj, eventData)
            %HANDLEUPDATESTREAMINGSTATE Update streaming state in Python
            %
            %   Called by JavaScript during streaming to keep Python in sync

            try
                if ~isfield(eventData, 'tabId')
                    return;
                end

                tabId = char(eventData.tabId);
                isStreaming = false;
                currentText = '';

                if isfield(eventData, 'isStreaming')
                    isStreaming = logical(eventData.isStreaming);
                end
                if isfield(eventData, 'currentText')
                    currentText = char(eventData.currentText);
                end

                if ~isempty(obj.PythonBridge)
                    obj.PythonBridge.update_streaming_state(tabId, isStreaming, currentText);
                end

            catch ME
                obj.Logger.warn('ChatUIController', 'update_streaming_error', struct(...
                    'error', ME.message));
            end
        end

        function handleDismissIntervention(obj, ~)
            %HANDLEDISMISSINTERVENTION Dismiss pending intervention in Python
            %
            %   Called by JavaScript when user cancels or dismisses the
            %   execution intent modal without selecting a mode.

            try
                if ~isempty(obj.PythonBridge)
                    obj.PythonBridge.dismiss_intervention();
                    obj.Logger.debug('ChatUIController', 'intervention_dismissed');
                end
            catch ME
                obj.Logger.warn('ChatUIController', 'dismiss_intervention_error', struct(...
                    'error', ME.message));
            end
        end

        function checkForPendingIntervention(obj)
            %CHECKFORPENDINGINTERVENTION Check if there's an execution intent intervention
            %
            %   Called after streaming completes to check for pending
            %   interventions (specifically execution_intent in Plan mode).

            try
                if isempty(obj.PythonBridge)
                    return;
                end

                % Get pending intervention from Python
                intervention = obj.PythonBridge.get_pending_intervention();

                if ~isempty(intervention)
                    intervention = obj.pyDictToStruct(intervention);

                    % Only handle execution_intent type
                    if isfield(intervention, 'type') && strcmp(char(intervention.type), 'execution_intent')
                        obj.Logger.info('ChatUIController', 'execution_intent_detected', struct(...
                            'confidence', intervention.confidence));

                        % Send prompt to JavaScript
                        obj.sendToJS('executionIntentPrompt', struct(...
                            'type', char(intervention.type), ...
                            'message', char(intervention.message), ...
                            'confidence', intervention.confidence, ...
                            'suggested_mode', char(intervention.suggested_mode)));
                    end
                end

            catch ME
                obj.Logger.warn('ChatUIController', 'check_intervention_error', struct(...
                    'error', ME.message));
            end
        end

        function updateTabStatus(obj, tabId, status)
            %UPDATETABSTATUS Send tab status update to JavaScript
            %
            %   updateTabStatus(obj, tabId, status)
            %
            %   tabId: The tab/session ID
            %   status: Status string ('ready', 'working', 'attention', 'unread')

            obj.sendToJS('tabStatusUpdate', struct(...
                'tabId', tabId, ...
                'status', status));
        end

        function onUIReady(obj)
            %ONUIREADY Handle UI ready signal

            obj.IsReady = true;

            % Detect and send theme to UI
            currentTheme = obj.detectMatlabTheme();
            obj.sendToJS('setTheme', struct('theme', currentTheme));

            % Update status bar with model, project, git info
            obj.updateStatusBar();

            % Note: Welcome message is now shown by JavaScript TabManager
            % when creating the initial tab
        end

        function themeStr = detectMatlabTheme(obj)
            %DETECTMATLABTHEME Detect current MATLAB theme (light or dark)

            themeStr = 'light';  % Default to light

            try
                % Try to get theme from settings (R2025a+)
                s = settings;
                if isprop(s.matlab, 'appearance') && ...
                   isprop(s.matlab.appearance, 'MATLABTheme')
                    themeValue = s.matlab.appearance.MATLABTheme.ActiveValue;
                    if contains(lower(char(themeValue)), 'dark')
                        themeStr = 'dark';
                    end
                end
            catch
                % Fallback: check figure theme if available
                try
                    if ~isempty(obj.ParentFigure) && isvalid(obj.ParentFigure)
                        figTheme = obj.ParentFigure.Theme;
                        if ~isempty(figTheme)
                            baseStyle = figTheme.BaseColorStyle;
                            if strcmpi(baseStyle, 'dark')
                                themeStr = 'dark';
                            end
                        end
                    end
                catch
                    % Keep default light theme
                end
            end
        end

        function addMessage(obj, role, content)
            %ADDMESSAGE Add a message to the UI
            %
            %   Note: Messages are stored in Python, not MATLAB.
            %   This method only sends the message to the JavaScript UI.

            % Send to UI for display
            obj.sendToJS('showMessage', struct('role', role, 'content', content));
        end

        function sendToJS(obj, eventName, data)
            %SENDTOJS Send data to JavaScript

            if obj.IsReady && ~isempty(obj.HTMLComponent) && isvalid(obj.HTMLComponent)
                sendEventToHTMLSource(obj.HTMLComponent, eventName, data);
            end
        end

        function [processedMessage, hasContext] = processContextCommand(obj, message)
            %PROCESSCONTEXTCOMMAND Check for /context command and process it
            %
            %   Returns:
            %       processedMessage: Message with /context stripped if present
            %       hasContext: true if /context command was used

            hasContext = false;
            processedMessage = message;

            % Check if message starts with /context
            trimmedMsg = strtrim(message);
            if startsWith(trimmedMsg, '/context', 'IgnoreCase', true)
                hasContext = true;

                % Remove /context from the message
                remainder = strtrim(trimmedMsg(9:end));  % Length of '/context' is 8

                if isempty(remainder)
                    % Just /context alone - add a prompt for Claude
                    processedMessage = 'Please analyze my current MATLAB workspace and Simulink model (if open).';
                else
                    % /context followed by a question
                    processedMessage = remainder;
                end

                obj.Logger.info('ChatUIController', 'context_command_used', struct(...
                    'has_followup', ~isempty(remainder)));
            end
        end

        function contextStr = buildFullContext(obj)
            %BUILDFULLCONTEXT Build full workspace + Simulink context string
            %
            %   Returns combined context from workspace and open Simulink model

            contextStr = '';

            % Add workspace context
            workspaceCtx = obj.WorkspaceProvider.getWorkspaceContext();
            if ~isempty(workspaceCtx)
                contextStr = ['## MATLAB Workspace Context', newline, workspaceCtx];
            end

            % Add Simulink context if available
            if ~isempty(obj.SimulinkBridge)
                simulinkCtx = obj.SimulinkBridge.buildSimulinkContext();
                if ~isempty(simulinkCtx)
                    if ~isempty(contextStr)
                        contextStr = [contextStr, newline, newline];
                    end
                    contextStr = [contextStr, '## Simulink Model Context', newline, simulinkCtx];
                end
            end
        end

        function gitInfo = getGitInfo(~)
            %GETGITINFO Get git branch and diff statistics
            %
            %   Returns struct with fields:
            %       branch: Current branch name (empty if not in a repo)
            %       additions: Total lines added (uncommitted)
            %       deletions: Total lines deleted (uncommitted)

            gitInfo = struct('branch', '', 'additions', 0, 'deletions', 0);

            try
                % Get current branch name (2 second timeout to prevent UI hang)
                if isunix
                    [status, branch] = system('timeout 2 git rev-parse --abbrev-ref HEAD 2>/dev/null');
                else
                    % Windows: no timeout utility, but less common for MATLAB users
                    [status, branch] = system('git rev-parse --abbrev-ref HEAD 2>nul');
                end
                if status == 0 && ~isempty(strtrim(branch))
                    gitInfo.branch = strtrim(branch);
                end

                % Get diff statistics (3 second timeout - this command can be slow on large repos)
                if isunix
                    [status, diffstat] = system('timeout 3 git diff --numstat HEAD 2>/dev/null');
                else
                    [status, diffstat] = system('git diff --numstat HEAD 2>nul');
                end
                if status == 0 && ~isempty(strtrim(diffstat))
                    lines = strsplit(strtrim(diffstat), newline);
                    for i = 1:numel(lines)
                        if isempty(strtrim(lines{i}))
                            continue;
                        end
                        parts = strsplit(lines{i});
                        if numel(parts) >= 2
                            % First column is additions, second is deletions
                            addVal = str2double(parts{1});
                            delVal = str2double(parts{2});
                            if ~isnan(addVal)
                                gitInfo.additions = gitInfo.additions + addVal;
                            end
                            if ~isnan(delVal)
                                gitInfo.deletions = gitInfo.deletions + delVal;
                            end
                        end
                    end
                end
            catch
                % Git not available or not in a repo - return defaults
            end
        end

        function shortName = getModelShortName(obj)
            %GETMODELSHORTNAME Get a short display name for the current model
            %   Dynamically parses version from model ID pattern:
            %   claude-{family}-{major}-{minor}[-datestamp]

            shortName = 'Claude';  % Default fallback

            try
                settings = derivux.config.Settings.load();
                modelId = char(settings.model);

                parts = strsplit(modelId, '-');
                if numel(parts) >= 4
                    family = parts{2};
                    version = [parts{3}, '.', parts{4}];
                    shortName = [upper(family(1)), family(2:end), ' ', version];
                elseif numel(parts) >= 2
                    % Fallback: capitalize the family name
                    shortName = [upper(parts{2}(1)), parts{2}(2:end)];
                end
            catch
                % Use default if settings can't be loaded
            end
        end

        function updateStatusBar(obj)
            %UPDATESTATUSBAR Send current status bar data to JavaScript UI
            %
            %   Sends model name, project name, git branch, diff stats, auth method,
            %   and execution mode

            try
                % Get model short name
                modelName = obj.getModelShortName();

                % Get project name from current directory
                [~, projectName] = fileparts(pwd);

                % Get git information
                gitInfo = obj.getGitInfo();

                % Get auth method
                authMethod = derivux.config.CredentialStore.getAuthMethod();

                % Get agent-based settings
                settings = derivux.config.Settings.load();
                agent = char(settings.agent);
                autoExecute = logical(settings.autoExecute);
                bypassMode = logical(settings.bypassMode);

                % Send to UI
                obj.sendToJS('statusBarUpdate', struct(...
                    'model', char(modelName), ...
                    'project', char(projectName), ...
                    'branch', char(gitInfo.branch), ...
                    'additions', gitInfo.additions, ...
                    'deletions', gitInfo.deletions, ...
                    'authMethod', authMethod, ...
                    'agent', agent, ...
                    'autoExecute', autoExecute, ...
                    'bypassMode', bypassMode));

            catch ME
                obj.Logger.warn('ChatUIController', 'status_bar_update_failed', struct(...
                    'error', ME.message));
            end
        end

        function s = pyDictToStruct(obj, pyDict)
            %PYDICTTOSTRUCT Convert Python dict to MATLAB struct (recursively)
            %   DEPRECATED: Use pyToJS() for new code.

            if ~isa(pyDict, 'py.dict')
                s = pyDict;
                return;
            end

            s = struct(pyDict);

            % Recursively convert nested py.dict fields
            fields = fieldnames(s);
            for i = 1:length(fields)
                fieldVal = s.(fields{i});
                if isa(fieldVal, 'py.dict')
                    s.(fields{i}) = obj.pyDictToStruct(fieldVal);
                elseif isa(fieldVal, 'py.str')
                    s.(fields{i}) = char(fieldVal);
                end
            end
        end

        function jsData = pyToJS(obj, pyObj)
            %PYTOJS Convert Python object to JavaScript-compatible MATLAB format
            %
            %   UNIFIED CONVERSION: This single method replaces all the previous
            %   conversion functions (convertSessionToJS, convertPyDictToStruct,
            %   convertPyListToCell, etc.).
            %
            %   Key features:
            %   - Converts py.dict to MATLAB struct
            %   - Converts py.list to MATLAB struct array (for proper JS array serialization)
            %   - Handles all Python primitives (str, int, float, bool, None)
            %   - Recursive conversion for nested structures
            %
            %   Usage:
            %       jsData = obj.pyToJS(pySessionData);
            %       obj.sendToJS('sessionLoaded', jsData);

            % Handle None/NoneType
            if isa(pyObj, 'py.NoneType') || (isa(pyObj, 'py.type') && pyObj == py.None)
                jsData = [];
                return;
            end

            % Try to catch py.None through comparison
            try
                if pyObj == py.None
                    jsData = [];
                    return;
                end
            catch
                % Not comparable to py.None, continue processing
            end

            % Handle Python dict
            if isa(pyObj, 'py.dict')
                jsData = struct();
                keys = cell(py.list(pyObj.keys()));

                for i = 1:length(keys)
                    key = char(keys{i});
                    % Ensure key is valid MATLAB field name
                    if isvarname(key)
                        jsData.(key) = obj.pyToJS(pyObj{key});
                    else
                        % Convert invalid field names (e.g., with spaces or special chars)
                        validKey = matlab.lang.makeValidName(key);
                        jsData.(validKey) = obj.pyToJS(pyObj{key});
                    end
                end
                return;
            end

            % Handle Python list
            % Normalize struct fields then use JSON round-trip for proper array serialization
            if isa(pyObj, 'py.list')
                pyList = cell(pyObj);
                n = length(pyList);

                if n == 0
                    jsData = {};  % Empty cell array for empty list
                    return;
                end

                % Convert each item recursively
                converted = cell(1, n);
                for i = 1:n
                    converted{i} = obj.pyToJS(pyList{i});
                end

                % Check if all items are structs - if so, normalize fields
                allStructs = true;
                for i = 1:n
                    if ~isstruct(converted{i})
                        allStructs = false;
                        break;
                    end
                end

                if allStructs && n > 0
                    % CRITICAL: Normalize all structs to have the same fields AND types
                    % This ensures struct array build succeeds and webwindow serializes correctly

                    % Step 1: Collect all unique field names and determine field types
                    allFields = {};
                    fieldTypes = struct();  % Map field name -> 'cell', 'struct', 'double', etc.
                    for i = 1:n
                        fnames = fieldnames(converted{i});
                        for j = 1:length(fnames)
                            fname = fnames{j};
                            if ~ismember(fname, allFields)
                                allFields{end+1} = fname; %#ok<AGROW>
                            end
                            % Track the type of non-empty values
                            val = converted{i}.(fname);
                            if ~isempty(val)
                                if isstruct(val)
                                    fieldTypes.(fname) = 'struct';
                                elseif iscell(val)
                                    fieldTypes.(fname) = 'cell';
                                else
                                    fieldTypes.(fname) = 'other';
                                end
                            end
                        end
                    end

                    % Step 2: Add missing fields with TYPE-COMPATIBLE empty values
                    % This is critical: all fields must have same type across structs
                    for i = 1:n
                        for j = 1:length(allFields)
                            fname = allFields{j};
                            if ~isfield(converted{i}, fname)
                                % Add missing field
                                if isfield(fieldTypes, fname)
                                    ftype = fieldTypes.(fname);
                                    if strcmp(ftype, 'struct')
                                        converted{i}.(fname) = struct([]);
                                    elseif strcmp(ftype, 'cell')
                                        converted{i}.(fname) = {};
                                    else
                                        converted{i}.(fname) = [];
                                    end
                                else
                                    converted{i}.(fname) = [];
                                end
                            else
                                % Field exists but might be empty with wrong type
                                % Normalize empty values to match expected type
                                val = converted{i}.(fname);
                                if isempty(val) && isfield(fieldTypes, fname)
                                    ftype = fieldTypes.(fname);
                                    if strcmp(ftype, 'struct') && ~isstruct(val)
                                        converted{i}.(fname) = struct([]);
                                    elseif strcmp(ftype, 'cell') && ~iscell(val)
                                        converted{i}.(fname) = {};
                                    end
                                end
                            end
                        end
                    end
                end

                % Use JSON round-trip to normalize the data structure
                try
                    jsonStr = jsonencode(converted);
                    decoded = jsondecode(jsonStr);

                    % Check if jsondecode returned a cell array (happens when values differ)
                    % If so, manually build struct array for proper webwindow serialization
                    if iscell(decoded) && ~isempty(decoded)
                        % Manually build struct array from cell array
                        % All structs now have the same field names after normalization
                        try
                            jsData = decoded{1};
                            for i = 2:length(decoded)
                                jsData(end+1) = decoded{i}; %#ok<AGROW>
                            end
                        catch
                            % If struct array build fails, keep cell array
                            jsData = decoded;
                        end
                    else
                        jsData = decoded;
                    end
                catch ME
                    % If JSON round-trip fails, log and return cell array
                    warning('pyToJS: JSON round-trip failed: %s', ME.message);
                    jsData = converted;
                end
                return;
            end

            % Handle Python primitives
            if isa(pyObj, 'py.str')
                jsData = char(pyObj);
            elseif isa(pyObj, 'py.int')
                jsData = double(pyObj);
            elseif isa(pyObj, 'py.float')
                jsData = double(pyObj);
            elseif isa(pyObj, 'py.bool')
                jsData = logical(pyObj);
            else
                % Unknown type - try to convert or pass through
                try
                    jsData = double(pyObj);
                catch
                    try
                        jsData = char(pyObj);
                    catch
                        jsData = pyObj;
                    end
                end
            end
        end
    end
end

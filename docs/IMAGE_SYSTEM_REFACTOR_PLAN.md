# Image System Refactoring Plan

## Current State (After Fix)

The image capture now works for both traditional figures and uifigures. However, the system has several areas that could be improved for better modularity, user experience, and maintainability.

### Current Data Flow

```
┌─────────────────────────────────────────────────────────────────────────────┐
│ MATLAB Execution                                                            │
│ t = 0:0.01:2*pi; y = sin(t); figure; plot(t,y);                            │
└─────────────────────────────────────────────────────────────────────────────┘
                                    │
                                    ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│ Worker (subprocess)                                                         │
│ - Executes code via MATLAB Engine API                                       │
│ - Captures figures with exportgraphics() → temp PNG files                   │
│ - Returns file paths in JSON response                                       │
└─────────────────────────────────────────────────────────────────────────────┘
                                    │
                                    ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│ SubprocessClient                                                            │
│ - Reads PNG files from temp paths                                           │
│ - Converts to base64                                                        │
│ - Deletes temp files                                                        │
│ - Returns ExecutionResult with figures array                                │
└─────────────────────────────────────────────────────────────────────────────┘
                                    │
                                    ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│ MatlabExecuteTool                                                           │
│ - Wraps figures as ToolResult content blocks                                │
│ - Returns to SDK                                                            │
└─────────────────────────────────────────────────────────────────────────────┘
                                    │
                                    ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│ _McpToolAdapter (processor.py)                                              │
│ - Pushes images to image_queue for streaming display                        │
│ - Returns result to Claude SDK                                              │
└─────────────────────────────────────────────────────────────────────────────┘
                                    │
                    ┌───────────────┴───────────────┐
                    │                               │
                    ▼                               ▼
┌───────────────────────────────┐   ┌───────────────────────────────────────┐
│ image_queue → poll_async_     │   │ Claude sees image in tool result      │
│ content() → ChatUIController  │   │ (for context in conversation)         │
└───────────────────────────────┘   └───────────────────────────────────────┘
                    │
                    ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│ ChatUIController.sendImage()                                                │
│ - Sends to JavaScript for display                                           │
│ - Also calls add_streaming_image() to persist                               │
└─────────────────────────────────────────────────────────────────────────────┘
                    │
                    ├───────────────────────────────┐
                    ▼                               ▼
┌───────────────────────────────┐   ┌───────────────────────────────────────┐
│ JavaScript renderImage()      │   │ SessionState.pending_images           │
│ (immediate display)           │   │ (persists on finalize_stream)         │
└───────────────────────────────┘   └───────────────────────────────────────┘
```

## Problems with Current System

### 1. Multiple Paths for Image Data
- Images flow through image_queue AND SDK tool results
- Dual-path creates complexity and potential inconsistencies

### 2. Base64 Memory Overhead
- Every image is base64 encoded (33% size increase)
- Large images held in memory multiple times
- Passed through multiple layers

### 3. No Image Caching
- Same figure regenerated if user switches tabs
- No deduplication of identical images

### 4. Limited Image Formats
- Only PNG supported (hardcoded)
- No SVG for vector graphics (smaller, scalable)

### 5. Logging Inconsistencies
- Worker logs to stderr (captured as "Worker stderr:")
- Main process logs through structured logger
- No unified tracing through image pipeline

---

## Proposed Refactoring

### Phase 1: Unified Image Pipeline (Priority: High)

**Goal:** Single path for all images with consistent handling.

#### 1.1 Create `ImageStore` Module

```
python/derivux/media/
├── __init__.py
├── store.py         # ImageStore class
├── types.py         # ImageData, ImageRef dataclasses
└── capture.py       # Figure capture utilities
```

**ImageStore responsibilities:**
- Store images with unique IDs
- Handle encoding/decoding
- Manage lifecycle (cleanup stale images)
- Provide retrieval by ID

```python
# media/store.py
@dataclass
class ImageRef:
    """Reference to a stored image."""
    id: str
    media_type: str
    width: int
    height: int
    caption: str = ""
    alt_text: str = ""
    source_tool: str = ""

    def to_js(self) -> Dict[str, Any]:
        """Convert to JS-compatible dict."""
        return {
            "id": self.id,
            "media_type": self.media_type,
            "caption": self.caption,
            "alt_text": self.alt_text,
            "source_tool": self.source_tool,
        }

class ImageStore:
    """Central store for images during a session."""

    def store(self, data: bytes, media_type: str, **metadata) -> ImageRef:
        """Store image and return reference."""
        ...

    def get_base64(self, image_id: str) -> Optional[str]:
        """Get base64 data for an image."""
        ...

    def get_bytes(self, image_id: str) -> Optional[bytes]:
        """Get raw bytes for an image."""
        ...

    def cleanup_stale(self, max_age_seconds: int = 3600):
        """Remove images older than max_age."""
        ...
```

#### 1.2 Refactor Worker Figure Capture

Move figure capture to dedicated module:

```python
# media/capture.py
def capture_figures(engine) -> List[ImageRef]:
    """Capture all MATLAB figures.

    Returns ImageRefs that point to the global ImageStore.
    """
    ...
```

#### 1.3 Simplify Data Flow

New flow:
```
Worker → ImageStore.store() → ImageRef
                    ↓
            ToolResult contains ImageRef
                    ↓
            _McpToolAdapter detects ImageRef
                    ↓
            Emit to ChatUIController
                    ↓
            JS requests image data via ID
```

Benefits:
- Single source of truth for images
- No duplicate base64 encoding
- Images can be served on-demand

---

### Phase 2: Improved Image Display (Priority: Medium)

#### 2.1 Lightbox/Modal for Full-Size View

Add click-to-expand functionality:

```javascript
// components/imageViewer.js
function showImageModal(imageId) {
    // Create modal overlay
    // Show full-resolution image
    // Add zoom controls
    // Add download button
}
```

#### 2.2 Image Gallery for Multiple Figures

When multiple figures are generated, display as gallery:

```html
<div class="image-gallery">
    <div class="gallery-thumb" data-id="img-1">
        <img src="..." />
        <span class="caption">Figure 1</span>
    </div>
    <div class="gallery-thumb" data-id="img-2">
        <img src="..." />
        <span class="caption">Figure 2</span>
    </div>
</div>
```

#### 2.3 Download/Export Options

- Download as PNG
- Download as SVG (if available)
- Copy to clipboard
- Open in MATLAB figure window

---

### Phase 3: Format Support (Priority: Low)

#### 3.1 SVG Support

For plots that benefit from vector graphics:

```python
# In worker capture
def capture_as_svg(fig_handle) -> Optional[bytes]:
    """Export figure as SVG for scalable display."""
    # Use MATLAB's SVG export
    engine.evalc(f"exportgraphics({fig_handle}, '{path}', 'ContentType', 'vector')")
```

#### 3.2 Animated GIF Support

For time-series or simulation results:

```python
def capture_animation(fig_handles: List) -> Optional[bytes]:
    """Create animated GIF from sequence of figures."""
    ...
```

---

### Phase 4: Logging Consolidation (Priority: High)

#### 4.1 Worker Logging via Structured Format

Instead of stderr prints, use JSON structured logs:

```python
# worker.py
def log_structured(level: str, component: str, event: str, data: dict):
    """Send structured log via stderr in JSON format."""
    msg = {
        "level": level,
        "component": component,
        "event": event,
        "data": data,
        "timestamp": datetime.utcnow().isoformat()
    }
    print(f"LOG:{json.dumps(msg)}", file=sys.stderr, flush=True)
```

#### 4.2 SubprocessClient Log Parser

```python
# subprocess_client.py
def _process_stderr_line(self, line: str):
    if line.startswith("LOG:"):
        log_data = json.loads(line[4:])
        self._logger.log(log_data["level"], log_data["component"],
                        log_data["event"], log_data["data"])
    else:
        # Legacy stderr handling
        self._logger.debug("Worker", "stderr", {"message": line})
```

---

## Implementation Order

### Sprint 1: Foundation (1-2 days)
1. [ ] Create `python/derivux/media/` module structure
2. [ ] Implement `ImageStore` with basic store/get
3. [ ] Refactor `worker.py` to use new capture module
4. [ ] Add logging consolidation

### Sprint 2: Integration (1-2 days)
5. [ ] Update `SubprocessClient` to work with `ImageRef`
6. [ ] Update `MatlabExecuteTool` for new image format
7. [ ] Update `_McpToolAdapter` image handling
8. [ ] Update `ChatUIController` to request images by ID

### Sprint 3: UI Improvements (1-2 days)
9. [ ] Add lightbox/modal component
10. [ ] Add image gallery for multiple figures
11. [ ] Add download/export options
12. [ ] Update CSS styling

### Sprint 4: Polish (1 day)
13. [ ] Add SVG export option
14. [ ] Performance testing with large images
15. [ ] Documentation update
16. [ ] Test tab switching and persistence

---

## File Changes Summary

| File | Changes |
|------|---------|
| `python/derivux/media/__init__.py` | NEW - Module exports |
| `python/derivux/media/store.py` | NEW - ImageStore class |
| `python/derivux/media/types.py` | NEW - ImageRef, ImageData |
| `python/derivux/media/capture.py` | NEW - Figure capture utilities |
| `python/derivux/engine/worker.py` | MODIFY - Use capture module, structured logs |
| `python/derivux/engine/subprocess_client.py` | MODIFY - Handle ImageRef, parse logs |
| `python/derivux/matlab/execute.py` | MODIFY - Use ImageRef in results |
| `python/derivux/session/processor.py` | MODIFY - ImageRef handling |
| `python/derivux/session/session.py` | MODIFY - Store ImageRef not base64 |
| `python/derivux/bridge.py` | MODIFY - Serve images by ID |
| `toolbox/+derivux/ChatUIController.m` | MODIFY - Request images by ID |
| `toolbox/chat_ui/js/components/messages.js` | MODIFY - Lazy load images |
| `toolbox/chat_ui/js/components/imageViewer.js` | NEW - Lightbox/modal |
| `toolbox/chat_ui/css/images.css` | NEW - Image styling |

---

## Success Criteria

1. **Functionality**: Images display correctly during streaming and persist across tab switches
2. **Performance**: Large images don't cause UI lag
3. **Memory**: No memory leaks from accumulated base64 strings
4. **UX**: Users can click to expand, download, and interact with images
5. **Logging**: All image operations traceable through unified log system
6. **Maintainability**: Clear separation of concerns, single image pipeline

---

## Notes

- The current fix (exportgraphics + pending_images) works. This refactoring improves architecture.
- Backward compatibility: Keep support for inline base64 during transition
- Consider MATLAB version compatibility for SVG export (R2020a+)

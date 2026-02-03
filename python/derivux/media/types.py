"""Image data types for the Derivux media system.

This module defines the core data structures used throughout the image
pipeline. The key abstraction is the separation between:

- ImageData: The actual image bytes and metadata
- ImageRef: A lightweight reference that can be passed around without
  copying the full image data

This separation allows efficient handling of large images while
maintaining a clean API.
"""

from dataclasses import dataclass, field
from typing import Any, Dict, Optional
import time
import uuid


@dataclass
class ImageData:
    """Container for actual image data.

    Stores the raw bytes along with metadata about the image.
    This is the "heavy" object that lives in ImageStore.
    """
    id: str
    data: bytes
    media_type: str
    width: Optional[int] = None
    height: Optional[int] = None
    caption: str = ""
    alt_text: str = ""
    source_tool: str = ""
    created_at: float = field(default_factory=time.time)

    @classmethod
    def create(
        cls,
        data: bytes,
        media_type: str = "image/png",
        caption: str = "",
        alt_text: str = "",
        source_tool: str = "",
        width: Optional[int] = None,
        height: Optional[int] = None
    ) -> "ImageData":
        """Create a new ImageData with a generated ID."""
        image_id = f"img_{uuid.uuid4().hex[:12]}"
        return cls(
            id=image_id,
            data=data,
            media_type=media_type,
            width=width,
            height=height,
            caption=caption,
            alt_text=alt_text,
            source_tool=source_tool
        )

    @property
    def size_bytes(self) -> int:
        """Size of the image data in bytes."""
        return len(self.data)

    def to_ref(self) -> "ImageRef":
        """Create a lightweight reference to this image."""
        return ImageRef(
            id=self.id,
            media_type=self.media_type,
            width=self.width,
            height=self.height,
            caption=self.caption,
            alt_text=self.alt_text,
            source_tool=self.source_tool
        )


@dataclass
class ImageRef:
    """Lightweight reference to a stored image.

    This is the "light" object that gets passed through the system.
    It contains all metadata needed for display but not the actual
    image bytes. The image data can be retrieved from ImageStore
    using the ID when needed.
    """
    id: str
    media_type: str
    width: Optional[int] = None
    height: Optional[int] = None
    caption: str = ""
    alt_text: str = ""
    source_tool: str = ""

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for serialization."""
        return {
            "id": self.id,
            "media_type": self.media_type,
            "width": self.width,
            "height": self.height,
            "caption": self.caption,
            "alt_text": self.alt_text,
            "source_tool": self.source_tool,
        }

    def to_js(self) -> Dict[str, Any]:
        """Convert to JS-compatible dict for sending to frontend."""
        result = {
            "id": self.id,
            "media_type": self.media_type,
            "source_tool": self.source_tool,
        }
        if self.caption:
            result["caption"] = self.caption
        if self.alt_text:
            result["alt_text"] = self.alt_text
        if self.width:
            result["width"] = self.width
        if self.height:
            result["height"] = self.height
        return result

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ImageRef":
        """Create from dictionary."""
        return cls(
            id=data["id"],
            media_type=data.get("media_type", "image/png"),
            width=data.get("width"),
            height=data.get("height"),
            caption=data.get("caption", ""),
            alt_text=data.get("alt_text", ""),
            source_tool=data.get("source_tool", "")
        )

"""Central image store for the Derivux media system.

The ImageStore is a singleton that manages all images during a session.
It provides:

- Storage with automatic ID generation
- Retrieval by ID (raw bytes or base64)
- Automatic cleanup of stale images
- Thread-safe operations

Architecture:
    Images are stored in memory with their metadata. The store can be
    queried to get base64-encoded data for transmission to the frontend,
    or raw bytes for other processing.

Usage:
    store = get_image_store()
    ref = store.store(png_bytes, "image/png", caption="Sine wave")
    # Later...
    base64_data = store.get_base64(ref.id)
"""

import base64
import threading
import time
from typing import Dict, List, Optional

from .types import ImageData, ImageRef
from ..logger import get_logger


# Module-level singleton
_image_store: Optional["ImageStore"] = None
_store_lock = threading.Lock()


def get_image_store() -> "ImageStore":
    """Get the global ImageStore instance."""
    global _image_store
    if _image_store is None:
        with _store_lock:
            if _image_store is None:
                _image_store = ImageStore()
    return _image_store


def reset_image_store() -> None:
    """Reset the global ImageStore (for testing)."""
    global _image_store
    with _store_lock:
        if _image_store is not None:
            _image_store.clear()
        _image_store = None


class ImageStore:
    """Central store for images during a session.

    Thread-safe storage for images with automatic cleanup of stale entries.
    """

    def __init__(self, max_age_seconds: int = 3600, max_images: int = 100):
        """Initialize the image store.

        Args:
            max_age_seconds: Maximum age before an image is considered stale
            max_images: Maximum number of images to store before pruning
        """
        self._images: Dict[str, ImageData] = {}
        self._lock = threading.RLock()
        self._max_age = max_age_seconds
        self._max_images = max_images
        self._logger = get_logger()

    def store(
        self,
        data: bytes,
        media_type: str = "image/png",
        caption: str = "",
        alt_text: str = "",
        source_tool: str = "",
        width: Optional[int] = None,
        height: Optional[int] = None
    ) -> ImageRef:
        """Store an image and return a reference.

        Args:
            data: Raw image bytes
            media_type: MIME type (e.g., 'image/png')
            caption: Human-readable caption
            alt_text: Accessibility text
            source_tool: Tool that created the image
            width: Image width in pixels (optional)
            height: Image height in pixels (optional)

        Returns:
            ImageRef that can be used to retrieve the image later
        """
        image = ImageData.create(
            data=data,
            media_type=media_type,
            caption=caption,
            alt_text=alt_text,
            source_tool=source_tool,
            width=width,
            height=height
        )

        with self._lock:
            # Prune if we're at capacity
            if len(self._images) >= self._max_images:
                self._prune_oldest()

            self._images[image.id] = image

            self._logger.debug("ImageStore", "image_stored", {
                "id": image.id,
                "media_type": media_type,
                "size_bytes": len(data),
                "has_caption": bool(caption),
                "source_tool": source_tool,
                "total_images": len(self._images),
            })

        return image.to_ref()

    def get(self, image_id: str) -> Optional[ImageData]:
        """Get the full ImageData by ID.

        Args:
            image_id: The image ID

        Returns:
            ImageData if found, None otherwise
        """
        with self._lock:
            return self._images.get(image_id)

    def get_bytes(self, image_id: str) -> Optional[bytes]:
        """Get raw image bytes by ID.

        Args:
            image_id: The image ID

        Returns:
            Raw bytes if found, None otherwise
        """
        with self._lock:
            image = self._images.get(image_id)
            return image.data if image else None

    def get_base64(self, image_id: str) -> Optional[str]:
        """Get base64-encoded image data by ID.

        Args:
            image_id: The image ID

        Returns:
            Base64 string if found, None otherwise
        """
        with self._lock:
            image = self._images.get(image_id)
            if image:
                return base64.b64encode(image.data).decode("utf-8")
            return None

    def get_ref(self, image_id: str) -> Optional[ImageRef]:
        """Get an ImageRef by ID.

        Args:
            image_id: The image ID

        Returns:
            ImageRef if found, None otherwise
        """
        with self._lock:
            image = self._images.get(image_id)
            return image.to_ref() if image else None

    def exists(self, image_id: str) -> bool:
        """Check if an image exists in the store.

        Args:
            image_id: The image ID

        Returns:
            True if the image exists
        """
        with self._lock:
            return image_id in self._images

    def delete(self, image_id: str) -> bool:
        """Delete an image from the store.

        Args:
            image_id: The image ID

        Returns:
            True if the image was deleted, False if not found
        """
        with self._lock:
            if image_id in self._images:
                del self._images[image_id]
                self._logger.debug("ImageStore", "image_deleted", {
                    "id": image_id,
                })
                return True
            return False

    def cleanup_stale(self, max_age_seconds: Optional[int] = None) -> int:
        """Remove images older than the specified age.

        Args:
            max_age_seconds: Maximum age in seconds (uses default if not specified)

        Returns:
            Number of images removed
        """
        max_age = max_age_seconds if max_age_seconds is not None else self._max_age
        cutoff = time.time() - max_age
        removed = 0

        with self._lock:
            stale_ids = [
                img_id for img_id, img in self._images.items()
                if img.created_at < cutoff
            ]
            for img_id in stale_ids:
                del self._images[img_id]
                removed += 1

            if removed > 0:
                self._logger.info("ImageStore", "cleanup_stale", {
                    "removed": removed,
                    "remaining": len(self._images),
                })

        return removed

    def clear(self) -> int:
        """Clear all images from the store.

        Returns:
            Number of images cleared
        """
        with self._lock:
            count = len(self._images)
            self._images.clear()
            if count > 0:
                self._logger.info("ImageStore", "cleared", {
                    "removed": count,
                })
            return count

    def list_refs(self) -> List[ImageRef]:
        """Get references to all stored images.

        Returns:
            List of ImageRefs for all stored images
        """
        with self._lock:
            return [img.to_ref() for img in self._images.values()]

    def stats(self) -> Dict:
        """Get statistics about the store.

        Returns:
            Dict with count, total_bytes, oldest_age_seconds
        """
        with self._lock:
            if not self._images:
                return {
                    "count": 0,
                    "total_bytes": 0,
                    "oldest_age_seconds": 0,
                }

            total_bytes = sum(img.size_bytes for img in self._images.values())
            oldest = min(img.created_at for img in self._images.values())

            return {
                "count": len(self._images),
                "total_bytes": total_bytes,
                "oldest_age_seconds": int(time.time() - oldest),
            }

    def _prune_oldest(self) -> None:
        """Remove the oldest images to make room for new ones.

        Called internally when at capacity. Removes 25% of images.
        """
        to_remove = max(1, len(self._images) // 4)

        # Sort by creation time and remove oldest
        sorted_images = sorted(
            self._images.items(),
            key=lambda x: x[1].created_at
        )

        for img_id, _ in sorted_images[:to_remove]:
            del self._images[img_id]

        self._logger.debug("ImageStore", "pruned_oldest", {
            "removed": to_remove,
            "remaining": len(self._images),
        })

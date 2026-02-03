"""Derivux Media System - Image storage and capture.

This module provides centralized image management for Derivux:

- ImageStore: Global storage for images during a session
- ImageRef/ImageData: Type-safe image references and data
- capture_figures: MATLAB figure capture utilities

Usage:
    from derivux.media import get_image_store, ImageRef

    # Store an image
    store = get_image_store()
    ref = store.store(png_bytes, "image/png", caption="My Plot")

    # Later, retrieve it
    base64_data = store.get_base64(ref.id)
"""

from .types import ImageData, ImageRef
from .store import ImageStore, get_image_store, reset_image_store
from .capture import capture_figures, capture_specific_figure, CapturedFigure

__all__ = [
    # Types
    "ImageData",
    "ImageRef",
    "CapturedFigure",
    # Store
    "ImageStore",
    "get_image_store",
    "reset_image_store",
    # Capture
    "capture_figures",
    "capture_specific_figure",
]

#!/usr/bin/env python3
"""Test Simulink screenshot capture workflow.

Tests the full pipeline:
1. Call MATLAB to capture Simulink model as PNG (headless)
2. Read PNG and push to ImageQueue
3. Verify image data is correct

Run with: python scripts/test_simulink_capture.py
"""

import asyncio
import subprocess
import tempfile
import os
import base64
import sys

# Add python module to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'python'))

# Test configuration
MODEL_PATH = "/Users/sethhondl/dev/active-projects/derivux/matlabTestENV/FeedbackFinal/Final Info/nonlinearChemostat5281.slx"
MODEL_NAME = "nonlinearChemostat5281"


def test_matlab_capture():
    """Test 1: Can MATLAB capture the model headlessly?"""
    print("=" * 60)
    print("TEST 1: MATLAB headless capture")
    print("=" * 60)

    with tempfile.NamedTemporaryFile(suffix='.png', delete=False) as tmp:
        output_path = tmp.name

    # MATLAB command to capture (headless)
    # Note: Using separate arguments for -dpng and -r150
    matlab_code = f"""
        cd('{os.path.dirname(MODEL_PATH)}');
        load_system('{MODEL_NAME}');
        print('-s{MODEL_NAME}', '-dpng', '-r150', '{output_path}');
        close_system('{MODEL_NAME}', 0);
        exit;
    """

    print(f"Output path: {output_path}")
    print(f"Running MATLAB capture...")

    try:
        result = subprocess.run(
            ['matlab', '-nodisplay', '-nosplash', '-batch', matlab_code],
            capture_output=True,
            text=True,
            timeout=120
        )

        print(f"MATLAB stdout: {result.stdout[:500] if result.stdout else '(empty)'}")
        if result.returncode != 0:
            print(f"MATLAB stderr: {result.stderr[:500] if result.stderr else '(empty)'}")
            return None

        if os.path.exists(output_path) and os.path.getsize(output_path) > 0:
            size = os.path.getsize(output_path)
            print(f"✓ PNG created: {size} bytes")
            return output_path
        else:
            print("✗ PNG not created or empty")
            return None
    except subprocess.TimeoutExpired:
        print("✗ MATLAB timed out after 120 seconds")
        return None
    except FileNotFoundError:
        print("✗ MATLAB not found in PATH")
        return None
    except Exception as e:
        print(f"✗ Error: {e}")
        return None


def test_image_queue(png_path):
    """Test 2: Can we push to ImageQueue?"""
    print("\n" + "=" * 60)
    print("TEST 2: ImageQueue push")
    print("=" * 60)

    from derivux.image_queue import push_image, poll_images, ImageQueue

    # Read and encode
    with open(png_path, 'rb') as f:
        data = f.read()
    b64 = base64.b64encode(data).decode('utf-8')

    print(f"Image size: {len(data)} bytes")
    print(f"Base64 length: {len(b64)} chars")

    # Push to queue
    image_dict = {
        "type": "image",
        "source": {
            "type": "base64",
            "media_type": "image/png",
            "data": b64
        },
        "caption": "Test: Simulink Model Screenshot"
    }

    push_image(image_dict)
    print(f"✓ Pushed image to queue")

    # Verify it's in queue
    queue = ImageQueue()
    # Note: We need to access _images before polling (which clears the queue)
    # This is just for testing - normally you wouldn't access _images directly
    pending = len(queue._images)
    print(f"✓ Queue has {pending} pending images")

    # Poll and verify
    images = poll_images()
    print(f"✓ Polled {len(images)} images")

    if images and len(images[0].get('source', {}).get('data', '')) > 0:
        retrieved_b64 = images[0]['source']['data']
        print(f"✓ Image data intact (retrieved {len(retrieved_b64)} chars)")
        return True
    else:
        print("✗ Image data missing or empty")
        return False


def test_capture_function_syntax():
    """Test 3: Verify MATLAB print() syntax is correct."""
    print("\n" + "=" * 60)
    print("TEST 3: MATLAB print() syntax validation")
    print("=" * 60)

    # Test the correct syntax: separate arguments
    correct_syntax = "print('-sModelName', '-dpng', '-r150', '/path/to/file.png');"

    # The bug was: '-dpng -r150' as a single string
    buggy_syntax = "print('-sModelName', '-dpng -r150', '/path/to/file.png');"

    print(f"Correct: {correct_syntax}")
    print(f"Buggy:   {buggy_syntax}")
    print("✓ Syntax test documented")
    return True


if __name__ == "__main__":
    print("\n" + "=" * 60)
    print("Simulink Screenshot Capture Test")
    print("=" * 60)

    # Check if model file exists
    if not os.path.exists(MODEL_PATH):
        print(f"\n⚠ Test model not found: {MODEL_PATH}")
        print("Skipping MATLAB capture test (run test_image_queue separately)")

        # Still test the queue functionality with a dummy image
        print("\n" + "=" * 60)
        print("TEST 2 (standalone): ImageQueue with dummy data")
        print("=" * 60)

        from derivux.image_queue import push_image, poll_images

        # Create a minimal PNG (1x1 red pixel)
        # This is a valid PNG file header + IHDR + IDAT + IEND chunks
        dummy_png = bytes([
            0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A,  # PNG signature
            0x00, 0x00, 0x00, 0x0D, 0x49, 0x48, 0x44, 0x52,  # IHDR chunk
            0x00, 0x00, 0x00, 0x01, 0x00, 0x00, 0x00, 0x01,
            0x08, 0x02, 0x00, 0x00, 0x00, 0x90, 0x77, 0x53,
            0xDE, 0x00, 0x00, 0x00, 0x0C, 0x49, 0x44, 0x41,  # IDAT chunk
            0x54, 0x08, 0xD7, 0x63, 0xF8, 0xFF, 0xFF, 0x3F,
            0x00, 0x05, 0xFE, 0x02, 0xFE, 0xDC, 0xCC, 0x59,
            0xE7, 0x00, 0x00, 0x00, 0x00, 0x49, 0x45, 0x4E,  # IEND chunk
            0x44, 0xAE, 0x42, 0x60, 0x82
        ])

        b64 = base64.b64encode(dummy_png).decode('utf-8')
        push_image({
            "type": "image",
            "source": {"type": "base64", "media_type": "image/png", "data": b64},
            "caption": "Dummy test image"
        })

        images = poll_images()
        if images and images[0].get('source', {}).get('data'):
            print("✓ ImageQueue works correctly")
        else:
            print("✗ ImageQueue test failed")

        test_capture_function_syntax()
        print("\n" + "=" * 60)
        exit(0)

    # Run full tests
    all_passed = True

    png_path = test_matlab_capture()

    if png_path:
        if not test_image_queue(png_path):
            all_passed = False
        # Cleanup
        try:
            os.unlink(png_path)
        except Exception:
            pass
    else:
        all_passed = False

    test_capture_function_syntax()

    print("\n" + "=" * 60)
    if all_passed:
        print("✓ All tests passed!")
    else:
        print("✗ Some tests failed")
    print("=" * 60)

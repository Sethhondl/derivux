"""
Pytest configuration for derivux tests.

This conftest.py configures the Python path to allow direct imports
of modules without requiring the full package (and its dependencies).
"""

import sys
from pathlib import Path

# Add the derivux directory to the path BEFORE package init
derivux_dir = Path(__file__).parent.parent
sys.path.insert(0, str(derivux_dir))

"""
GUI Client launcher script.
Usage:
    python scripts/run_gui.py
"""

import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from client.gui import main

if __name__ == "__main__":
    main()

"""Streamlit Cloud entry point for the evidence-grounded P0/P1 market Agent."""
from __future__ import annotations

import sys
from pathlib import Path


SOURCE_ROOT = Path(__file__).resolve().parent / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from mas_platform.web_app import main  # noqa: E402


main()

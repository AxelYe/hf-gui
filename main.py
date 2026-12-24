"""Project entry point used by `python main.py` and by Nuitka builds."""
from __future__ import annotations

from hf_model_manager.app import main

if __name__ == "__main__":
    raise SystemExit(main())

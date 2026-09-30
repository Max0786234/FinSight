from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parents[1]
load_dotenv(ROOT_DIR / ".env")


def get_data_root() -> Path:
    raw_path = os.getenv("DATA_ROOT") or os.getenv("RAW_DATA_DIR") or str(ROOT_DIR / "data")
    return Path(raw_path).expanduser().resolve()


def get_raw_data_root() -> Path:
    return Path(os.getenv("RAW_DATA_DIR", str(ROOT_DIR / "data" / "raw"))).expanduser().resolve()

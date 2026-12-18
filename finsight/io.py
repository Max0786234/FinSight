"""Crash-safe artifact writes.

A pipeline stage that dies half-way through ``DataFrame.to_csv`` would otherwise leave a truncated
CSV that the next stage (or the dashboard) reads as if it were complete. Every artifact is written
to a temporary file in the destination folder and moved into place with ``os.replace``, which is
atomic on POSIX and Windows when source and target are on the same volume.
"""

from __future__ import annotations

import hashlib
import os
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import IO, Any

import pandas as pd


def atomic_write(path: str | Path, write: Callable[[IO[Any]], None], *, mode: str = "w") -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    handle, temp_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=target.parent)
    try:
        kwargs = {"encoding": "utf-8", "newline": ""} if "b" not in mode else {}
        with os.fdopen(handle, mode, **kwargs) as stream:
            write(stream)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_name, target)
    except BaseException:
        Path(temp_name).unlink(missing_ok=True)
        raise
    return target


def atomic_write_csv(frame: pd.DataFrame, path: str | Path, **to_csv_kwargs: Any) -> Path:
    """``frame.to_csv(path, index=False)``, but never a partial file and always ``\n`` line endings.

    pandas defaults to ``os.linesep``, so the same data hashed differently on Windows (CRLF) and
    Linux/CI/Docker (LF); a fixed terminator makes run-manifest hashes comparable across machines.
    """
    to_csv_kwargs.setdefault("index", False)
    to_csv_kwargs.setdefault("lineterminator", "\n")
    return atomic_write(path, lambda stream: frame.to_csv(stream, **to_csv_kwargs))


def atomic_write_text(text: str, path: str | Path) -> Path:
    return atomic_write(path, lambda stream: stream.write(text))


def file_sha256(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()

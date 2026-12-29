"""Data and configuration file path handling."""
from __future__ import annotations

import os
from pathlib import Path


def resolve_path(path: str | Path, *, create_parent: bool = False) -> Path:
    """Expand environment variables and ~, and optionally create the parent folder."""
    resolved = Path(os.path.expandvars(str(path))).expanduser()
    if create_parent:
        resolved.parent.mkdir(parents=True, exist_ok=True)
    return resolved

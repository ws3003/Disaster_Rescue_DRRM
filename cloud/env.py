"""Load simple KEY=VALUE environment files without overriding existing env."""

from __future__ import annotations

import os
from pathlib import Path


def load_env_file(path: str | Path = "/etc/drrm-cloud.env") -> bool:
    path = Path(path)
    if not path.is_file():
        return False
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return False
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if not key:
            continue
        os.environ.setdefault(key, value.strip().strip('"'))
    return True

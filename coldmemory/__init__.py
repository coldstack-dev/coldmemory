"""ColdMemory: private memory bundles, checked against live disk, served over local MCP."""

import os
from pathlib import Path

__version__ = "0.3.1"


def resolve_v2_spec_path(env=None) -> Path | None:
    settings = os.environ if env is None else env
    path = settings.get("COLDMEMORY_V2_SPEC")
    return Path(path) if path else None

"""The ML person's registry.json: the current version of each model (Backend Guide 10.4).

    {"crowd": {"current": "v0.2.0-lgbm", "previous": "v0.1.0-rules"}, ...}

scripts/sync_models.ps1 copies it into models_cache/ (REGISTRY_PATH; mounted read-only into the
api and worker containers). Read by GET /v1/models/status and by the model client's cache guard:
a cached crowd/safety answer is served only when its model_version is the registry's current
one, so a sync (switch or rollback) stops old entries being served at once, in every process,
without a restart.

The registry stores versions without the model prefix ("v0.2.0-lgbm"); answers carry it
("crowd-v0.2.0-lgbm"). current_version() returns the prefixed form so the two compare equal.
"""

from __future__ import annotations

import json
import logging
import threading
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

_lock = threading.Lock()
# path -> ((mtime_ns, size), parsed registry or None); re-read only when the file changes
_seen: dict[str, tuple[tuple[int, int], dict[str, Any] | None]] = {}


def read_registry(path: str) -> dict[str, Any] | None:
    """The parsed registry.json, or None when the file is missing or unreadable."""
    file = Path(path)
    if not file.is_file():
        return None
    try:
        # utf-8-sig: registry.json saved by Windows tools (PowerShell, Notepad) starts with a BOM
        data = json.loads(file.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def prefixed(model: str, version: Any) -> str | None:
    """'v0.1.0-rules' -> 'crowd-v0.1.0-rules' (already prefixed or None: unchanged)."""
    if version is None:
        return None
    text = str(version)
    return text if text.startswith(f"{model}-") else f"{model}-{text}"


def version_in(registry: dict[str, Any] | None, model: str) -> str | None:
    """The registry's current version for `model`, prefixed; None when it has none."""
    entry = (registry or {}).get(model)
    return prefixed(model, entry.get("current")) if isinstance(entry, dict) else None


def current_version(path: str, model: str) -> str | None:
    """version_in(read_registry(path), model), re-reading the file only after it changed.

    Called on every cached model call, so it costs one stat() when nothing changed.
    """
    try:
        stat = Path(path).stat()
        stamp = (stat.st_mtime_ns, stat.st_size)
    except OSError:
        with _lock:
            _seen.pop(path, None)
        return None
    with _lock:
        cached = _seen.get(path)
    if cached is None or cached[0] != stamp:
        registry = read_registry(path)
        if registry is None:
            log.warning("registry %s is unreadable; cache guard uses the live versions", path)
        cached = (stamp, registry)
        with _lock:
            _seen[path] = cached
    return version_in(cached[1], model)

"""registry.json reader shared by /v1/models/status and the model cache guard (B7)."""

from __future__ import annotations

import json
import os
from pathlib import Path

from app.data.registry import current_version, prefixed, read_registry, version_in


def test_versions_get_the_model_prefix_once() -> None:
    assert prefixed("crowd", "v0.2.0-lgbm") == "crowd-v0.2.0-lgbm"
    assert prefixed("crowd", "crowd-v0.2.0-lgbm") == "crowd-v0.2.0-lgbm"
    assert prefixed("crowd", None) is None
    registry = {"crowd": {"current": "v0.2.0-lgbm"}, "delay": "broken", "eta": {}}
    assert version_in(registry, "crowd") == "crowd-v0.2.0-lgbm"
    assert version_in(registry, "delay") is None and version_in(registry, "eta") is None
    assert version_in(None, "crowd") is None


def test_missing_unreadable_and_bom_files(tmp_path: Path) -> None:
    path = tmp_path / "registry.json"
    assert read_registry(str(path)) is None and current_version(str(path), "crowd") is None
    path.write_text("{not json", encoding="utf-8")
    assert read_registry(str(path)) is None
    path.write_text(json.dumps({"crowd": {"current": "v1"}}), encoding="utf-8-sig")  # PowerShell
    assert read_registry(str(path)) == {"crowd": {"current": "v1"}}


def test_current_version_rereads_only_after_the_file_changed(tmp_path: Path) -> None:
    path = tmp_path / "registry.json"
    path.write_text(json.dumps({"crowd": {"current": "v1.0.0"}}), encoding="utf-8")
    os.utime(path, ns=(10**18, 10**18))
    assert current_version(str(path), "crowd") == "crowd-v1.0.0"
    path.write_text(json.dumps({"crowd": {"current": "v2.0.0"}}), encoding="utf-8")
    os.utime(path, ns=(10**18, 10**18))  # same stamp and size: the cached answer stands
    assert current_version(str(path), "crowd") == "crowd-v1.0.0"
    os.utime(path, ns=(2 * 10**18, 2 * 10**18))
    assert current_version(str(path), "crowd") == "crowd-v2.0.0"
    path.unlink()
    assert current_version(str(path), "crowd") is None

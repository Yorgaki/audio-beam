from __future__ import annotations

import json
from pathlib import Path
from typing import Any

DEFAULT_SETTINGS: dict[str, Any] = {
    "local_playback": True,
    "control_port": 5899,
}


class SettingsStore:
    """JSON-file-backed settings persisted under Decky's per-plugin settings dir."""

    def __init__(self, settings_dir: str):
        self._path = Path(settings_dir) / "settings.json"
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._data: dict[str, Any] = dict(DEFAULT_SETTINGS)
        self._load()

    def _load(self) -> None:
        if not self._path.exists():
            return
        try:
            loaded = json.loads(self._path.read_text())
        except (json.JSONDecodeError, OSError):
            return
        if isinstance(loaded, dict):
            self._data.update(loaded)

    def _save(self) -> None:
        self._path.write_text(json.dumps(self._data, indent=2))

    def get(self, key: str) -> Any:
        return self._data.get(key, DEFAULT_SETTINGS.get(key))

    def set(self, key: str, value: Any) -> None:
        self._data[key] = value
        self._save()

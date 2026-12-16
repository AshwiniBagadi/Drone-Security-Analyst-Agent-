"""Where the application finds its database, scenario files and property configuration."""

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

_OFF = {"", "0", "false", "no", "off"}


@dataclass(frozen=True)
class AppSettings:
    db_path: Path
    data_dir: Path
    config_path: Path
    base_dir: Path
    demo_mode: bool = False  # public demo: read-only and offline mock only

    @classmethod
    def from_env(
        cls, env: Mapping[str, str] | None = None, base_dir: Path | None = None
    ) -> "AppSettings":
        """Read the optional path overrides and ``AERIS_DEMO_MODE``. Relative paths are
        resolved against ``base_dir`` (default: the working directory). ``.env`` is never read here.

        Demo mode is off when unset (local development). Any other value than a clear "off"
        turns it on, so a mistyped setting in a deployment fails safe."""
        env = os.environ if env is None else env
        base = Path(base_dir) if base_dir is not None else Path.cwd()

        def path(name: str, default: str) -> Path:
            value = Path((env.get(name) or "").strip() or default)
            return value if value.is_absolute() else base / value

        return cls(
            db_path=path("AERIS_DB_PATH", "data/processed/aeris.db"),
            data_dir=path("AERIS_DATA_DIR", "data/raw"),
            config_path=path("AERIS_CONFIG", "config/property.json"),
            base_dir=base,
            demo_mode=(env.get("AERIS_DEMO_MODE") or "").strip().lower() not in _OFF,
        )

    def display_path(self, path: Path) -> str:
        """A path safe to show in the UI: relative to the project, else just the file name."""
        try:
            return path.relative_to(self.base_dir).as_posix()
        except ValueError:
            return path.name

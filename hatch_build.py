"""Include the locked dashboard in Python distributions built directly from Git."""

import subprocess
from pathlib import Path

from hatchling.builders.hooks.plugin.interface import BuildHookInterface  # ty: ignore[unresolved-import]


class CustomBuildHook(BuildHookInterface):
    def initialize(self, version: str, build_data: dict[str, object]) -> None:
        if version == "editable":
            return

        root = Path(self.root)
        frontend = root / "frontend"
        # Nix and the sdist provide compiled assets without a frontend workspace.
        if frontend.is_dir():
            subprocess.run(["bun", "install", "--frozen-lockfile"], cwd=frontend, check=True)
            subprocess.run(["bun", "run", "build"], cwd=frontend, check=True)

        static = root / "app" / "static"
        for pattern in ("index.html", "assets/*.js", "assets/*.css"):
            if not any(path.is_file() for path in static.glob(pattern)):
                raise RuntimeError(f"Dashboard build missing app/static/{pattern}")

"""Isolate the home, runtime, keys and imports of restart-test interpreters."""

import os
from pathlib import Path

from backend.child_environment import helper_environment


def restart_environment(directory: Path, runtime: Path) -> dict[str, str]:
    env = helper_environment()
    for name in (
        "HOME",
        "USERPROFILE",
        "LOCALAPPDATA",
        "APPDATA",
        "TEMP",
        "TMP",
        "TMPDIR",
    ):
        env[name] = str(directory)
    env.update(
        DLE_RUNTIME_ROOT=str(runtime),
        UKG_KEY_DIR=str(directory / "keys"),
        FLASK_ENV="testing",
        PROVIDER_WEB_SEARCH_ENABLED="false",
        PYTHON_DOTENV_DISABLED="1",
        PYTHONNOUSERSITE="1",
        PYTHONPATH=str(Path(__file__).resolve().parents[1]),
    )
    # GitHub's Linux Python distribution can need its own libpython at startup.
    if "LD_LIBRARY_PATH" in os.environ:
        env["LD_LIBRARY_PATH"] = os.environ["LD_LIBRARY_PATH"]
    return env

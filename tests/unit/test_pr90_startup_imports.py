"""The application and the gateway must be independently importable."""

import os
from pathlib import Path
import subprocess
import sys

import pytest


@pytest.mark.parametrize("first", ["app", "backend.llm_gateway.api"])
def test_gateway_registration_imports_in_either_order(first, tmp_path):
    env = {
        **os.environ,
        "DLE_RUNTIME_ROOT": str(tmp_path / "runtime"),
        "UKG_KEY_DIR": str(tmp_path / "keys"),
        "PYTHON_DOTENV_DISABLED": "1",
        "FLASK_ENV": "testing",
    }
    probe = """
from importlib import import_module
import sys

import_module(sys.argv[1])
from app import create_app
from backend.llm_gateway.api import register_gateway_routes
assert callable(create_app)
assert callable(register_gateway_routes)
"""
    subprocess.run(
        [sys.executable, "-B", "-c", probe, first],
        env=env,
        cwd=Path(__file__).resolve().parents[2],
        timeout=60,
        check=True,
    )

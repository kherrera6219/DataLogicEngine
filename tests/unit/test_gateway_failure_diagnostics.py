"""Exercise the CI-only gateway diagnostic without changing test outcomes."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[2]
TARGET = "test_gateway_persists_full_governed_trace_when_legacy_bypass_is_requested"


def _run_synthetic(tmp_path: Path, name: str) -> subprocess.CompletedProcess[str]:
    (tmp_path / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    (tmp_path / "test_synthetic.py").write_text(
        "from types import SimpleNamespace\n"
        f"def {name}():\n"
        "    response = SimpleNamespace(ok=False, status='failed', "
        "failure={'kind':'internal_failure','code':'SYNTHETIC_CODE',"
        "'stage':'synthetic_stage','message':'PRIVATE_MARKER'}, "
        "trace=[{'name':'synthetic_stage','status':'failed',"
        "'error_code':'SYNTHETIC_CODE','input':'PRIVATE_MARKER'}])\n"
        "    assert response.ok is True\n",
        encoding="utf-8",
    )
    env = os.environ.copy()
    env["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
    env["PYTHONPATH"] = os.pathsep.join(
        filter(None, [str(ROOT), env.get("PYTHONPATH", "")])
    )
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-p",
            "scripts.gateway_failure_diagnostics",
            "-q",
            "--tb=short",
        ],
        cwd=tmp_path,
        env=env,
        text=True,
        capture_output=True,
        timeout=30,
        check=False,
    )


def test_failed_target_keeps_failure_and_reports_only_bounded_fields(tmp_path):
    result = _run_synthetic(tmp_path, TARGET)
    assert result.returncode == 1
    assert "Gateway failure diagnostic" in result.stdout
    diagnostic = result.stdout.split("Gateway failure diagnostic", 1)[1].split(
        "===========================", 1
    )[0]
    assert "SYNTHETIC_CODE" in diagnostic
    assert "PRIVATE_MARKER" not in diagnostic


def test_unrelated_failure_is_not_given_gateway_diagnostics(tmp_path):
    result = _run_synthetic(tmp_path, "test_unrelated_failure")
    assert result.returncode == 1
    assert "Gateway failure diagnostic" not in result.stdout + result.stderr


def test_failover_failure_reports_bounded_gateway_fields(tmp_path):
    result = _run_synthetic(tmp_path, "test_gateway_does_not_cross_provider_failover")
    assert result.returncode == 1
    assert "Gateway failure diagnostic" in result.stdout
    diagnostic = result.stdout.split("Gateway failure diagnostic", 1)[1].split(
        "===========================", 1
    )[0]
    assert "SYNTHETIC_CODE" in diagnostic
    assert "PRIVATE_MARKER" not in diagnostic


def test_lifecycle_failure_reports_only_bounded_diagnostics(tmp_path):
    (tmp_path / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    (tmp_path / "test_synthetic.py").write_text(
        "from types import SimpleNamespace as S\n"
        "def fail_operation():\n"
        "    event = S(state='failed', reason='PRIVATE_MARKER')\n"
        "    result = S(error=S(code='TIMEOUT', message='PRIVATE_MARKER'))\n"
        "    report = S(status='failed', required_failure='KA-005', "
        "traces={'KA-005': S(events=[event])}, results={'KA-005': result})\n"
        "    raise RuntimeError('synthetic')\n"
        "def test_ka_1046_owning_path():\n"
        "    fail_operation()\n",
        encoding="utf-8",
    )
    env = os.environ.copy()
    env["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
    env["PYTHONPATH"] = os.pathsep.join(
        filter(None, [str(ROOT), env.get("PYTHONPATH", "")])
    )
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-p",
            "scripts.gateway_failure_diagnostics",
            "-q",
            "--tb=short",
        ],
        cwd=tmp_path,
        env=env,
        text=True,
        capture_output=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 1
    diagnostic = result.stdout.split("KA failure diagnostic", 1)[1].split(
        "===========================", 1
    )[0]
    assert "KA-005" in diagnostic
    assert "TIMEOUT" in diagnostic
    assert "PRIVATE_MARKER" not in diagnostic


def test_governed_failure_reports_stages_without_private_content(tmp_path):
    (tmp_path / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    (tmp_path / "test_synthetic.py").write_text(
        "from types import SimpleNamespace as S\n"
        "def test_l9_blocks_forged_uncommitted_ka_trace():\n"
        "    failure = S(kind='internal_failure', code='SYNTHETIC_CODE', "
        "stage='layer8', message='PRIVATE_MARKER')\n"
        "    stage = S(name='layer8', status='failed', error_code='TIMEOUT', "
        "inputs={'query': 'PRIVATE_MARKER'})\n"
        "    result = S(status='internal_failure', failure=failure, stages=[stage])\n"
        "    assert result.status == 'policy_block'\n",
        encoding="utf-8",
    )
    env = os.environ.copy()
    env["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
    env["PYTHONPATH"] = os.pathsep.join(
        filter(None, [str(ROOT), env.get("PYTHONPATH", "")])
    )
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-p",
            "scripts.gateway_failure_diagnostics",
            "-q",
            "--tb=short",
        ],
        cwd=tmp_path,
        env=env,
        text=True,
        capture_output=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 1
    diagnostic = result.stdout.split("Governed failure diagnostic", 1)[1].split(
        "===========================", 1
    )[0]
    assert "SYNTHETIC_CODE" in diagnostic
    assert "layer8" in diagnostic
    assert "TIMEOUT" in diagnostic
    assert "PRIVATE_MARKER" not in diagnostic


def test_cp19f_failure_reports_bounded_candidates_without_private_content(tmp_path):
    (tmp_path / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    (tmp_path / "test_synthetic.py").write_text(
        "from types import SimpleNamespace as S\n"
        "def test_cp19f_persona_output_changes_prompt_and_single_candidate():\n"
        "    failure = S(kind='internal_failure', code='KA_BUDGET_TIMEOUT', "
        "stage='layer4_dsqp', message='PRIVATE_PROMPT_EVIDENCE')\n"
        "    stage = S(name='layer4_dsqp', status='failed', error_code='TIMEOUT', "
        "inputs={'prompt': 'PRIVATE_PROMPT_EVIDENCE'})\n"
        "    first = S(ok=False, status='internal_failure', failure=failure, "
        "stages=[stage], answer='PRIVATE_ANSWER')\n"
        "    second = S(ok=True, status='completed', failure=None, "
        "stages=[S(name='persistence', status='completed', error_code=None)])\n"
        "    assert first.ok is True\n",
        encoding="utf-8",
    )
    env = os.environ.copy()
    env["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
    env["PYTHONPATH"] = os.pathsep.join(
        filter(None, [str(ROOT), env.get("PYTHONPATH", "")])
    )
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-p",
            "scripts.gateway_failure_diagnostics",
            "-q",
            "--tb=short",
        ],
        cwd=tmp_path,
        env=env,
        text=True,
        capture_output=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 1
    diagnostic = result.stdout.split("Governed failure diagnostic", 1)[1].split(
        "===========================", 1
    )[0]
    assert "KA_BUDGET_TIMEOUT" in diagnostic
    assert "layer4_dsqp" in diagnostic
    assert "TIMEOUT" in diagnostic
    assert "first" in diagnostic
    assert "second" in diagnostic
    assert "PRIVATE_PROMPT_EVIDENCE" not in diagnostic
    assert "PRIVATE_ANSWER" not in diagnostic

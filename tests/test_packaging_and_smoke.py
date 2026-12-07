"""Tests for take-home zip packaging, smoke-test --live-llm pre-flight, and shell script syntax."""

from __future__ import annotations

import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import zipfile

import httpx
import pytest

from tests.fake_llm import FakeLLMServer

REPO_ROOT = Path(__file__).resolve().parent.parent
BUILD_ZIP_SCRIPT = REPO_ROOT / "scripts" / "build-take-home-zip.sh"
SMOKE_TEST_SCRIPT = REPO_ROOT / "scripts" / "smoke-test.sh"
VALIDATE_ALL_SCRIPT = REPO_ROOT / "scripts" / "validate-all.sh"

EXPECTED_EXERCISES = (
    "01-naive-agent",
    "02-pydantic-ai",
    "03-durable-agent",
    "04-guardrails-retries",
    "05-hitl-approval",
    "06-agent-kit",
)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def test_take_home_zip_builds_extracts_and_runs_standalone(tmp_path: Path) -> None:
    """Take-home zip contains a self-contained workshop that runs ERP + Ch 01/02 standalone."""
    dist_dir = tmp_path / "dist"
    extract_dir = tmp_path / "extracted"

    build = subprocess.run(
        ["bash", str(BUILD_ZIP_SCRIPT), str(dist_dir)],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert build.returncode == 0, f"stdout:\n{build.stdout}\nstderr:\n{build.stderr}"

    zip_path = dist_dir / "vendorgate-workshop.zip"
    assert zip_path.is_file(), "Expected vendorgate-workshop.zip in dist dir"
    assert (dist_dir / "index.html").is_file(), "Expected downloads/index.html in dist dir"

    with zipfile.ZipFile(zip_path) as zf:
        zf.extractall(extract_dir)

    workshop_root = extract_dir / "vendorgate-workshop"
    assert workshop_root.is_dir()

    # Verify required root files and vendorgate package
    for required in ("pyproject.toml", "uv.lock", ".python-version", "README.md"):
        assert (workshop_root / required).is_file(), f"Missing {required} in take-home zip"
    assert (workshop_root / "vendorgate" / "erp_service.py").is_file()
    assert (workshop_root / "vendorgate" / "model_factory.py").is_file()

    # Verify all 6 exercises include README.md, practice/, and solution/
    for exercise in EXPECTED_EXERCISES:
        ex_dir = workshop_root / "exercises" / exercise
        assert (ex_dir / "README.md").is_file(), f"Missing README.md for {exercise}"
        assert (ex_dir / "practice").is_dir(), f"Missing practice/ for {exercise}"
        assert (ex_dir / "solution").is_dir(), f"Missing solution/ for {exercise}"

    # Verify no __pycache__ directories leaked into the zip
    assert not list(workshop_root.rglob("__pycache__"))

    # Execute standalone ERP + Challenge 01 & 02 directly from the extracted directory
    erp_port = _free_port()
    erp_url = f"http://127.0.0.1:{erp_port}"

    with FakeLLMServer() as fake_llm:
        env = {
            k: v
            for k, v in os.environ.items()
            if k not in {"OPENAI_BASE_URL", "OPENAI_API_KEY", "OPENAI_MODEL", "LLM_MODEL", "GEMINI_API_KEY"}
        }
        env.update(
            {
                "PYTHONPATH": str(workshop_root),
                "VENDORGATE_PORT": str(erp_port),
                "VENDORGATE_URL": erp_url,
                "VENDORGATE_DELAY_SECONDS": "0",
                "OPENAI_BASE_URL": fake_llm.base_url,
                "OPENAI_API_KEY": "test-key",
                "LLM_MODEL": "gemini-4-hydrogen",
            }
        )

        erp_proc = subprocess.Popen(
            [sys.executable, "-m", "vendorgate.erp_service"],
            cwd=str(workshop_root),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            deadline = time.monotonic() + 15.0
            while time.monotonic() < deadline:
                try:
                    resp = httpx.get(f"{erp_url}/health", timeout=2.0)
                    if resp.status_code == 200:
                        break
                except httpx.HTTPError:
                    pass
                time.sleep(0.2)
            else:
                raise AssertionError("Standalone ERP did not become healthy")

            # Run Challenge 01 naive agent from extracted take-home directory
            ch01 = subprocess.run(
                [sys.executable, "exercises/01-naive-agent/solution/naive_agent.py", "acme-cloud"],
                cwd=str(workshop_root),
                env=env,
                capture_output=True,
                text=True,
                timeout=30,
            )
            assert ch01.returncode == 0, f"Ch 01 failed:\n{ch01.stdout}\n{ch01.stderr}"

            # Reset audit ledger and run Challenge 02 Pydantic AI solution
            httpx.post(f"{erp_url}/audit/reset", timeout=5.0).raise_for_status()
            ch02 = subprocess.run(
                [sys.executable, "exercises/02-pydantic-ai/solution/agent.py", "acme-cloud"],
                cwd=str(workshop_root),
                env=env,
                capture_output=True,
                text=True,
                timeout=30,
            )
            assert ch02.returncode == 0, f"Ch 02 failed:\n{ch02.stdout}\n{ch02.stderr}"

            audit = httpx.get(f"{erp_url}/audit", timeout=5.0).json()
            assert audit["vendors"]["acme-cloud"]["provision_count"] == 1
            assert audit["vendors"]["acme-cloud"]["erp_sync_successes"] == 1
        finally:
            erp_proc.terminate()
            try:
                erp_proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                erp_proc.kill()
                erp_proc.wait(timeout=5)


def test_take_home_zip_supports_relative_output_dir(tmp_path: Path) -> None:
    """build-take-home-zip.sh resolves a relative OUTPUT_DIR before changing into staging."""
    build = subprocess.run(
        ["bash", str(BUILD_ZIP_SCRIPT), "relative-dist"],
        cwd=str(tmp_path),
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert build.returncode == 0, f"stdout:\n{build.stdout}\nstderr:\n{build.stderr}"

    rel_dist = tmp_path / "relative-dist"
    zip_path = rel_dist / "vendorgate-workshop.zip"
    assert zip_path.is_file(), f"Expected archive at relative OUTPUT_DIR: {zip_path}"
    assert (rel_dist / "index.html").is_file(), "Expected index.html in relative OUTPUT_DIR"
    with zipfile.ZipFile(zip_path) as zf:
        assert "vendorgate-workshop/README.md" in zf.namelist()


def _stripped_llm_env() -> dict[str, str]:
    return {
        k: v
        for k, v in os.environ.items()
        if k
        not in {
            "OPENAI_BASE_URL",
            "OPENAI_API_KEY",
            "OPENAI_MODEL",
            "LLM_MODEL",
            "GEMINI_API_KEY",
        }
    }


def test_smoke_test_live_llm_fails_fast_when_credentials_missing() -> None:
    """smoke-test.sh --live-llm fails immediately with actionable instructions when no LLM keys exist."""
    result = subprocess.run(
        ["bash", str(SMOKE_TEST_SCRIPT), "--live-llm"],
        cwd=str(REPO_ROOT),
        env=_stripped_llm_env(),
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode != 0
    combined = result.stdout + result.stderr
    assert "OPENAI_BASE_URL" in combined
    assert "OPENAI_API_KEY" in combined
    assert "GEMINI_API_KEY" in combined


def test_smoke_test_live_llm_fails_fast_when_openai_pair_is_incomplete() -> None:
    """smoke-test.sh --live-llm rejects partial OPENAI_BASE_URL without OPENAI_API_KEY."""
    env = _stripped_llm_env()
    env["OPENAI_BASE_URL"] = "https://litellm.example.com/v1"

    result = subprocess.run(
        ["bash", str(SMOKE_TEST_SCRIPT), "--live-llm"],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode != 0
    combined = result.stdout + result.stderr
    assert "OPENAI_API_KEY" in combined


def test_smoke_test_rejects_unknown_flags() -> None:
    """smoke-test.sh rejects unknown CLI options with usage help."""
    result = subprocess.run(
        ["bash", str(SMOKE_TEST_SCRIPT), "--not-a-real-flag"],
        cwd=str(REPO_ROOT),
        env=_stripped_llm_env(),
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode != 0
    combined = result.stdout + result.stderr
    assert "--live-llm" in combined


@pytest.mark.parametrize(
    "script_path",
    [BUILD_ZIP_SCRIPT, SMOKE_TEST_SCRIPT, VALIDATE_ALL_SCRIPT],
    ids=lambda p: p.name,
)
def test_packaging_and_validation_scripts_pass_bash_syntax_check(script_path: Path) -> None:
    """All new packaging, smoke-test, and validation scripts exist, are executable, and pass bash -n."""
    assert script_path.is_file(), f"Missing script: {script_path}"
    assert os.access(script_path, os.X_OK), f"Script is not executable: {script_path}"
    check = subprocess.run(
        ["bash", "-n", str(script_path)],
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert check.returncode == 0, f"Syntax error in {script_path}: {check.stderr}"



"""Tests for the Instruqt content sync script and static UX validator."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
VALIDATOR_SCRIPT = REPO_ROOT / "scripts" / "validate_instruqt_ux.py"
SYNC_SCRIPT = REPO_ROOT / "scripts" / "sync_instruqt_content.py"


def _run_script(script: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(script), *args],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=15,
    )


def _clone_valid_repo(tmp_path: Path) -> Path:
    """Create an isolated copy of the repository's exercises/ and instruqt/ trees."""
    repo = tmp_path / "repo"
    shutil.copytree(REPO_ROOT / "exercises", repo / "exercises")
    shutil.copytree(REPO_ROOT / "instruqt", repo / "instruqt")
    return repo


def test_validator_passes_on_actual_repository() -> None:
    result = _run_script(VALIDATOR_SCRIPT, "--root", str(REPO_ROOT))
    assert result.returncode == 0, f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"


def test_validator_rejects_zero_numbered_challenge_directory(tmp_path: Path) -> None:
    repo = _clone_valid_repo(tmp_path)
    zero_dir = repo / "instruqt" / "00-broken-setup"
    zero_dir.mkdir(parents=True)
    (zero_dir / "assignment.md").write_text("---\nslug: broken\n---\n\nHello\n", encoding="utf-8")

    result = _run_script(VALIDATOR_SCRIPT, "--root", str(repo))
    assert result.returncode != 0
    assert "00-" in (result.stdout + result.stderr)


def test_validator_rejects_mismatched_tab_button_index(tmp_path: Path) -> None:
    repo = _clone_valid_repo(tmp_path)
    readme = repo / "exercises" / "01-naive-agent" / "README.md"
    assignment = repo / "instruqt" / "01-meet-the-naive-agent" / "assignment.md"

    bad_text = readme.read_text(encoding="utf-8").replace(
        '[button label="CLI"](tab-4)',
        '[button label="CLI"](tab-1)',
        1,
    )
    readme.write_text(bad_text, encoding="utf-8")
    _run_script(SYNC_SCRIPT, "--root", str(repo))

    result = _run_script(VALIDATOR_SCRIPT, "--root", str(repo))
    assert result.returncode != 0
    combined = result.stdout + result.stderr
    assert "tab-1" in combined and "tab-4" in combined
    assert assignment.name in combined


def test_validator_rejects_command_under_wrong_tab_button(tmp_path: Path) -> None:
    repo = _clone_valid_repo(tmp_path)
    readme = repo / "exercises" / "01-naive-agent" / "README.md"
    text = readme.read_text(encoding="utf-8")
    # Put temporal server start-dev under CLI instead of Server
    text = text.replace('[button label="Server"](tab-1)', '[button label="CLI"](tab-4)', 1)
    readme.write_text(text, encoding="utf-8")
    _run_script(SYNC_SCRIPT, "--root", str(repo))

    result = _run_script(VALIDATOR_SCRIPT, "--root", str(repo))
    assert result.returncode != 0
    assert "Server" in (result.stdout + result.stderr)


def test_validator_rejects_plain_bash_code_fence(tmp_path: Path) -> None:
    repo = _clone_valid_repo(tmp_path)
    readme = repo / "exercises" / "01-naive-agent" / "README.md"
    readme.write_text(
        readme.read_text(encoding="utf-8") + "\n```bash\necho stray\n```\n",
        encoding="utf-8",
    )
    _run_script(SYNC_SCRIPT, "--root", str(repo))

    result = _run_script(VALIDATOR_SCRIPT, "--root", str(repo))
    assert result.returncode != 0
    assert "plain" in (result.stdout + result.stderr).lower() or "non-runnable" in (result.stdout + result.stderr).lower()


def test_validator_rejects_missing_practice_or_solution_directory(tmp_path: Path) -> None:
    repo = _clone_valid_repo(tmp_path)
    shutil.rmtree(repo / "exercises" / "01-naive-agent" / "solution")

    result = _run_script(VALIDATOR_SCRIPT, "--root", str(repo))
    assert result.returncode != 0
    assert "solution" in (result.stdout + result.stderr).lower()


def test_validator_rejects_missing_persistent_tmux_session(tmp_path: Path) -> None:
    repo = _clone_valid_repo(tmp_path)
    assignment = repo / "instruqt" / "01-meet-the-naive-agent" / "assignment.md"
    assignment.write_text(
        assignment.read_text(encoding="utf-8").replace(
            "cmd: tmux new-session -A -s erp -c /root/workshop",
            "cmd: /bin/bash",
        ),
        encoding="utf-8",
    )

    result = _run_script(VALIDATOR_SCRIPT, "--root", str(repo))
    assert result.returncode != 0
    assert "tmux" in (result.stdout + result.stderr).lower()


def test_validator_detects_readme_drift_and_sync_repairs_it(tmp_path: Path) -> None:
    repo = _clone_valid_repo(tmp_path)
    readme = repo / "exercises" / "01-naive-agent" / "README.md"
    assignment = repo / "instruqt" / "01-meet-the-naive-agent" / "assignment.md"

    original_frontmatter = assignment.read_text(encoding="utf-8").split("\n---\n", 1)[0]
    readme.write_text(
        readme.read_text(encoding="utf-8") + "\n> [!NOTE]\n> Drift check line.\n",
        encoding="utf-8",
    )

    # Before sync: validator must catch drift
    before = _run_script(VALIDATOR_SCRIPT, "--root", str(repo))
    assert before.returncode != 0
    assert "sync" in (before.stdout + before.stderr).lower()

    # Run sync: preserves frontmatter and restores sync
    sync_res = _run_script(SYNC_SCRIPT, "--root", str(repo))
    assert sync_res.returncode == 0, sync_res.stderr
    assert assignment.read_text(encoding="utf-8").startswith(original_frontmatter + "\n---\n")

    # After sync: validator passes
    after = _run_script(VALIDATOR_SCRIPT, "--root", str(repo))
    assert after.returncode == 0, after.stdout + after.stderr

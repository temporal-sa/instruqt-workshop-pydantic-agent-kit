#!/usr/bin/env python3
"""Static Instruqt UX and track integrity validator.

Enforces:
- Challenge directories strictly numbered 01+ (never 00-, avoiding Instruqt's silent-drop bug).
- Matching exercise directory with README.md, practice/, and solution/ pairs.
- Exact synchronization between exercise README.md and Instruqt assignment.md body.
- Persistent tmux terminal tabs (Server, ERP, Worker, CLI) with `tmux new-session -A -s <session>`.
- Valid clickable tab button indices (`[button label="..."](tab-N)`).
- Every runnable ```bash,run block preceded by the matching clickable tab button.
- Zero disallowed plain ```bash blocks.
- Track config declares TEMPORAL_LITELLM_BROKER_SECRET and required ports.

Usage:
    uv run python scripts/validate_instruqt_ux.py [--root PATH]
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

PREFIX_RE = re.compile(r"^(\d{2})-")
ASSIGNMENT_RE = re.compile(r"^---\n([\s\S]*?)\n---\n\n([\s\S]*)$")
TAB_LINK_RE = re.compile(r'\[button label="([^"]+)"\]\(tab-([0-9]+)\)')
RUNNABLE_BASH_RE = re.compile(r"^```bash,run\n([\s\S]*?)^```$", re.MULTILINE)
PLAIN_BASH_RE = re.compile(r"^```bash\n([\s\S]*?)^```$", re.MULTILINE)

PERSISTENT_TABS: dict[str, str] = {
    "Server": "server",
    "ERP": "erp",
    "Worker": "worker",
    "CLI": "cli",
}

TAB_INDEXES: dict[str, int] = {
    "Editor": 0,
    "Server": 1,
    "ERP": 2,
    "Worker": 3,
    "CLI": 4,
    "Temporal UI": 5,
    "Download": 6,
    "Agent Console": 7,
}


def expected_command_tab(command: str) -> str:
    """Infer the expected Instruqt terminal tab for a runnable command."""
    if "temporal server start-dev" in command:
        return "Server"
    if (
        "vendorgate.erp_service" in command
        or "vendorgate-erp" in command
        or "erp_service.py" in command
    ):
        return "ERP"
    if "/worker.py" in command or "worker.py" in command:
        return "Worker"
    return "CLI"


def _extract_tab_blocks(frontmatter: str) -> list[str]:
    tabs_match = re.search(r"^tabs:\n([\s\S]*?)(?=^\w+:|\Z)", frontmatter, re.MULTILINE)
    if not tabs_match:
        return []
    tabs_section = tabs_match.group(1)
    return re.findall(r"^- id:[\s\S]*?(?=^- id:|\Z)", tabs_section, re.MULTILINE)


def validate_repo(repo_root: Path) -> list[str]:
    """Validate Instruqt track structure, UX hygiene, and README synchronization."""
    failures: list[str] = []

    def fail(path: Path | str, message: str) -> None:
        failures.append(f"{path}: {message}")

    exercises_root = repo_root / "exercises"
    instruqt_root = repo_root / "instruqt"

    if not instruqt_root.is_dir():
        fail(instruqt_root, "missing instruqt directory")
        return failures

    config_path = instruqt_root / "config.yml"
    if not config_path.is_file():
        fail(config_path, "missing Instruqt config.yml")
    else:
        config_text = config_path.read_text(encoding="utf-8")
        if "TEMPORAL_LITELLM_BROKER_SECRET" not in config_text:
            fail(config_path, "must declare TEMPORAL_LITELLM_BROKER_SECRET")
        for port in ("8080", "8233", "8000", "8081"):
            if port not in config_text:
                fail(config_path, f"must expose port {port}")

    # Collect numbered exercise directories
    exercises_by_prefix: dict[str, Path] = {}
    if exercises_root.is_dir():
        for child in sorted(exercises_root.iterdir()):
            if not child.is_dir():
                continue
            match = PREFIX_RE.match(child.name)
            if not match:
                continue
            prefix = match.group(1)
            if prefix == "00":
                fail(child, "00- prefixed exercise directories are disallowed; number from 01+")
                continue
            exercises_by_prefix[prefix] = child

    # Validate Instruqt challenge directories
    challenge_dirs: list[tuple[str, Path]] = []
    for child in sorted(instruqt_root.iterdir()):
        if not child.is_dir() or child.name == "track_scripts":
            continue
        match = PREFIX_RE.match(child.name)
        if not match:
            continue
        prefix = match.group(1)
        if prefix == "00":
            fail(child, "00- prefixed challenge directories are disallowed (Instruqt silently drops 00- challenges)")
            continue
        challenge_dirs.append((prefix, child))

    if not challenge_dirs:
        fail(instruqt_root, "no 01+ challenge directories found")
        return failures

    for prefix, challenge_dir in challenge_dirs:
        assignment_path = challenge_dir / "assignment.md"
        if not assignment_path.is_file():
            fail(assignment_path, "missing assignment.md")
            continue

        exercise_dir = exercises_by_prefix.get(prefix)
        if exercise_dir is None:
            fail(challenge_dir, f"no matching exercises/{prefix}-* directory found")
            continue

        for subdir in ("practice", "solution"):
            if not (exercise_dir / subdir).is_dir():
                fail(exercise_dir, f"missing required '{subdir}/' directory")

        readme_path = exercise_dir / "README.md"
        if not readme_path.is_file():
            fail(readme_path, "missing exercise README.md")
            continue

        readme = readme_path.read_text(encoding="utf-8")
        assignment = assignment_path.read_text(encoding="utf-8")

        assignment_match = ASSIGNMENT_RE.match(assignment)
        if not assignment_match:
            fail(assignment_path, "missing YAML frontmatter or markdown body")
            continue

        frontmatter, body = assignment_match.group(1), assignment_match.group(2)

        if body.rstrip() != readme.rstrip():
            fail(assignment_path, "body is out of sync with its exercise README.md (run scripts/sync_instruqt_content.py)")

        # Check persistent tmux tabs
        tab_blocks = _extract_tab_blocks(frontmatter)
        for tab_title, session_name in PERSISTENT_TABS.items():
            matching_block = next(
                (blk for blk in tab_blocks if f"  title: {tab_title}\n" in blk),
                None,
            )
            if matching_block is None:
                fail(assignment_path, f"missing persistent '{tab_title}' terminal tab")
                continue
            expected_cmd = f"  cmd: tmux new-session -A -s {session_name} -c /root/workshop"
            if expected_cmd not in matching_block:
                fail(
                    assignment_path,
                    f"'{tab_title}' tab must attach persistent tmux session in /root/workshop via '{expected_cmd.strip()}'",
                )

        # Check clickable tab buttons
        links = list(TAB_LINK_RE.finditer(body))
        if not links:
            fail(assignment_path, "has no clickable Instruqt tab buttons")
        for link in links:
            label = link.group(1)
            index = int(link.group(2))
            expected_index = TAB_INDEXES.get(label)
            if expected_index is None:
                fail(assignment_path, f'uses unknown tab label "{label}"')
            elif index != expected_index:
                fail(assignment_path, f'"{label}" points to tab-{index}, expected tab-{expected_index}')

        # Check runnable bash blocks paired with the right preceding tab button
        runnable_blocks = list(RUNNABLE_BASH_RE.finditer(body))
        if not runnable_blocks:
            fail(assignment_path, "has no runnable ```bash,run blocks")
        for block in runnable_blocks:
            preceding = body[: block.start()]
            preceding_links = list(TAB_LINK_RE.finditer(preceding))
            if not preceding_links:
                fail(assignment_path, "runnable command has no preceding clickable tab button")
                continue
            last_label = preceding_links[-1].group(1)
            expected_tab = expected_command_tab(block.group(1))
            if last_label != expected_tab:
                fail(
                    assignment_path,
                    f"command expected in {expected_tab}, but preceding button opens {last_label}",
                )

        # Disallow plain ```bash blocks
        plain_blocks = list(PLAIN_BASH_RE.finditer(body))
        if plain_blocks:
            fail(
                assignment_path,
                f"has {len(plain_blocks)} disallowed plain ```bash block(s); use ```bash,run or ```text",
            )

        # Challenge 01 specific checks: must start Temporal dev server and VendorGate ERP
        if prefix == "01":
            if "temporal server start-dev --ip 0.0.0.0 --ui-ip 0.0.0.0" not in body:
                fail(assignment_path, "Challenge 01 must start the externally reachable Temporal dev server")
            if "vendorgate.erp_service" not in body and "vendorgate-erp" not in body:
                fail(assignment_path, "Challenge 01 must start the VendorGate Mock ERP service")

        # Challenge 06 specific checks: must declare Agent Console service tab on port 8081
        if prefix == "06":
            console_block = next(
                (blk for blk in tab_blocks if "  title: Agent Console\n" in blk),
                None,
            )
            if console_block is None:
                fail(assignment_path, "Challenge 06 must declare the 'Agent Console' service tab")
            elif "  port: 8081" not in console_block:
                fail(assignment_path, "Challenge 06 'Agent Console' tab must target port 8081")

    return failures


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root",
        type=Path,
        default=Path(__file__).resolve().parent.parent,
        help="Repository root path",
    )
    args = parser.parse_args()
    failures = validate_repo(args.root.resolve())
    if failures:
        print("Instruqt UX validation failed:", file=sys.stderr)
        for item in failures:
            print(f"- {item}", file=sys.stderr)
        return 1

    print("Instruqt track structure, tab buttons, runnable blocks, tmux tabs, and README sync are valid.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

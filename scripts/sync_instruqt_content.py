#!/usr/bin/env python3
"""Synchronize local exercise READMEs into Instruqt assignment.md bodies.

Local `exercises/<NN>-*/README.md` files are the single source of truth for
learner instructions. This script preserves each Instruqt challenge's YAML
frontmatter (tabs, notes, slug, timelimit) and replaces only the markdown body.

Usage:
    uv run python scripts/sync_instruqt_content.py [--root PATH]
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

FRONTMATTER_RE = re.compile(r"^---\n([\s\S]*?)\n---\n")
PREFIX_RE = re.compile(r"^(\d{2})-")


def _discover_by_prefix(parent: Path) -> dict[str, Path]:
    mapping: dict[str, Path] = {}
    if not parent.is_dir():
        return mapping
    for child in sorted(parent.iterdir()):
        if not child.is_dir():
            continue
        match = PREFIX_RE.match(child.name)
        if not match:
            continue
        prefix = match.group(1)
        if prefix in mapping:
            raise ValueError(f"Duplicate challenge prefix '{prefix}' under {parent}: {mapping[prefix].name}, {child.name}")
        mapping[prefix] = child
    return mapping


def sync_repo(repo_root: Path) -> list[Path]:
    """Sync every matched exercise README.md into its Instruqt assignment.md."""
    exercises = _discover_by_prefix(repo_root / "exercises")
    challenges = _discover_by_prefix(repo_root / "instruqt")

    updated: list[Path] = []
    for prefix, challenge_dir in sorted(challenges.items()):
        if prefix == "00":
            continue
        exercise_dir = exercises.get(prefix)
        if exercise_dir is None:
            raise FileNotFoundError(
                f"No matching exercise directory for Instruqt challenge {challenge_dir.name} (prefix {prefix})"
            )

        readme_path = exercise_dir / "README.md"
        assignment_path = challenge_dir / "assignment.md"

        readme_text = readme_path.read_text(encoding="utf-8")
        assignment_text = assignment_path.read_text(encoding="utf-8")

        match = FRONTMATTER_RE.match(assignment_text)
        if not match:
            raise ValueError(f"Missing YAML frontmatter in {assignment_path}")

        frontmatter = match.group(1)
        new_content = f"---\n{frontmatter}\n---\n\n{readme_text.rstrip()}\n"
        assignment_path.write_text(new_content, encoding="utf-8")
        updated.append(assignment_path)

    return updated


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root",
        type=Path,
        default=Path(__file__).resolve().parent.parent,
        help="Repository root path",
    )
    args = parser.parse_args()
    updated = sync_repo(args.root.resolve())
    for path in updated:
        print(f"Synced {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

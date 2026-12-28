#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Check tracked Markdown inline links and known stale path literals.

Run from anywhere: ``python tools/check_doc_links.py``. The check is deliberately
conservative: only inline Markdown links are resolved, plus a small allowlisted
set of path strings that must not reappear in current docs.

Relative links into ``OPTIONAL_DEPENDENCY_ROOTS`` are reported separately as
uninitialized external dependencies instead of being treated as broken repo
links. This keeps the check strict for owned paths without requiring a fresh
clone to initialize the gitignored Marauder working tree.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LINK_RE = re.compile(r"\]\(([^)#]+?)(?:#[^)]*)?\)")
MALFORMED_IMAGE_RE = re.compile(
    r"^![^\[\s].*\([^)]+\.(?:svg|png|jpe?g|gif|webp)\)\s*$", re.IGNORECASE
)
SKIP_DIRS = {"vendor", ".tooling", ".git", "node_modules", "__pycache__"}
OPTIONAL_DEPENDENCY_ROOTS = ("ESP32Marauder", "vendor/ESP32Marauder")

# These literals only survive in explicitly historical notes.
STALE_LITERALS = {
    "docs/lesson_notes/": {"docs/flippergotchi_validation_matrix.md"},
    "docs/flippergotchi_wifi_study_template.md": set(),
    "push_v07_release_to_flipper.py": set(),
}


def tracked_markdown() -> list[Path]:
    out = subprocess.run(
        ["git", "ls-files", "*.md"], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout.splitlines()
    return [ROOT / rel for rel in out if not any(part in SKIP_DIRS for part in Path(rel).parts)]


def is_optional_dependency(target: str) -> bool:
    """True for paths that only exist after an external dependency is initialized."""
    posix = target.replace("\\", "/")
    if posix.startswith("./"):
        posix = posix[2:]
    return any(
        posix == root or posix.startswith(root + "/")
        for root in OPTIONAL_DEPENDENCY_ROOTS
    )


def main() -> int:
    problems: list[str] = []
    skipped_optional = 0
    files = tracked_markdown()
    for path in files:
        text = path.read_text(encoding="utf-8", errors="replace")
        for rel, allowed in STALE_LITERALS.items():
            if rel not in text:
                continue
            if path.relative_to(ROOT).as_posix() in allowed:
                continue
            problems.append(f"{path.relative_to(ROOT)}: stale literal {rel!r}")
        in_fence = False
        for line_no, line in enumerate(text.splitlines(), 1):
            stripped = line.lstrip()
            if stripped.startswith(("```", "~~~")):
                in_fence = not in_fence
                continue
            if not in_fence and MALFORMED_IMAGE_RE.match(line):
                problems.append(
                    f"{path.relative_to(ROOT)}:{line_no}: malformed image syntax (missing [...])"
                )
        for match in LINK_RE.finditer(text):
            target = match.group(1).strip()
            if target.startswith(("http://", "https://", "mailto:", "#")):
                continue
            resolved = (path.parent / target).resolve()
            base = ROOT.resolve()
            if resolved == base or base not in resolved.parents:
                continue
            if not resolved.exists():
                if is_optional_dependency(target):
                    skipped_optional += 1
                    continue
                problems.append(
                    f"{path.relative_to(ROOT)}: broken link {target!r}"
                )

    if problems:
        print(f"doc link check FAILED ({len(problems)} problem(s)):")
        for problem in problems:
            print(f"  {problem}")
        return 1
    suffix = (
        f"; {skipped_optional} uninitialized external-dependency path(s) skipped"
        if skipped_optional
        else ""
    )
    print(f"doc link check OK ({len(files)} markdown files{suffix})")
    return 0


if __name__ == "__main__":
    sys.exit(main())

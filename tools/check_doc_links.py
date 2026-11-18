#!/usr/bin/env python3
"""Check tracked Markdown inline links and known stale path literals.

Run from anywhere: ``python tools/check_doc_links.py``. The check is deliberately
conservative: only inline Markdown links are resolved, plus a small allowlisted
set of path strings that must not reappear in current docs.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LINK_RE = re.compile(r"\]\(([^)#]+?)(?:#[^)]*)?\)")
SKIP_DIRS = {"vendor", ".tooling", ".git", "node_modules", "__pycache__", ".workbuddy-ai"}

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


def main() -> int:
    problems: list[str] = []
    files = tracked_markdown()
    for path in files:
        text = path.read_text(encoding="utf-8", errors="replace")
        for rel, allowed in STALE_LITERALS.items():
            if rel not in text:
                continue
            if path.relative_to(ROOT).as_posix() in allowed:
                continue
            problems.append(f"{path.relative_to(ROOT)}: stale literal {rel!r}")
        for match in LINK_RE.finditer(text):
            target = match.group(1).strip()
            if target.startswith(("http://", "https://", "mailto:", "#")):
                continue
            resolved = (path.parent / target).resolve()
            base = ROOT.resolve()
            if resolved == base or base not in resolved.parents:
                continue
            if not resolved.exists():
                problems.append(
                    f"{path.relative_to(ROOT)}: broken link {target!r}"
                )

    if problems:
        print(f"doc link check FAILED ({len(problems)} problem(s)):")
        for problem in problems:
            print(f"  {problem}")
        return 1
    print(f"doc link check OK ({len(files)} markdown files)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

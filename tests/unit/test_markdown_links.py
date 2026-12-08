"""A relative link in a tracked markdown file opens on GitHub: its target is tracked in this repository.

The public repository carries neither `.omo/` nor `docs/qa/` (a maintainer checkout links them from the private ops
repository), and a page that was never published here does not open either. An external review (2026-12) found 711
such links in 33 files, README's own two among them; the text of a link whose page is not here stays, the link goes.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path, PurePosixPath
from typing import Final
from urllib.parse import unquote

_REPO_ROOT: Final = Path(__file__).resolve().parents[2]
_LINK: Final = re.compile(r"(?<!!)\[([^\]\n]*)\]\(([^)\s]+)\)")
_FENCE: Final = re.compile(r"^\s*(```|~~~)")
_ABSOLUTE: Final = re.compile(r"^(?:[a-z][a-z0-9+.-]*:|#|/)", re.IGNORECASE)


def _tracked() -> list[str]:
    listing = subprocess.run(
        ("git", "-C", str(_REPO_ROOT), "ls-files", "-z"), capture_output=True, check=True
    ).stdout.decode("utf-8")
    return [name for name in listing.split("\0") if name]


def _dead_links(markdown: str, text: str, present: set[str]) -> list[str]:
    dead: list[str] = []
    fenced = False
    for number, line in enumerate(text.splitlines(), start=1):
        if _FENCE.match(line):
            fenced = not fenced
            continue
        if fenced:
            continue
        for match in _LINK.finditer(line):
            target = match.group(2)
            path = unquote(target.split("#", 1)[0])
            if not path or _ABSOLUTE.match(target):
                continue
            parts: list[str] = []
            for part in (PurePosixPath(markdown).parent / path).parts:
                if part == "..":
                    if parts:
                        _ = parts.pop()
                elif part not in (".", ""):
                    parts.append(part)
            if "/".join(parts).rstrip("/") not in present:
                dead.append(f"{markdown}:{number}: {target}")
    return dead


def test_every_relative_link_in_tracked_markdown_has_a_tracked_target() -> None:
    files = _tracked()
    present = set(files)
    for name in files:
        parts = name.split("/")
        present.update("/".join(parts[:end]) for end in range(1, len(parts)))
    dead = [
        link
        for name in files
        if name.endswith(".md")
        for link in _dead_links(name, (_REPO_ROOT / name).read_text(encoding="utf-8"), present)
    ]
    assert not dead, f"{len(dead)} relative link(s) point at nothing tracked here:\n" + "\n".join(dead[:40])

"""Check that all local markdown links in README.md and docs/*.md resolve to existing targets."""
from __future__ import annotations

import argparse
import glob
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LINK_RE = re.compile(r"!?\[[^\]]*\]\(([^)]+)\)")


def extract_local_links(md_text: str) -> list[str]:
    """Return local relative targets from markdown links/images (skipping URLs and bare anchors)."""
    out: list[str] = []
    # Strip fenced code blocks so illustrative examples are not treated as doc links
    cleaned = re.sub(r"```.*?```", "", md_text, flags=re.S)
    for raw in LINK_RE.findall(cleaned):
        tgt = raw.strip().split()[0].strip("<>")
        if not tgt or tgt.startswith(("#", "http://", "https://", "mailto:", "file://")):
            continue
        path_only = tgt.split("#", 1)[0]
        if path_only:
            out.append(path_only)
    return out


def check_markdown_files(files: list[str]) -> list[tuple[str, str]]:
    """Return list of (source_file, broken_target) for any unresolved local link."""
    broken: list[tuple[str, str]] = []
    for path in files:
        base_dir = os.path.dirname(os.path.abspath(path))
        with open(path, encoding="utf-8") as f:
            links = extract_local_links(f.read())
        for rel in links:
            resolved = os.path.normpath(os.path.join(base_dir, rel))
            if not os.path.exists(resolved):
                broken.append((os.path.relpath(path, ROOT), rel))
    return broken


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Verify local markdown links in README.md and docs/*.md resolve on disk.")
    ap.add_argument("--readme-only", action="store_true")
    args = ap.parse_args(argv)

    targets = [os.path.join(ROOT, "README.md")]
    if not args.readme_only:
        targets.extend(sorted(glob.glob(os.path.join(ROOT, "docs", "*.md"))))

    broken = check_markdown_files(targets)
    total_links = sum(len(extract_local_links(open(p, encoding="utf-8").read())) for p in targets)
    if broken:
        for src, tgt in broken:
            print(f"BROKEN LINK: {src} -> {tgt}", file=sys.stderr)
        return 1
    print(f"All {total_links} local links across {len(targets)} markdown file(s) resolved cleanly.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

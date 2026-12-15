#!/usr/bin/env python3
"""Repository checks that keep the repo uploadable and the docs honest.

    python3 scripts/check_files.py

  * every YAML and JSON file parses
  * at most 95 files, none larger than 1 MB, no binaries (web upload limits)
  * the only dot files are .gitignore, .github/workflows/ci.yml and
    .github/pull_request_template.md
  * relative links in Markdown point at files that exist
  * no words from the banned list in Markdown, Terraform comments or Python
  * every diagram SVG is under 80 KB, has a reduced-motion rule, uses SMIL
    only (no script, no external references) and keyTimes start at 0 and end at 1

Exit 1 with a list of problems, 0 when clean.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
IGNORED = {".git", ".tools", "reports", ".terraform", ".venv", "__pycache__", ".pytest_cache", ".ruff_cache"}
ALLOWED_DOT_FILES = {".gitignore", ".github/workflows/ci.yml", ".github/pull_request_template.md"}
MAX_FILES, MAX_BYTES, MAX_SVG = 95, 1_000_000, 80_000
BANNED = [
    "leverage", "seamless", "robust", "cutting-edge", "delve", "empower", "elevate", "harness", "unlock",
    "game-changer", "state-of-the-art", "best-in-class", "synergy", "holistic", "journey", "fast-paced",
]  # fmt: skip
TEXT_SUFFIXES = {".md", ".tf", ".hcl", ".py", ".sh", ".yml", ".yaml", ".json", ".svg", ".in", ".txt", ".kql", ".toml"}
TEXT_SUFFIXES |= {".example", ""}


def files() -> list[Path]:
    out = []
    for p in sorted(ROOT.rglob("*")):
        rel = p.relative_to(ROOT)
        skip = any(part in IGNORED for part in rel.parts) or p.name.endswith((".pyc", ".lock.hcl"))
        if p.is_file() and not skip:
            out.append(p)
    return out


def main() -> int:
    problems: list[str] = []
    all_files = files()
    rel = {p: p.relative_to(ROOT).as_posix() for p in all_files}

    if len(all_files) > MAX_FILES:
        problems.append(f"{len(all_files)} files; the upload limit used here is {MAX_FILES}")
    for p, r in rel.items():
        if p.stat().st_size > MAX_BYTES:
            problems.append(f"{r}: larger than 1 MB")
        if any(part.startswith(".") for part in Path(r).parts) and r not in ALLOWED_DOT_FILES:
            problems.append(f"{r}: only {sorted(ALLOWED_DOT_FILES)} may be dot files (web upload)")
        if p.suffix not in TEXT_SUFFIXES:
            problems.append(f"{r}: unexpected file type (binary?)")
        try:
            text = p.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            problems.append(f"{r}: not UTF-8 text")
            continue
        try:
            if p.suffix in (".yml", ".yaml"):
                yaml.safe_load(text)
            elif p.suffix == ".json":
                json.loads(text)
        except Exception as err:  # noqa: BLE001
            problems.append(f"{r}: does not parse: {err}")

        if p.suffix in (".md", ".tf", ".py", ".sh", ".yaml", ".yml") and r != "scripts/check_files.py":
            for word in BANNED:
                if re.search(rf"\b{re.escape(word)}", text, re.IGNORECASE):
                    problems.append(f"{r}: banned word '{word}'")
        if p.suffix == ".md":
            for target in re.findall(r"\]\(([^)#\s]+)(?:#[^)]*)?\)", text):
                if re.match(r"^[a-z]+:", target):
                    continue
                if not (p.parent / target).resolve().exists():
                    problems.append(f"{r}: broken relative link {target}")
            for target in re.findall(r'srcset="([^"]+)"|src="([^"]+)"', text):
                t = next(x for x in target if x)
                if not re.match(r"^[a-z]+:", t) and not (p.parent / t).resolve().exists():
                    problems.append(f"{r}: missing image {t}")
        if p.suffix == ".svg":
            if p.stat().st_size > MAX_SVG:
                problems.append(f"{r}: {p.stat().st_size} bytes, limit {MAX_SVG}")
            if "prefers-reduced-motion" not in text:
                problems.append(f"{r}: no reduced-motion rule")
            if re.search(r"<script|href=\"http|xlink:href=\"http|@import|url\(http", text):
                problems.append(f"{r}: script or external reference")
            for kt in re.findall(r'keyTimes="([^"]+)"', text):
                parts = kt.split(";")
                if parts[0] != "0" or parts[-1] != "1":
                    problems.append(f"{r}: keyTimes must start at 0 and end at 1: {kt}")
                    break

    print("\n".join(problems) or f"{len(all_files)} files checked: limits, dot files, YAML/JSON, links, wording, SVGs")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())

"""Offline secret and proprietary-leak scanner for repository hygiene."""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKIP_DIRS = {
    ".git",
    ".venv",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "dist",
    "build",
}
TEXT_SUFFIXES = {
    ".py", ".md", ".json", ".yml", ".yaml", ".toml", ".txt", ".example", ".gitignore",
}

SECRET_PATTERNS = [
    ("private_key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("github_token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b")),
    ("aws_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("basic_auth_literal", re.compile(r"Authorization\s*:\s*Basic\s+[A-Za-z0-9+/=]{12,}")),
    ("bearer_literal", re.compile(r"Authorization\s*:\s*Bearer\s+[A-Za-z0-9._-]{16,}")),
]


def scan_repo(root: Path = ROOT) -> list[str]:
    findings: list[str] = []
    for path in root.rglob("*"):
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        if not path.is_file():
            continue
        is_special = path.name in (".gitignore", ".env.example", "LICENSE")
        if path.suffix not in TEXT_SUFFIXES and not is_special:
            continue
        if path.name == "secret_scan.py":
            continue
        content = path.read_text(encoding="utf-8", errors="replace")
        for label, pattern in SECRET_PATTERNS:
            for match in pattern.finditer(content):
                snippet = match.group(0)[:40]
                if "REDACTED" in snippet or "base64(" in snippet or "<" in snippet:
                    continue
                findings.append(f"{path.relative_to(root)}: matched {label}")
    return findings


def main() -> int:
    findings = scan_repo()
    if findings:
        print("Potential secrets detected:\n" + "\n".join(findings), file=sys.stderr)
        return 1
    print("Secret scan passed (0 findings).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

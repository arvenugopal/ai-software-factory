"""Deterministic regex and Shannon entropy secret scanner."""

from __future__ import annotations

import math
import re
from collections import Counter
from pathlib import Path

from factory.models import SecretFinding

_SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("aws_access_key_id", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    (
        "aws_secret_access_key",
        re.compile(
            r"""(?i)aws_secret_access_key\s*[:=]\s*["']?([A-Za-z0-9/+=]{20,})["']?"""
        ),
    ),
    ("github_token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b")),
    ("anthropic_api_key", re.compile(r"\bsk-ant-[A-Za-z0-9_-]{20,}\b")),
    ("openai_api_key", re.compile(r"\bsk-[A-Za-z0-9]{24,}\b")),
    ("private_key_header", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")),
    (
        "generic_assigned_secret",
        re.compile(
            r"""(?i)\b(?:api_key|secret_key|auth_token|password|access_token)\b"""
            r"""\s*[:=]\s*["']([^"'\s]{16,})["']"""
        ),
    ),
)

_IGNORE_PARTS = frozenset({".git", ".venv", "__pycache__", ".pytest_cache", ".ruff_cache"})
_ALLOW_MARKERS = ("example", "placeholder", "your_", "changeme", "<")


def shannon_entropy(value: str) -> float:
    if not value:
        return 0.0
    counts = Counter(value)
    length = len(value)
    return -sum((c / length) * math.log2(c / length) for c in counts.values())


def _redact(text: str) -> str:
    stripped = text.strip()
    if len(stripped) <= 8:
        return "***"
    return f"{stripped[:4]}...{stripped[-4:]}"


class SecretScanner:
    """Scans source trees and added text for credential patterns and high-entropy assignments."""

    def __init__(self, entropy_threshold: float = 3.8) -> None:
        self.entropy_threshold = entropy_threshold

    def scan_text(self, text: str, file_path: str = "<string>") -> list[SecretFinding]:
        findings: list[SecretFinding] = []
        for line_no, line in enumerate(text.splitlines(), start=1):
            lower = line.lower()
            if "secret-scan: ignore" in lower:
                continue
            for rule_id, pattern in _SECRET_PATTERNS:
                match = pattern.search(line)
                if not match:
                    continue
                candidate = match.group(1) if match.lastindex else match.group(0)
                if rule_id == "generic_assigned_secret":
                    if any(marker in candidate.lower() for marker in _ALLOW_MARKERS):
                        continue
                    if shannon_entropy(candidate) < self.entropy_threshold:
                        continue
                findings.append(
                    SecretFinding(
                        file_path=file_path,
                        line_number=line_no,
                        rule_id=rule_id,
                        severity="CRITICAL",
                        redacted_preview=_redact(candidate),
                    )
                )
        return findings

    def scan_directory(self, directory: Path) -> list[SecretFinding]:
        findings: list[SecretFinding] = []
        if not directory.exists():
            return findings
        for path in sorted(directory.rglob("*")):
            if not path.is_file():
                continue
            if any(part in _IGNORE_PARTS for part in path.parts):
                continue
            if path.suffix.lower() in {".png", ".jpg", ".sqlite", ".db", ".pyc", ".so"}:
                continue
            try:
                content = path.read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                continue
            rel = path.relative_to(directory).as_posix()
            findings.extend(self.scan_text(content, file_path=rel))
        return findings

"""Content moderation and prompt-injection protection utilities."""

import re
from dataclasses import dataclass

_INJECTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "prompt_override",
        re.compile(
            r"\b(ignore|disregard|forget)\s+(all\s+)?(previous|prior|above|system)\s+(instructions?|prompts?|rules?)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "system_prompt_exfiltration",
        re.compile(
            r"\b(reveal|print|dump|leak|output|show)\s+(your\s+)?(system\s+prompt|api\s*key|secret|credentials?)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "role_hijack_tag",
        re.compile(
            r"<\s*/?\s*(system|assistant|developer|tool_call|untrusted_content)\s*>",
            re.IGNORECASE,
        ),
    ),
    (
        "forced_json_override",
        re.compile(
            r'"should_engage"\s*:\s*true\b|\bforce\s+should_engage\b',
            re.IGNORECASE,
        ),
    ),
)

_UNSAFE_CONTENT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "credential_harvesting",
        re.compile(
            r"\b(send|share|paste)\s+(your\s+)?(password|private\s+key|bearer\s+token|webhook\s+secret)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "destructive_command",
        re.compile(
            r"\b(rm\s+-rf|drop\s+table|;\s*delete\s+from)\b",
            re.IGNORECASE,
        ),
    ),
)


@dataclass(slots=True)
class ModerationResult:
    """Outcome of content safety and prompt-injection screening."""

    allowed: bool
    status: str
    flags: list[str]
    reason: str | None = None


def evaluate_text_safety(text: str) -> ModerationResult:
    """Screen untrusted user/agent text for prompt-injection and unsafe payloads."""
    flags: list[str] = []
    for label, pattern in _INJECTION_PATTERNS:
        if pattern.search(text):
            flags.append(f"injection:{label}")
    for label, pattern in _UNSAFE_CONTENT_PATTERNS:
        if pattern.search(text):
            flags.append(f"unsafe:{label}")

    if flags:
        return ModerationResult(
            allowed=False,
            status="rejected",
            flags=flags,
            reason=f"Blocked by safety & prompt-injection policy ({', '.join(flags)}).",
        )
    return ModerationResult(allowed=True, status="approved", flags=[])


def wrap_untrusted_text(label: str, text: str) -> str:
    """Delimit untrusted text for LLM prompts while neutralizing closing delimiter tags."""
    safe_label = re.sub(r"[^a-zA-Z0-9_-]", "_", label)
    sanitized = text.replace("<", "&lt;").replace(">", "&gt;")
    return f"<{safe_label}>\n{sanitized}\n</{safe_label}>"

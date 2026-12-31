"""Mask likely secrets in any code text that leaves the analysis (PLAN.md, section 20)."""

import math
import re
from collections import Counter

MASK = "[masked]"

# Each pattern masks its `secret` group, or the whole match if it has none.
_PATTERNS = [
    re.compile(p)
    for p in (
        r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----[\s\S]*?"
        r"(?:-----END [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----|\Z)",
        r"\bsk-[A-Za-z0-9_-]{12,}",  # OpenAI, Anthropic and OpenRouter, hyphens included
        r"\b[srp]k_(?:live|test)_[A-Za-z0-9]{8,}",
        r"\bgh[opsur]_[A-Za-z0-9]{16,}",
        r"\bgithub_pat_[A-Za-z0-9_]{16,}",
        r"\bglpat-[A-Za-z0-9_-]{16,}",
        r"\bnpm_[A-Za-z0-9]{20,}",
        r"\bhf_[A-Za-z0-9]{20,}",
        r"\bpypi-[A-Za-z0-9_-]{20,}",
        r"\bxox[a-z]-[A-Za-z0-9-]{10,}",
        r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b",
        r"\bAIza[A-Za-z0-9_-]{30,}",
        r"\bGOCSPX-[A-Za-z0-9_-]{16,}",
        r"\bSG\.[A-Za-z0-9_-]{16,}\.[A-Za-z0-9_-]{16,}",
        r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]*",
        r"(?i)\bbearer\s+(?P<secret>[A-Za-z0-9._~+/=-]{12,})",
        r"://[^\s/:@'\"]*:(?P<secret>[^\s/@'\"]+)@",
        # password = "...", "api_key": "...", clientSecret: '...'
        r"(?i)(?:passw(?:or)?d|passphrase|secret|token|api[_-]?key|access[_-]?key|private[_-]?key"
        r"|credential)[\w-]*['\"]?\]?\s*(?::\s*\w+\s*=|:=|[:=])\s*[a-z]{0,2}"
        r"(?P<quote>['\"`])(?P<secret>(?:(?!(?P=quote))[^\\\n]|\\.){4,})",
    )
]
_LONG_STRING = re.compile(r"(?<=['\"`])[A-Za-z0-9+/_=-]{32,}(?=['\"`])")


def _looks_random(text: str) -> bool:
    if not (re.search(r"[a-z]", text) and re.search(r"[A-Z]", text) and re.search(r"\d", text)):
        return False
    counts = Counter(text)
    return -sum(n / len(text) * math.log2(n / len(text)) for n in counts.values()) >= 4.0


def _replace(match: re.Match[str]) -> str:
    if "secret" not in match.re.groupindex:
        return MASK
    start, end = (position - match.start() for position in match.span("secret"))
    return match[0][:start] + MASK + match[0][end:]


def mask(text: str) -> str:
    """Return the text with likely secrets replaced. Unusual secrets can be missed."""
    for pattern in _PATTERNS:
        text = pattern.sub(_replace, text)
    return _LONG_STRING.sub(lambda m: MASK if _looks_random(m[0]) else m[0], text)


def safe_snippet(text: str, limit: int = 120) -> str:
    """Mask, then shorten. Shortening first could leave half a secret that no rule matches."""
    try:
        text = " ".join(mask(text).split())
    except Exception:  # the rule is to leave text out whenever masking fails
        return ""
    return text if len(text) <= limit else text[: limit - 1] + "…"

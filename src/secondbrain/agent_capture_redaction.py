"""Remove recognizable credentials from text before passive capture."""

import re


REDACTED = "[REDACTED]"

_PRIVATE_KEY = re.compile(
    r"-----BEGIN (?P<kind>(?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?)-----"
    r".*?(?:-----END (?P=kind)-----|\Z)",
    re.DOTALL,
)
_AUTHORIZATION = re.compile(
    r"""(\bauthorization["']?[ \t]*:[ \t]*["']?(?:bearer|basic)[ \t]+)[a-z0-9_.~+/=-]+""",
    re.IGNORECASE,
)
_URL_CREDENTIALS = re.compile(
    r"(\b(?:https?|postgres(?:ql)?|mysql|redis(?:s)?|mongodb(?:\+srv)?)://)"
    r"[^:@/\s<>\"']*:[^@/\s<>\"']+@",
    re.IGNORECASE,
)
_BINDING = re.compile(
    r"""(?<![\w-])((?:[a-z0-9][a-z0-9_-]{0,62}[_-])?"""
    r"""(?:api[_-]?key|access[_-]?token|refresh[_-]?token|client[_-]?secret|secret[_-]?key|"""
    r"""secret[_-]?access[_-]?key|private[_-]?key|token|password|passwd|secret)["']?[ \t]*(?:=[ \t]*|:[ \t]*))"""
    r"""("(?:\\[^\r\n]|[^"\\\r\n])*"|'(?:\\[^\r\n]|[^'\\\r\n])*'|[^\s"'\x60,;}\[\]<>]+)""",
    re.IGNORECASE,
)
_TOKEN = re.compile(
    r"(?<![A-Za-z0-9_-])(?:"
    r"ghs_[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+){2}"
    r"|(?:gh[pousr]_|github_pat_)[A-Za-z0-9_-]{20,}"
    r"|(?:sk-|sb_secret_|sbp_|xox[baprs]-)[A-Za-z0-9_-]{16,}"
    r"|eyJ[A-Za-z0-9_-]{8,}(?:\.[A-Za-z0-9_-]{4,}){2,4}"
    r")(?![A-Za-z0-9_-])",
)


def _redact_binding(match):
    name, value = match.groups()
    quote = value[0] if value[0] in "\"'" else ""
    return f"{name}{quote}{REDACTED}{quote}"


def redact_text(text: str) -> str:
    """Replace credentials with a fixed marker, preserving surrounding text."""
    text = _PRIVATE_KEY.sub(REDACTED, text)
    text = _AUTHORIZATION.sub(r"\g<1>" + REDACTED, text)
    text = _URL_CREDENTIALS.sub(r"\g<1>" + REDACTED + "@", text)
    text = _BINDING.sub(_redact_binding, text)
    return _TOKEN.sub(REDACTED, text)

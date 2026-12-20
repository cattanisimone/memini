"""Pin source links to GitHub or the instance's local read-only Git viewer."""
import os
import re


def source_base(value):
    if value is None or value in {"https://github.com", "https://github.com/"}:
        return "https://github.com"
    match = re.fullmatch(r"http://127\.0\.0\.1:([1-9][0-9]{0,4})/git/?", value)
    if not match or int(match[1]) > 65535:
        raise ValueError("Invalid BRAIN_SOURCE_URL_BASE")
    return value.removesuffix("/")


SOURCE_URL_BASE = source_base(os.getenv("BRAIN_SOURCE_URL_BASE"))
SOURCE_URL_PATTERN = re.escape(SOURCE_URL_BASE)

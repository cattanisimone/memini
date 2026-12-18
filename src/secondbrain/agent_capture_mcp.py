"""Send one queued conversation fragment to Memini's stateless MCP."""
from .mcp_client import META, VERSION, capture

__all__ = ["META", "VERSION", "send_capture"]


def send_capture(url: str, token: str, key: str, payload: dict) -> None:
    """Return only on a matching durable Git receipt, including an identical retry."""
    capture(url, token, "conversation", key, payload)

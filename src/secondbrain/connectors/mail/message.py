"""Shared Gmail endpoint and multipart message selection for both reader contracts."""
import base64
from html.parser import HTMLParser
from urllib.parse import urljoin

# The relative API route uses Google's "me" alias, never a local account name.
GMAIL = urljoin("https://gmail.googleapis.com/gmail/v1/", "users/me/messages")


class _VisibleText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"style", "script"}:
            self.hidden += 1

    def handle_endtag(self, tag):
        if tag in {"style", "script"}:
            self.hidden = max(0, self.hidden - 1)

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def message_text(part):
    """Select one alternative and ignore attachments, markup and scripts."""
    body = part.get("body", {})
    if part.get("filename") or body.get("attachmentId"):
        return ""
    kind = part.get("mimeType")
    children = part.get("parts")
    if children:
        if kind == "multipart/alternative":
            ordered = sorted(children, key=lambda p: p.get("mimeType") != "text/plain")
            return next(filter(None, map(message_text, ordered)), "")
        return "\n".join(filter(None, map(message_text, children)))
    if kind not in {"text/plain", "text/html"} or not body.get("data"):
        return ""
    data = body["data"]
    text = base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode(errors="replace")
    if kind == "text/plain":
        return text
    parser = _VisibleText()
    parser.feed(text)
    parser.close()
    return " ".join(parser.parts)

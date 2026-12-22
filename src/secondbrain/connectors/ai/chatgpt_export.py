"""Read the user's visible text from one branch of a downloaded conversation."""
import json


def chat_text(data):
    doc = json.loads(data)
    if isinstance(doc, list):
        doc, = doc
    nodes = doc["mapping"]
    current = doc["current_node"]
    seen, notes = set(), []
    while current is not None:
        if not isinstance(current, str) or current in seen:
            raise ValueError("Invalid conversation branch")
        seen.add(current)
        node = nodes[current]
        message = node.get("message")
        if (message and message["author"]["role"] == "user"
                and not (message.get("metadata") or {}).get("is_visually_hidden_from_conversation")):
            content = message["content"]
            if content.get("content_type") == "text":
                parts = content["parts"]
                if not isinstance(parts, list):
                    raise ValueError("Invalid text message")
                notes.extend(p for p in reversed(parts) if isinstance(p, str))
        current = node["parent"]
    return "\n\n".join(reversed(notes))

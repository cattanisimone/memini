"""Small local contract for proposals backed by approved message excerpts."""
import hashlib
import json
import re


def commitment_role(message, *, personal, author_marked):
    """Check the decisive author, never promote somebody in the context.

    This filter handles bare acknowledgements. Semantic support still needs
    review, including whether the message made a promise in the first place.
    """
    mine = message["mine"]
    if type(mine) is not bool:
        raise ValueError("Missing author role")
    words = " ".join(re.findall(r"[^\W_]+", message["text"].casefold()))
    if words in {"", "ok", "okay", "yes", "thanks", "thank you", "si", "sì", "va bene",
                 "perfetto", "grazie", "grazie per la notizia", "ok grazie", "ricevuto"}:
        return None
    if not mine:
        return "other" if author_marked and not personal else None
    return "owner"


def evidence_trace(decisive, context):
    """Bind the primary and supporting excerpts without exporting source IDs."""
    def token(message):
        if type(message["mine"]) is not bool or not all(
                isinstance(message[k], str) and message[k] for k in ("id", "at", "text")):
            raise ValueError("Invalid excerpt")
        role = "owner" if message["mine"] else "other"
        payload = json.dumps(["v1", message["id"], message["at"], role, message["text"]],
                             ensure_ascii=False, separators=(",", ":"))
        return role + ":" + hashlib.sha256(payload.encode()).hexdigest()[:32]

    if len(context) > 3 or len({m["id"] for m in [decisive, *context]}) != len(context) + 1:
        raise ValueError("Invalid support set")
    return "primary:" + token(decisive) + "".join(":context:" + t for t in sorted(map(token, context)))

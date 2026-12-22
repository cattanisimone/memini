"""Read a single explicitly selected message export."""


def exported_note(data):
    """Import only an explicitly selected message's plain body, without headers or attachments."""
    from email import policy
    from email.parser import BytesParser
    from email.errors import MessageError

    try:
        message = BytesParser(policy=policy.default).parsebytes(data)
        body = message.get_body(preferencelist=("plain",))
        if body is None or body.get_filename() is not None or body.is_attachment():
            raise ValueError("A plain message body is required")
        return body.get_content(errors="strict").strip()
    except (LookupError, MessageError):
        raise ValueError("Invalid exported message") from None

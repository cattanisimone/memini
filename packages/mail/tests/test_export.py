import pytest


def test_export_has_no_addresses_or_attachments():
    from memini_collector_mail import exported_note
    data = b"""From: Sender <private@example.invalid>
To: Recipient <another@example.invalid>
Subject: Station
MIME-Version: 1.0
Content-Type: multipart/mixed; boundary=example

--example
Content-Type: text/plain

Measurements start at dawn.
--example
Content-Disposition: attachment; filename=hidden.txt
Content-Type: text/plain

Stay hidden
--example--
"""
    assert exported_note(data) == "Measurements start at dawn."
    with pytest.raises(ValueError):
        exported_note(b"Content-Type: text/html\n\n<script>no</script>")

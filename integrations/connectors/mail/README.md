# Mail

| Profile | What you supply | How it works |
| --- | --- | --- |
| `gmail-api` | Read-only Google session | `google_api` lists and reads messages in a label. |
| `gmail-mcp` | Authorized Gmail tools | `google_mcp` searches and reads threads. Allow it only where the whole thread may be read. |
| `outlook-mail` | Scoped Work IQ client | `work_iq` reads a folder and checks each message's folder ID. |

Choose label or folder IDs. The example uses an exact sender domain and excludes
automated replies. Sender rules select messages **after** reading. Restrict access
at the service first. The Gmail readers omit drafts and attachments. A snippet is
partial evidence. Keep one writer for a mailbox when changing the access method.

For a downloaded message, use the [EML file reader](../files/). Existing scheduled
installations can keep the [account and primary calendar reader](../../../docs/mail.md).

## Try it offline

From the repository root, validate the [disabled examples](examples.yaml) and
simulate one plan with fictional records. This uses no account or model.

```sh
memini sources validate --config integrations/connectors/mail/examples.yaml
memini sources simulate --config integrations/connectors/mail/examples.yaml sample-gmail-api
```

[All connectors](../) · [Configuration and permissions](../../../docs/sources.md)

## Implementation

[Gmail](../../../src/secondbrain/connectors/mail/gmail.py) · [Google client](../../../src/secondbrain/connectors/providers/google.py) · [Outlook](../../../src/secondbrain/connectors/providers/microsoft.py) · [Combined account](../../../src/secondbrain/connectors/mail/account.py)

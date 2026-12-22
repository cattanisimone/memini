# Selected files

These local readers start disabled. Run `memini collectors list` to check their
state. Each run takes one regular file of up to 2 MiB. The resulting serialized
note must fit in 12,000 characters.

| Reader | Input | Retained content |
| --- | --- | --- |
| `text` | UTF-8 TXT or Markdown | One note |
| `whatsapp` | Selected TXT transcript | All speakers in the excerpt. There is no live WhatsApp connection. |
| `chatgpt` | Single conversation JSON | Visible user text on the active branch |
| `mail` | EML file | Plain message body without headers or attachments |

With an initialized local instance and a fictional `sample.txt`, enable the text
reader and preview the file. Enabling persists for this instance. Preview writes no note.

```sh
memini collectors enable text
memini collectors preview text sample.txt
```

[Import and disable a reader](../../../docs/collectors.md) · [Live sources](../)

## Implementation

[File selection and text](../../../src/secondbrain/connectors/files/imports.py) · [EML](../../../src/secondbrain/connectors/mail/eml.py) · [ChatGPT JSON](../../../src/secondbrain/connectors/ai/chatgpt_export.py)

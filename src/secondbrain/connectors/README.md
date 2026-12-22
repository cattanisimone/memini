# Connector code map

For setup, use the [integration directory](../../../integrations/) and its
[disabled examples](../../../integrations/connectors/). These modules ship in one
Python distribution. A catalog entry documents a supported contract. It grants no
access to a service.

## Follow one source

1. [catalog.py](catalog.py) defines profiles, default examples and validation.
   [cli.py](cli.py) handles `memini sources` and delegates live operations to the
   [extractor runner](../extractors/runner.py). The runner owns enablement and locks.
2. The instance supplies [bindings and models](core/contracts.py) to the runner.
   It authorizes clients and credentials outside YAML. [Agent controls](core/agents.py)
   check tool schemas and receipts when used by a trusted client.
3. [Collection](core/collection.py) requests bounded pages, tracks revisions and
   applies [selection and model policy](core/policy.py). A reader returns records
   without writing to Raw. The [extractor framework](../extractors/framework.py)
   publishes the evidence and its checkpoint together.

## Find a reader

| Family | Readers | Shared transport or host |
| --- | --- | --- |
| [Mail](../../../integrations/connectors/mail/) | [Gmail messages](mail/gmail.py), [existing account with primary calendar](mail/account.py), [EML](mail/eml.py) | [Google](providers/google.py), [Outlook through Work IQ](providers/microsoft.py) |
| [Calendar](../../../integrations/connectors/calendar/) | [Google occurrences](calendar/google.py) | [Google](providers/google.py), [Outlook through Work IQ](providers/microsoft.py) |
| [Chat](../../../integrations/connectors/chat/) | [Slack search](chat/slack.py) | [Teams through Work IQ](providers/microsoft.py). The host supplies Slack history pages. |
| [Meetings](../../../integrations/connectors/meetings/) | [Section changes and event matching](meetings/agent.py) | The host lists notes and reads sections for Notion or Granola. |
| [Projects](../../../integrations/connectors/projects/) | [GitHub Projects via gh](projects/github_gh.py) | The host supplies GitHub MCP or Linear pages. |
| [AI](../../../integrations/connectors/ai/) | [Browser conversations](ai/agent.py), [ChatGPT JSON](ai/chatgpt_export.py) | The browser worker produces a read-only batch. |
| [Files](../../../integrations/connectors/files/) | [Selection, text decoding, preview and import](files/imports.py) | TXT and WhatsApp excerpts share a decoder. JSON and EML use the family readers above. |

## Add or move a reader

Keep the service-specific projection in its family. Share provider code only when
multiple families use the same client. Add the profile, link its guide from the
integration index and include a disabled sample. Register new Python subpackages
in [pyproject.toml](../../../pyproject.toml). The release build compares every connector
module against the wheel. See the [development checks](../../../docs/development.md).

Keep instance IDs, aliases, evidence keys and checkpoint semantics stable across
moves. The earlier `secondbrain.extractors.source_*`, `secondbrain.extractors.sources`,
`secondbrain.collectors` and `memini_collector_mail` imports still point to the
same implementations. For a private extension, see [instance bindings](../../../docs/sources.md#bind-a-trusted-reader).

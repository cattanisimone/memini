# Integrations

Choose what you want to bring into Memini. All examples start disabled. Installing
the package opens no accounts and starts no scheduled jobs.

| Source and setup | Direct access | Agent access | What you collect |
| --- | --- | --- | --- |
| [Mail](connectors/mail/) | Gmail API | Gmail, Outlook | Messages in selected labels or folders |
| [Calendar](connectors/calendar/) | Google Calendar API | Google Calendar, Outlook | Occurrences and explicit cancellations |
| [Chat](connectors/chat/) | | Slack search or history, Teams | Messages, mentions and followed threads |
| [Meeting notes](connectors/meetings/) | | Notion, Granola | Changed sections and an optional calendar reference |
| [Projects](connectors/projects/) | GitHub CLI | GitHub Projects, Linear | Issue cards on selected boards |
| [AI conversations](connectors/ai/) | | ChatGPT via browser | Attributed excerpts or summaries |
| [Selected files](connectors/files/) | Local files | | Text, WhatsApp excerpts, ChatGPT JSON and email exports |

**What is ready to use?** File readers work locally. GitHub Projects can use an
existing authorized `gh` login. Every other live source needs an authorized client
supplied by the installation. For Slack history, GitHub Projects over MCP and
Linear, the installation also implements the reader. Each guide explains the
boundary and includes an offline example.

From a checkout with the CLI installed, try a fictional Slack channel.

```sh
memini sources list
memini sources validate --config integrations/connectors/chat/examples.yaml
memini sources simulate --config integrations/connectors/chat/examples.yaml sample-slack-search
```

[Reader code map](../src/secondbrain/connectors/) · [All profiles and prerequisites](connectors/) · [Selection, model policies and delivery](../docs/sources.md) · [File import commands](../docs/collectors.md)

## Custom sources

The [extractor guide](../docs/extractors.md) covers the common writer, schedules
and recovery. See [generic examples](extractors/instances.example.yaml) and the
[custom Python adapter](extractors/custom.py). Keep operator configuration,
credentials and timers outside this checkout.

## Connect an assistant to Memini

Use the [setup guide](../docs/setup.md) to create a Python environment, then configure the [MCP gateway](../mcp/README.md) with your own issuer and audience. Start with read-only recall and a fictional Wiki page.

The [OpenClaw bridge](openclaw/) is an optional example. The [capture queue](../src/secondbrain/agent_capture.py) also supports Codex and Claude Code transcripts. The worker and client hooks require separate configuration. No hooks are installed as part of the Python package.

Only enable capture after reviewing what the client stores and confirming that every participant has agreed to the intended processing. Keep credentials and queue files outside Git.

See the [ChatGPT plugin example](chatgpt-plugin/README.md) for local packaging and incremental OAuth consent.

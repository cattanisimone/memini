# Source connectors

Pick a family for its profiles, prerequisites and disabled examples.

| Family | Profiles |
| --- | --- |
| [Mail](mail/) | `gmail-api`, `gmail-mcp`, `outlook-mail` |
| [Calendar](calendar/) | `google-calendar-api`, `google-calendar-mcp`, `outlook-calendar` |
| [Chat](chat/) | `slack-search`, `slack-history`, `teams-chat` |
| [Meeting notes](meetings/) | `notion-notes`, `granola-notes` |
| [Projects](projects/) | `github-gh`, `github-projects`, `linear-issues` |
| [AI conversations](ai/) | `chatgpt-browser` |
| [Selected files](files/) | `text`, `whatsapp`, `chatgpt`, `mail` |

## Choose an access method

- **Direct.** `github-gh` has a built-in reader. The Google API readers take a
  session from your installation. Keep credentials outside the configuration.
- **Agent.** An authorized MCP client or browser worker provides the data. A
  trusted launcher checks permissions, schemas and pagination. The installation
  chooses the agent and model. The same source can use separate tools for reading
  and a tool-free model for selection or summaries.
- **File.** Use `memini collectors` to import one selected export. No agent or
  account is needed.

## From example to installation

1. Run the offline commands in the family guide. Outside a checkout, use
   `memini sources example PROFILE` to print a minimal disabled instance.
2. Copy one entry to a private configuration. Keep a stable ID and account alias.
   Narrow the read scope at the provider before applying selection rules.
3. [Bind the approved reader](../../docs/sources.md#bind-a-trusted-reader).
   Slack history, GitHub Projects via MCP and Linear need an implementation of
   the page contract. The other agent readers still need a working client.
4. Review the [permissions and output rules](../../docs/sources.md). An explicit
   external preview can read live data even if the entry is disabled. Plan
   [one writer per stream](../../docs/sources.md#migrate-one-stream) before enabling it.

[Reader code map](../../src/secondbrain/connectors/) · [All integrations](../) · [Custom adapter](../extractors/custom.py)

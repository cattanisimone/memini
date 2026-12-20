# Integrations

For scheduled sources, start with the [extractor guide](../docs/extractors.md), [disabled instances](extractors/instances.example.yaml) and [custom Python adapter](extractors/custom.py). Keep operator configuration, credentials and timers outside this checkout. The capture queue below uses the MCP channel.

Use the [setup guide](../docs/setup.md) to create a Python environment, then configure the [MCP gateway](../mcp/README.md) with your own issuer and audience. Start with read-only recall and a fictional Wiki page.

The [OpenClaw bridge](openclaw/) is an optional example. The [capture queue](../src/secondbrain/agent_capture.py) also supports Codex and Claude Code transcripts. The worker and client hooks require separate configuration. No hooks are installed as part of the Python package.

Only enable capture after reviewing what the client stores and confirming that every participant has agreed to the intended processing. Keep credentials and queue files outside Git.

See the [ChatGPT plugin example](chatgpt-plugin/README.md) for local packaging and incremental OAuth consent.

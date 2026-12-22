# AI conversations

| Profile | What you supply | How it works |
| --- | --- | --- |
| `chatgpt-browser` | Authorized, read-only browser worker | `conversations` checks project IDs, attribution and partial coverage. |

Select projects explicitly. The installation supplies the export callback and
validates that the batch finished. Coverage remains partial. Preserve the roles
`user`, `assistant`, `summary` and `candidate`. Avoid a second writer if a browser
exporter already publishes to Raw.

For a downloaded conversation, use the [JSON reader](../files/). To give
ChatGPT access to Memini, see the [plugin example](../../chatgpt-plugin/).

## Try it offline

From the repository root, validate the [disabled examples](examples.yaml) and
simulate one plan with fictional records. This uses no account or model.

```sh
memini sources validate --config integrations/connectors/ai/examples.yaml
memini sources simulate --config integrations/connectors/ai/examples.yaml sample-chatgpt-browser
```

[All connectors](../) · [Configuration and permissions](../../../docs/sources.md)

## Implementation

[Browser reader](../../../src/secondbrain/connectors/ai/agent.py) · [JSON reader](../../../src/secondbrain/connectors/ai/chatgpt_export.py)

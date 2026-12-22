# Chat

| Profile | What you supply | How it works |
| --- | --- | --- |
| `slack-search` | Authorized search per channel | `slack_search` checks channel IDs and timestamps. Results have partial coverage. |
| `slack-history` | Installation implements paginated history | The shared contract validates each page. Verify coverage before choosing original output. |
| `teams-chat` | Scoped Work IQ client | `work_iq` reads one granted chat. Channel access is separate. |

Pick channel or chat IDs, list prohibited IDs in `never_read` and enforce scope
before making requests. Direct and group messages require separate grants. Supply
the user ID and followed threads to select mentions and replies. The sample
prioritizes a launch channel and leaves private conversations disabled.

The [Slack launcher example](../../../docs/sources.md#bind-a-trusted-reader)
shows how to supply an authorized reader and a separate summarizer.

## Try it offline

From the repository root, validate the [disabled examples](examples.yaml) and
simulate one plan with fictional records. This uses no account or model.

```sh
memini sources validate --config integrations/connectors/chat/examples.yaml
memini sources simulate --config integrations/connectors/chat/examples.yaml sample-slack-search
```

[All connectors](../) · [Configuration and permissions](../../../docs/sources.md)

## Implementation

[Slack search](../../../src/secondbrain/connectors/chat/slack.py) · [Teams](../../../src/secondbrain/connectors/providers/microsoft.py) · [History page contract](../../../src/secondbrain/connectors/core/contracts.py)

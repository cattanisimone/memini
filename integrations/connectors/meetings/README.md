# Meeting notes

| Profile | What you supply | How it works |
| --- | --- | --- |
| `notion-notes` | Scoped listing and section reader for a Notion collection | `meetings` tracks edited sections. |
| `granola-notes` | Equivalent callbacks for a Granola collection | The same reader can link one unambiguous event. |

Allow only approved collections. Translate provider markup inside the client and
request only the chosen sections. The examples omit transcripts. Set
`settle_minutes` to give the recorder time to finish. A later summary can arrive
independently. The optional agenda callback needs a separate calendar grant.
Leave it unset to avoid reading the calendar.

## Try it offline

From the repository root, validate the [disabled examples](examples.yaml) and
simulate one plan with fictional records. This uses no account or model.

```sh
memini sources validate --config integrations/connectors/meetings/examples.yaml
memini sources simulate --config integrations/connectors/meetings/examples.yaml sample-notion-notes
```

[All connectors](../) · [Configuration and permissions](../../../docs/sources.md)

## Implementation

[Sections and event matching](../../../src/secondbrain/connectors/meetings/agent.py)

# Calendar

| Profile | What you supply | How it works |
| --- | --- | --- |
| `google-calendar-api` | Read-only Google session | `google_api` requests occurrences for one permitted calendar at a time. |
| `google-calendar-mcp` | Authorized Calendar tools | `google_mcp` reads the corresponding tool results. |
| `outlook-calendar` | Scoped Work IQ client | `work_iq` selects the exact calendar resource. |

Use stable calendar IDs. Set `past_days` and `future_days` to cover recent edits and
upcoming events. Google records keep status, title and times. Descriptions,
attendees and conference fields are omitted. Only explicit cancellations count.
A missing occurrence may reflect reduced access. Choose one access method per calendar.

## Try it offline

From the repository root, validate the [disabled examples](examples.yaml) and
simulate one plan with fictional records. This uses no account or model.

```sh
memini sources validate --config integrations/connectors/calendar/examples.yaml
memini sources simulate --config integrations/connectors/calendar/examples.yaml sample-google-calendar-api
```

[All connectors](../) · [Configuration and permissions](../../../docs/sources.md)

## Implementation

[Occurrences](../../../src/secondbrain/connectors/calendar/google.py) · [Google client](../../../src/secondbrain/connectors/providers/google.py) · [Outlook](../../../src/secondbrain/connectors/providers/microsoft.py)

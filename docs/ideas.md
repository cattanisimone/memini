# Ideas · from related notes to a decision

[Deployment options](deployment.md) · [Local workers](workers.md) · [Control room](monitoring.md)

The [Ideator](../src/secondbrain/ideator.py) looks for useful connections between pairs of Wiki pages. In the fictional Aurora station, a buoy and a weather relay share one radio. Memini proposes checking their transmission windows before a deployment. You decide whether the overlap is worth addressing.

![Aurora inbox with a proposal, two sources and the operator's comment](screenshots/ideas.png)

Follow the Ideator and Ideas API on the [deployment diagram](deployment.md#reference-topology).

## Review a proposal

Search the current queue or use **J** and **K** to move between proposals. Inspect the proposed first step, source paths at the recorded Wiki revision, agent checks and earlier feedback. Failed checks appear under **Filtered by AI**. Passing the checks does not approve the proposal.

| Action | Result |
| --- | --- |
| Comment | Keep a note in the review history. |
| Later | Choose a future date. The proposal returns to the inbox when due. |
| Dismiss | Record a decision and, optionally, a reason for future rounds. |
| Accept | Save an opportunity to Raw. This creates no task and starts no work. |

![Dark mode with the four checks and a revisit date awaiting confirmation](screenshots/idea-checks.png)

## How Ideator selects passages

The worker reads only eligible pages from the filtered Wiki mirror. It selects text locally before each generation and review call. Limits are **1,400 characters per page** during generation and **3,500** during review. The worker first takes the complete text of a short page. A longer page with no verifiable current decision or preference keeps the original prefix. In that fallback a dated sentence can still be historical or incomplete.

For a longer page with current evidence, the worker takes one UTC date for the run, checks citation definitions and predecessor anchors with the Wiki parser, and treats the end date as exclusive. A replacement can retire only one rule already in force under its target heading when the change starts. An ambiguous match, same-day start, later target or reciprocal reference keeps the candidate rules eligible. Later additions to the old section keep their own validity. This rule affects selection for long pages only. Explicit dates in the Wiki and search results stay intact. Current rules get up to half of the initial budget, capped at 960 characters, newest first. Further rules can use spare room. Up to two following lines can explain a rule. The selector favors distinct references already visible in the original window and uses words from partner titles to find relevant passages. Review also considers words from the proposal and its first step to surface possible objections.

After selection, both stages omit the generated list of pinned URLs when the block checksum, all keys and all link targets match. Inline citation keys and manually written notes stay in place. If the original character window ends inside a generated link, the fragment is removed too. Later text never moves into the window to fill freed space. Hand edits or uncertain metadata preserve the original excerpt.

The selected lines retain their original wording, inline citation keys and order. Omitted lines can include useful context, even when every citation key survives. Open the pinned Wiki page to check a proposal. Page pairing, model call limits, archive permissions and acceptance rules stay the same. No Raw reads, additional provider calls, data stores or setup steps are required.

Run `python -m pytest -q tests/test_ideator.py tests/test_memory_replay.py` and the [paired replay](development.md#compare-changes-to-memory-behavior) when changing selection. The tests inspect what the model receives. Track the usefulness of generated ideas separately.

## Optional deployment

The standard bootstrap does not provision this integration. Start after a successful [end-to-end check](deployment.md#first-end-to-end-check). Skip this entire section if you only need capture and search.

1. **Create the archive.** Initialize a third private Git repository such as `YOUR_GITHUB_LOGIN/memini-ideas` with a README on the same branch. Allow the gateway App to read and write it. Set `BRAIN_IDEAS_REPO` on the gateway. Exclude the archive from any project reader. The [Ideas service](../mcp/ideas.mjs) maintains a catalog and a versioned JSON document per proposal.
2. **Choose review clients.** Grant `brain:ideas` only to trusted MCP reviewers. It includes decisions. Clients can list with `ideas_list` and inspect a proposal with `idea_fetch`. Require human approval for accept, defer and dismiss. Send the current event count as the version and reuse the same event key on retry. On conflict, reload and inspect the new history.
3. **Configure machine identities.** Generate independent high-entropy tokens for the publishing worker and optional UI bridge. For each, hash the exact UTF-8 string `Bearer ` followed by its token, with SHA-256, lowercase hex, no newline. Set `IDEATOR_HASH` and, for the bridge, `IDEAS_UI_HASH` on the gateway. Keep the corresponding plaintext tokens only on the host. The Edge wrapper passes environment settings through. The local launcher filters settings, so explicitly extend its MCP environment mapping for these names and `BRAIN_IDEAS_REPO` before using this path locally.
4. **Prepare the worker.** Under `$HOME/.config/memini`, use private files owned by the worker with mode 0600. The Ideator loads `jobs.json` even if you pass a different supervisor configuration. Configure the [model login](workers.md), Wiki identity and an index connection. Prefer a dedicated read-only `BRAIN_DREAM_SEMANTIC_DSN` with access to the index tables. The gateway's RPC-only reader is insufficient. Verify the embedding environment and leave semantic matching enabled.
5. **Refresh evidence.** Follow the [mirror and observation steps](monitoring.md#1-local-receipts-and-atlas). The worker expects `wiki/` and `backlog.json` inside `$HOME/Library/Application Support/Memini/control-ui`. The observation must be less than seven minutes old and match the mirror's HEAD. Reconcile the index first.

Use this shape for `ideator.json` and, only if using the browser bridge, `ideas-ui.json`. Set the full gateway URL and a different raw token in each file. The client adds the Bearer prefix.

```json
{
  "URL": "https://gateway.example.invalid/mcp",
  "TOKEN": "REPLACE_WITH_ROLE_SPECIFIC_TOKEN"
}
```

## Probe, publish and verify

Run `python -m secondbrain.ideator --probe` first. It reads the archive and checks candidate selection without publishing a proposal. If it reports zero pairs, check that eligible pages and a matching searchable generation exist. A failed probe should be resolved before enabling a timer.

Run `python -m secondbrain.ideator` to generate proposals using the subscription adapter. The current worker targets up to three unfiltered proposals per UTC ISO week and pauses at ten due items. It checks premises, value, novelty and priority. The two default LaunchAgents do not schedule it. Add a separate weekly job after the mirror refresh, using the same account and virtual environment.

For browser review, the [host bridge](../src/secondbrain/ideas_host.py) requires a recognized owner device on Tailscale. Bind the Control room to the assigned Tailscale IPv4 using `--host`, add the exact MagicDNS name with `--dns-name` if needed and restrict access to the intended devices. The bridge checks the origin and untagged owner identity. A loopback-only browser without that identity can be denied. Keep credentials server-side. MCP review can operate independently of this bridge.

In a test instance, comment, reload and confirm the comment persists. Defer a proposal and check **Later**. Accept a different one only if intended. Verify the new opportunity in Raw and the review event in the private archive.

See the [ChatGPT plugin example](../integrations/chatgpt-plugin/README.md) for local packaging and incremental OAuth consent.

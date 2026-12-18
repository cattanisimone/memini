# Memini for ChatGPT

This optional example packages instructions and the Memini icon for a workspace that supports plugin uploads. It does not create an OAuth client, register a gateway, grant permissions or install anything. Start with a separate [MCP deployment](../../docs/deployment.md).

Using Auth0? [Connect ChatGPT and verify a private read](../../docs/auth0.md) before packaging. To enable writes or review, [add the permission to the active connection](../../docs/auth0.md#add-a-permission-later).

| Included instructions | What they use |
| --- | --- |
| [Memory](../../skills/brain-memory/SKILL.md) | Search, fetch a cited section, follow context and review changes with `brain:read`. |
| [Raw intake](../../skills/brain-raw-intake/SKILL.md) | Save an explicitly requested note with `brain:capture`. Imports need a separate executor. |
| [Ideas](../../skills/brain-ideas/SKILL.md) | Review proposals and record human decisions with `brain:ideas`. |

## Build locally

From the checkout root with Python 3.11+, choose a new output file outside the repository. This first command produces a portable archive without a workspace mapping.

```sh
python3 scripts/build_chatgpt_plugin.py "$HOME/memini.zip"
```

For a workspace-bound build, first register your own MCP connection with your own issuer, audience and callback. Supply its technical app ID using a private local variable. This is an identifier, never an access token or a URL.

```sh
python3 scripts/build_chatgpt_plugin.py "$HOME/memini-private.zip" \
  --app-id "${MEMINI_APP_ID:?set your registered app ID}"
```

The second archive contains a workspace-specific `.app.json` mapping under the alias `brain`. Keep that ZIP private. Inspect the archive before importing it into a compatible workspace. Each reviewer signs in individually.

## Check incremental consent

1. Run the [gateway check](../../mcp/README.md#check-discovery) with Ideas enabled. Connect as a Wiki reader without the Ideas grant. The seven Ideas descriptors should appear.
2. Ask for the pending proposals. The gateway must require `brain:ideas` before returning data. If the client cannot request incremental consent, update the permitted scopes at your issuer and reconnect the client with the intended grant.
3. After consent, open one synthetic proposal and check its sources. Reading must leave the event history unchanged. Request a comment explicitly and confirm that it appears once.
4. Remember that this grant allows decisions as well as reading. Give it only to trusted reviewers. See [Ideas setup and access](../../docs/ideas.md).

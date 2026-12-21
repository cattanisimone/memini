# Security and privacy

Treat each installation as a single trust boundary. All readers with Wiki access can see all its contexts. Keep personal and work installations separate.

- Keep Raw, Wiki and optional Ideas private. Store credentials outside the checkout. Use separate GitHub App installations with access limited to the required repositories.
- Keep the control room on loopback. It has no general user login. The optional Ideas bridge has its own device checks. Do not expose the control room to the internet.
- A [standalone installation](docs/standalone.md) trusts the OS account. Keep the instance and its backups private. The viewer binds to IPv4 loopback and other local processes may access it. Limit stdio to trusted clients and enable `--allow-capture` only for intentional writers. The default writer is offline. Explicit model calls and cloud-backed clients may send content outside the device.
- Treat [selected files](docs/collectors.md) as untrusted evidence. Enable only the readers you need. Preview reports size, not safety. The selected text may include third-party or confidential information. Classification metadata does not prevent disclosure. Restrict access at the instance and provider boundaries.
- For HTTP gateways, authenticate MCP clients and verify scope grants in your own OAuth tenant. A capture permission allows writes. Review source permissions before attaching any project reader.
- Give each [Dreamer document reader](docs/dreamer-sources.md) a scoped read-only identity. Allow only destinations and material approved for this Wiki and its model provider. [Native connectors](docs/dreamer-sources.md#use-a-native-claude-code-connector) require a trusted Claude Code profile. Review the services and hooks it can start. Name-only entries allow discovery across the profile. [Pin each connector](docs/dreamer-sources.md#pin-one-connector) for strict startup. Keep its ID and URL in private settings and verify both against the approved account. Keep managed policy active. Restrict access at the document service as well as in the worker. Confirm tool annotations and permission checks after upgrades.
- For the [CLI](docs/cli.md), verify the selected gateway and use a separate credential per profile. Keep tokens out of command arguments and send sensitive notes by file or stdin.
- Start with invented notes. Check provider data handling before enabling model calls or transcript capture. Redaction can miss sensitive content.
- [Passive capture exclusions](docs/instance-extensions.md#hold-passive-capture-by-project) depend on trusted hook metadata. Unknown projects stay queued when project rules are present. Pause delivery and inspect the queue before changing rules or rolling back.
- [Export rules](docs/export-policy.md) cover the standalone export command. Inspect every preview before approval. Published and reviewed files are plain text. Restrict the target and delete stale copies separately. Client access, native connectors, remote providers and backups require their own controls.
- A forget request controls what Memini presents. Git history, existing clones, provider logs and backups may retain older data.
- Keep any public development environment separate from production machines, credentials and runners.

For a suspected security issue, contact the maintainer privately through the channel used to arrange access. Keep secrets, live URLs, real notes and logs out of public issues and pull requests.

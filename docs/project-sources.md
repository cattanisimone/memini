# Read project files from Dreamer

Dreamer can check a statement against a committed file and cite the exact lines in the Wiki. Choose one access method per repository. All four adapters ship with the worker. They stay inactive until an operator grants access. No cloning, background scan, project write or new import job is involved.

Project files are separate from [issue boards](sources.md#use-github-projects-directly), [document checks](dreamer-sources.md) and the Git stores used for Raw and Wiki. A GitHub App for hosted storage does not grant project access. The [gateway's optional project tools](../mcp/README.md#external-git-projects) still use their own App. A local configuration never exposes worker access to gateway clients.

## Start with one local checkout

Choose a trusted folder whose immediate children are normal Git checkouts. Save this JSON outside version control, in a regular file owned by the worker account with mode `0600`. Use a private parent directory. Replace the examples with the intended scope.

```json
{
  "providers": [
    {"type": "local-git", "root": "~/Projects", "owner": "example-team", "repos": ["aurora"]}
  ]
}
```

- **Standalone** — save as `projects.json` next to `instance.toml` in the selected instance. The default root is `~/.local/share/memini/local`. Hosted settings are ignored. Offline note transcription does not open project files. Use the already authorized model via `dream --configured` or an explicit provider.
- **Scheduled Python worker** — set `BRAIN_PROJECTS_FILE` to the absolute path of this file in the Dreamer job settings. With it set, only listed routes are active. A malformed file stops the pass. Without it, existing App-only environments keep their installation catalog and other instances stay disabled.

Validate a file under the same OS identity, environment and executable as the job. The check reads the tree, verifies the requested file against the Git blob and rechecks the head. It prints only a success flag and two hashes. It never calls a model or writes memory. Remote routes may contact their provider. A native session starts Claude Code for tool control.

```sh
memini local --root "$INSTANCE" check-project example-team/aurora --path README.md
# For a scheduled Python worker with its private environment already loaded
python -m secondbrain.project_providers example-team/aurora --path README.md
```

Compare the two hashes with `git -C ~/Projects/aurora rev-parse HEAD HEAD:README.md`. A successful check establishes access for this file at this revision. It does not force the model to request it. A normal configured run reports `project_lookups` (including catalog calls), `project_fetched` (successful file windows) and `project_unavailable` for the completed passes. The Wiki citation shows which evidence was actually used.

## Combine methods

Keep only the entries you need. Every entry requires an owner and individual repository names. The same owner and repository cannot occur twice, even with different capitalization. Listing a name is a discovery hint. Reads use the specified provider exclusively. A denial, missing checkout, account mismatch or unsupported tool returns no evidence. An invalidated revision or a changed configuration prevents publication.

```json
{
  "providers": [
    {"type": "local-git", "owner": "example-team", "root": "~/Projects", "repos": ["aurora", "beacon"]},
    {"type": "github-cli", "owner": "example-team", "login": "example-user", "repos": ["charts"]},
    {"type": "github-mcp", "owner": "example-team", "transport": "claude", "server": "github", "source": "user", "repos": ["handbook"]},
    {"type": "github-app", "owner": "example-team", "app_id": "123", "installation_id": "456", "key_file": "/private/example/reader.pem", "repos": ["relay"]}
  ],
  "exclude": ["example-team/archives"],
  "store_ids": [123456, 123457]
}
```

### Local Git

The example maps `example-team/aurora` to `~/Projects/aurora`. Preserve the exact folder spelling in `repos`. Add another entry for a different root. The owner is a stable namespace chosen by the operator. Local reads work without a remote. The configured folder is the trust boundary. GitHub ownership, fork lineage and numeric IDs cannot be verified offline. Review each clone before granting access and use dedicated folders. Do not include checkouts of the memory stores.

The worker reads the current local `HEAD`, including a detached HEAD or unpublished commit. It never pulls, follows a remote branch or reads a dirty working file. Use ordinary self-contained SHA-1 checkouts. Symlinked checkout roots, linked worktrees and alternate object stores are unsupported. Citations use `git-local://owner/name/blob/<commit>/<path>#L1-L5`. These are Git identifiers without absolute paths. Inspect a specific revision with `git -C ~/Projects/aurora show <commit>:README.md`. A local commit may be stale or exist on only one computer.

### GitHub CLI

Install `gh` on the worker PATH and verify the existing login on github.com. The worker checks `GET /user` against `login` before resolving and rechecking the default branch. It supplies fixed read-only `gh api` requests. It ignores token and host overrides, never logs in or switches accounts, and retains the configured CLI settings directory. The account itself may have wider permissions. Use an account approved for these files.

### GitHub MCP

The worker calls a compatible [GitHub MCP Server](https://github.com/github/github-mcp-server/tree/abadc771cdadacb4de16dc59dd8faf748ee82ab6) through one of two transports.

- **Claude Code** — use the exact server name and `source` of `user` or `claudeai` reported by the scheduled account. Select Claude explicitly and use a supported subscription model. If the job overrides the standalone provider, pass the same `--provider claude` to the check. The worker uses the existing permission-checked control channel in a temporary directory. The account must expose the server through user settings or its connected account. Other configured servers may start during discovery. A project-only file, an interactive chat connection or an unrelated agent session is insufficient. Model inference keeps tools disabled.
- **Streamable HTTP** — for another model runtime or a separately managed MCP endpoint use the following entry. Provide its scoped token in the named worker variable. Only literal loopback HTTP can omit it. No token copying, browser login, redirects or arbitrary server commands. Standalone workers clear inherited `BRAIN_*` settings, so use a separate instance-specific token variable.

```json
{"type": "github-mcp", "owner": "example-team", "repos": ["handbook"],
 "transport": "http", "url": "https://mcp.example.test/github", "token_env": "EXAMPLE_PROJECT_MCP_TOKEN"}
```

The client checks four read tools before use. `search_repositories` must return the exact repository with its numeric ID, default branch and fork status. Forks are rejected because search lacks verifiable ancestry. `list_commits` must return canonical commit URLs and support path history. `get_repository_tree` must return untruncated trees with modes and blob IDs for a specific revision. `get_file_contents` must return an embedded text or base64 resource for that commit. Missing read-only annotations, incompatible schemas, metadata-only responses and oversized replies cannot supply a citation. No mutation tool is requested. Configure read-only access at the endpoint too.

### GitHub App

Use a separate installation with read-only Contents and Metadata on selected projects. Keep the private key in an owner-only file. Use string identifiers. The scheduled worker can also omit all three App fields in an entry and reuse its dedicated project App environment for the same owner.

For an existing installation without a providers file, keep `BRAIN_PROJECT_OWNER`, `BRAIN_PROJECT_GITHUB_APP_ID`, `BRAIN_PROJECT_GITHUB_INSTALLATION_ID` and `BRAIN_PROJECT_GITHUB_PRIVATE_KEY_FILE`. Keep `BRAIN_STORE_IDS` and `BRAIN_PROJECT_EXCLUDE_REPOS` as comma-separated additional exclusions.

## Boundaries and rollback

Only allow projects whose excerpts may reach the selected model and whose summaries and citations may be visible to all Wiki readers. Remote reads send repository identities, revisions and paths to the configured service. The worker never gives the model the settings file or an open shell. The catalog can expose authorized names. Exclusions match repository names across owners. For remote repositories add the numeric IDs of every memory store to protect against renames.

`project_list`, `project_tree` and `project_history` are discovery operations. Only `project_fetch` yields citable lines. The worker filters sensitive names, known secret markers, binary data, symlinks, submodules and withdrawal targets. These filters cannot identify every secret. A single window covers up to 80 lines and 8 KiB from a blob of at most 128 KiB. History checks up to five revisions of an exact path. Remote snapshots follow the default branch.

Project requests share the Dreamer limit of six lookups in three rounds with document and Wiki checks. A lookup can make several calls. Configured routes share a per-pass limit of 96 Git commands, CLI requests, App requests or MCP tool calls, plus connector initialization and discovery. Retries repeat reads. Remote quotas and model token usage may increase. No new index or stored clone is created.

For rollback, restore the previous private settings and worker build. Remove `projects.json` or unset `BRAIN_PROJECTS_FILE` and remove any legacy project App credentials to disable all reading. Keep a separate private copy of project settings. Standalone backups do not transfer these grants. Existing citations remain subject to normal withdrawal rules.

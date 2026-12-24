# Projects

These connectors import issue cards. To verify source files and commit history from Dreamer, configure [project references](../../../docs/project-sources.md).

| Profile | What you supply | How it works |
| --- | --- | --- |
| `github-gh` | Existing authorized GitHub CLI login | Built-in reader for issue cards on organization boards. |
| `github-projects` | Installation implements a scoped MCP reader | Shared page and revision checks. |
| `linear-issues` | Installation implements a scoped MCP reader | Shared page and revision checks. |

For `github-gh`, set the binding to the exact GitHub login. Supply board IDs as
`organization/number` and use the exact field names. The whole board must be
authorized, including issues from other repositories. A query only narrows the
results. A missing issue never implies closure. Drafts and pull requests are skipped.

See [GitHub setup and explicit preview](../../../docs/sources.md#use-github-projects-directly).
Policies for transferred issues and initiative tracking belong to your installation.

## Try it offline

From the repository root, validate the [disabled examples](examples.yaml) and
simulate one plan with fictional records. This uses no account or model.

```sh
memini sources validate --config integrations/connectors/projects/examples.yaml
memini sources simulate --config integrations/connectors/projects/examples.yaml sample-github-gh
```

[All connectors](../) · [Configuration and permissions](../../../docs/sources.md)

## Implementation

[GitHub CLI reader](../../../src/secondbrain/connectors/projects/github_gh.py) · [MCP page contract](../../../src/secondbrain/connectors/core/contracts.py)

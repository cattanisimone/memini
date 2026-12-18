# Connect Memini to Auth0 with GitHub sign-in

Use this guide for the Supabase gateway after [preparing PostgreSQL](supabase.md#1-prepare-postgresql) and the [private stores](setup.md#2-create-the-private-stores). The first test is a private Wiki read from ChatGPT or Claude. The [local Mac setup](../deploy/local/README.md) already uses Keycloak.

Use a dedicated Auth0 tenant for this walkthrough. **Dynamic Client Registration (DCR)** lets anyone register an OAuth client in that tenant. The default grant below applies to all third-party apps. Only assign access to people you trust with the entire Wiki. If you need a fixed list of clients, use [manual registration](#manual-registration) instead.

## 1. Copy the gateway URL

In Supabase, take your project URL and append `/functions/v1/memini-mcp`. In Auth0, copy your tenant domain. Replace both example hosts below.

| Value | Where it goes |
| --- | --- |
| `https://project.example.invalid/functions/v1/memini-mcp` | Auth0 API **Identifier**, Edge settings `BRAIN_MCP_URL` and `BRAIN_OAUTH_AUDIENCE`, and the assistant’s MCP URL. No final slash |
| `https://login.example.invalid/` | Auth0 **issuer** and `BRAIN_OAUTH_ISSUER`. Keep the issuer’s final slash |
| `https://login.example.invalid/login/callback` | GitHub OAuth App **Authorization callback URL** |

## 2. Create the API and allow one read permission

1. In Auth0, open **Applications → APIs → Create API**. Name it **Memini MCP**, paste the gateway URL as **Identifier** and choose **RS256**.
2. Under **Permissions**, add `brain:read` with the description “Read the Memini Wiki”. Under **Settings**, enable [RBAC](https://auth0.com/docs/get-started/apis/enable-role-based-access-control-for-apis) and save.
3. Under **Settings → Application Access Policy**, choose **Per-app authorization** for user-delegated access. Leave machine-to-machine **Client Access** ungranted.
4. Under **Default Permissions for Third Party Apps**, set **User-Delegated Access** to **Authorized**, select only `brain:read` and save.

## 3. Sign in once and authorize your account

1. In GitHub, open **Settings → Developer settings → OAuth Apps → New OAuth App**. Enter a recognizable name and your homepage. Use the Auth0 callback from step 1. Register the app and generate a client secret.
2. In Auth0, open **Authentication → Social → Create Connection → GitHub**. Choose login, enter the GitHub OAuth App’s client ID and secret, and save. Request only the profile information you need. The separate [GitHub App](setup.md#3-limit-access-to-this-installation) handles repository access. Keep the login secret out of Edge settings and assistants.
3. Open the GitHub connection. Enable **Promote Connection to Domain Level** so DCR clients can use it. Select **Try Connection** and sign in with the intended GitHub account. Check the returned profile.
4. Open **User Management → Users**. Select that GitHub identity, then **Permissions → Assign Permissions → Memini MCP**. Add `brain:read`. Leave other accounts unassigned.

[GitHub sign-in](https://auth0.com/docs/authenticate/identity-providers/social-identity-providers/github) · [Third-party grants and connections](https://auth0.com/docs/get-started/applications/third-party-applications/configure-third-party-applications) · [User permissions](https://auth0.com/docs/manage-users/access-control/configure-core-rbac/rbac-users/assign-permissions-to-users)

## 4. Enable registration and deploy

In the tenant’s **Settings → Advanced**, enable **Resource Parameter Compatibility Profile** and [Dynamic Client Registration](https://auth0.com/docs/get-started/applications/dynamic-client-registration). Save. The compatibility setting lets Auth0 use the MCP client’s `resource` as the API audience.

Open `https://login.example.invalid/.well-known/openid-configuration` on your Auth0 domain. Copy `issuer` and `jwks_uri` exactly into `BRAIN_OAUTH_ISSUER` and `BRAIN_OAUTH_JWKS_URL`. Check for a `registration_endpoint` here or in `/.well-known/oauth-authorization-server` on the same domain.

Continue with [Supabase steps 2–4](supabase.md#gateway-credentials) using those values and the gateway URL from step 1. The PostgREST reader token stays on the server. Return here after deploying.

## 5. Verify the gateway

From the checkout root, replace the example URL and run these public checks. No token is needed.

```sh
BRAIN_MCP_URL=https://project.example.invalid/functions/v1/memini-mcp
curl -fsS "$BRAIN_MCP_URL/.well-known/oauth-protected-resource" | python3 -m json.tool
env -u BRAIN_SMOKE_TOKEN python3 scripts/check_mcp.py "$BRAIN_MCP_URL"
```

Check that `resource` matches the entire URL and `authorization_servers` names your issuer. Expect `Verified public MCP tool scopes`. The gateway advertises enabled tools, including `brain:capture`, even when your account can only read. The check expects a 401 challenge on an unauthenticated tool call.

## 6. Connect one assistant

| Client | Where to start |
| --- | --- |
| [ChatGPT](https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt) | **Plugins → + → Add custom MCP server** |
| [Claude web or Desktop](https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp) | **Customize → Connectors → Add custom connector** |

1. Name the connection Memini. Paste the **gateway URL**, choose **OAuth** and select **Automatic registration (DCR)** if offered. Leave manual credentials blank.
2. Save the connector. In ChatGPT, choose **Create as a plugin** and install it. The [skills ZIP](../integrations/chatgpt-plugin/README.md) is optional.
3. Connect, choose **Continue with GitHub** and review the requested access. In a new chat, select this connection and try the prompt below.

> Use Memini’s fetch tool with the path wiki/index.md. Return the page title and its GitHub link pinned to a commit.

A private page and a revision-specific link confirm read access. This works before indexing. Finish the [remaining boundary checks](supabase.md#access-checks). You can stop here for a read-only installation.

## Add a permission later

| Permission | What it allows | How to test |
| --- | --- | --- |
| `brain:capture` | Write to Raw | In a disposable instance, [save the sample note twice](deployment.md#first-end-to-end-check) and verify one record. |
| `brain:ideas` | Read **and decide on** proposals | [Enable Ideas](ideas.md#optional-deployment) first. Run `ideas_list` with `{}`. An empty list is valid. |

1. Add the permission to **Memini MCP → Permissions** and assign it to the intended GitHub user as in step 3.
2. Under **Memini MCP → Application Access**, edit **User-Delegated Access** for the active client ID. Keep all required scopes, including `brain:read`. [Per-app grants](https://auth0.com/docs/get-started/applications/application-access-to-apis-client-grants) override defaults. A new Claude DCR connection can get a different ID. Only expand the third-party default if every third-party client should be able to request that permission.
3. Request the action and approve the additional scope, or reauthorize the connection if the client cannot request it incrementally. Refresh the tools and test in a new chat. A tool refresh alone cannot change a token.

## Troubleshooting

| Symptom | First check |
| --- | --- |
| Registration returns 404 or `requested path is invalid` | Check the issuer and its `registration_endpoint` in step 4. If the client tries to register at the Supabase host, check the metadata and issuer in step 5. See [Claude Code](#claude-code) for a discovery override. |
| ChatGPT can list tools but cannot connect | Run step 5. An empty POST must return 401 with a Bearer challenge and a reachable `resource_metadata` URL. Check proxy forwarding and the packaged function’s [JWT settings](supabase.md#3-stage-the-gateway). |
| GitHub is missing at login | Check domain-level promotion on the GitHub connection in this tenant. |
| Callback mismatch or token exchange failure | Check which service rejected the redirect. GitHub returns to Auth0. Auth0 returns to the assistant. Reconnecting an old manual client can reuse its settings. To switch to DCR, create a separate connection and verify it before retiring the old one. |
| Auth0 reports a `userinfo` audience or the gateway returns 401 **with** a token | Check the resource compatibility setting, API identifier and URL path. Verify the access token’s `iss`, `aud`, `exp`, `sub` and signing key locally. Keep tokens out of chats and online decoders. |
| 403 `insufficient_scope` or read works but capture is missing | Compare the requested scope, active client grant, signed-in user’s RBAC permissions and consent. The gateway checks `scope` or `scp`. A `permissions` array or `offline_access` alone grants no tool access. Check workspace write policies too. |
| Ideas are missing or visible but denied | [Check discovery with `BRAIN_EXPECT_IDEAS=1`](../mcp/README.md#check-discovery). If it fails, check `BRAIN_IDEAS_REPO` and the deployment. If it passes, verify the selected connection and `brain:ideas` consent. All seven descriptors can appear before consent. |
| Reconnecting still gives the old permissions | Compare the client ID in Auth0’s login logs with the app you edited. If the client never requests the scope, update its configuration. Check that the selected plugin points to the new connection before retrying. |
| Fetch works but search fails | Check the index generation and PostgREST reader credentials in [Supabase](supabase.md#5-test-the-boundaries). |

## Manual registration

If open registration is unsuitable, leave DCR off. Skip the third-party defaults and domain promotion. Register the assistant’s own application in Auth0, enable GitHub for it, and grant only the needed user-delegated scopes under **Application Access**. Keep RBAC and the user assignment. Use authorization code with PKCE S256 and the exact callback shown by the client. Enter that application’s credentials only in the assistant’s OAuth settings.

## Claude Code

Try the existing Claude account connector in `/mcp` first. A local entry at the same URL can take precedence. For a separate public native client, set `--callback-port 8765` if that port is free. Register the exact callback emitted by the CLI in **Allowed Callback URLs**, for example `http://localhost:8765/callback`. Use no client secret.

If [Claude Code](https://code.claude.com/docs/en/mcp) discovers the wrong host, set `oauth.authServerMetadataUrl` in its MCP entry to the issuer metadata URL from step 4. Set `oauth.scopes` to the string `brain:read` for the first test. The issuer’s standard scope list can omit custom API permissions.

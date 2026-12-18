# Sign in to Memini with GitHub

Connect ChatGPT or Claude to your Supabase gateway and read a private Wiki page. Start with the [private stores](setup.md#2-create-the-private-stores), [PostgreSQL](supabase.md#1-prepare-postgresql) and a dedicated Auth0 tenant. The [local Mac setup](../deploy/local/README.md) already includes Keycloak.

## 1. Create the Memini API

Append `/functions/v1/memini-mcp` to your Supabase project URL. Save this **gateway URL** without a trailing slash. You’ll use it in Auth0, Supabase and your assistant.

1. In Auth0, open **Applications → APIs → Create API**. Enter **Memini MCP**, use the gateway URL as **Identifier** and select **RS256**.
2. In **Permissions**, add `brain:read` with the description “Read the Memini Wiki”.
3. In **Settings**, enable [RBAC](https://auth0.com/docs/get-started/apis/enable-role-based-access-control-for-apis). Under **Application Access Policy**, set **User-Delegated Access** to **Per-app authorization**.
4. Under **Default Permissions for Third Party Apps**, set **User-Delegated Access** to **Authorized**. Select only `brain:read` and save. Leave **Client Access** ungranted.

## 2. Connect GitHub to Auth0

1. In GitHub, go to **Settings → Developer settings → OAuth Apps → New OAuth App**. Enter a name and homepage. Set **Authorization callback URL** to `https://YOUR_AUTH0_DOMAIN/login/callback` using your Auth0 tenant domain.
2. Register the app and generate a client secret. In Auth0, open **Authentication → Social → Create Connection → GitHub**. Choose login, enter the OAuth App’s client ID and secret, and save. Only Auth0 needs these credentials. The [repository GitHub App](setup.md#3-limit-access-to-this-installation) handles file access separately.
3. Enable **Promote Connection to Domain Level**. Select **Try Connection** and sign in with GitHub.

## 3. Give your account read access

In Auth0, open **User Management → Users** and select the GitHub identity you just used. Under **Permissions → Assign Permissions**, choose **Memini MCP** and add `brain:read`. This grants access to the entire Wiki.

## 4. Deploy the gateway

In the tenant’s **Settings → Advanced**, enable **Resource Parameter Compatibility Profile** and [Dynamic Client Registration (DCR)](https://auth0.com/docs/get-started/applications/dynamic-client-registration). Save. DCR lets anyone register a client in this tenant. Reading the Wiki still requires an authorized user’s consent.

Open `https://YOUR_AUTH0_DOMAIN/.well-known/openid-configuration`. Use these values when you [configure and deploy the Supabase function](supabase.md#gateway-credentials).

| Edge setting | Value to copy |
| --- | --- |
| `BRAIN_MCP_URL` and `BRAIN_OAUTH_AUDIENCE` | Gateway URL from step 1 |
| `BRAIN_OAUTH_ISSUER` | `issuer`, including the final slash |
| `BRAIN_OAUTH_JWKS_URL` | `jwks_uri` |

## 5. Connect your assistant

- **[ChatGPT](https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt)** — Plugins → + → Add custom MCP server.
- **[Claude](https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp)** — Customize → Connectors → Add custom connector.

Name it **Memini**, paste the gateway URL and choose **OAuth**. Select **Automatic registration (DCR)** if prompted. Leave the client ID and secret blank. Save the connector or, in ChatGPT, choose **Create as a plugin** and install it.

Choose **Connect → Continue with GitHub** and review the permissions. If GitHub is missing, check **Promote Connection to Domain Level** in step 2.

In a new chat, select Memini and try this prompt.

> Use Memini to fetch `wiki/index.md`. Show the page title and a GitHub link pinned to its commit.

A title and a commit link confirm read access, even before indexing. Finish the [Supabase access checks](supabase.md#access-checks).

## Add a permission later

For writing notes, add `brain:capture`. For [Ideas](ideas.md#optional-deployment), `brain:ideas` allows both reading and decisions.

1. Add the permission to **Memini MCP → Permissions** and assign it to your user as in step 3.
2. Under **Memini MCP → Application Access**, edit **User-Delegated Access** for the active client. Keep `brain:read` and add the new permission.
3. Approve the new permission in your assistant. If it still has read-only access, reconnect to renew consent. Refreshing the tool list alone won’t change permissions.

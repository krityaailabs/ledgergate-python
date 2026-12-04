# client-site

The website of Budget Helper, a made-up MCP client the bank has never met (Section 5). The `client-site`
service in `compose.yaml` serves this folder, so Keycloak can fetch the client's metadata document.

| File | What it is |
|---|---|
| `budget-helper.json` | Budget Helper's Client ID Metadata Document. Its URL, `http://client-site/budget-helper.json`, is the client ID. |
| `copied-budget-helper.json` | The same document copied to another address. Its `client_id` names the original URL, so Keycloak refuses it (a test of the exact-match rule). |

A real client serves its document over https on its own domain. The lab uses http, which the realm allows for
`client-site` only (`cimd-allow-http-scheme`, development only).

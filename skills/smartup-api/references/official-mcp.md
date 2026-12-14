# Official SmartUp MCP Connector Investigation

Checked: `2026-12-14` | Source: [mcp.greenwhite.uz](https://mcp.greenwhite.uz/?lang=en)

## Verified technical profile
- **Endpoint patterns:** Generic `https://mcp.greenwhite.uz/mcp` and company-specific `https://mcp.greenwhite.uz/mcp/c/<company_code>` (copied from the SmartUp MCP Connection window).
- **Transport:** Streamable HTTP (`GET /mcp` returns `405 Method Not Allowed` with `Allow: POST, DELETE`; client guides use `--transport http` / `"type": "http"`).
- **Authentication:** OAuth 2.0 Authorization Code flow with PKCE (`S256`) and RFC 7591 Dynamic Client Registration (`/authorize`, `/token`, `/register`, discovered via `/.well-known/oauth-authorization-server` and `/.well-known/oauth-protected-resource`). Sign-in uses SmartUp credentials (`username@company_code` + password).
- **Session & access checks:** 30-day session lifetime; server re-checks access to the MCP connection form every few minutes and revokes access automatically if removed.
- **Permissions & isolation:** Requires company-level MCP activation plus the MCP connection form on the user's role in the main branch. Exposes branches the user can open in SmartUp; reports amounts per currency and branch separately.
- **Supported AI platforms:** Claude (`claude.ai`, Claude Desktop), ChatGPT (Apps & Connectors, Developer mode), Claude Code, Cursor, VS Code.
- **Rate limit:** Monthly limit enforced per company (exact quota not publicly disclosed).

## Documented capabilities vs. blockers
- **Publicly documented scope:** Natural-language sales and analytical queries (sales totals, order counts, top products, top customers by profit, monthly breakdowns, branch comparisons).
- **Blocked without authorized login:** Exact `tools/list` inventory, tool input/output JSON schemas, and whether any write tools exist.

## Reproducible inspection procedure (requires authorized user)
1. Enable MCP for a test company and assign the MCP connection form to a test role.
2. Connect an MCP inspector or client to `https://mcp.greenwhite.uz/mcp/c/<company_code>` and complete OAuth PKCE sign-in.
3. Call `tools/list` and record tool names, descriptions, read-only annotations, and JSON schemas without executing mutations.
4. Reconcile findings into `catalog/mcp_official.json`.

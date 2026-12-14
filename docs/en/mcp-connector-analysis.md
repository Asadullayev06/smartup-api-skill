# Official SmartUp MCP Connector Analysis

Inspected `2026-12-14` via [mcp.greenwhite.uz](https://mcp.greenwhite.uz/?lang=en) and OAuth discovery endpoints.

## Technical Findings
- **Endpoints:** Generic `https://mcp.greenwhite.uz/mcp` and company-scoped `https://mcp.greenwhite.uz/mcp/c/<company_code>`.
- **Transport:** Streamable HTTP (`GET /mcp` responds `405 Method Not Allowed` with `Allow: POST, DELETE`; setup guides specify `--transport http` / `"type": "http"`).
- **OAuth 2.0 Discovery:**
  - `/.well-known/oauth-authorization-server`: Authorization Code + Refresh Token, PKCE (`S256`), Dynamic Client Registration (`/register`), `/authorize`, `/token`.
  - `/.well-known/oauth-protected-resource`: Resource `https://mcp.greenwhite.uz/mcp`, Bearer header auth.
- **Permissions & Tenant Isolation:** Requires company-level MCP activation plus the "MCP connection form" on the user's main-branch role. Covers branches openable by that user; re-checks form access every few minutes; 30-day session expiry.
- **Supported Clients:** Claude (`claude.ai`, Claude Desktop), ChatGPT, Claude Code, Cursor, VS Code.
- **Quotas:** Subject to a company monthly limit.

## Comparison with REST API & Project Positioning
- **Official MCP strengths:** Turnkey OAuth setup for end users asking natural-language sales/profit/branch analytics questions.
- **Official MCP blockers:** Tool names, JSON schemas, and write support (if any) cannot be inspected without an authenticated company login.
- **Complementary role of this project:** We do not duplicate the official MCP's interactive analytics connector. Instead, this project provides a complete `97`-endpoint REST knowledge base, strict Python SDK/validator, approval-gated write engine, and offline testing toolkit.

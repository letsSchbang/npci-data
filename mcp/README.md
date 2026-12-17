# UPI data connector (MCP server)

A remote MCP server that lets Claude query this repo's NPCI UPI data. It runs on
Cloudflare Workers and keeps a copy of the 17 tables in a D1 (SQLite) database.

Address: `https://npci-upi-mcp.npci-upi.workers.dev/mcp` (Streamable HTTP)

## Tools

| Tool | What it does |
|---|---|
| `list_datasets` | Tables, columns, row counts and months covered |
| `query_sql` | One read-only SELECT on any table, up to 500 rows |
| `upi_totals` | National volume, value, average payment, growth, P2M share, by month or year |
| `top_entities` | Top apps, banks, PSPs, states, districts or shop categories for a month, with share and growth |
| `trend` | Monthly series for one app, bank, state or category |
| `insight_festive_lift` | October (Diwali month) against July to September, all shops and each category |
| `insight_habits` | Categories that grow steadily over the last 12 months |
| `insight_app_share` | App shares now and a year ago, concentration, fastest growers |
| `insight_location_gap` | Share of volume NPCI files as Unclassified, by month |
| `insight_failures` | Approval, business-decline and technical-decline rates; worst large banks |
| `insight_ticket_size` | Average payment by year, P2P against P2M |
| `data_status` | When each table was loaded and its latest month; recent update job runs |
| `refresh_from_npci` | Starts the GitHub update job (needs `GITHUB_TOKEN` on the server) |

## Add it to Claude

1. Claude (web, desktop or mobile app): Settings > Connectors > Add custom connector.
2. Name: `UPI data`. URL: the address above.
3. Under authentication, pick **Request headers** (or API key) and add the header
   `Authorization` with the value `Bearer <key>`. The key is in `mcp/.connector-key`
   on the machine that set this up; it is not in git.
4. On Team or Enterprise plans an Owner adds the connector for the organization.

To open the server to everyone later, delete the `MCP_KEY` secret on the Worker
and add the connector with "No sign-in".

## How data stays fresh

The `Update NPCI data` GitHub job runs Monday and Thursday. Its last step runs
`mcp/build_sql.py` and posts each table to `/admin/load`, so the connector gets
the same data as the repo. That step needs the repo secret `MCP_KEY` (same key).
Each table is swapped in one D1 batch, so a failed load leaves the old table.

## Server secrets

| Name | Purpose |
|---|---|
| `MCP_KEY` | Key clients send as `Authorization: Bearer <key>`. Remove it to open the server. |
| `GITHUB_TOKEN` | Optional. Fine-grained token for this repo with Actions: read and write. Lets `refresh_from_npci` and `data_status` reach GitHub. |

## Develop and deploy

```bash
cd mcp && npm install
python build_sql.py                       # writes mcp/sql/*.sql
echo "MCP_KEY=localtest" > .dev.vars
npx wrangler dev --local                  # then POST each sql file to /admin/load
npx wrangler deploy                       # needs `npx wrangler login` once
```

The Worker uses the official MCP TypeScript SDK in stateless mode with JSON
responses, so it needs no Durable Objects.

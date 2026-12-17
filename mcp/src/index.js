// NPCI UPI data: remote MCP server on Cloudflare Workers + D1.
// POST /mcp            MCP over Streamable HTTP (stateless, JSON responses)
// POST /admin/load     run one SQL batch from build_sql.py (loads one table)
// Both need "Authorization: Bearer <MCP_KEY>" while MCP_KEY is set.
// Remove the MCP_KEY secret to make the connector open (no sign-in).
import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { WebStandardStreamableHTTPServerTransport } from "@modelcontextprotocol/sdk/server/webStandardStreamableHttp.js";
import { z } from "zod";

const VERSION = "1.0.0";
const MAX_ROWS = 500;
const SEP = "\n--;;\n";

// ---------- helpers ----------
const r2 = (x, d = 1) => (x == null || !isFinite(x) ? null : Math.round(x * 10 ** d) / 10 ** d);
const pct = (a, b) => (a == null || !b ? null : r2((a / b - 1) * 100));
const avgRs = (cr, mn) => (mn ? r2((cr * 1e7) / (mn * 1e6), 0) : null);
function shift(p, months) {
  let [y, m] = p.split("-").map(Number);
  m += months;
  while (m <= 0) { m += 12; y--; }
  while (m > 12) { m -= 12; y++; }
  return `${y}-${String(m).padStart(2, "0")}`;
}
const median = (a) => {
  const s = [...a].sort((x, y) => x - y), n = s.length;
  return n ? (n % 2 ? s[(n - 1) / 2] : (s[n / 2 - 1] + s[n / 2]) / 2) : null;
};
const ok = (data, note) => ({
  content: [{ type: "text", text: JSON.stringify(note ? { note, ...data } : data) }],
});
const fail = (msg) => ({ content: [{ type: "text", text: msg }], isError: true });

async function all(env, sql, ...binds) {
  const r = await env.DB.prepare(sql).bind(...binds).all();
  return r.results;
}
async function latest(env, table, where = "") {
  const r = await all(env, `SELECT MAX(period) p FROM ${table} ${where ? "WHERE " + where : ""}`);
  return r[0]?.p;
}

// What each "kind" of entity means in SQL.
const KINDS = {
  apps: { table: "upi_apps", name: "app", vol: "total_volume_mn", val: "total_value_cr", note: "UPI apps (TPAPs). Volume in million payments, value in Rs crore." },
  banks: { table: "upi_banks_volume_value", name: "bank_name", vol: "volume_mn", val: "value_cr", where: "is_total <> 'True'", note: "Banks by UPI volume and value." },
  remitter_banks: { table: "upi_banks_remitter", name: "upi_remitter_banks", vol: "total_volume_in_mn", extra: ["approved_percent", "bd_percent", "td_percent"], note: "Banks whose customers send money. bd = business decline (customer side), td = technical decline." },
  beneficiary_banks: { table: "upi_banks_beneficiary", name: "upi_beneficiary_banks", vol: "total_volume_in_mn", extra: ["approved_percent", "bd_percent", "td_percent"], note: "Banks that receive money." },
  payer_psp: { table: "upi_psp_payer", name: "payer_psp", vol: "total_volume_in_mn", extra: ["approved_percent", "td_percent"], note: "Payer PSP banks (the bank behind the sending app)." },
  payee_psp: { table: "upi_psp_payee", name: "payee_psp", vol: "total_volume_in_mn", extra: ["approved_percent", "td_percent"], note: "Payee PSP banks." },
  states: { table: "upi_statewise", name: "state", vol: "volume_in_mn", val: "value_in_cr", where: "level = 'state' AND state <> 'UNCLASSIFIED'", note: "States by where the payment happened. NPCI cannot place over 40% of volume (UNCLASSIFIED), left out here; use insight_location_gap for it." },
  districts: { table: "upi_statewise", name: "district || ', ' || state", vol: "volume_in_mn", val: "value_in_cr", where: "level = 'district' AND state <> 'UNCLASSIFIED'", note: "Districts." },
  categories: { table: "upi_mcc", name: "description", vol: "volume_in_mn", val: "value_in_cr", where: "description NOT IN ('Total', 'Others')", note: "Shop (merchant) categories by MCC code. NPCI files a large share under Others, left out here." },
};

// ---------- the MCP server ----------
function buildServer(env) {
  const s = new McpServer(
    { name: "npci-upi-data", version: VERSION },
    {
      instructions:
        "Monthly UPI statistics published by NPCI (npci.org.in), cleaned into 17 tables: national totals since 2016, " +
        "P2P/P2M split, apps, banks, PSPs, states and districts, merchant categories, chargebacks and new products " +
        "(UPI Lite, credit line, Circle, biometric). Periods are 'YYYY-MM'. Volume is in million payments, value in Rs crore " +
        "(1 crore = 10 million). Start with list_datasets or data_status; use the ready tools first and query_sql for anything else. " +
        "Always name NPCI as the source and the month of the data.",
    }
  );
  const RO = { readOnlyHint: true, openWorldHint: false };

  s.registerTool("list_datasets", {
    title: "List datasets",
    description: "List every table with its columns, row count and the months it covers. Call this before writing SQL.",
    inputSchema: {},
    annotations: RO,
  }, async () => ok({ datasets: await all(env, "SELECT name, title, description, rows, min_period, max_period, columns, loaded_at FROM _meta ORDER BY name") }));

  s.registerTool("query_sql", {
    title: "Run a SQL query",
    description:
      "Run one read-only SQLite query (SELECT or WITH) on the tables from list_datasets. Returns up to 500 rows. " +
      "Tips: upi_apps.app and upi_statewise.state are cleaned names; upi_statewise.level is 'state' or 'district'; " +
      "upi_mcc.description 'Total' rows hold category totals per tier.",
    inputSchema: { sql: z.string().describe("A single SELECT or WITH statement") },
    annotations: RO,
  }, async ({ sql }) => {
    const q = sql.trim().replace(/;\s*$/, "");
    if (!/^(select|with)\b/i.test(q) || q.includes(";") ||
        /\b(insert|update|delete|drop|alter|create|replace|attach|detach|pragma|vacuum|reindex)\b/i.test(q))
      return fail("Only a single read-only SELECT or WITH query is allowed.");
    try {
      const r = await env.DB.prepare(q).raw({ columnNames: true });
      const [cols, ...rows] = r;
      return ok({ columns: cols, rows: rows.slice(0, MAX_ROWS), total_rows: rows.length, truncated: rows.length > MAX_ROWS });
    } catch (e) {
      return fail("SQL error: " + e.message);
    }
  });

  s.registerTool("upi_totals", {
    title: "UPI totals over time",
    description: "National UPI volume, value, average payment size and year-on-year growth, by month or by calendar year. Adds the P2M (shop payment) share where NPCI publishes it (2022 on).",
    inputSchema: {
      from: z.string().optional().describe("First month, YYYY-MM"),
      to: z.string().optional().describe("Last month, YYYY-MM"),
      by: z.enum(["month", "year"]).optional().describe("Default month"),
    },
    annotations: RO,
  }, async ({ from = "2016-01", to = "9999-12", by = "month" }) => {
    const m = await all(env, `SELECT m.period, m.no_of_banks_live_on_upi banks, m.volume_in_mn vol, m.value_in_cr val,
        p.p_2_m_volume_mn p2m_vol, p.total_volume_mn pt_vol, p.p_2_m_value_cr p2m_val, p.total_value_cr pt_val
      FROM upi_monthly m LEFT JOIN upi_p2p_p2m p ON p.period = m.period ORDER BY m.period`);
    const idx = Object.fromEntries(m.map((x) => [x.period, x]));
    if (by === "year") {
      const ys = {};
      for (const x of m) {
        const y = x.period.slice(0, 4);
        (ys[y] ||= { year: y, months: 0, volume_mn: 0, value_cr: 0 });
        ys[y].months++; ys[y].volume_mn += x.vol; ys[y].value_cr += x.val;
      }
      const out = Object.values(ys).filter((y) => y.year >= from.slice(0, 4) && y.year <= to.slice(0, 4)).map((y) => ({
        ...y, volume_mn: r2(y.volume_mn, 0), value_cr: r2(y.value_cr, 0), avg_payment_rs: avgRs(y.value_cr, y.volume_mn),
        yoy_volume_pct: ys[+y.year - 1]?.months === 12 && y.months === 12 ? pct(y.volume_mn, ys[+y.year - 1].volume_mn) : null,
      }));
      return ok({ rows: out }, "Partial years have months < 12; their growth is left blank.");
    }
    const out = m.filter((x) => x.period >= from && x.period <= to).map((x) => {
      const ly = idx[shift(x.period, -12)];
      return {
        period: x.period, banks_live: x.banks, volume_mn: x.vol, value_cr: x.val, avg_payment_rs: avgRs(x.val, x.vol),
        yoy_volume_pct: ly ? pct(x.vol, ly.vol) : null, yoy_value_pct: ly ? pct(x.val, ly.val) : null,
        p2m_volume_share_pct: x.p2m_vol ? r2((x.p2m_vol / x.pt_vol) * 100) : null,
        p2m_value_share_pct: x.p2m_val ? r2((x.p2m_val / x.pt_val) * 100) : null,
      };
    });
    return ok({ rows: out });
  });

  s.registerTool("top_entities", {
    title: "Top apps, banks, states or categories",
    description: "Rank apps, banks, PSPs, states, districts or shop categories for one month, with share of the month's total and growth against the same month a year before.",
    inputSchema: {
      kind: z.enum(Object.keys(KINDS)),
      period: z.string().optional().describe("YYYY-MM; default the latest month in that table"),
      metric: z.enum(["volume", "value"]).optional().describe("Default volume"),
      limit: z.number().int().min(1).max(100).optional().describe("Default 15"),
    },
    annotations: RO,
  }, async ({ kind, period, metric = "volume", limit = 15 }) => {
    const k = KINDS[kind];
    if (metric === "value" && !k.val) return fail(`${kind} has no value column; use metric volume.`);
    const w = k.where ? `AND ${k.where}` : "";
    const p = period || (await latest(env, k.table, k.where));
    const py = shift(p, -12);
    const sel = `${k.name} AS name, SUM(${k.vol}) vol` + (k.val ? `, SUM(${k.val}) val` : "") +
      (k.extra || []).map((c) => `, MAX(${c}) ${c}`).join("");
    const cur = await all(env, `SELECT ${sel} FROM ${k.table} WHERE period = ? ${w} GROUP BY 1`, p);
    if (!cur.length) return fail(`No ${kind} rows for ${p}.`);
    const prev = Object.fromEntries((await all(env, `SELECT ${k.name} AS name, SUM(${k.vol}) vol${k.val ? `, SUM(${k.val}) val` : ""} FROM ${k.table} WHERE period = ? ${w} GROUP BY 1`, py)).map((x) => [x.name, x]));
    const key = metric === "value" ? "val" : "vol";
    const tot = cur.reduce((a, x) => a + (x[key] || 0), 0);
    const rows = cur.sort((a, b) => (b[key] || 0) - (a[key] || 0)).slice(0, limit).map((x, i) => {
      const o = { rank: i + 1, name: x.name, volume_mn: r2(x.vol, 2) };
      if (k.val) { o.value_cr = r2(x.val, 0); o.avg_payment_rs = avgRs(x.val, x.vol); }
      o[`share_of_${metric}_pct`] = r2(((x[key] || 0) / tot) * 100, 2);
      o[`yoy_${metric}_pct`] = prev[x.name] ? pct(x[key], prev[x.name][key]) : null;
      for (const c of k.extra || []) o[c] = x[c];
      return o;
    });
    return ok({ kind, period: p, compared_with: py, rows }, k.note);
  });

  s.registerTool("trend", {
    title: "Monthly trend for one app, bank, state or category",
    description: "Month-by-month series for every name that contains the search text (case-insensitive), e.g. kind=apps name=phonepe, kind=categories name=liquor.",
    inputSchema: {
      kind: z.enum(Object.keys(KINDS)),
      name: z.string().describe("Part of the name"),
      from: z.string().optional(), to: z.string().optional(),
    },
    annotations: RO,
  }, async ({ kind, name, from = "2016-01", to = "9999-12" }) => {
    const k = KINDS[kind];
    const w = k.where ? `AND ${k.where}` : "";
    const rows = await all(env, `SELECT period, ${k.name} AS name, SUM(${k.vol}) vol${k.val ? `, SUM(${k.val}) val` : ""}
      FROM ${k.table} WHERE ${k.name} LIKE ? AND period BETWEEN ? AND ? ${w} GROUP BY 1, 2 ORDER BY 2, 1`, `%${name}%`, from, to);
    if (!rows.length) return fail(`No ${kind} matched "${name}".`);
    const names = [...new Set(rows.map((x) => x.name))];
    if (names.length > 8) return ok({ matched_names: names.slice(0, 60) }, "Too many matches; repeat with a more exact name.");
    return ok({
      kind, series: names.map((n) => ({
        name: n,
        rows: rows.filter((x) => x.name === n).map((x) => ({ period: x.period, volume_mn: r2(x.vol, 2), ...(k.val ? { value_cr: r2(x.val, 0), avg_payment_rs: avgRs(x.val, x.vol) } : {}) })),
      })),
    }, k.note);
  });

  // ---------- insights (same method as the published analysis) ----------
  async function mccFrames() {
    const rows = await all(env, "SELECT period, description d, SUM(volume_in_mn) vol, SUM(value_in_cr) val FROM upi_mcc GROUP BY 1, 2");
    const V = {}, N = {}, T = {};
    for (const x of rows) {
      if (x.d === "Total") { (T[x.period] ||= { vol: 0, val: 0 }); T[x.period].vol += x.vol; T[x.period].val += x.val; continue; }
      (V[x.d] ||= {})[x.period] = x.val; (N[x.d] ||= {})[x.period] = x.vol;
    }
    return { V, N, T, periods: Object.keys(T).sort() };
  }

  s.registerTool("insight_festive_lift", {
    title: "Diwali / festive lift by shop category",
    description: "Shop payments in October (the Diwali shopping month) against the average of July to September, each year, for all shops and for each category. Median across years; vs_all_shops shows how much a category beats the overall lift.",
    inputSchema: { min_base_cr: z.number().optional().describe("Skip categories with a Jul-Sep average below this many crore (default 100)") },
    annotations: RO,
  }, async ({ min_base_cr = 100 }) => {
    const { V, T } = await mccFrames();
    const years = [...new Set(Object.keys(T).map((p) => p.slice(0, 4)))].filter((y) => [`${y}-07`, `${y}-08`, `${y}-09`, `${y}-10`].every((p) => T[p]));
    const base = (o, y, f) => ([7, 8, 9].reduce((a, m) => a + f(o[`${y}-0${m}`]), 0) / 3);
    const overall = years.map((y) => ({
      year: y,
      value_lift_pct: pct(T[`${y}-10`].val, base(T, y, (t) => t.val)),
      volume_lift_pct: pct(T[`${y}-10`].vol, base(T, y, (t) => t.vol)),
    }));
    const cats = [];
    for (const [d, s] of Object.entries(V)) {
      if (d === "Others") continue;
      const lift = [], rel = [], ys = [];
      for (const y of years) {
        const b = [7, 8, 9].map((m) => s[`${y}-0${m}`]); const a = s[`${y}-10`];
        if (b.some((v) => v == null) || a == null) continue;
        const bm = (b[0] + b[1] + b[2]) / 3; if (bm < min_base_cr) continue;
        const tb = base(T, y, (t) => t.val), ta = T[`${y}-10`].val;
        lift.push(a / bm - 1); rel.push(a / ta / (bm / tb) - 1); ys.push(y);
      }
      if (lift.length >= 3) cats.push({ category: d, years: ys.join(","), median_value_lift_pct: r2(median(lift) * 100), median_vs_all_shops_pct: r2(median(rel) * 100), each_year_pct: lift.map((x) => r2(x * 100, 0)) });
    }
    cats.sort((a, b) => b.median_value_lift_pct - a.median_value_lift_pct);
    return ok({ all_shops: overall, categories: cats }, "Diwali falls in late October or early November; October holds most of the pre-Diwali shopping days in these years. Values are rupee value of shop (P2M) payments.");
  });

  s.registerTool("insight_habits", {
    title: "Habit categories",
    description: "Shop categories that grow steadily month after month over the last 12 months: months up out of 12, year-on-year volume growth, average payment and volatility.",
    inputSchema: { min_volume_mn: z.number().optional().describe("Minimum latest-month volume in million (default 80)") },
    annotations: RO,
  }, async ({ min_volume_mn = 80 }) => {
    const { V, N, periods } = await mccFrames();
    const last = periods.slice(-13), p = last[12];
    const out = [];
    for (const [d, s] of Object.entries(N)) {
      if (d === "Others") continue;
      const v = last.map((q) => s[q]);
      if (v.some((x) => x == null) || v[12] < min_volume_mn) continue;
      const mom = v.slice(1).map((x, i) => x / v[i] - 1);
      const mean = mom.reduce((a, b) => a + b, 0) / mom.length;
      const sd = Math.sqrt(mom.reduce((a, b) => a + (b - mean) ** 2, 0) / (mom.length - 1));
      out.push({ category: d, volume_mn: r2(v[12], 0), avg_payment_rs: avgRs(V[d][p], v[12]), yoy_volume_pct: pct(v[12], v[0]), up_months_of_12: mom.filter((x) => x > 0).length, mom_sd_pct: r2(sd * 100) });
    }
    out.sort((a, b) => b.up_months_of_12 - a.up_months_of_12 || b.yoy_volume_pct - a.yoy_volume_pct);
    return ok({ window: `${last[0]} to ${p}`, categories: out });
  });

  s.registerTool("insight_app_share", {
    title: "App market share shifts",
    description: "UPI app shares of volume this month vs the same month last year, top-2 combined share, a concentration index (HHI), and the fastest-growing apps above a size floor.",
    inputSchema: {
      period: z.string().optional(),
      min_volume_mn: z.number().optional().describe("Size floor for the fastest-growing list (default 100 million payments a month)"),
    },
    annotations: RO,
  }, async ({ period, min_volume_mn = 100 }) => {
    const p = period || (await latest(env, "upi_apps")), py = shift(p, -12);
    const get = async (q) => Object.fromEntries((await all(env, "SELECT app, SUM(total_volume_mn) v, SUM(total_value_cr) c FROM upi_apps WHERE period = ? GROUP BY 1", q)).map((x) => [x.app, x]));
    const a = await get(p), b = await get(py);
    const ta = Object.values(a).reduce((s, x) => s + x.v, 0), tb = Object.values(b).reduce((s, x) => s + x.v, 0);
    const rows = Object.values(a).sort((x, y) => y.v - x.v).map((x) => ({
      app: x.app, volume_mn: r2(x.v, 1), share_pct: r2((x.v / ta) * 100, 2),
      share_year_ago_pct: b[x.app] ? r2((b[x.app].v / tb) * 100, 2) : null,
      yoy_volume_pct: b[x.app] ? pct(x.v, b[x.app].v) : null, avg_payment_rs: avgRs(x.c, x.v),
    }));
    const hhi = (o, t) => r2(Object.values(o).reduce((s, x) => s + ((x.v / t) * 100) ** 2, 0), 0);
    return ok({
      period: p, compared_with: py, apps_reporting: rows.length,
      top2_share_pct: r2(rows.slice(0, 2).reduce((s, x) => s + x.share_pct, 0)),
      hhi: hhi(a, ta), hhi_year_ago: hhi(b, tb),
      top: rows.slice(0, 12),
      fastest_growing: rows.filter((x) => x.volume_mn >= min_volume_mn && x.yoy_volume_pct != null).sort((x, y) => y.yoy_volume_pct - x.yoy_volume_pct).slice(0, 8),
    }, "HHI above 2500 means a highly concentrated market. App names are cleaned (symbols removed, renamed apps merged).");
  });

  s.registerTool("insight_location_gap", {
    title: "Share of UPI that NPCI cannot place in a state",
    description: "Month by month, the share of UPI volume NPCI files as 'Unclassified' (no state), plus the states' combined total.",
    inputSchema: {},
    annotations: RO,
  }, async () => {
    const rows = await all(env, `SELECT period, SUM(CASE WHEN state = 'UNCLASSIFIED' THEN volume_in_mn END) u, SUM(volume_in_mn) t
      FROM upi_statewise WHERE level = 'state' GROUP BY 1 ORDER BY 1`);
    return ok({ rows: rows.map((x) => ({ period: x.period, unclassified_volume_mn: r2(x.u, 0), total_volume_mn: r2(x.t, 0), unclassified_share_pct: r2((x.u / x.t) * 100) })) },
      "NPCI does not explain the unclassified share. State rankings exclude it.");
  });

  s.registerTool("insight_failures", {
    title: "Failed payments",
    description: "Volume-weighted approval, business-decline (customer side: wrong PIN, low balance, limits) and technical-decline rates across remitter banks by month, plus the large banks with the most technical declines in the latest month.",
    inputSchema: { from: z.string().optional(), min_bank_volume_mn: z.number().optional().describe("Default 100") },
    annotations: RO,
  }, async ({ from = "2022-01", min_bank_volume_mn = 100 }) => {
    const t = await all(env, `SELECT period,
        SUM(approved_percent * total_volume_in_mn) / SUM(total_volume_in_mn) approved,
        SUM(bd_percent * total_volume_in_mn) / SUM(total_volume_in_mn) bd,
        SUM(td_percent * total_volume_in_mn) / SUM(total_volume_in_mn) td
      FROM upi_banks_remitter WHERE period >= ? AND total_volume_in_mn > 0 GROUP BY 1 ORDER BY 1`, from);
    const p = t.at(-1)?.period;
    const worst = await all(env, `SELECT upi_remitter_banks bank, total_volume_in_mn volume_mn, approved_percent, bd_percent, td_percent
      FROM upi_banks_remitter WHERE period = ? AND total_volume_in_mn >= ? ORDER BY td_percent DESC LIMIT 8`, p, min_bank_volume_mn);
    return ok({ monthly: t.map((x) => ({ period: x.period, approved_pct: r2(x.approved, 2), business_decline_pct: r2(x.bd, 2), technical_decline_pct: r2(x.td, 2) })), latest_period: p, most_technical_declines: worst });
  });

  s.registerTool("insight_ticket_size", {
    title: "Average payment size",
    description: "Average rupees per UPI payment by year, and for person-to-person (P2P) vs person-to-shop (P2M) payments.",
    inputSchema: {},
    annotations: RO,
  }, async () => {
    const y = await all(env, "SELECT substr(period,1,4) year, COUNT(*) months, SUM(volume_in_mn) v, SUM(value_in_cr) c FROM upi_monthly WHERE volume_in_mn > 0 GROUP BY 1 ORDER BY 1");
    const p = await all(env, "SELECT substr(period,1,4) year, SUM(p_2_p_volume_mn) pv, SUM(p_2_p_value_cr) pc, SUM(p_2_m_volume_mn) mv, SUM(p_2_m_value_cr) mc FROM upi_p2p_p2m GROUP BY 1 ORDER BY 1");
    return ok({
      by_year: y.map((x) => ({ year: x.year, months: x.months, avg_payment_rs: avgRs(x.c, x.v) })),
      p2p_vs_p2m: p.map((x) => ({ year: x.year, p2p_avg_rs: avgRs(x.pc, x.pv), p2m_avg_rs: avgRs(x.mc, x.mv), p2m_volume_share_pct: r2((x.mv / (x.mv + x.pv)) * 100) })),
    });
  });

  // ---------- data freshness and refresh ----------
  s.registerTool("data_status", {
    title: "Data status",
    description: "When each table was last loaded and its latest month, plus the latest runs of the GitHub job that pulls from NPCI (if a GitHub token is set).",
    inputSchema: {},
    annotations: RO,
  }, async () => {
    const tables = await all(env, "SELECT name, rows, min_period, max_period, loaded_at FROM _meta ORDER BY name");
    let runs = "GitHub token not set on the server, so job status is unavailable.";
    if (env.GITHUB_TOKEN) {
      try {
        const r = await gh(env, `/actions/workflows/${env.GITHUB_WORKFLOW}/runs?per_page=5`);
        runs = (await r.json()).workflow_runs?.map((x) => ({ started: x.created_at, status: x.status, conclusion: x.conclusion, event: x.event, url: x.html_url }));
      } catch (e) { runs = "GitHub error: " + e.message; }
    }
    return ok({ source: `https://github.com/${env.GITHUB_REPO}`, tables, update_job_runs: runs });
  });

  s.registerTool("refresh_from_npci", {
    title: "Refresh data from NPCI",
    description: "Start the GitHub job that downloads the latest files from npci.org.in, checks them, commits them and reloads this server's database. Takes about 10 to 30 minutes; check progress with data_status.",
    inputSchema: { full: z.boolean().optional().describe("Refetch every month, not just recent ones (slow). Default false") },
    annotations: { readOnlyHint: false, destructiveHint: false, idempotentHint: true, openWorldHint: true },
  }, async ({ full = false }) => {
    if (!env.GITHUB_TOKEN) return fail("This server has no GITHUB_TOKEN secret, so it cannot start the update job. The job still runs on its own every Monday and Thursday at 09:47 IST.");
    const r = await gh(env, `/actions/workflows/${env.GITHUB_WORKFLOW}/dispatches`, { method: "POST", body: JSON.stringify({ ref: "main", inputs: { full } }) });
    if (r.status !== 204) return fail(`GitHub refused (${r.status}): ${await r.text()}`);
    return ok({ started: true, full, runs: `https://github.com/${env.GITHUB_REPO}/actions/workflows/${env.GITHUB_WORKFLOW}` }, "Job started. Call data_status in a few minutes.");
  });

  return s;
}

function gh(env, path, init = {}) {
  return fetch(`https://api.github.com/repos/${env.GITHUB_REPO}${path}`, {
    ...init,
    headers: { Authorization: `Bearer ${env.GITHUB_TOKEN}`, Accept: "application/vnd.github+json", "User-Agent": "npci-upi-mcp", "X-GitHub-Api-Version": "2022-11-28" },
  });
}

// ---------- HTTP ----------
function authorized(req, env) {
  if (!env.MCP_KEY) return true;
  const h = req.headers.get("Authorization") || "";
  const got = h.startsWith("Bearer ") ? h.slice(7).trim() : (req.headers.get("x-api-key") || "").trim();
  const a = new TextEncoder().encode(got), b = new TextEncoder().encode(env.MCP_KEY);
  if (a.length !== b.length) return false;
  let d = 0;
  for (let i = 0; i < a.length; i++) d |= a[i] ^ b[i];
  return d === 0;
}
const json = (o, status = 200) => new Response(JSON.stringify(o), { status, headers: { "Content-Type": "application/json" } });

async function load(req, env) {
  const text = await req.text();
  const stmts = text.split(SEP).map((x) => x.trim()).filter(Boolean);
  if (!stmts.length) return json({ error: "empty" }, 400);
  await env.DB.batch(stmts.map((x) => env.DB.prepare(x)));
  return json({ ok: true, statements: stmts.length });
}

export default {
  async fetch(req, env) {
    const url = new URL(req.url);
    if (url.pathname === "/" && req.method === "GET")
      return new Response("NPCI UPI data MCP server. Connect Claude to /mcp.\n", { headers: { "Content-Type": "text/plain" } });
    if (url.pathname === "/mcp" || url.pathname === "/admin/load") {
      if (!authorized(req, env)) return json({ error: "unauthorized" }, 401);
      if (url.pathname === "/admin/load") return req.method === "POST" ? load(req, env) : json({ error: "POST only" }, 405);
      if (req.method !== "POST") return json({ jsonrpc: "2.0", error: { code: -32000, message: "Method not allowed" }, id: null }, 405);
      const server = buildServer(env);
      const transport = new WebStandardStreamableHTTPServerTransport({ sessionIdGenerator: undefined, enableJsonResponse: true });
      await server.connect(transport);
      return transport.handleRequest(req);
    }
    return json({ error: "not found" }, 404);
  },
};

import { McpServer } from "@modelcontextprotocol/server";
import { z } from "zod";
import { parseAccounts, resolveCustomerId } from "../config";
import type { Env } from "../env";
import { AppError, errorMessage } from "../errors";
import { compareSummaries, generateInsights } from "../google-ads/analytics";
import { GoogleAdsClient } from "../google-ads/client";
import type { DateRangeInput } from "../google-ads/date-range";
import { resolveDateRange } from "../google-ads/date-range";
import {
  accountQuery,
  assetQuery,
  adGroupQuery,
  adQuery,
  campaignQuery,
  conversionQuery,
  dimensionQuery,
  ensureReadOnlyGaql,
  keywordQuery,
  searchTermsQuery,
  type Dimension,
  type Granularity,
} from "../google-ads/queries";
import { runReport, summarizeRows } from "../google-ads/report";

const DATE_PRESETS = [
  "TODAY",
  "YESTERDAY",
  "LAST_7_DAYS",
  "LAST_14_DAYS",
  "LAST_30_DAYS",
  "THIS_MONTH",
  "LAST_MONTH",
  "THIS_WEEK_MON_TODAY",
  "LAST_WEEK_MON_SUN",
] as const;

const periodSchema = z.union([
  z.object({ preset: z.enum(DATE_PRESETS) }).strict(),
  z.object({ lastDays: z.int().min(1).max(365) }).strict(),
  z.object({ startDate: z.iso.date(), endDate: z.iso.date() }).strict(),
]).describe("Use preset, lastDays, ou startDate/endDate. lastDays 7, 14 e 30 usam DURING; outros valores usam BETWEEN.");

const customerSchema = z.string().min(1).describe("Nome configurado da conta ou customer ID de 10 dígitos.");
const granularitySchema = z.enum(["summary", "daily", "weekly", "monthly"]).default("summary");
const maxRowsSchema = z.int().min(1).max(5_000).default(500);
const campaignIdSchema = z.string().regex(/^\d+$/).optional();

export function createGoogleAdsMcpServer(env: Env): McpServer {
  const server = new McpServer({
    name: "Google Ads Analytics",
    title: "Google Ads",
    version: "1.0.0",
    description: "Relatórios e análises de desempenho do Google Ads.",
    icons: [
      {
        src: "https://pub-fa056e132d36483f957dc9040fc807dc.r2.dev/GoogleAdsLogoTransparent.png",
        mimeType: "image/png",
        sizes: ["400x400"],
      },
    ],
  });

  server.registerTool(
    "google_ads_list_accounts",
    {
      description: "Lista os aliases e customer IDs disponíveis. Use antes dos relatórios quando a conta não estiver explícita.",
      inputSchema: z.object({}),
    },
    tool(async () => ({ accounts: parseAccounts(env.ACCOUNTS_JSON) })),
  );

  server.registerTool(
    "google_ads_account_report",
    {
      description: "Relatório geral da conta com custo, impressões, cliques, conversões, CPA e ROAS; aceita visão consolidada, diária, semanal ou mensal.",
      inputSchema: z.object({ customerId: customerSchema, period: periodSchema, granularity: granularitySchema, maxRows: maxRowsSchema }),
    },
    tool(async ({ customerId, period, granularity, maxRows }) => runReport(
      env,
      { customerId, period: period as DateRangeInput, maxRows },
      (range) => accountQuery(range, granularity as Granularity),
    )),
  );

  server.registerTool(
    "google_ads_campaign_report",
    {
      description: "Desempenho por campanha, incluindo tipo de canal, estratégia de lance e métricas de eficiência.",
      inputSchema: z.object({ customerId: customerSchema, period: periodSchema, granularity: granularitySchema, includeRemoved: z.boolean().default(false), maxRows: maxRowsSchema }),
    },
    tool(async ({ customerId, period, granularity, includeRemoved, maxRows }) => runReport(
      env,
      { customerId, period: period as DateRangeInput, maxRows },
      (range) => campaignQuery(range, granularity as Granularity, includeRemoved),
    )),
  );

  server.registerTool(
    "google_ads_ad_group_report",
    {
      description: "Relatório granular por grupo de anúncios, opcionalmente filtrado por campanha.",
      inputSchema: z.object({ customerId: customerSchema, period: periodSchema, granularity: granularitySchema, campaignId: campaignIdSchema, maxRows: maxRowsSchema }),
    },
    tool(async ({ customerId, period, granularity, campaignId, maxRows }) => runReport(
      env,
      { customerId, period: period as DateRangeInput, maxRows },
      (range) => adGroupQuery(range, granularity as Granularity, campaignId),
    )),
  );

  server.registerTool(
    "google_ads_ad_report",
    {
      description: "Relatório por anúncio com URLs finais e métricas, opcionalmente filtrado por campanha.",
      inputSchema: z.object({ customerId: customerSchema, period: periodSchema, granularity: granularitySchema, campaignId: campaignIdSchema, maxRows: maxRowsSchema }),
    },
    tool(async ({ customerId, period, granularity, campaignId, maxRows }) => runReport(
      env,
      { customerId, period: period as DateRangeInput, maxRows },
      (range) => adQuery(range, granularity as Granularity, campaignId),
    )),
  );

  server.registerTool(
    "google_ads_keyword_report",
    {
      description: "Relatório de palavras-chave com correspondência, quality score, custo, conversões, CPA e ROAS.",
      inputSchema: z.object({ customerId: customerSchema, period: periodSchema, granularity: granularitySchema, campaignId: campaignIdSchema, maxRows: maxRowsSchema }),
    },
    tool(async ({ customerId, period, granularity, campaignId, maxRows }) => runReport(
      env,
      { customerId, period: period as DateRangeInput, maxRows },
      (range) => keywordQuery(range, granularity as Granularity, campaignId),
    )),
  );

  server.registerTool(
    "google_ads_search_terms",
    {
      description: "Termos reais pesquisados pelos usuários, ordenados por custo e opcionalmente filtrados por campanha.",
      inputSchema: z.object({ customerId: customerSchema, period: periodSchema, campaignId: campaignIdSchema, maxRows: maxRowsSchema }),
    },
    tool(async ({ customerId, period, campaignId, maxRows }) => runReport(
      env,
      { customerId, period: period as DateRangeInput, maxRows },
      (range) => searchTermsQuery(range, campaignId),
    )),
  );

  server.registerTool(
    "google_ads_asset_report",
    {
      description: "Desempenho de assets vinculados aos anúncios, com tipo, campo e classificação de performance.",
      inputSchema: z.object({ customerId: customerSchema, period: periodSchema, campaignId: campaignIdSchema, maxRows: maxRowsSchema }),
    },
    tool(async ({ customerId, period, campaignId, maxRows }) => runReport(
      env,
      { customerId, period: period as DateRangeInput, maxRows },
      (range) => assetQuery(range, campaignId),
    )),
  );

  server.registerTool(
    "google_ads_conversion_report",
    {
      description: "Detalha conversões por ação e categoria, em visão consolidada, diária, semanal ou mensal.",
      inputSchema: z.object({ customerId: customerSchema, period: periodSchema, granularity: granularitySchema, maxRows: maxRowsSchema }),
    },
    tool(async ({ customerId, period, granularity, maxRows }) => runReport(
      env,
      { customerId, period: period as DateRangeInput, maxRows },
      (range) => conversionQuery(range, granularity as Granularity),
    )),
  );

  server.registerTool(
    "google_ads_dimension_report",
    {
      description: "Quebra o desempenho por data, dispositivo, rede, dia da semana ou hora.",
      inputSchema: z.object({
        customerId: customerSchema,
        period: periodSchema,
        dimension: z.enum(["date", "device", "network", "day_of_week", "hour"]),
        maxRows: maxRowsSchema,
      }),
    },
    tool(async ({ customerId, period, dimension, maxRows }) => runReport(
      env,
      { customerId, period: period as DateRangeInput, maxRows },
      (range) => dimensionQuery(range, dimension as Dimension),
    )),
  );

  server.registerTool(
    "google_ads_compare_periods",
    {
      description: "Compara dois períodos da conta e calcula variação percentual para investimento, tráfego, conversões, CPA e ROAS.",
      inputSchema: z.object({ customerId: customerSchema, currentPeriod: periodSchema, previousPeriod: periodSchema }),
    },
    tool(async ({ customerId, currentPeriod, previousPeriod }) => {
      const [current, previous] = await Promise.all([
        runReport(env, { customerId, period: currentPeriod as DateRangeInput, maxRows: 5 }, (range) => accountQuery(range, "summary")),
        runReport(env, { customerId, period: previousPeriod as DateRangeInput, maxRows: 5 }, (range) => accountQuery(range, "summary")),
      ]);
      return {
        currentPeriod: current.period,
        previousPeriod: previous.period,
        comparison: compareSummaries(summarizeRows(current.rows), summarizeRows(previous.rows)),
      };
    }),
  );

  server.registerTool(
    "google_ads_performance_insights",
    {
      description: "Detecta automaticamente picos de custo, queda de conversões, aumento de CPA e queda de ROAS usando dados diários.",
      inputSchema: z.object({ customerId: customerSchema, period: periodSchema.default({ lastDays: 30 }) }),
    },
    tool(async ({ customerId, period }) => {
      const report = await runReport(env, { customerId, period: period as DateRangeInput, maxRows: 366 }, (range) => accountQuery(range, "daily"));
      return { period: report.period, summary: summarizeRows(report.rows), insights: generateInsights(report.rows), daily: report.rows };
    }),
  );

  server.registerTool(
    "google_ads_keyword_ideas",
    {
      description: "Pesquisa volume mensal, concorrência e ideias de palavras-chave pelo Keyword Planner. Padrão: Brasil e português.",
      inputSchema: z.object({
        customerId: customerSchema,
        keywords: z.array(z.string().min(1).max(80)).min(1).max(20),
        languageId: z.string().regex(/^\d+$/).default("1014"),
        geoTargetIds: z.array(z.string().regex(/^\d+$/)).min(1).max(10).default(["2076"]),
        maxResults: z.int().min(1).max(500).default(100),
      }),
    },
    tool(async ({ customerId, keywords, languageId, geoTargetIds, maxResults }) => {
      const cleanId = resolveCustomerId(customerId, env);
      const response = await new GoogleAdsClient(env).request<{ results?: unknown[] }>(
        `customers/${cleanId}:generateKeywordIdeas`,
        {
          customerId: cleanId,
          language: `languageConstants/${languageId}`,
          geoTargetConstants: geoTargetIds.map((id) => `geoTargetConstants/${id}`),
          keywordPlanNetwork: "GOOGLE_SEARCH_AND_PARTNERS",
          includeAdultKeywords: false,
          keywordSeed: { keywords },
        },
        cleanId,
      );
      const results = response.results || [];
      return { rowCount: Math.min(results.length, maxResults), truncated: results.length > maxResults, rows: results.slice(0, maxResults) };
    }),
  );

  server.registerTool(
    "google_ads_run_gaql",
    {
      description: "Executa GAQL avançada somente de leitura. Prefira as ferramentas de relatório para análises comuns.",
      inputSchema: z.object({ customerId: customerSchema, query: z.string().min(10).max(20_000), maxRows: maxRowsSchema }),
    },
    tool(async ({ customerId, query, maxRows }) => {
      const cleanId = resolveCustomerId(customerId, env);
      const result = await new GoogleAdsClient(env).search(cleanId, ensureReadOnlyGaql(query), maxRows);
      return { rowCount: result.rows.length, truncated: result.truncated, rows: result.rows };
    }),
  );

  return server;
}

function tool<TArgs extends Record<string, unknown>, TResult>(
  action: (args: TArgs) => Promise<TResult>,
): (args: TArgs) => Promise<{ content: Array<{ type: "text"; text: string }>; isError?: boolean }> {
  return async (args) => {
    try {
      return { content: [{ type: "text", text: JSON.stringify(await action(args), null, 2) }] };
    } catch (error) {
      const payload = error instanceof AppError
        ? { code: error.code, message: error.message, details: error.details }
        : { code: "INTERNAL_ERROR", message: errorMessage(error) };
      console.error(JSON.stringify({ event: "google_ads_tool_error", code: payload.code, message: payload.message }));
      return { content: [{ type: "text", text: JSON.stringify(payload) }], isError: true };
    }
  };
}

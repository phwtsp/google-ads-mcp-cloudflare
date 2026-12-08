"""MCP server and HTTP/Tailscale app for Google Ads analytics."""

from __future__ import annotations

import asyncio
import hmac
import json
import logging
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Annotated, Any

import httpx
from mcp.server.mcpserver import Icon, MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from mcp_types import CallToolResult, TextContent, ToolAnnotations
from pydantic import Field
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp, Receive, Scope, Send

from .analytics import compare_summaries, generate_insights
from .client import GoogleAdsClient
from .config import Settings, parse_accounts, resolve_customer_id
from .date_range import LastDaysPeriod, PeriodInput
from .errors import AppError, error_message
from .queries import (
    Dimension,
    Granularity,
    account_query,
    ad_group_query,
    ad_query,
    asset_query,
    campaign_query,
    conversion_query,
    dimension_query,
    ensure_read_only_gaql,
    keyword_query,
    search_terms_query,
)
from .report import run_report, summarize_rows

logger = logging.getLogger(__name__)

SERVER_ICON_URL = "https://pub-fa056e132d36483f957dc9040fc807dc.r2.dev/GoogleAdsLogoTransparent.png"

CustomerIdField = Annotated[
    str,
    Field(min_length=1, description="Nome configurado da conta ou customer ID de 10 dígitos."),
]
PeriodField = Annotated[
    PeriodInput,
    Field(
        description=(
            "Use preset, lastDays, ou startDate/endDate. "
            "lastDays 7, 14 e 30 usam DURING; outros valores usam BETWEEN."
        )
    ),
]
GranularityField = Annotated[
    Granularity,
    Field(description="Granularidade do relatório: summary, daily, weekly ou monthly."),
]
MaxRowsField = Annotated[
    int,
    Field(ge=1, le=5000, description="Limite máximo de linhas retornadas (1 a 5000)."),
]
OptionalCampaignIdField = Annotated[
    str | None,
    Field(pattern=r"^\d+$", description="ID numérico opcional da campanha para filtro."),
]

READ_ONLY_REMOTE_ANNOTATIONS = ToolAnnotations(
    readOnlyHint=True,
    destructiveHint=False,
    idempotentHint=True,
    openWorldHint=True,
)
READ_ONLY_LOCAL_ANNOTATIONS = ToolAnnotations(
    readOnlyHint=True,
    destructiveHint=False,
    idempotentHint=True,
    openWorldHint=False,
)


def _format_json(data: Any) -> str:
    return json.dumps(data, indent=2, ensure_ascii=False)


async def _run_tool(action: Callable[[], Awaitable[Any]]) -> CallToolResult:
    try:
        result = await action()
        return CallToolResult(content=[TextContent(type="text", text=_format_json(result))])
    except AppError as exc:
        payload = exc.to_payload()
        logger.error(json.dumps({"event": "google_ads_tool_error", "code": exc.code, "message": exc.message}))
        return CallToolResult(
            content=[TextContent(type="text", text=json.dumps(payload, ensure_ascii=False))],
            is_error=True,
        )
    except Exception as exc:
        message = error_message(exc)
        payload = {"code": "INTERNAL_ERROR", "message": message}
        logger.exception(json.dumps({"event": "google_ads_tool_error", "code": "INTERNAL_ERROR", "message": message}))
        return CallToolResult(
            content=[TextContent(type="text", text=json.dumps(payload, ensure_ascii=False))],
            is_error=True,
        )


def _build_readiness_payload(settings: Settings) -> tuple[dict[str, Any], int]:
    missing = settings.missing_google_ads_vars()
    invalid_config: list[str] = []
    accounts_count = 0
    try:
        accounts_count = len(settings.accounts())
    except AppError as exc:
        invalid_config.append(exc.code)

    ok = not missing and not invalid_config
    payload: dict[str, Any] = {
        "status": "ok" if ok else "degraded",
        "missing": missing,
        "accountsConfigured": accounts_count,
        "apiVersion": settings.api_version,
        "transport": settings.transport,
    }
    if invalid_config:
        payload["invalid"] = invalid_config
    return payload, (200 if ok else 503)


def create_mcp_server(
    settings: Settings | None = None,
    *,
    http_client: httpx.AsyncClient | None = None,
) -> tuple[MCPServer[Any], GoogleAdsClient]:
    """Create the configured MCPServer and its shared GoogleAdsClient."""
    resolved_settings = settings or Settings.from_env()
    ads_client = GoogleAdsClient(resolved_settings, http_client=http_client)

    @asynccontextmanager
    async def server_lifespan(_app: MCPServer[Any]):
        try:
            yield {"ads_client": ads_client, "settings": resolved_settings}
        finally:
            if http_client is None:
                await ads_client.aclose()

    server = MCPServer(
        name="Google Ads Analytics",
        title="Google Ads",
        version="1.0.0",
        description="Relatórios e análises de desempenho do Google Ads.",
        icons=[Icon(src=SERVER_ICON_URL, mime_type="image/png", sizes=["400x400"])],
        lifespan=server_lifespan,
    )

    @server.custom_route("/", methods=["GET"])
    async def root_info(_request: Request) -> Response:
        return JSONResponse(
            {
                "name": "Google Ads MCP",
                "status": "ok",
                "mcp": resolved_settings.mcp_path,
                "transport": resolved_settings.transport,
            }
        )

    @server.custom_route("/health", methods=["GET"])
    async def health_check(_request: Request) -> Response:
        return JSONResponse({"status": "ok"})

    @server.custom_route("/ready", methods=["GET"])
    async def readiness_check(_request: Request) -> Response:
        payload, status_code = _build_readiness_payload(resolved_settings)
        return JSONResponse(payload, status_code=status_code)

    @server.tool(
        name="google_ads_list_accounts",
        description="Lista os aliases e customer IDs disponíveis. Use antes dos relatórios quando a conta não estiver explícita.",
        annotations=READ_ONLY_LOCAL_ANNOTATIONS,
    )
    async def google_ads_list_accounts() -> CallToolResult:
        return await _run_tool(
            lambda: _async_value({"accounts": parse_accounts(resolved_settings.accounts_json)})
        )

    @server.tool(
        name="google_ads_account_report",
        description="Relatório geral da conta com custo, impressões, cliques, conversões, CPA e ROAS; aceita visão consolidada, diária, semanal ou mensal.",
        annotations=READ_ONLY_REMOTE_ANNOTATIONS,
    )
    async def google_ads_account_report(
        customerId: CustomerIdField,
        period: PeriodField,
        granularity: GranularityField = "summary",
        maxRows: MaxRowsField = 500,
    ) -> CallToolResult:
        return await _run_tool(
            lambda: run_report(
                ads_client,
                resolved_settings,
                customerId,
                period,
                maxRows,
                lambda rng: account_query(rng, granularity),
            )
        )

    @server.tool(
        name="google_ads_campaign_report",
        description="Desempenho por campanha, incluindo tipo de canal, estratégia de lance e métricas de eficiência.",
        annotations=READ_ONLY_REMOTE_ANNOTATIONS,
    )
    async def google_ads_campaign_report(
        customerId: CustomerIdField,
        period: PeriodField,
        granularity: GranularityField = "summary",
        includeRemoved: Annotated[bool, Field(description="Incluir campanhas removidas.")] = False,
        maxRows: MaxRowsField = 500,
    ) -> CallToolResult:
        return await _run_tool(
            lambda: run_report(
                ads_client,
                resolved_settings,
                customerId,
                period,
                maxRows,
                lambda rng: campaign_query(rng, granularity, includeRemoved),
            )
        )

    @server.tool(
        name="google_ads_ad_group_report",
        description="Relatório granular por grupo de anúncios, opcionalmente filtrado por campanha.",
        annotations=READ_ONLY_REMOTE_ANNOTATIONS,
    )
    async def google_ads_ad_group_report(
        customerId: CustomerIdField,
        period: PeriodField,
        granularity: GranularityField = "summary",
        campaignId: OptionalCampaignIdField = None,
        maxRows: MaxRowsField = 500,
    ) -> CallToolResult:
        return await _run_tool(
            lambda: run_report(
                ads_client,
                resolved_settings,
                customerId,
                period,
                maxRows,
                lambda rng: ad_group_query(rng, granularity, campaignId),
            )
        )

    @server.tool(
        name="google_ads_ad_report",
        description="Relatório por anúncio com URLs finais e métricas, opcionalmente filtrado por campanha.",
        annotations=READ_ONLY_REMOTE_ANNOTATIONS,
    )
    async def google_ads_ad_report(
        customerId: CustomerIdField,
        period: PeriodField,
        granularity: GranularityField = "summary",
        campaignId: OptionalCampaignIdField = None,
        maxRows: MaxRowsField = 500,
    ) -> CallToolResult:
        return await _run_tool(
            lambda: run_report(
                ads_client,
                resolved_settings,
                customerId,
                period,
                maxRows,
                lambda rng: ad_query(rng, granularity, campaignId),
            )
        )

    @server.tool(
        name="google_ads_keyword_report",
        description="Relatório de palavras-chave com correspondência, quality score, custo, conversões, CPA e ROAS.",
        annotations=READ_ONLY_REMOTE_ANNOTATIONS,
    )
    async def google_ads_keyword_report(
        customerId: CustomerIdField,
        period: PeriodField,
        granularity: GranularityField = "summary",
        campaignId: OptionalCampaignIdField = None,
        maxRows: MaxRowsField = 500,
    ) -> CallToolResult:
        return await _run_tool(
            lambda: run_report(
                ads_client,
                resolved_settings,
                customerId,
                period,
                maxRows,
                lambda rng: keyword_query(rng, granularity, campaignId),
            )
        )

    @server.tool(
        name="google_ads_search_terms",
        description="Termos reais pesquisados pelos usuários, ordenados por custo e opcionalmente filtrados por campanha.",
        annotations=READ_ONLY_REMOTE_ANNOTATIONS,
    )
    async def google_ads_search_terms(
        customerId: CustomerIdField,
        period: PeriodField,
        campaignId: OptionalCampaignIdField = None,
        maxRows: MaxRowsField = 500,
    ) -> CallToolResult:
        return await _run_tool(
            lambda: run_report(
                ads_client,
                resolved_settings,
                customerId,
                period,
                maxRows,
                lambda rng: search_terms_query(rng, campaignId),
            )
        )

    @server.tool(
        name="google_ads_asset_report",
        description="Desempenho de assets vinculados aos anúncios, com tipo, campo e classificação de performance.",
        annotations=READ_ONLY_REMOTE_ANNOTATIONS,
    )
    async def google_ads_asset_report(
        customerId: CustomerIdField,
        period: PeriodField,
        campaignId: OptionalCampaignIdField = None,
        maxRows: MaxRowsField = 500,
    ) -> CallToolResult:
        return await _run_tool(
            lambda: run_report(
                ads_client,
                resolved_settings,
                customerId,
                period,
                maxRows,
                lambda rng: asset_query(rng, campaignId),
            )
        )

    @server.tool(
        name="google_ads_conversion_report",
        description="Detalha conversões por ação e categoria, em visão consolidada, diária, semanal ou mensal.",
        annotations=READ_ONLY_REMOTE_ANNOTATIONS,
    )
    async def google_ads_conversion_report(
        customerId: CustomerIdField,
        period: PeriodField,
        granularity: GranularityField = "summary",
        maxRows: MaxRowsField = 500,
    ) -> CallToolResult:
        return await _run_tool(
            lambda: run_report(
                ads_client,
                resolved_settings,
                customerId,
                period,
                maxRows,
                lambda rng: conversion_query(rng, granularity),
            )
        )

    @server.tool(
        name="google_ads_dimension_report",
        description="Quebra o desempenho por data, dispositivo, rede, dia da semana ou hora.",
        annotations=READ_ONLY_REMOTE_ANNOTATIONS,
    )
    async def google_ads_dimension_report(
        customerId: CustomerIdField,
        period: PeriodField,
        dimension: Annotated[
            Dimension,
            Field(description="Dimensão: date, device, network, day_of_week ou hour."),
        ],
        maxRows: MaxRowsField = 500,
    ) -> CallToolResult:
        return await _run_tool(
            lambda: run_report(
                ads_client,
                resolved_settings,
                customerId,
                period,
                maxRows,
                lambda rng: dimension_query(rng, dimension),
            )
        )

    @server.tool(
        name="google_ads_compare_periods",
        description="Compara dois períodos da conta e calcula variação percentual para investimento, tráfego, conversões, CPA e ROAS.",
        annotations=READ_ONLY_REMOTE_ANNOTATIONS,
    )
    async def google_ads_compare_periods(
        customerId: CustomerIdField,
        currentPeriod: PeriodField,
        previousPeriod: PeriodField,
    ) -> CallToolResult:
        async def _action() -> dict[str, Any]:
            current, previous = await asyncio.gather(
                run_report(
                    ads_client,
                    resolved_settings,
                    customerId,
                    currentPeriod,
                    5,
                    lambda rng: account_query(rng, "summary"),
                ),
                run_report(
                    ads_client,
                    resolved_settings,
                    customerId,
                    previousPeriod,
                    5,
                    lambda rng: account_query(rng, "summary"),
                ),
            )
            return {
                "currentPeriod": current["period"],
                "previousPeriod": previous["period"],
                "comparison": compare_summaries(
                    summarize_rows(current["rows"]),
                    summarize_rows(previous["rows"]),
                ),
            }

        return await _run_tool(_action)

    @server.tool(
        name="google_ads_performance_insights",
        description="Detecta automaticamente picos de custo, queda de conversões, aumento de CPA e queda de ROAS usando dados diários.",
        annotations=READ_ONLY_REMOTE_ANNOTATIONS,
    )
    async def google_ads_performance_insights(
        customerId: CustomerIdField,
        period: PeriodField = LastDaysPeriod(lastDays=30),
    ) -> CallToolResult:
        async def _action() -> dict[str, Any]:
            report = await run_report(
                ads_client,
                resolved_settings,
                customerId,
                period,
                366,
                lambda rng: account_query(rng, "daily"),
            )
            return {
                "period": report["period"],
                "summary": summarize_rows(report["rows"]).to_dict(),
                "insights": generate_insights(report["rows"]),
                "daily": report["rows"],
            }

        return await _run_tool(_action)

    @server.tool(
        name="google_ads_keyword_ideas",
        description="Pesquisa volume mensal, concorrência e ideias de palavras-chave pelo Keyword Planner. Padrão: Brasil e português.",
        annotations=READ_ONLY_REMOTE_ANNOTATIONS,
    )
    async def google_ads_keyword_ideas(
        customerId: CustomerIdField,
        keywords: Annotated[
            list[str],
            Field(min_length=1, max_length=20, description="Lista de palavras-chave semente (1 a 20)."),
        ],
        languageId: Annotated[
            str,
            Field(pattern=r"^\d+$", description="ID do idioma (padrão 1014 = português)."),
        ] = "1014",
        geoTargetIds: Annotated[
            list[str],
            Field(min_length=1, max_length=10, description="IDs geográficos (padrão ['2076'] = Brasil)."),
        ] = ["2076"],
        maxResults: Annotated[
            int,
            Field(ge=1, le=500, description="Número máximo de ideias retornadas (1 a 500)."),
        ] = 100,
    ) -> CallToolResult:
        async def _action() -> dict[str, Any]:
            for keyword in keywords:
                if not keyword or len(keyword) > 80:
                    raise AppError("INVALID_KEYWORD", "Cada palavra-chave deve ter entre 1 e 80 caracteres.")
            for geo_id in geoTargetIds:
                if not geo_id.isdigit():
                    raise AppError("INVALID_GEO_TARGET", f"geoTargetId inválido: {geo_id}.")

            clean_id = resolve_customer_id(customerId, resolved_settings.accounts_json)
            response = await ads_client.request(
                f"customers/{clean_id}:generateKeywordIdeas",
                {
                    "customerId": clean_id,
                    "language": f"languageConstants/{languageId}",
                    "geoTargetConstants": [f"geoTargetConstants/{geo_id}" for geo_id in geoTargetIds],
                    "keywordPlanNetwork": "GOOGLE_SEARCH_AND_PARTNERS",
                    "includeAdultKeywords": False,
                    "keywordSeed": {"keywords": keywords},
                },
                clean_id,
            )
            results = response.get("results") or []
            return {
                "rowCount": min(len(results), maxResults),
                "truncated": len(results) > maxResults,
                "rows": results[:maxResults],
            }

        return await _run_tool(_action)

    @server.tool(
        name="google_ads_run_gaql",
        description="Executa GAQL avançada somente de leitura. Prefira as ferramentas de relatório para análises comuns.",
        annotations=READ_ONLY_REMOTE_ANNOTATIONS,
    )
    async def google_ads_run_gaql(
        customerId: CustomerIdField,
        query: Annotated[
            str,
            Field(min_length=10, max_length=20000, description="Consulta GAQL somente leitura iniciada com SELECT."),
        ],
        maxRows: MaxRowsField = 500,
    ) -> CallToolResult:
        async def _action() -> dict[str, Any]:
            clean_id = resolve_customer_id(customerId, resolved_settings.accounts_json)
            validated_query = ensure_read_only_gaql(query)
            result = await ads_client.search(clean_id, validated_query, maxRows)
            return {
                "rowCount": len(result["rows"]),
                "truncated": result["truncated"],
                "rows": result["rows"],
            }

        return await _run_tool(_action)

    return server, ads_client


async def _async_value(value: Any) -> Any:
    return value


class BearerTokenAuthMiddleware:
    """Protect MCP HTTP endpoints with an optional Bearer token, keeping health routes open."""

    def __init__(self, app: ASGIApp, api_key: str) -> None:
        self.app = app
        self.api_key = api_key
        self._public_paths = {"/", "/health", "/ready"}

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope.get("path") not in self._public_paths:
            headers = {k.lower(): v for k, v in scope.get("headers", [])}
            auth_raw = headers.get(b"authorization", b"").decode("latin1")
            expected = f"Bearer {self.api_key}"
            if not hmac.compare_digest(auth_raw, expected):
                response = JSONResponse(
                    {"error": "Unauthorized"},
                    status_code=401,
                    headers={"WWW-Authenticate": "Bearer"},
                )
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)


def _transport_security_for(settings: Settings) -> TransportSecuritySettings:
    if settings.allowed_hosts:
        return TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=list(settings.allowed_hosts),
        )
    # Disabled by default when binding to 0.0.0.0 so Tailscale IPs (100.x.y.z) and *.ts.net work.
    return TransportSecuritySettings(enable_dns_rebinding_protection=False)


def build_http_app(
    settings: Settings | None = None,
    *,
    http_client: httpx.AsyncClient | None = None,
) -> ASGIApp:
    """Build the Starlette/ASGI app for Streamable HTTP or SSE transport."""
    resolved_settings = settings or Settings.from_env()
    server, ads_client = create_mcp_server(resolved_settings, http_client=http_client)
    security = _transport_security_for(resolved_settings)

    if resolved_settings.transport == "sse":
        starlette_app: Starlette = server.sse_app(
            sse_path="/sse",
            message_path="/messages/",
            transport_security=security,
            host=resolved_settings.host,
        )
    else:
        starlette_app = server.streamable_http_app(
            streamable_http_path=resolved_settings.mcp_path,
            json_response=resolved_settings.json_response,
            stateless_http=resolved_settings.stateless_http,
            transport_security=security,
            host=resolved_settings.host,
        )

    if http_client is None:
        original_lifespan = starlette_app.router.lifespan_context

        @asynccontextmanager
        async def combined_lifespan(app: Starlette):
            try:
                async with original_lifespan(app) as state:
                    yield state
            finally:
                await ads_client.aclose()

        starlette_app.router.lifespan_context = combined_lifespan

    if resolved_settings.mcp_api_key:
        return BearerTokenAuthMiddleware(starlette_app, resolved_settings.mcp_api_key)
    return starlette_app

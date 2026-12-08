from __future__ import annotations

import asyncio
import json
import socket
from contextlib import asynccontextmanager

import httpx
import pytest
import uvicorn

from google_ads_mcp.config import Settings
from google_ads_mcp.server import build_http_app


def _base_settings(**overrides) -> Settings:
    data = dict(
        developer_token="dev-token",
        client_id="client-id",
        client_secret="client-secret",
        refresh_token="refresh-token",
        login_customer_id="790-888-4890",
        api_version="v25",
        accounts_json='{"MCC": "790-888-4890", "Banda Sim": "466-946-1974"}',
        host="0.0.0.0",
        port=0,
        mcp_path="/mcp",
        transport="streamable-http",
        json_response=True,
        stateless_http=True,
        mcp_api_key="",
    )
    data.update(overrides)
    return Settings(**data)


@asynccontextmanager
async def _run_uvicorn_app(app):
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    sock.listen(16)
    port = sock.getsockname()[1]

    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    task = asyncio.create_task(server.serve(sockets=[sock]))
    try:
        while not server.started:
            await asyncio.sleep(0.02)
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        await task
        sock.close()


def _mock_google_ads_client() -> httpx.AsyncClient:
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url == "https://oauth2.googleapis.com/token":
            return httpx.Response(200, json={"access_token": "tok-123", "expires_in": 3600})
        if url.endswith(":generateKeywordIdeas"):
            return httpx.Response(
                200,
                json={"results": [{"text": "piso vinilico", "keywordIdeaMetrics": {"avgMonthlySearches": "1200"}}]},
            )
        if url.endswith("/googleAds:search"):
            body = json.loads(request.content)
            query = body.get("query", "")
            if "FROM campaign" in query:
                return httpx.Response(
                    200,
                    json={
                        "results": [
                            {
                                "campaign": {"id": "10", "name": "Campanha Search", "status": "ENABLED"},
                                "metrics": {
                                    "impressions": "1000",
                                    "clicks": "50",
                                    "costMicros": "100000000",
                                    "conversions": "5",
                                    "conversionsValue": "500",
                                },
                            }
                        ]
                    },
                )
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "segments": {"date": "2026-08-11"},
                            "metrics": {
                                "impressions": "1000",
                                "clicks": "100",
                                "costMicros": "100000000",
                                "conversions": "10",
                                "conversionsValue": "500",
                            },
                        },
                        {
                            "segments": {"date": "2026-08-12"},
                            "metrics": {
                                "impressions": "1000",
                                "clicks": "100",
                                "costMicros": "180000000",
                                "conversions": "4",
                                "conversionsValue": "100",
                            },
                        },
                    ]
                },
            )
        return httpx.Response(404, json={"error": {"message": f"Unexpected URL {url}"}})

    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


@pytest.mark.asyncio
async def test_streamable_http_tools_health_and_tailscale_host_header() -> None:
    async with _mock_google_ads_client() as mock_ads_http:
        app = build_http_app(_base_settings(), http_client=mock_ads_http)
        async with _run_uvicorn_app(app) as base_url:
            async with httpx.AsyncClient(base_url=base_url) as client:
                health = await client.get("/health")
                assert health.status_code == 200
                assert health.json() == {"status": "ok"}

                ready = await client.get("/ready")
                assert ready.status_code == 200
                assert ready.json()["status"] == "ok"
                assert ready.json()["accountsConfigured"] == 2

                # Simulate request arriving over Tailscale IP / MagicDNS Host header
                headers = {
                    "Accept": "application/json, text/event-stream",
                    "Content-Type": "application/json",
                    "Host": "100.92.212.122:8000",
                }
                init_resp = await client.post(
                    "/mcp",
                    headers=headers,
                    json={
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "initialize",
                        "params": {
                            "protocolVersion": "2025-03-26",
                            "capabilities": {},
                            "clientInfo": {"name": "tailscale-ai-test", "version": "1.0"},
                        },
                    },
                )
                assert init_resp.status_code == 200
                assert init_resp.json()["result"]["serverInfo"]["name"] == "Google Ads Analytics"

                list_resp = await client.post(
                    "/mcp",
                    headers=headers,
                    json={"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
                )
                assert list_resp.status_code == 200
                tools = list_resp.json()["result"]["tools"]
                assert len(tools) == 14
                assert {t["name"] for t in tools} >= {
                    "google_ads_list_accounts",
                    "google_ads_campaign_report",
                    "google_ads_performance_insights",
                    "google_ads_keyword_ideas",
                    "google_ads_run_gaql",
                }

                accounts_resp = await client.post(
                    "/mcp",
                    headers=headers,
                    json={
                        "jsonrpc": "2.0",
                        "id": 3,
                        "method": "tools/call",
                        "params": {"name": "google_ads_list_accounts", "arguments": {}},
                    },
                )
                assert accounts_resp.status_code == 200
                accounts_data = json.loads(accounts_resp.json()["result"]["content"][0]["text"])
                assert accounts_data == {"accounts": {"MCC": "7908884890", "Banda Sim": "4669461974"}}

                camp_resp = await client.post(
                    "/mcp",
                    headers=headers,
                    json={
                        "jsonrpc": "2.0",
                        "id": 4,
                        "method": "tools/call",
                        "params": {
                            "name": "google_ads_campaign_report",
                            "arguments": {
                                "customerId": "Banda Sim",
                                "period": {"lastDays": 30},
                                "granularity": "summary",
                            },
                        },
                    },
                )
                assert camp_resp.status_code == 200
                camp_payload = json.loads(camp_resp.json()["result"]["content"][0]["text"])
                assert camp_payload["rowCount"] == 1
                assert camp_payload["rows"][0]["metrics"]["cost"] == 100.0
                assert camp_payload["rows"][0]["metrics"]["roas"] == 5.0

                insights_resp = await client.post(
                    "/mcp",
                    headers=headers,
                    json={
                        "jsonrpc": "2.0",
                        "id": 5,
                        "method": "tools/call",
                        "params": {
                            "name": "google_ads_performance_insights",
                            "arguments": {"customerId": "Banda Sim"},
                        },
                    },
                )
                assert insights_resp.status_code == 200
                insights_payload = json.loads(insights_resp.json()["result"]["content"][0]["text"])
                insight_codes = {item["code"] for item in insights_payload["insights"]}
                assert "COST_SPIKE" in insight_codes
                assert "ROAS_DROP" in insight_codes

                ideas_resp = await client.post(
                    "/mcp",
                    headers=headers,
                    json={
                        "jsonrpc": "2.0",
                        "id": 6,
                        "method": "tools/call",
                        "params": {
                            "name": "google_ads_keyword_ideas",
                            "arguments": {"customerId": "Banda Sim", "keywords": ["piso vinilico"]},
                        },
                    },
                )
                assert ideas_resp.status_code == 200
                ideas_payload = json.loads(ideas_resp.json()["result"]["content"][0]["text"])
                assert ideas_payload["rowCount"] == 1

                bad_gaql = await client.post(
                    "/mcp",
                    headers=headers,
                    json={
                        "jsonrpc": "2.0",
                        "id": 7,
                        "method": "tools/call",
                        "params": {
                            "name": "google_ads_run_gaql",
                            "arguments": {
                                "customerId": "Banda Sim",
                                "query": "UPDATE campaign SET name = 'x'",
                            },
                        },
                    },
                )
                assert bad_gaql.status_code == 200
                bad_result = bad_gaql.json()["result"]
                assert bad_result["isError"] is True
                assert json.loads(bad_result["content"][0]["text"])["code"] == "INVALID_GAQL"


@pytest.mark.asyncio
async def test_bearer_auth_and_degraded_ready() -> None:
    degraded_settings = _base_settings(refresh_token="", mcp_api_key="super-secret-key")
    app = build_http_app(degraded_settings)
    async with _run_uvicorn_app(app) as base_url:
        async with httpx.AsyncClient(base_url=base_url) as client:
            health = await client.get("/health")
            assert health.status_code == 200

            ready = await client.get("/ready")
            assert ready.status_code == 503
            assert ready.json()["status"] == "degraded"
            assert "GOOGLE_ADS_REFRESH_TOKEN" in ready.json()["missing"]

            unauth = await client.post(
                "/mcp",
                headers={"Accept": "application/json, text/event-stream", "Content-Type": "application/json"},
                json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
            )
            assert unauth.status_code == 401
            assert unauth.headers["www-authenticate"] == "Bearer"

            auth = await client.post(
                "/mcp",
                headers={
                    "Accept": "application/json, text/event-stream",
                    "Content-Type": "application/json",
                    "Authorization": "Bearer super-secret-key",
                },
                json={"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
            )
            assert auth.status_code == 200
            assert len(auth.json()["result"]["tools"]) == 14

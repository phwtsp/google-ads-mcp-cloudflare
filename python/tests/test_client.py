from __future__ import annotations

import json

import httpx
import pytest

from google_ads_mcp.client import GoogleAdsClient
from google_ads_mcp.config import Settings
from google_ads_mcp.errors import AppError

SETTINGS = Settings(
    developer_token="developer-token",
    client_id="client-id",
    client_secret="client-secret",
    refresh_token="refresh-token",
    login_customer_id="123-456-7890",
    api_version="v25",
)


@pytest.mark.asyncio
async def test_refreshes_oauth_and_calls_paged_rest_search() -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if str(request.url) == "https://oauth2.googleapis.com/token":
            return httpx.Response(200, json={"access_token": "access-token", "expires_in": 3600})
        return httpx.Response(200, json={"results": [{"campaign": {"id": "1"}}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
        client = GoogleAdsClient(SETTINGS, http_client=http_client)
        result = await client.search("987-654-3210", "SELECT campaign.id FROM campaign", 10)

    assert len(result["rows"]) == 1
    assert len(calls) == 2
    search_req = calls[1]
    assert str(search_req.url) == "https://googleads.googleapis.com/v25/customers/9876543210/googleAds:search"
    assert search_req.headers["authorization"] == "Bearer access-token"
    assert search_req.headers["developer-token"] == "developer-token"
    assert search_req.headers["login-customer-id"] == "1234567890"
    assert json.loads(search_req.content) == {"query": "SELECT campaign.id FROM campaign"}


@pytest.mark.asyncio
async def test_paginates_and_caches_access_token() -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if str(request.url) == "https://oauth2.googleapis.com/token":
            return httpx.Response(200, json={"access_token": "access-token", "expires_in": 3600})
        body = json.loads(request.content)
        if "pageToken" not in body:
            return httpx.Response(200, json={"results": [{"campaign": {"id": "1"}}], "nextPageToken": "next-page"})
        return httpx.Response(200, json={"results": [{"campaign": {"id": "2"}}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
        client = GoogleAdsClient(SETTINGS, http_client=http_client)
        result = await client.search("9876543210", "SELECT campaign.id FROM campaign", 10)

    assert len(result["rows"]) == 2
    assert result["truncated"] is False
    assert len(calls) == 3  # 1 token refresh + 2 search pages
    assert json.loads(calls[2].content) == {
        "query": "SELECT campaign.id FROM campaign",
        "pageToken": "next-page",
    }


@pytest.mark.asyncio
async def test_surfaces_structured_upstream_error_and_disabled_api() -> None:
    def disabled_handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == "https://oauth2.googleapis.com/token":
            return httpx.Response(200, json={"access_token": "access-token"})
        return httpx.Response(
            403,
            headers={"request-id": "req-123"},
            json={
                "error": {
                    "status": "PERMISSION_DENIED",
                    "message": "Google Ads API has not been used in project 566841809685 before or it is disabled.",
                    "details": [
                        {
                            "errors": [
                                {
                                    "errorCode": {"authorizationError": "USER_PERMISSION_DENIED"},
                                    "message": "Disabled",
                                }
                            ]
                        }
                    ],
                }
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(disabled_handler)) as http_client:
        client = GoogleAdsClient(SETTINGS, http_client=http_client)
        with pytest.raises(AppError) as exc_info:
            await client.search("9876543210", "SELECT campaign.id FROM campaign", 10)

    assert exc_info.value.code == "GOOGLE_ADS_API_DISABLED"
    assert exc_info.value.details["projectNumber"] == "566841809685"
    assert exc_info.value.details["requestId"] == "req-123"
    assert exc_info.value.details["googleAdsErrors"][0]["message"] == "Disabled"
    assert (
        exc_info.value.details["activationUrl"]
        == "https://console.cloud.google.com/apis/library/googleads.googleapis.com?project=566841809685"
    )


@pytest.mark.asyncio
async def test_surfaces_oauth_invalid_grant_clearly() -> None:
    def oauth_fail_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": "invalid_grant", "error_description": "Bad Request"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(oauth_fail_handler)) as http_client:
        client = GoogleAdsClient(SETTINGS, http_client=http_client)
        with pytest.raises(AppError) as exc_info:
            await client.search("9876543210", "SELECT campaign.id FROM campaign", 10)

    assert exc_info.value.code == "GOOGLE_OAUTH_ERROR"
    assert "invalid_grant" in exc_info.value.message

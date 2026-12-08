from __future__ import annotations

import json

import httpx
import pytest

from google_ads_mcp.config import Settings, parse_env_file, update_env_file_vars
from google_ads_mcp.errors import AppError
from google_ads_mcp.oauth_setup import save_and_verify_refresh_token


def test_update_env_file_vars_preserves_other_entries(tmp_path) -> None:
    env_file = tmp_path / ".dev.vars"
    env_file.write_text(
        "# comment\nGOOGLE_ADS_CLIENT_ID=old-id\nGOOGLE_ADS_REFRESH_TOKEN=old-token\nACCOUNTS_JSON={\"MCC\": \"790-888-4890\"}\n",
        encoding="utf-8",
    )
    update_env_file_vars(
        env_file,
        {
            "GOOGLE_ADS_REFRESH_TOKEN": "new-token",
            "MCP_API_KEY": "secret-123",
        },
    )
    parsed = parse_env_file(env_file)
    assert parsed["GOOGLE_ADS_CLIENT_ID"] == "old-id"
    assert parsed["GOOGLE_ADS_REFRESH_TOKEN"] == "new-token"
    assert parsed["MCP_API_KEY"] == "secret-123"
    assert "# comment" in env_file.read_text(encoding="utf-8")


@pytest.mark.asyncio
async def test_save_and_verify_refresh_token_updates_dev_vars(tmp_path) -> None:
    env_file = tmp_path / ".dev.vars"
    env_file.write_text(
        "GOOGLE_ADS_CLIENT_ID=cid\nGOOGLE_ADS_CLIENT_SECRET=csec\nGOOGLE_ADS_REFRESH_TOKEN=expired\n",
        encoding="utf-8",
    )
    settings = Settings(
        developer_token="dev-tok",
        client_id="cid",
        client_secret="csec",
        refresh_token="expired",
        login_customer_id="7908884890",
        api_version="v25",
    )

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url == "https://oauth2.googleapis.com/token":
            return httpx.Response(200, json={"access_token": "acc-tok", "expires_in": 3600})
        if url.endswith("/customers:listAccessibleCustomers"):
            return httpx.Response(200, json={"resourceNames": ["customers/7908884890"]})
        if url.endswith("/customers/7908884890/googleAds:search"):
            return httpx.Response(200, json={"results": [{"customer": {"id": "7908884890"}}]})
        return httpx.Response(404, json={"error": {"message": url}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
        result = await save_and_verify_refresh_token(
            settings,
            "1//fresh-token",
            env_file=env_file,
            http_client=http_client,
        )

    assert result["oauth"] == "ok"
    assert result["gaqlProbe"] == "ok"
    assert result["accessibleCustomers"] == ["customers/7908884890"]
    assert parse_env_file(env_file)["GOOGLE_ADS_REFRESH_TOKEN"] == "1//fresh-token"


@pytest.mark.asyncio
async def test_save_and_verify_rejects_unapproved_project_before_writing(tmp_path) -> None:
    env_file = tmp_path / ".dev.vars"
    env_file.write_text("GOOGLE_ADS_REFRESH_TOKEN=keep-existing\n", encoding="utf-8")
    settings = Settings(
        developer_token="dev-tok",
        client_id="cid",
        client_secret="csec",
        refresh_token="expired",
        login_customer_id="7908884890",
        api_version="v25",
    )

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url == "https://oauth2.googleapis.com/token":
            return httpx.Response(200, json={"access_token": "acc-tok", "expires_in": 3600})
        if url.endswith("/customers:listAccessibleCustomers"):
            return httpx.Response(200, json={"resourceNames": ["customers/7908884890"]})
        return httpx.Response(
            403,
            json={
                "error": {
                    "status": "PERMISSION_DENIED",
                    "message": "The Google Cloud project is only approved for use with test accounts.",
                }
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
        with pytest.raises(AppError, match="test accounts"):
            await save_and_verify_refresh_token(
                settings,
                "1//bad-project-token",
                env_file=env_file,
                http_client=http_client,
            )

    assert parse_env_file(env_file)["GOOGLE_ADS_REFRESH_TOKEN"] == "keep-existing"

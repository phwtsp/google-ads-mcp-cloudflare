from __future__ import annotations

import pytest

from google_ads_mcp.config import (
    Settings,
    google_ads_api_version,
    load_env_files,
    normalize_customer_id,
    parse_accounts,
    resolve_customer_id,
)
from google_ads_mcp.errors import AppError


def test_normalize_and_resolve_customer_id() -> None:
    assert normalize_customer_id("790-888-4890") == "7908884890"
    accounts_json = '{"MCC": "790-888-4890", "Banda Sim": "466-946-1974"}'
    assert parse_accounts(accounts_json) == {
        "MCC": "7908884890",
        "Banda Sim": "4669461974",
    }
    assert resolve_customer_id("banda sim", accounts_json) == "4669461974"
    assert resolve_customer_id("123-456-7890", accounts_json) == "1234567890"

    with pytest.raises(AppError) as exc_info:
        normalize_customer_id("12345")
    assert exc_info.value.code == "INVALID_CUSTOMER_ID"


def test_parse_accounts_validation() -> None:
    assert parse_accounts("") == {}
    with pytest.raises(AppError) as exc_info:
        parse_accounts("not-json")
    assert exc_info.value.code == "INVALID_ACCOUNTS_JSON"


def test_api_version_validation() -> None:
    assert google_ads_api_version(None) == "v25"
    assert google_ads_api_version("v26") == "v26"
    with pytest.raises(AppError) as exc_info:
        google_ads_api_version("25")
    assert exc_info.value.code == "INVALID_API_VERSION"


def test_load_env_files_precedence(tmp_path, monkeypatch) -> None:
    (tmp_path / "pyproject.toml").write_text("[project]\nname='x'\n", encoding="utf-8")
    (tmp_path / ".dev.vars").write_text(
        "GOOGLE_ADS_API_VERSION=v24\nGOOGLE_ADS_DEVELOPER_TOKEN=from-dev-vars\n",
        encoding="utf-8",
    )
    (tmp_path / ".env").write_text(
        "GOOGLE_ADS_API_VERSION=v25\nMCP_PORT=9100\n",
        encoding="utf-8",
    )
    monkeypatch.delenv("GOOGLE_ADS_API_VERSION", raising=False)
    monkeypatch.delenv("GOOGLE_ADS_DEVELOPER_TOKEN", raising=False)
    monkeypatch.setenv("MCP_PORT", "9200")

    loaded = load_env_files(tmp_path)
    assert [p.name for p in loaded] == [".dev.vars", ".env"]
    settings = Settings.from_env()
    assert settings.api_version == "v25"
    assert settings.developer_token == "from-dev-vars"
    assert settings.port == 9200

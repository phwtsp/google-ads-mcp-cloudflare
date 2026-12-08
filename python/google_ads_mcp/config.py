"""Configuration loading and customer ID validation."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

from .errors import AppError

CUSTOMER_ID_PATTERN = re.compile(r"^\d{10}$")
API_VERSION_PATTERN = re.compile(r"^v\d+$")

REQUIRED_GOOGLE_ADS_ENV_VARS = (
    "GOOGLE_ADS_DEVELOPER_TOKEN",
    "GOOGLE_ADS_CLIENT_ID",
    "GOOGLE_ADS_CLIENT_SECRET",
    "GOOGLE_ADS_REFRESH_TOKEN",
)


def find_project_root(start: Path | None = None) -> Path:
    """Locate the repository root containing .dev.vars or pyproject.toml."""
    current = (start or Path.cwd()).resolve()
    for candidate in (current, *current.parents):
        if (candidate / "pyproject.toml").is_file() or (candidate / "wrangler.jsonc").is_file():
            return candidate
    return current


def parse_env_file(path: Path) -> dict[str, str]:
    """Parse KEY=VALUE lines from a .dev.vars or .env file."""
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if key.startswith("export "):
            key = key[7:].strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        if key:
            values[key] = value
    return values


def load_env_files(base_dir: Path | None = None) -> list[Path]:
    """Load .env and .dev.vars into os.environ without overriding existing env vars.

    Precedence: existing process env > .env > .dev.vars.
    """
    root = find_project_root(base_dir)
    loaded: list[Path] = []
    merged: dict[str, str] = {}
    for filename in (".dev.vars", ".env"):
        file_path = root / filename
        if file_path.is_file():
            merged.update(parse_env_file(file_path))
            loaded.append(file_path)
    for key, value in merged.items():
        os.environ.setdefault(key, value)
    return loaded


def update_env_file_vars(path: Path, updates: Mapping[str, str]) -> None:
    """Update or append KEY=VALUE entries in a .dev.vars/.env file preserving existing lines."""
    lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
    remaining = dict(updates)
    new_lines: list[str] = []

    for raw_line in lines:
        stripped = raw_line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            key = stripped.split("=", 1)[0].strip()
            if key.startswith("export "):
                key = key[7:].strip()
            if key in remaining:
                new_lines.append(f"{key}={remaining.pop(key)}")
                continue
        new_lines.append(raw_line)

    for key, value in remaining.items():
        new_lines.append(f"{key}={value}")

    path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")


def normalize_customer_id(value: str) -> str:
    """Strip non-digits and validate a 10-digit Google Ads customer ID."""
    customer_id = re.sub(r"\D", "", value)
    if not CUSTOMER_ID_PATTERN.fullmatch(customer_id):
        raise AppError("INVALID_CUSTOMER_ID", "Customer ID deve conter exatamente 10 dígitos.")
    return customer_id


def parse_accounts(value: str | None) -> dict[str, str]:
    """Parse ACCOUNTS_JSON into a mapping of alias -> 10-digit customer ID."""
    if not value:
        return {}
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError as exc:
        raise AppError(
            "INVALID_ACCOUNTS_JSON",
            "ACCOUNTS_JSON deve ser um objeto JSON de nome para customer ID.",
            500,
        ) from exc
    if not isinstance(parsed, dict):
        raise AppError(
            "INVALID_ACCOUNTS_JSON",
            "ACCOUNTS_JSON deve ser um objeto JSON de nome para customer ID.",
            500,
        )
    result: dict[str, str] = {}
    for name, raw_id in parsed.items():
        if not isinstance(name, str) or not isinstance(raw_id, str):
            raise AppError(
                "INVALID_ACCOUNTS_JSON",
                "ACCOUNTS_JSON deve ser um objeto JSON de nome para customer ID.",
                500,
            )
        result[name] = normalize_customer_id(raw_id)
    return result


def resolve_customer_id(identifier: str, accounts_json: str | None) -> str:
    """Resolve an account alias (case-insensitive) or direct 10-digit ID."""
    accounts = parse_accounts(accounts_json)
    target = identifier.strip().lower()
    for name, customer_id in accounts.items():
        if name.lower() == target:
            return customer_id
    return normalize_customer_id(identifier)


def google_ads_api_version(version: str | None) -> str:
    """Validate and return the configured Google Ads REST API version."""
    resolved = (version or "v25").strip()
    if not API_VERSION_PATTERN.fullmatch(resolved):
        raise AppError("INVALID_API_VERSION", "GOOGLE_ADS_API_VERSION deve ter o formato v25.", 500)
    return resolved


def parse_bool(value: str | None, default: bool) -> bool:
    """Parse boolean environment variable values."""
    if value is None or not value.strip():
        return default
    normalized = value.strip().lower()
    if normalized in ("1", "true", "yes", "on"):
        return True
    if normalized in ("0", "false", "no", "off"):
        return False
    return default


@dataclass(frozen=True)
class Settings:
    """Runtime settings for the local Python Google Ads MCP server."""

    developer_token: str = ""
    client_id: str = ""
    client_secret: str = ""
    refresh_token: str = ""
    login_customer_id: str = ""
    api_version: str = "v25"
    accounts_json: str = ""
    host: str = "0.0.0.0"
    port: int = 8000
    mcp_path: str = "/mcp"
    transport: str = "streamable-http"
    json_response: bool = True
    stateless_http: bool = True
    mcp_api_key: str = ""
    allowed_hosts: tuple[str, ...] = ()

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Settings:
        source = env if env is not None else os.environ
        raw_path = (source.get("MCP_PATH") or source.get("MCP_MOUNT_PATH") or "/mcp").strip() or "/mcp"
        if not raw_path.startswith("/"):
            raw_path = f"/{raw_path}"

        raw_hosts = source.get("MCP_ALLOWED_HOSTS", "").strip()
        allowed_hosts = tuple(item.strip() for item in raw_hosts.split(",") if item.strip())

        raw_port = (source.get("MCP_PORT") or source.get("PORT") or "8000").strip()
        try:
            port = int(raw_port)
        except ValueError as exc:
            raise AppError("INVALID_PORT", f"Porta inválida: {raw_port}", 500) from exc

        return cls(
            developer_token=source.get("GOOGLE_ADS_DEVELOPER_TOKEN", "").strip(),
            client_id=source.get("GOOGLE_ADS_CLIENT_ID", "").strip(),
            client_secret=source.get("GOOGLE_ADS_CLIENT_SECRET", "").strip(),
            refresh_token=source.get("GOOGLE_ADS_REFRESH_TOKEN", "").strip(),
            login_customer_id=source.get("GOOGLE_ADS_LOGIN_CUSTOMER_ID", "").strip(),
            api_version=google_ads_api_version(source.get("GOOGLE_ADS_API_VERSION")),
            accounts_json=source.get("ACCOUNTS_JSON", "").strip(),
            host=(source.get("MCP_HOST") or source.get("HOST") or "0.0.0.0").strip(),
            port=port,
            mcp_path=raw_path,
            transport=(source.get("MCP_TRANSPORT") or "streamable-http").strip().lower(),
            json_response=parse_bool(source.get("MCP_JSON_RESPONSE"), True),
            stateless_http=parse_bool(source.get("MCP_STATELESS_HTTP"), True),
            mcp_api_key=source.get("MCP_API_KEY", "").strip(),
            allowed_hosts=allowed_hosts,
        )

    def missing_google_ads_vars(self) -> list[str]:
        mapping = {
            "GOOGLE_ADS_DEVELOPER_TOKEN": self.developer_token,
            "GOOGLE_ADS_CLIENT_ID": self.client_id,
            "GOOGLE_ADS_CLIENT_SECRET": self.client_secret,
            "GOOGLE_ADS_REFRESH_TOKEN": self.refresh_token,
        }
        return [name for name in REQUIRED_GOOGLE_ADS_ENV_VARS if not mapping[name]]

    def accounts(self) -> dict[str, str]:
        return parse_accounts(self.accounts_json)

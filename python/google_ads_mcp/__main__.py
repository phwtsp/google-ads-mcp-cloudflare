"""CLI entrypoint for running or verifying the local Python Google Ads MCP server."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import subprocess
import sys
from pathlib import Path

import uvicorn

from .client import GoogleAdsClient
from .config import Settings, find_project_root, load_env_files
from .errors import AppError
from .oauth_setup import run_local_oauth_flow, save_and_verify_refresh_token
from .server import build_http_app, create_mcp_server

TAILSCALE_BINARIES = (
    "tailscale",
    "/Applications/Tailscale.app/Contents/MacOS/Tailscale",
)


def _detect_tailscale_ip() -> str | None:
    for binary in TAILSCALE_BINARIES:
        try:
            proc = subprocess.run(
                [binary, "ip", "-4"],
                capture_output=True,
                text=True,
                timeout=2,
                check=False,
            )
            if proc.returncode == 0:
                ip = proc.stdout.strip().splitlines()[0].strip()
                if ip:
                    return ip
        except (OSError, IndexError, subprocess.SubprocessError):
            continue
    return None


async def _run_credential_check(settings: Settings) -> int:
    missing = settings.missing_google_ads_vars()
    try:
        accounts = settings.accounts()
    except AppError as exc:
        print(json.dumps({"status": "error", "code": exc.code, "message": exc.message}, indent=2, ensure_ascii=False))
        return 1

    print(
        json.dumps(
            {
                "config": {
                    "apiVersion": settings.api_version,
                    "loginCustomerIdConfigured": bool(settings.login_customer_id),
                    "accounts": accounts,
                    "missing": missing,
                }
            },
            indent=2,
            ensure_ascii=False,
        )
    )
    if missing:
        return 1

    client = GoogleAdsClient(settings)
    try:
        await client.get_access_token(force_refresh=True)
        accessible = await client.list_accessible_customers()
        print(
            json.dumps(
                {
                    "oauth": "ok",
                    "accessibleCustomers": accessible,
                },
                indent=2,
                ensure_ascii=False,
            )
        )
        return 0
    except AppError as exc:
        print(
            json.dumps(
                {
                    "oauth_or_api_error": exc.to_payload(),
                },
                indent=2,
                ensure_ascii=False,
            )
        )
        return 2
    finally:
        await client.aclose()


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="google-ads-mcp",
        description="Servidor MCP local em Python para Google Ads (Streamable HTTP / Tailscale / stdio).",
    )
    parser.add_argument(
        "--transport",
        choices=("streamable-http", "sse", "stdio"),
        default=None,
        help="Transporte MCP (padrão: streamable-http, ou MCP_TRANSPORT).",
    )
    parser.add_argument("--host", default=None, help="Host HTTP (padrão: 0.0.0.0 ou MCP_HOST).")
    parser.add_argument("--port", type=int, default=None, help="Porta HTTP (padrão: 8000 ou MCP_PORT).")
    parser.add_argument("--path", default=None, help="Caminho MCP HTTP (padrão: /mcp ou MCP_PATH).")
    parser.add_argument(
        "--env-dir",
        type=Path,
        default=None,
        help="Diretório contendo .dev.vars / .env (padrão: raiz do projeto).",
    )
    parser.add_argument(
        "--check-credentials",
        action="store_true",
        help="Valida configuração local, renova o token OAuth e consulta listAccessibleCustomers.",
    )
    parser.add_argument(
        "--auth",
        action="store_true",
        help="Abre o login Google no navegador para gerar um novo GOOGLE_ADS_REFRESH_TOKEN e salvar no .dev.vars.",
    )
    parser.add_argument(
        "--save-refresh-token",
        default=None,
        help="Valida um GOOGLE_ADS_REFRESH_TOKEN (ex.: do OAuth Playground) e salva no .dev.vars.",
    )
    parser.add_argument("--oauth-port", type=int, default=8765, help="Porta local do callback OAuth (padrão: 8765).")
    parser.add_argument("--client-id", default=None, help="Sobrescreve GOOGLE_ADS_CLIENT_ID ao autenticar/salvar.")
    parser.add_argument("--client-secret", default=None, help="Sobrescreve GOOGLE_ADS_CLIENT_SECRET ao autenticar/salvar.")
    return parser


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    loaded_files = load_env_files(args.env_dir)
    base_settings = Settings.from_env()
    mcp_path = args.path if args.path is not None else base_settings.mcp_path
    if not mcp_path.startswith("/"):
        mcp_path = f"/{mcp_path}"

    settings = Settings(
        developer_token=base_settings.developer_token,
        client_id=base_settings.client_id,
        client_secret=base_settings.client_secret,
        refresh_token=base_settings.refresh_token,
        login_customer_id=base_settings.login_customer_id,
        api_version=base_settings.api_version,
        accounts_json=base_settings.accounts_json,
        host=args.host if args.host is not None else base_settings.host,
        port=args.port if args.port is not None else base_settings.port,
        mcp_path=mcp_path,
        transport=args.transport if args.transport is not None else base_settings.transport,
        json_response=base_settings.json_response,
        stateless_http=base_settings.stateless_http,
        mcp_api_key=base_settings.mcp_api_key,
        allowed_hosts=base_settings.allowed_hosts,
    )

    if args.check_credentials:
        return asyncio.run(_run_credential_check(settings))

    target_env_file = (args.env_dir / ".dev.vars") if args.env_dir else (find_project_root() / ".dev.vars")

    if args.auth:
        try:
            result = run_local_oauth_flow(
                settings,
                env_file=target_env_file,
                port=args.oauth_port,
                client_id=args.client_id,
                client_secret=args.client_secret,
            )
            print(json.dumps(result, indent=2, ensure_ascii=False))
            return 0
        except AppError as exc:
            print(json.dumps({"error": exc.to_payload()}, indent=2, ensure_ascii=False), file=sys.stderr)
            return 2

    if args.save_refresh_token is not None:
        try:
            result = asyncio.run(
                save_and_verify_refresh_token(
                    settings,
                    args.save_refresh_token,
                    env_file=target_env_file,
                    client_id=args.client_id,
                    client_secret=args.client_secret,
                )
            )
            print(json.dumps(result, indent=2, ensure_ascii=False))
            return 0
        except AppError as exc:
            print(json.dumps({"error": exc.to_payload()}, indent=2, ensure_ascii=False), file=sys.stderr)
            return 2

    if settings.transport == "stdio":
        server, _ = create_mcp_server(settings)
        server.run("stdio")
        return 0

    if settings.transport not in ("streamable-http", "sse"):
        print(f"Transporte inválido: {settings.transport}", file=sys.stderr)
        return 1

    tailscale_ip = _detect_tailscale_ip()
    endpoint_path = "/sse" if settings.transport == "sse" else settings.mcp_path
    env_names = ", ".join(p.name for p in loaded_files) if loaded_files else "process env only"
    logging.getLogger(__name__).info(
        "Google Ads MCP local iniciado (%s) | env=%s | local=http://127.0.0.1:%d%s%s | auth=%s",
        settings.transport,
        env_names,
        settings.port,
        endpoint_path,
        f" | tailscale=http://{tailscale_ip}:{settings.port}{endpoint_path}" if tailscale_ip else "",
        "bearer" if settings.mcp_api_key else "none",
    )

    app = build_http_app(settings)
    uvicorn.run(app, host=settings.host, port=settings.port, log_level="info")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

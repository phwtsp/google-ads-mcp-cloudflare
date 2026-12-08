"""Interactive OAuth 2.0 helper to obtain, verify, and save a Google Ads refresh token."""

from __future__ import annotations

import asyncio
import html
import json
import secrets
import urllib.parse
import webbrowser
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import httpx

from .client import GoogleAdsClient, TOKEN_URL
from .config import Settings, find_project_root, update_env_file_vars
from .errors import AppError

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
ADWORDS_SCOPE = "https://www.googleapis.com/auth/adwords"


def build_authorize_url(client_id: str, redirect_uri: str, state: str) -> str:
    params = urllib.parse.urlencode(
        {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": ADWORDS_SCOPE,
            "access_type": "offline",
            "prompt": "consent",
            "state": state,
        }
    )
    return f"{GOOGLE_AUTH_URL}?{params}"


async def exchange_code_for_tokens(
    *,
    client_id: str,
    client_secret: str,
    code: str,
    redirect_uri: str,
    http_client: httpx.AsyncClient | None = None,
) -> dict[str, Any]:
    async def _post(client: httpx.AsyncClient) -> httpx.Response:
        return await client.post(
            TOKEN_URL,
            data={
                "client_id": client_id,
                "client_secret": client_secret,
                "code": code,
                "redirect_uri": redirect_uri,
                "grant_type": "authorization_code",
            },
        )

    if http_client is not None:
        response = await _post(http_client)
    else:
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await _post(client)

    payload = response.json() if response.content else {}
    if response.status_code >= 400 or not isinstance(payload, dict) or not payload.get("refresh_token"):
        err = payload.get("error") if isinstance(payload, dict) else None
        desc = payload.get("error_description") if isinstance(payload, dict) else None
        msg = f"{err}: {desc}" if err and desc else str(desc or err or "Não foi possível obter refresh_token.")
        raise AppError("GOOGLE_OAUTH_ERROR", msg, 502)
    return payload


async def save_and_verify_refresh_token(
    settings: Settings,
    refresh_token: str,
    *,
    env_file: Path | None = None,
    client_id: str | None = None,
    client_secret: str | None = None,
    http_client: httpx.AsyncClient | None = None,
) -> dict[str, Any]:
    """Validate a Google Ads refresh token (OAuth + API access) and persist it to .dev.vars."""
    clean_token = refresh_token.strip()
    if not clean_token:
        raise AppError("INVALID_REFRESH_TOKEN", "Refresh token vazio.")

    updated_settings = replace(
        settings,
        client_id=(client_id or settings.client_id).strip(),
        client_secret=(client_secret or settings.client_secret).strip(),
        refresh_token=clean_token,
    )

    ads_client = GoogleAdsClient(updated_settings, http_client=http_client)
    try:
        await ads_client.get_access_token(force_refresh=True)
        accessible = await ads_client.list_accessible_customers()

        # Also test a minimal GAQL query if a customer or login_customer_id is configured,
        # so CLOUD_PROJECT_NOT_APPROVED_FOR_PRODUCTION is caught immediately.
        test_customer = updated_settings.login_customer_id
        if not test_customer:
            accounts = updated_settings.accounts()
            if accounts:
                test_customer = next(iter(accounts.values()))

        probe_status = "skipped"
        if test_customer:
            await ads_client.search(test_customer, "SELECT customer.id FROM customer LIMIT 1", 1)
            probe_status = "ok"
    finally:
        if http_client is None:
            await ads_client.aclose()

    target_file = env_file or (find_project_root() / ".dev.vars")
    updates: dict[str, str] = {"GOOGLE_ADS_REFRESH_TOKEN": clean_token}
    if client_id:
        updates["GOOGLE_ADS_CLIENT_ID"] = updated_settings.client_id
    if client_secret:
        updates["GOOGLE_ADS_CLIENT_SECRET"] = updated_settings.client_secret
    update_env_file_vars(target_file, updates)

    return {
        "savedTo": str(target_file),
        "oauth": "ok",
        "accessibleCustomers": accessible,
        "gaqlProbe": probe_status,
    }


def _wait_for_oauth_callback(port: int, expected_state: str, timeout_seconds: int = 180) -> str:
    result: dict[str, str] = {}

    class CallbackHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            return

        def do_GET(self) -> None:  # noqa: N802
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path not in ("/", "/callback"):
                self.send_response(404)
                self.end_headers()
                return

            params = urllib.parse.parse_qs(parsed.query)
            error = params.get("error", [None])[0]
            code = params.get("code", [None])[0]
            state = params.get("state", [None])[0]

            if error:
                result["error"] = str(error)
                body = f"<h1>Autorização cancelada ou recusada</h1><p>{html.escape(str(error))}</p>"
                status = 400
            elif not code or state != expected_state:
                result["error"] = "invalid_state_or_missing_code"
                body = "<h1>Estado OAuth inválido ou código ausente.</h1>"
                status = 400
            else:
                result["code"] = str(code)
                body = "<h1>Autorização concluída!</h1><p>Você já pode fechar esta aba e voltar ao terminal.</p>"
                status = 200

            encoded = body.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

    server = HTTPServer(("127.0.0.1", port), CallbackHandler)
    server.timeout = 1.0
    try:
        elapsed = 0.0
        while "code" not in result and "error" not in result and elapsed < timeout_seconds:
            server.handle_request()
            elapsed += 1.0
    finally:
        server.server_close()

    if "error" in result:
        raise AppError("GOOGLE_OAUTH_ERROR", f"Erro na autorização Google: {result['error']}")
    if "code" not in result:
        raise AppError("OAUTH_TIMEOUT", "Tempo esgotado aguardando retorno do login Google no navegador.")
    return result["code"]


def run_local_oauth_flow(
    settings: Settings,
    *,
    env_file: Path | None = None,
    port: int = 8765,
    client_id: str | None = None,
    client_secret: str | None = None,
) -> dict[str, Any]:
    """Open Google OAuth in the local browser, capture callback, verify, and update .dev.vars."""
    resolved_client_id = (client_id or settings.client_id).strip()
    resolved_client_secret = (client_secret or settings.client_secret).strip()
    if not resolved_client_id or not resolved_client_secret:
        raise AppError("MISSING_CONFIGURATION", "GOOGLE_ADS_CLIENT_ID e GOOGLE_ADS_CLIENT_SECRET são obrigatórios.", 500)

    redirect_uri = f"http://127.0.0.1:{port}/callback"
    state = secrets.token_urlsafe(24)
    auth_url = build_authorize_url(resolved_client_id, redirect_uri, state)

    print("Abrindo autorização OAuth do Google Ads no navegador...")
    print(f"Redirect URI: {redirect_uri}")
    print(f"Se o navegador não abrir automaticamente, acesse:\n{auth_url}\n")
    webbrowser.open(auth_url)

    code = _wait_for_oauth_callback(port, state)

    async def _finish() -> dict[str, Any]:
        tokens = await exchange_code_for_tokens(
            client_id=resolved_client_id,
            client_secret=resolved_client_secret,
            code=code,
            redirect_uri=redirect_uri,
        )
        return await save_and_verify_refresh_token(
            settings,
            tokens["refresh_token"],
            env_file=env_file,
            client_id=resolved_client_id,
            client_secret=resolved_client_secret,
        )

    return asyncio.run(_finish())

"""Async Google Ads REST API client with OAuth refresh token management."""

from __future__ import annotations

import asyncio
import json
import re
import time
from typing import Any

import httpx

from .config import Settings, normalize_customer_id
from .errors import AppError

TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_ADS_BASE_URL = "https://googleads.googleapis.com"


class GoogleAdsClient:
    """Async REST client mirroring src/google-ads/client.ts."""

    def __init__(
        self,
        settings: Settings,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._settings = settings
        self._external_client = http_client
        self._owned_client: httpx.AsyncClient | None = None
        self._access_token: str | None = None
        self._access_token_expires_at: float = 0.0
        self._token_lock = asyncio.Lock()

    async def _client(self) -> httpx.AsyncClient:
        if self._external_client is not None:
            return self._external_client
        if self._owned_client is None or self._owned_client.is_closed:
            self._owned_client = httpx.AsyncClient(timeout=30.0)
        return self._owned_client

    async def aclose(self) -> None:
        if self._owned_client is not None and not self._owned_client.is_closed:
            await self._owned_client.aclose()
            self._owned_client = None

    def _required(self, name: str, value: str) -> str:
        if not value:
            raise AppError("MISSING_CONFIGURATION", f"Secret obrigatório ausente: {name}.", 500)
        return value

    async def get_access_token(self, *, force_refresh: bool = False) -> str:
        now = time.monotonic()
        if not force_refresh and self._access_token and now < self._access_token_expires_at:
            return self._access_token

        async with self._token_lock:
            now = time.monotonic()
            if not force_refresh and self._access_token and now < self._access_token_expires_at:
                return self._access_token

            client = await self._client()
            response = await client.post(
                TOKEN_URL,
                data={
                    "client_id": self._required("GOOGLE_ADS_CLIENT_ID", self._settings.client_id),
                    "client_secret": self._required("GOOGLE_ADS_CLIENT_SECRET", self._settings.client_secret),
                    "refresh_token": self._required("GOOGLE_ADS_REFRESH_TOKEN", self._settings.refresh_token),
                    "grant_type": "refresh_token",
                },
            )
            try:
                payload = response.json()
            except ValueError:
                payload = {}

            access_token = payload.get("access_token") if isinstance(payload, dict) else None
            if response.status_code >= 400 or not access_token:
                err_desc = payload.get("error_description") if isinstance(payload, dict) else None
                err_code = payload.get("error") if isinstance(payload, dict) else None
                if err_code and err_desc and err_code != err_desc:
                    message = f"{err_code}: {err_desc}"
                else:
                    message = str(err_desc or err_code or "Falha ao renovar acesso ao Google Ads.")
                raise AppError("GOOGLE_OAUTH_ERROR", message, 502)

            expires_in = payload.get("expires_in", 3600)
            try:
                expires_seconds = int(expires_in)
            except (TypeError, ValueError):
                expires_seconds = 3600

            self._access_token = str(access_token)
            self._access_token_expires_at = time.monotonic() + max(expires_seconds - 60, 60)
            return self._access_token

    async def request(
        self,
        path: str,
        body: Any = None,
        customer_id: str | None = None,
        *,
        method: str = "POST",
    ) -> dict[str, Any]:
        access_token = await self.get_access_token()
        headers = {
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json",
            "developer-token": self._required("GOOGLE_ADS_DEVELOPER_TOKEN", self._settings.developer_token),
        }
        if self._settings.login_customer_id:
            headers["login-customer-id"] = normalize_customer_id(self._settings.login_customer_id)

        url = f"{GOOGLE_ADS_BASE_URL}/{self._settings.api_version}/{path}"
        client = await self._client()
        if method.upper() == "GET":
            response = await client.get(url, headers=headers)
        else:
            response = await client.post(url, headers=headers, json=body)
        return self._parse_response(response, customer_id)

    async def search_page(
        self,
        customer_id: str,
        query: str,
        page_token: str | None = None,
    ) -> dict[str, Any]:
        clean_id = normalize_customer_id(customer_id)
        body: dict[str, Any] = {"query": query}
        if page_token:
            body["pageToken"] = page_token
        return await self.request(f"customers/{clean_id}/googleAds:search", body, clean_id)

    async def search(self, customer_id: str, query: str, max_rows: int = 500) -> dict[str, Any]:
        if not isinstance(max_rows, int) or isinstance(max_rows, bool) or max_rows < 1 or max_rows > 5000:
            raise AppError("INVALID_MAX_ROWS", "maxRows deve estar entre 1 e 5000.")
        rows: list[dict[str, Any]] = []
        page_token: str | None = None
        while True:
            page = await self.search_page(customer_id, query, page_token)
            results = page.get("results") or []
            if isinstance(results, list):
                rows.extend(results)
            page_token = page.get("nextPageToken")
            if not page_token or len(rows) >= max_rows:
                break
        return {
            "rows": rows[:max_rows],
            "truncated": bool(page_token) or len(rows) > max_rows,
        }

    async def list_accessible_customers(self) -> list[str]:
        payload = await self.request("customers:listAccessibleCustomers", method="GET")
        resource_names = payload.get("resourceNames") or []
        return [str(item) for item in resource_names]

    def _parse_response(self, response: httpx.Response, customer_id: str | None = None) -> dict[str, Any]:
        request_id = response.headers.get("request-id") or None
        try:
            payload = response.json()
            if not isinstance(payload, dict):
                payload = {}
        except ValueError:
            payload = {}

        if response.status_code < 400:
            return payload

        upstream_error = payload.get("error") if isinstance(payload.get("error"), dict) else {}
        upstream_message = str(
            upstream_error.get("message") or f"Google Ads API retornou HTTP {response.status_code}."
        )
        project_match = re.search(r"project\s+(\d+)", upstream_message, re.IGNORECASE)
        project_number = project_match.group(1) if project_match else None

        details_list = upstream_error.get("details") if isinstance(upstream_error.get("details"), list) else []
        google_ads_errors: list[dict[str, Any]] = []
        for detail in details_list:
            if not isinstance(detail, dict):
                continue
            for err in detail.get("errors") or []:
                if isinstance(err, dict):
                    google_ads_errors.append(
                        {
                            "errorCode": err.get("errorCode"),
                            "message": err.get("message"),
                        }
                    )

        combined_text = f"{upstream_message} {json.dumps(details_list)}"
        api_disabled = response.status_code == 403 and bool(
            re.search(r"has not been used|disabled|SERVICE_DISABLED", combined_text, re.IGNORECASE)
        )

        error_code = (
            "GOOGLE_ADS_API_DISABLED"
            if api_disabled
            else str(upstream_error.get("status") or "GOOGLE_ADS_API_ERROR")
        )
        message = (
            "A Google Ads API está desativada no projeto Google Cloud associado ao OAuth. "
            "Ative googleads.googleapis.com nesse mesmo projeto e tente novamente."
            if api_disabled
            else upstream_message
        )
        details: dict[str, Any] = {
            "requestId": request_id,
            "customerId": customer_id,
            "upstreamStatus": upstream_error.get("status"),
        }
        if google_ads_errors:
            details["googleAdsErrors"] = google_ads_errors
        if project_number:
            details["projectNumber"] = project_number
            details["activationUrl"] = (
                f"https://console.cloud.google.com/apis/library/googleads.googleapis.com?project={project_number}"
            )

        raise AppError(error_code, message, 502, details)

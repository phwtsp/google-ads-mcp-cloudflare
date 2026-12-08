import { googleAdsApiVersion, normalizeCustomerId } from "../config";
import { AppError } from "../errors";
import type { Env } from "../env";
import type { GoogleAdsRow, GoogleAdsSearchResponse, GoogleTokenResponse } from "./types";

const TOKEN_URL = "https://oauth2.googleapis.com/token";
const GOOGLE_ADS_BASE_URL = "https://googleads.googleapis.com";

export class GoogleAdsClient {
  private accessToken?: string;
  private accessTokenExpiresAt = 0;
  private readonly fetcher: typeof fetch;

  constructor(private readonly env: Env, fetcher: typeof fetch = globalThis.fetch) {
    this.fetcher = fetcher.bind(globalThis);
  }

  async search(customerId: string, query: string, maxRows = 500): Promise<{ rows: GoogleAdsRow[]; truncated: boolean }> {
    if (!Number.isInteger(maxRows) || maxRows < 1 || maxRows > 5_000) {
      throw new AppError("INVALID_MAX_ROWS", "maxRows deve estar entre 1 e 5000.");
    }
    const rows: GoogleAdsRow[] = [];
    let pageToken: string | undefined;
    do {
      const page = await this.searchPage(customerId, query, pageToken);
      rows.push(...(page.results || []));
      pageToken = page.nextPageToken;
    } while (pageToken && rows.length < maxRows);
    return { rows: rows.slice(0, maxRows), truncated: Boolean(pageToken) || rows.length > maxRows };
  }

  async request<T>(path: string, body: unknown, customerId?: string): Promise<T> {
    const accessToken = await this.getAccessToken();
    const headers: Record<string, string> = {
      Authorization: `Bearer ${accessToken}`,
      "Content-Type": "application/json",
      "developer-token": this.required("GOOGLE_ADS_DEVELOPER_TOKEN", this.env.GOOGLE_ADS_DEVELOPER_TOKEN),
    };
    if (this.env.GOOGLE_ADS_LOGIN_CUSTOMER_ID) {
      headers["login-customer-id"] = normalizeCustomerId(this.env.GOOGLE_ADS_LOGIN_CUSTOMER_ID);
    }
    const response = await this.fetcher(`${GOOGLE_ADS_BASE_URL}/${googleAdsApiVersion(this.env)}/${path}`, {
      method: "POST",
      headers,
      body: JSON.stringify(body),
    });
    return this.parseResponse<T>(response, customerId);
  }

  private async searchPage(customerId: string, query: string, pageToken?: string): Promise<GoogleAdsSearchResponse> {
    const cleanId = normalizeCustomerId(customerId);
    return this.request<GoogleAdsSearchResponse>(
      `customers/${cleanId}/googleAds:search`,
      { query, ...(pageToken ? { pageToken } : {}) },
      cleanId,
    );
  }

  private async getAccessToken(): Promise<string> {
    if (this.accessToken && Date.now() < this.accessTokenExpiresAt) return this.accessToken;
    const body = new URLSearchParams({
      client_id: this.required("GOOGLE_ADS_CLIENT_ID", this.env.GOOGLE_ADS_CLIENT_ID),
      client_secret: this.required("GOOGLE_ADS_CLIENT_SECRET", this.env.GOOGLE_ADS_CLIENT_SECRET),
      refresh_token: this.required("GOOGLE_ADS_REFRESH_TOKEN", this.env.GOOGLE_ADS_REFRESH_TOKEN),
      grant_type: "refresh_token",
    });
    const response = await this.fetcher(TOKEN_URL, {
      method: "POST",
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body,
    });
    const payload = (await response.json()) as GoogleTokenResponse;
    if (!response.ok || !payload.access_token) {
      throw new AppError("GOOGLE_OAUTH_ERROR", payload.error_description || payload.error || "Falha ao renovar acesso ao Google Ads.", 502);
    }
    this.accessToken = payload.access_token;
    this.accessTokenExpiresAt = Date.now() + Math.max((payload.expires_in || 3_600) - 60, 60) * 1_000;
    return this.accessToken;
  }

  private required(name: string, value?: string): string {
    if (!value) throw new AppError("MISSING_CONFIGURATION", `Secret obrigatório ausente: ${name}.`, 500);
    return value;
  }

  private async parseResponse<T>(response: Response, customerId?: string): Promise<T> {
    const requestId = response.headers.get("request-id") || undefined;
    const payload = (await response.json().catch(() => ({}))) as Record<string, unknown>;
    if (!response.ok) {
      const upstreamError = payload.error as { message?: string; status?: string; details?: unknown } | undefined;
      const upstreamMessage = upstreamError?.message || `Google Ads API retornou HTTP ${response.status}.`;
      const projectNumber = upstreamMessage.match(/project\s+(\d+)/i)?.[1];
      const googleAdsErrors = (Array.isArray(upstreamError?.details) ? upstreamError.details : [])
        .flatMap((detail) => ((detail as { errors?: unknown[] })?.errors ?? []) as { errorCode?: unknown; message?: string }[])
        .map((error) => ({ errorCode: error.errorCode, message: error.message }));
      const apiDisabled = response.status === 403
        && /has not been used|disabled|SERVICE_DISABLED/i.test(`${upstreamMessage} ${JSON.stringify(upstreamError?.details || "")}`);
      throw new AppError(
        apiDisabled ? "GOOGLE_ADS_API_DISABLED" : upstreamError?.status || "GOOGLE_ADS_API_ERROR",
        apiDisabled
          ? "A Google Ads API está desativada no projeto Google Cloud associado ao OAuth. Ative googleads.googleapis.com nesse mesmo projeto e tente novamente."
          : upstreamMessage,
        502,
        {
          requestId,
          customerId,
          upstreamStatus: upstreamError?.status,
          ...(googleAdsErrors.length ? { googleAdsErrors } : {}),
          ...(projectNumber ? {
            projectNumber,
            activationUrl: `https://console.cloud.google.com/apis/library/googleads.googleapis.com?project=${projectNumber}`,
          } : {}),
        },
      );
    }
    return payload as T;
  }
}

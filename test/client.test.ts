import { describe, expect, it, vi } from "vitest";
import type { Env } from "../src/env";
import { GoogleAdsClient } from "../src/google-ads/client";

const env = {
  GOOGLE_ADS_DEVELOPER_TOKEN: "developer-token",
  GOOGLE_ADS_CLIENT_ID: "client-id",
  GOOGLE_ADS_CLIENT_SECRET: "client-secret",
  GOOGLE_ADS_REFRESH_TOKEN: "refresh-token",
  GOOGLE_ADS_LOGIN_CUSTOMER_ID: "123-456-7890",
  GOOGLE_ADS_API_VERSION: "v25",
} as Env;

describe("GoogleAdsClient", () => {
  it("refreshes OAuth and calls the paged REST search endpoint", async () => {
    const fetcher = vi.fn()
      .mockResolvedValueOnce(Response.json({ access_token: "access-token", expires_in: 3600 }))
      .mockResolvedValueOnce(Response.json({ results: [{ campaign: { id: "1" } }] }));
    const result = await new GoogleAdsClient(env, fetcher).search("987-654-3210", "SELECT campaign.id FROM campaign", 10);
    expect(result.rows).toHaveLength(1);
    expect(fetcher).toHaveBeenCalledTimes(2);
    const [url, options] = fetcher.mock.calls[1]!;
    expect(url).toBe("https://googleads.googleapis.com/v25/customers/9876543210/googleAds:search");
    expect(options.headers).toMatchObject({
      Authorization: "Bearer access-token",
      "developer-token": "developer-token",
      "login-customer-id": "1234567890",
    });
  });

  it("surfaces a safe structured upstream error", async () => {
    const fetcher = vi.fn()
      .mockResolvedValueOnce(Response.json({ access_token: "access-token" }))
      .mockResolvedValueOnce(Response.json({ error: { status: "INVALID_ARGUMENT", message: "Invalid GAQL" } }, { status: 400 }));
    await expect(new GoogleAdsClient(env, fetcher).search("9876543210", "SELECT invalid FROM campaign", 10)).rejects.toMatchObject({
      code: "INVALID_ARGUMENT",
      message: "Invalid GAQL",
    });
  });
});

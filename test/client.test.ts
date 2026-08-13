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
  it("preserves the Cloudflare runtime this reference when calling fetch", async () => {
    const runtimeFetch = vi.fn(async function (this: typeof globalThis) {
      if (this !== globalThis) throw new TypeError("Illegal invocation");
      return runtimeFetch.mock.calls.length === 1
        ? Response.json({ access_token: "access-token", expires_in: 3600 })
        : Response.json({ results: [{ campaign: { id: "1" } }] });
    });
    vi.stubGlobal("fetch", runtimeFetch);
    try {
      const result = await new GoogleAdsClient(env).search("9876543210", "SELECT campaign.id FROM campaign", 10);
      expect(result.rows).toHaveLength(1);
      expect(runtimeFetch).toHaveBeenCalledTimes(2);
    } finally {
      vi.unstubAllGlobals();
    }
  });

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
    expect(JSON.parse(String(options.body))).toEqual({ query: "SELECT campaign.id FROM campaign" });
  });

  it("uses the fixed Google Ads page size and sends only pageToken when paginating", async () => {
    const fetcher = vi.fn()
      .mockResolvedValueOnce(Response.json({ access_token: "access-token", expires_in: 3600 }))
      .mockResolvedValueOnce(Response.json({ results: [{ campaign: { id: "1" } }], nextPageToken: "next-page" }))
      .mockResolvedValueOnce(Response.json({ results: [{ campaign: { id: "2" } }] }));
    const query = "SELECT campaign.id FROM campaign";
    const result = await new GoogleAdsClient(env, fetcher).search("9876543210", query, 10);
    expect(result.rows).toHaveLength(2);
    expect(JSON.parse(String(fetcher.mock.calls[1]![1].body))).toEqual({ query });
    expect(JSON.parse(String(fetcher.mock.calls[2]![1].body))).toEqual({ query, pageToken: "next-page" });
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

  it("turns a disabled Google Ads API response into an actionable error", async () => {
    const fetcher = vi.fn()
      .mockResolvedValueOnce(Response.json({ access_token: "access-token" }))
      .mockResolvedValueOnce(Response.json({
        error: {
          status: "PERMISSION_DENIED",
          message: "Google Ads API has not been used in project 566841809685 before or it is disabled.",
        },
      }, { status: 403 }));
    await expect(new GoogleAdsClient(env, fetcher).search("9876543210", "SELECT campaign.id FROM campaign", 10)).rejects.toMatchObject({
      code: "GOOGLE_ADS_API_DISABLED",
      details: {
        projectNumber: "566841809685",
        activationUrl: "https://console.cloud.google.com/apis/library/googleads.googleapis.com?project=566841809685",
      },
    });
  });
});

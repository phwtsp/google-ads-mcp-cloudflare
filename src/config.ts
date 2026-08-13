import { AppError } from "./errors";
import type { Env } from "./env";

const CUSTOMER_ID_PATTERN = /^\d{10}$/;
const API_VERSION_PATTERN = /^v\d+$/;

export function normalizeCustomerId(value: string): string {
  const customerId = value.replace(/\D/g, "");
  if (!CUSTOMER_ID_PATTERN.test(customerId)) {
    throw new AppError("INVALID_CUSTOMER_ID", "Customer ID deve conter exatamente 10 dígitos.");
  }
  return customerId;
}

export function parseAccounts(value?: string): Record<string, string> {
  if (!value) return {};
  try {
    const parsed: unknown = JSON.parse(value);
    if (!parsed || Array.isArray(parsed) || typeof parsed !== "object") throw new Error();
    return Object.fromEntries(
      Object.entries(parsed).map(([name, id]) => {
        if (typeof id !== "string") throw new Error();
        return [name, normalizeCustomerId(id)];
      }),
    );
  } catch {
    throw new AppError("INVALID_ACCOUNTS_JSON", "ACCOUNTS_JSON deve ser um objeto JSON de nome para customer ID.", 500);
  }
}

export function resolveCustomerId(identifier: string, env: Env): string {
  const accounts = parseAccounts(env.ACCOUNTS_JSON);
  const match = Object.entries(accounts).find(([name]) => name.toLocaleLowerCase() === identifier.trim().toLocaleLowerCase());
  return match ? match[1] : normalizeCustomerId(identifier);
}

export function googleAdsApiVersion(env: Env): string {
  const version = env.GOOGLE_ADS_API_VERSION || "v25";
  if (!API_VERSION_PATTERN.test(version)) {
    throw new AppError("INVALID_API_VERSION", "GOOGLE_ADS_API_VERSION deve ter o formato v25.", 500);
  }
  return version;
}

export function allowedEmails(env: Env): Set<string> {
  return new Set(env.ALLOWED_GOOGLE_EMAILS.split(",").map((email) => email.trim().toLocaleLowerCase()).filter(Boolean));
}

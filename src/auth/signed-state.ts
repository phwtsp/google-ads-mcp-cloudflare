interface SignedPayload<T> {
  data: T;
  expiresAt: number;
}

export async function createSignedState<T>(data: T, secret: string, ttlSeconds: number): Promise<string> {
  if (!secret) throw new Error("COOKIE_ENCRYPTION_KEY não configurada.");
  const encodedPayload = encodeBase64Url(JSON.stringify({
    data,
    expiresAt: Date.now() + ttlSeconds * 1_000,
  } satisfies SignedPayload<T>));
  const signature = await sign(encodedPayload, secret);
  return `${encodedPayload}.${signature}`;
}

export async function verifySignedState<T>(value: string | undefined, secret: string): Promise<T | null> {
  if (!value || !secret) return null;
  const [encodedPayload, signature, extra] = value.split(".");
  if (!encodedPayload || !signature || extra) return null;
  const key = await importKey(secret);
  const isValid = await crypto.subtle.verify(
    "HMAC",
    key,
    decodeBase64UrlBytes(signature),
    new TextEncoder().encode(encodedPayload),
  );
  if (!isValid) return null;
  try {
    const payload = JSON.parse(decodeBase64Url(encodedPayload)) as SignedPayload<T>;
    if (!payload.expiresAt || payload.expiresAt < Date.now()) return null;
    return payload.data;
  } catch {
    return null;
  }
}

async function sign(value: string, secret: string): Promise<string> {
  const signature = await crypto.subtle.sign(
    "HMAC",
    await importKey(secret),
    new TextEncoder().encode(value),
  );
  return encodeBytesBase64Url(new Uint8Array(signature));
}

function importKey(secret: string): Promise<CryptoKey> {
  return crypto.subtle.importKey(
    "raw",
    new TextEncoder().encode(secret),
    { name: "HMAC", hash: "SHA-256" },
    false,
    ["sign", "verify"],
  );
}

function encodeBase64Url(value: string): string {
  return encodeBytesBase64Url(new TextEncoder().encode(value));
}

function encodeBytesBase64Url(value: Uint8Array): string {
  let binary = "";
  for (const byte of value) binary += String.fromCharCode(byte);
  return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

function decodeBase64Url(value: string): string {
  return new TextDecoder().decode(decodeBase64UrlBytes(value));
}

function decodeBase64UrlBytes(value: string): ArrayBuffer {
  const normalized = value.replace(/-/g, "+").replace(/_/g, "/");
  const padded = normalized.padEnd(Math.ceil(normalized.length / 4) * 4, "=");
  const binary = atob(padded);
  return Uint8Array.from(binary, (character) => character.charCodeAt(0)).buffer as ArrayBuffer;
}
